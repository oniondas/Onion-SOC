// =============================================================================
// mac_accel.sv — 4-lane fixed-point MAC / 1-D convolution accelerator
// -----------------------------------------------------------------------------
// Operations (see docs/modules/accel.md for the derivations):
//   DOT : RESULT  = sat32( (Σ_{i<LEN} X[i]·W[i] + r) >>> s )
//   FIR : Y[n]    = sat16( (Σ_{k<T}  W[k]·X[n+k] + r) >>> s ),  n < LEN
//   r = (s>0) ? 2^(s−1) : 0  (round half up), optional ReLU: y = max(y,0)
//
// Datapath: 4 MAC lanes. Each buffer (X, W) is split into 4 banks by
// element index mod 4, so any 4 *consecutive* elements live in 4 different
// banks and can be read in one cycle even from an unaligned start index
// (needed for X[n+k] in FIR mode). Bank b serves element
//     e_b = start + ((b − start) mod 4)       at bank address e_b >> 2
// and its output is routed to lane (b − start) mod 4.
//
// Accumulator width: |x·w| ≤ 2^30 (−32768·−32768), 256 terms → |Σ| ≤ 2^38,
// so a 40-bit signed accumulator can never overflow; only the final result is
// rounded and saturated.
//
// Pipeline (one 4-element step per clock):
//   P0 issue  : bank addresses + lane masks
//   P1 read   : RAM outputs → rotate → 4 products (registered, DSP-mappable)
//   P2 reduce : s = p0+p1+p2+p3                       (v2.2, registered)
//   P3 acc    : acc += s ; on the last step of an output: fin = acc + s
//   P4 shift  : sh = fin >>> SHIFT                     (v2.2, registered)
//   P5 write  : saturate (+ReLU) → Y RAM / RESULT, DONE
// Throughput: FIR = LEN·⌈T/4⌉ cycles, DOT = ⌈LEN/4⌉ cycles, + 5 cycles pipeline fill
// (CYCLES register = steps + 5, checked against model/accel_model.py).
//
// v2.2 (FPGA timing): v2.1 did acc + p0 + p1 + p2 + p3, the rounding add, the variable
// shift and the saturation compare in one cycle and wrote the result straight into the
// Y RAM: 3 cascaded DSP48E1 + 13 CARRY4, 15.7 ns, the worst path of the whole SoC on an
// Artix-7 (62.5 MHz ceiling). Now each cycle does one of those things:
//   * the 4-product sum is registered first (P2), so the accumulator loop is one 40-bit
//     two-input add (acc_q + s), which is the only true recurrence in the datapath;
//   * the rounding term r = 2^(s−1) is preloaded into the accumulator when an output
//     starts instead of being added at the end: (Σ + r) is the same number either way,
//     and it removes a whole 40-bit adder from the output path;
//   * shift (P4) and saturate/write (P5) get a cycle each.
// Cost: 3 more cycles of latency per job (not per output: outputs still stream one
// per step), e.g. a 256-pair dot product takes 69 cycles instead of 66.
//
// v2.1 packed bus view (CTRL[4] PACK): the buffers hold one int16 per 32-bit
// word, so moving N samples costs N bus beats. With PACK = 1, word i of the
// WBUF/XBUF/YBUF windows is the element pair {e[2i+1], e[2i]} (i < 128), the
// layout of a packed int16 array in memory: N samples cost N/2 beats and the
// DMA can copy them word for word. It costs nothing in the datapath: elements
// 2i and 2i+1 are always in banks (2i mod 4) and (2i mod 4)+1 of the same row,
// so a packed write is two bank writes in one cycle; Y is split into an even
// and an odd bank (128 × 16 each) for the same reason.
// =============================================================================
module mac_accel (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        irq
);
  // ------------------------------------------------------------ registers
  logic       mode_q, irq_en_q, relu_q, pack_q, busy_q, done_q;
  logic [8:0] len_q, taps_q;
  logic [4:0] shift_q;
  logic [31:0] result_q, cycles_q;

  logic [1:0] region;      // 0 regs, 1 WBUF, 2 XBUF, 3 YBUF
  logic [7:0] bidx;        // element index within a buffer
  assign region = reg_addr[11:10];
  assign bidx   = reg_addr[9:2];
  logic wr, rd;
  assign wr = reg_req && reg_we;
  assign rd = reg_req && !reg_we;

  // ------------------------------------------------------------ buffers
  // 4 banks × 64 entries × 16 bit for X and W; Y is a plain 256 × 16 RAM.
  logic [5:0]  xa [4], wa [4];
  logic [15:0] xq [4], wq [4];
  logic [15:0] yq;
  logic [7:0]  y_waddr;
  logic        y_we;
  logic [15:0] y_wdata;

  // engine-side read addresses (when busy) else bus-side
  logic [5:0]  ex_addr [4], ew_addr [4];

  // bus-side element addressing: unpacked word i = element i; packed word i =
  // elements 2i (low half) and 2i+1 (high half), same bank row
  logic [5:0]  brow;           // bank row of the access
  logic [3:0]  bmask;          // banks written
  assign brow  = pack_q ? bidx[6:1] : bidx[7:2];
  always_comb begin
    bmask = '0;
    if (pack_q) begin bmask[{bidx[0], 1'b0}] = 1'b1; bmask[{bidx[0], 1'b1}] = 1'b1; end
    else        bmask[bidx[1:0]] = 1'b1;
  end
  for (genvar b = 0; b < 4; b++) begin : g_bank
    logic bus_wx, bus_ww;
    logic [15:0] bwd;
    assign bwd    = (pack_q && b[0]) ? reg_wdata[31:16] : reg_wdata[15:0];
    assign bus_wx = wr && region == 2'd2 && bmask[b] && !busy_q;
    assign bus_ww = wr && region == 2'd1 && bmask[b] && !busy_q;
    assign xa[b]  = busy_q ? ex_addr[b] : brow;
    assign wa[b]  = busy_q ? ew_addr[b] : brow;
    sdp_ram #(.WIDTH(16), .DEPTH(64)) u_x (
      .clk, .raddr(xa[b]), .rdata(xq[b]),
      .we(bus_wx), .wbe(1'b1), .waddr(brow), .wdata(bwd));
    sdp_ram #(.WIDTH(16), .DEPTH(64)) u_w (
      .clk, .raddr(wa[b]), .rdata(wq[b]),
      .we(bus_ww), .wbe(1'b1), .waddr(brow), .wdata(bwd));
  end

  // Y: even and odd bank, 128 × 16 each
  logic [15:0] yq_b [2];
  logic [6:0]  y_row;
  assign y_row   = pack_q ? bidx[6:0] : bidx[7:1];
  for (genvar b = 0; b < 2; b++) begin : g_ybank
    sdp_ram #(.WIDTH(16), .DEPTH(128)) u_y (
      .clk, .raddr(y_row), .rdata(yq_b[b]),
      .we(y_we && y_waddr[0] == 1'(b)), .wbe(1'b1), .waddr(y_waddr[7:1]), .wdata(y_wdata));
  end

  // ------------------------------------------------------------ P0: issue
  logic [8:0] n_q;          // output index (FIR) — 0 in DOT mode
  logic [8:0] k_q;          // element offset within the current output: 0,4,8,...
  logic [8:0] span;         // elements per output: T (FIR) or LEN (DOT)
  logic [8:0] outs;         // number of outputs: LEN (FIR) or 1 (DOT)
  logic       issuing;
  assign span = mode_q ? taps_q : len_q;
  assign outs = mode_q ? len_q  : 9'd1;

  logic [8:0] xstart;
  assign xstart = n_q + k_q;          // first X element of this step

  always_comb begin
    for (int b = 0; b < 4; b++) begin
      logic [1:0] lane;
      logic [8:0] e;
      lane       = 2'(b) - xstart[1:0];
      e          = xstart + {7'b0, lane};
      ex_addr[b] = e[7:2];
      ew_addr[b] = k_q[7:2];        // k is a multiple of 4: bank b ↔ lane b
    end
  end

  logic       last_step;
  assign last_step = (k_q + 9'd4 >= span);

  // P1 control (registered alongside the RAM read)
  logic       p1_v, p1_last;
  logic [3:0] p1_mask;
  logic [1:0] p1_rot;
  logic [8:0] p1_n;
  // P2
  logic       p2_v, p2_last;
  logic [8:0] p2_n;
  logic signed [31:0] prod_q [4];

  logic [3:0] mask0;
  always_comb
    for (int l = 0; l < 4; l++) mask0[l] = (k_q + 9'(l) < span);

  // ------------------------------------------------------------ P1: multiply
  logic signed [15:0] xl [4], wl [4];
  always_comb begin
    for (int l = 0; l < 4; l++) begin
      xl[l] = xq[2'(l) + p1_rot];        // lane l came from bank (start + l) mod 4
      wl[l] = wq[l];
    end
  end

  // ------------------------------------------------------------ P2: accumulate
  // P2: sum of the 4 products. |p| <= 2^30, so |s| <= 2^32: 34 bits signed.
  logic               p3_v, p3_last;
  logic [8:0]         p3_n;
  logic signed [33:0] psum_q;
  // P3: accumulate. r is preloaded into acc_q at the start of every output.
  logic signed [39:0] acc_q, acc_sum, rnd;
  assign rnd     = (shift_q != 5'd0) ? (40'sd1 <<< (shift_q - 5'd1)) : 40'sd0;
  assign acc_sum = acc_q + 40'(psum_q);
  logic               p4_v;
  logic [8:0]         p4_n;
  logic signed [39:0] fin_q;
  // P4: arithmetic shift
  logic               p5_v;
  logic [8:0]         p5_n;
  logic signed [39:0] acc_sh;

  logic signed [15:0] sat16;
  logic signed [31:0] sat32;
  always_comb begin
    if (acc_sh > 40'sd32767)        sat16 = 16'sh7FFF;
    else if (acc_sh < -40'sd32768)  sat16 = -16'sh8000;
    else                            sat16 = acc_sh[15:0];
    if (acc_sh > 40'sd2147483647)        sat32 = 32'sh7FFF_FFFF;
    else if (acc_sh < -40'sd2147483648)  sat32 = -32'sh8000_0000;
    else                                 sat32 = acc_sh[31:0];
    if (relu_q && sat16 < 0) sat16 = 16'sd0;
    if (relu_q && sat32 < 0) sat32 = 32'sd0;
  end

  assign y_we    = p5_v && mode_q;
  assign y_waddr = p5_n[7:0];
  assign y_wdata = sat16;

  // ------------------------------------------------------------ control
  logic start;
  assign start = wr && region == 2'd0 && bidx == 8'd0 && reg_wdata[0] && !busy_q;

  always_ff @(posedge clk) begin
    if (rst) begin
      mode_q <= 1'b0; irq_en_q <= 1'b0; relu_q <= 1'b0; pack_q <= 1'b0;
      busy_q <= 1'b0; done_q <= 1'b0;
      len_q <= 9'd1; taps_q <= 9'd1; shift_q <= 5'd0;
      result_q <= 32'd0; cycles_q <= 32'd0;
      issuing <= 1'b0; n_q <= '0; k_q <= '0;
      p1_v <= 1'b0; p2_v <= 1'b0; p3_v <= 1'b0; p4_v <= 1'b0; p5_v <= 1'b0;
      acc_q <= '0;
    end else begin
      // ---- register writes (ignored while busy, except STATUS W1C)
      if (wr && region == 2'd0 && !busy_q) begin
        unique case (bidx)
          8'd0: begin mode_q <= reg_wdata[1]; irq_en_q <= reg_wdata[2]; relu_q <= reg_wdata[3]; pack_q <= reg_wdata[4]; end
          8'd2: len_q   <= reg_wdata[8:0];
          8'd3: taps_q  <= reg_wdata[8:0];
          8'd4: shift_q <= reg_wdata[4:0];
          default: ;
        endcase
      end
      if (wr && region == 2'd0 && bidx == 8'd1 && reg_wdata[1]) done_q <= 1'b0;

      if (start) begin
        busy_q   <= 1'b1;
        done_q   <= 1'b0;
        issuing  <= 1'b1;
        n_q      <= '0;
        k_q      <= '0;
        acc_q    <= rnd;
        cycles_q <= 32'd0;
      end else if (busy_q) begin
        cycles_q <= cycles_q + 32'd1;
      end

      // ---- P0 issue sequencing
      p1_v <= issuing;
      if (issuing) begin
        p1_last <= last_step;
        p1_mask <= mask0;
        p1_rot  <= xstart[1:0];
        p1_n    <= n_q;
        if (last_step) begin
          k_q <= '0;
          if (n_q + 9'd1 >= outs) issuing <= 1'b0;
          else                    n_q <= n_q + 9'd1;
        end else begin
          k_q <= k_q + 9'd4;
        end
      end

      // ---- P1 multiply
      p2_v    <= p1_v;
      p2_last <= p1_last;
      p2_n    <= p1_n;
      for (int l = 0; l < 4; l++)
        prod_q[l] <= p1_mask[l] ? (xl[l] * wl[l]) : 32'sd0;

      // ---- P2 reduce
      p3_v    <= p2_v;
      p3_last <= p2_last;
      p3_n    <= p2_n;
      psum_q  <= 34'(prod_q[0]) + 34'(prod_q[1]) + 34'(prod_q[2]) + 34'(prod_q[3]);

      // ---- P3 accumulate (acc_q = r + partial sum of the current output)
      p4_v <= p3_v && p3_last;
      p4_n <= p3_n;
      if (p3_v) begin
        if (p3_last) begin
          fin_q <= acc_sum;
          acc_q <= rnd;
        end else begin
          acc_q <= acc_sum;
        end
      end

      // ---- P4 shift
      p5_v   <= p4_v;
      p5_n   <= p4_n;
      acc_sh <= fin_q >>> shift_q;

      // ---- P5 saturate / write-out
      if (p5_v) begin
        if (!mode_q) result_q <= sat32;
        if (p5_n + 9'd1 >= outs) begin
          busy_q <= 1'b0;
          done_q <= 1'b1;
        end
      end
    end
  end

  // ------------------------------------------------------------ bus reads
  logic [1:0] rd_region_q;
  logic [1:0] rd_bank_q;
  logic       rd_pack_q;
  logic [31:0] regs_rdata_q;
  always_ff @(posedge clk) begin
    if (rd) begin
      rd_region_q <= region;
      rd_bank_q   <= pack_q ? {bidx[0], 1'b0} : bidx[1:0];
      rd_pack_q   <= pack_q;
      unique case (bidx)
        8'd0:    regs_rdata_q <= {27'b0, pack_q, relu_q, irq_en_q, mode_q, 1'b0};
        8'd1:    regs_rdata_q <= {30'b0, done_q, busy_q};
        8'd2:    regs_rdata_q <= {23'b0, len_q};
        8'd3:    regs_rdata_q <= {23'b0, taps_q};
        8'd4:    regs_rdata_q <= {27'b0, shift_q};
        8'd5:    regs_rdata_q <= result_q;
        8'd6:    regs_rdata_q <= cycles_q;
        default: regs_rdata_q <= 32'd0;
      endcase
    end
  end
  assign yq = yq_b[rd_bank_q[0]];
  always_comb begin
    unique case (rd_region_q)
      2'd1:    reg_rdata = rd_pack_q ? {wq[rd_bank_q | 2'd1], wq[rd_bank_q]} : {{16{wq[rd_bank_q][15]}}, wq[rd_bank_q]};
      2'd2:    reg_rdata = rd_pack_q ? {xq[rd_bank_q | 2'd1], xq[rd_bank_q]} : {{16{xq[rd_bank_q][15]}}, xq[rd_bank_q]};
      2'd3:    reg_rdata = rd_pack_q ? {yq_b[1], yq_b[0]} : {{16{yq[15]}}, yq};
      default: reg_rdata = regs_rdata_q;
    endcase
  end

  assign irq = irq_en_q && done_q;

  logic unused;
  assign unused = ^{reg_addr[31:12], reg_addr[1:0], reg_wstrb, k_q[8], n_q[8], p2_n[8]};
endmodule
