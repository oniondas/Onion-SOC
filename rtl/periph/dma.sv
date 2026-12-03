// =============================================================================
// dma.sv — 2-channel DMA controller with AXI4 burst master, v2
// (golden model: model/dma_model.py — read it for the block maths)
// -----------------------------------------------------------------------------
// Why: v1's accelerator ran 58× faster than software but only 7.9× end to end,
// because the CPU copied every operand over the bus one store at a time. A DMA
// moves blocks with bursts while the CPU does something else (or sleeps).
//
// Per channel: SRC, DST, COUNT elements, element sizes SSIZE/DSIZE (byte, half,
// word) with zero/sign extension or truncation, and increment/fixed address on
// each side (fixed = a peripheral data register). Size conversion lets one
// program feed the accelerator (one int16 per 32-bit word) from a packed
// int16 array.
//
// Engine, one block of n = min(COUNT, BLK) elements at a time:
//   read : incrementing source → one INCR burst over the block's words;
//          fixed source → n single reads. Beats land in rbuf (BLK·4 bytes).
//   write: incrementing destination → one INCR burst with byte strobes;
//          fixed destination → n single writes. Each W beat is *computed*
//          from rbuf as it leaves (no second buffer): destination byte p of
//          the block belongs to element j = (p − DST%4) / dsz, byte i of it;
//          its value is source byte ro_j + i if i < ssz, else the extension
//          byte (sign of byte ssz−1, or 0). ro_j as in the model.
// v2.1 area fix: the first version packed elements one per clock into a
// second 64-byte buffer (+64 strobe flops). On the SoC's shared bus the write
// burst cannot start before the read burst ends anyway, so that buffer bought
// no overlap; computing the beat on the fly removes ~600 flops at the same
// cycle count. BLK (elements per block) is a parameter: 16 by default.
// Channels alternate per block (round-robin), so neither can starve the other
// for more than one block (≤ 16 beats each way). An error response on any
// beat stops the channel with STATUS.ERR.
//
// Registers, channel c at 0x20·c:
//   0x00 CTRL   [0] START (write 1; ignored while busy) [1] IRQ_EN
//               [3:2] SSIZE [5:4] DSIZE (0 byte, 1 half, 2 word) [6] SINC
//               [7] DINC [8] SEXT
//   0x04 SRC  0x08 DST  0x0C COUNT [15:0]   (live: advance as blocks finish;
//                                            writes ignored while busy)
//   0x10 STATUS [0] BUSY [1] DONE (W1C) [2] ERR (W1C)
// irq = OR over channels of IRQ_EN && (DONE || ERR)
// Coherence: the DMA bypasses the D-cache. Software writes back dirty lines
// (FENCE.I flushes the write-back D-cache) before a DMA reads SRAM, and must
// not hold cached copies of a DMA destination in SRAM.
// =============================================================================
module dma #(
  parameter int NCH = 2,
  parameter int BLK = 16          // elements per block (power of two, 4..16)
) (
  input  logic        clk,
  input  logic        rst,
  // register slave
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        irq,
  output logic        busy,          // v2.2: a transfer is active (PMU: holds off stop, keeps the clock on)
  // AXI4 master (burst subset, INCR only)
  output logic        m_awvalid,
  input  logic        m_awready,
  output logic [31:0] m_awaddr,
  output logic [7:0]  m_awlen,
  output logic [1:0]  m_awburst,
  output logic        m_wvalid,
  input  logic        m_wready,
  output logic [31:0] m_wdata,
  output logic [3:0]  m_wstrb,
  output logic        m_wlast,
  input  logic        m_bvalid,
  output logic        m_bready,
  input  logic [1:0]  m_bresp,
  output logic        m_arvalid,
  input  logic        m_arready,
  output logic [31:0] m_araddr,
  output logic [7:0]  m_arlen,
  output logic [1:0]  m_arburst,
  input  logic        m_rvalid,
  input  logic        m_rlast,
  output logic        m_rready,
  input  logic [31:0] m_rdata,
  input  logic [1:0]  m_rresp
);
  localparam int RB  = BLK * 4;           // rbuf bytes
  localparam int RBW = $clog2(RB);        // rbuf byte-index width

  // ---------------- channel registers
  logic [8:0]  ctrl_q  [NCH];
  logic [31:0] src_q   [NCH], dst_q [NCH];
  logic [15:0] cnt_q   [NCH];
  logic [NCH-1:0] busy_q, done_q, err_q;

  logic wr, rd;
  logic [2:0] roff;
  logic [$clog2(NCH)-1:0] rch;
  assign wr   = reg_req && reg_we;
  assign rd   = reg_req && !reg_we;
  assign roff = reg_addr[4:2];
  assign rch  = reg_addr[5 +: $clog2(NCH)];

  // ---------------- engine state
  typedef enum logic [2:0] {S_IDLE, S_AR, S_R, S_AW, S_B} state_e;
  state_e state;
  logic [$clog2(NCH)-1:0] cur, last;
  logic [4:0]  n_q;            // elements in this block (1..16)
  logic [4:0]  rk;             // read beats received
  logic [4:0]  rsp;            // read beats expected (span or n)
  logic [4:0]  wk;             // write beat index within the transaction / single index
  logic [4:0]  wsp;            // write beats per burst - 1 (span-1), or 0 for singles
  logic [4:0]  wt;             // write transactions done (fixed destination)
  logic        aw_done, w_done, blk_err;
  logic [7:0]  rbuf [RB];

  // current channel's configuration
  logic [1:0]  ssize, dsize;
  logic        sinc, dinc, sext;
  logic [2:0]  ssz, dsz;       // bytes
  logic [31:0] src, dst;
  assign ssize = ctrl_q[cur][3:2];
  assign dsize = ctrl_q[cur][5:4];
  assign sinc  = ctrl_q[cur][6];
  assign dinc  = ctrl_q[cur][7];
  assign sext  = ctrl_q[cur][8];
  assign ssz   = (ssize == 2'd0) ? 3'd1 : (ssize == 2'd1) ? 3'd2 : 3'd4;
  assign dsz   = (dsize == 2'd0) ? 3'd1 : (dsize == 2'd1) ? 3'd2 : 3'd4;
  // addresses aligned to the element size
  assign src   = src_q[cur] & ~32'(ssz - 3'd1);
  assign dst   = dst_q[cur] & ~32'(dsz - 3'd1);

  // ---------------- next channel (round-robin after `last`)
  logic                   any_busy;
  logic [$clog2(NCH)-1:0] pick;
  always_comb begin
    any_busy = |busy_q;
    pick     = last;
    for (int k = NCH; k >= 1; k--) begin
      int i;
      i = (int'(last) + k) % NCH;
      if (busy_q[i]) pick = i[$clog2(NCH)-1:0];
    end
  end

  // ---------------- block geometry (for the channel being started: `pick`)
  logic [15:0] p_cnt;
  logic [4:0]  p_n;
  assign p_cnt = cnt_q[pick];
  assign p_n   = (p_cnt >= 16'(BLK)) ? 5'(BLK) : p_cnt[4:0];
  function automatic logic [2:0] bytes_of(input logic [1:0] s);
    bytes_of = (s == 2'd0) ? 3'd1 : (s == 2'd1) ? 3'd2 : 3'd4;
  endfunction
  logic [2:0] p_ssz, p_dsz;
  logic [6:0] p_rbytes, p_wbytes;
  assign p_ssz    = bytes_of(ctrl_q[pick][3:2]);
  assign p_dsz    = bytes_of(ctrl_q[pick][5:4]);
  assign p_rbytes = 7'(src_q[pick][1:0] & 2'(~(p_ssz - 3'd1))) + 7'(p_n) * 7'(p_ssz);
  assign p_wbytes = 7'(dst_q[pick][1:0] & 2'(~(p_dsz - 3'd1))) + 7'(p_n) * 7'(p_dsz);

  // ---------------- write-beat datapath: W word computed from rbuf
  logic [4:0]  wbeat;          // block word (incrementing dst) or element (fixed dst)
  logic [1:0]  lsz_s, lsz_d;   // log2 of the element sizes
  assign wbeat = dinc ? wk : wt;
  assign lsz_s = ssize == 2'd0 ? 2'd0 : ssize == 2'd1 ? 2'd1 : 2'd2;
  assign lsz_d = dsize == 2'd0 ? 2'd0 : dsize == 2'd1 ? 2'd1 : 2'd2;
  logic [31:0] wword;
  logic [3:0]  wstrb;
  always_comb begin
    for (int b = 0; b < 4; b++) begin
      logic [7:0] rel;         // byte offset inside the element run, may be < 0 (bit 7)
      logic [6:0] j;           // element index in the block
      logic [1:0] i;           // byte inside the element
      logic [7:0] ro;          // source byte offset of element j
      logic       ok;
      logic [7:0] sb;
      if (dinc) rel = {1'b0, wbeat, 2'(b)} - 8'(dst[1:0]);
      else      rel = 8'(b) - 8'(dst[1:0]);
      j  = dinc ? 7'(rel >> lsz_d) : 7'(wbeat);
      i  = 2'(rel & 8'(dsz - 3'd1));
      ok = !rel[7] && (dinc ? (j < 7'(n_q)) : (rel < 8'(dsz)));
      ro = sinc ? 8'(src[1:0]) + 8'(j << lsz_s) : {j[5:0], src[1:0]};
      if (3'(i) < ssz) sb = rbuf[RBW'(ro + 8'(i))];
      else             sb = {8{sext & rbuf[RBW'(ro + 8'(ssz) - 8'd1)][7]}};
      wword[8*b +: 8] = sb;
      wstrb[b]        = ok;
    end
  end

  // ---------------- AXI drive
  assign m_arburst = 2'b01;
  assign m_awburst = 2'b01;
  assign m_arvalid = state == S_AR;
  assign m_araddr  = sinc ? {src[31:2], 2'b00} : {src[31:2], 2'b00};
  assign m_arlen   = sinc ? 8'(rsp - 5'd1) : 8'd0;
  assign m_rready  = state == S_R;
  assign m_awvalid = state == S_AW && !aw_done;
  assign m_awaddr  = {dst[31:2], 2'b00};
  assign m_awlen   = 8'(wsp);
  assign m_bready  = state == S_B;

  // v2.2 (FPGA timing): W-channel register slice. The W word is a byte-lane packer over
  // rbuf (above) driven by the channel's CTRL bits; in v2.1 it went straight through the
  // crossbar and the slave's register bridge into the written register's enable and
  // data, e.g. DMA CTRL -> packer -> xbar -> accelerator START -> cycle counter clear:
  // 12-15 LUT levels, 80 % routing, the worst non-core path at 77-83 MHz. A 2-entry skid
  // buffer makes WVALID/WDATA/WSTRB/WLAST come straight from flops while still taking one
  // beat per cycle, so bursts keep full speed; a write transaction gets 1 cycle of latency
  // (the slave accepts AW together with the first W beat).
  logic        wv_i, wr_i;         // engine side of the slice
  logic        wv_q, sk_v;
  logic [36:0] wd_q, sk_d;
  assign wv_i     = state == S_AW && !w_done;
  assign wr_i     = !sk_v;
  assign m_wvalid = wv_q;
  assign {m_wlast, m_wstrb, m_wdata} = wd_q;
  always_ff @(posedge clk) begin
    if (rst) begin
      wv_q <= 1'b0;
      sk_v <= 1'b0;
    end else if (!wv_q || m_wready) begin
      // output slot empty or emptied this cycle: refill it (skid first)
      if (sk_v) begin wv_q <= 1'b1; wd_q <= sk_d; sk_v <= 1'b0; end
      else begin      wv_q <= wv_i; wd_q <= {wk == wsp, wstrb, wword}; end
    end else if (wv_i && wr_i) begin
      // output stalled: park the accepted beat in the skid register
      sk_v <= 1'b1;
      sk_d <= {wk == wsp, wstrb, wword};
    end
  end

  logic w_hs, r_hs, aw_hs;
  assign w_hs  = wv_i && wr_i;
  assign aw_hs = m_awvalid && m_awready;
  assign r_hs = m_rvalid && m_rready;

  // ---------------- engine
  always_ff @(posedge clk) begin
    if (rst) begin
      state   <= S_IDLE;
      cur     <= '0;
      last    <= '0;
      n_q     <= '0;
      rk      <= '0;
      rsp     <= '0;
      wk      <= '0;
      wsp     <= '0;
      wt      <= '0;
      aw_done <= 1'b0;
      w_done  <= 1'b0;
      blk_err <= 1'b0;
    end else begin
      unique case (state)
        S_IDLE: if (any_busy) begin
          cur     <= pick;
          n_q     <= p_n;
          rk      <= '0;
          wk      <= '0;
          wt      <= '0;
          aw_done <= 1'b0;
          w_done  <= 1'b0;
          blk_err <= 1'b0;
          rsp     <= ctrl_q[pick][6] ? 5'((p_rbytes + 7'd3) >> 2) : p_n;
          wsp     <= ctrl_q[pick][7] ? 5'(((p_wbytes + 7'd3) >> 2) - 7'd1) : 5'd0;
          state   <= S_AR;
        end
        S_AR: if (m_arready) state <= S_R;
        S_R: if (r_hs) begin
          for (int b = 0; b < 4; b++) rbuf[RBW'({rk, 2'(b)})] <= m_rdata[8*b +: 8];
          rk <= rk + 5'd1;
          if (m_rresp != 2'b00) blk_err <= 1'b1;
          if (m_rlast || !sinc)
            state <= (!sinc && rk + 5'd1 < n_q) ? S_AR : S_AW;
        end
        S_AW: begin
          // AW and W are independent channels: finish both, in either order
          if (aw_hs) aw_done <= 1'b1;
          if (w_hs) begin
            if (wk == wsp) w_done <= 1'b1;
            else           wk <= wk + 5'd1;
          end
          if ((aw_done || aw_hs) && (w_done || (w_hs && wk == wsp))) state <= S_B;
        end
        S_B: if (m_bvalid) begin
          if (m_bresp != 2'b00) blk_err <= 1'b1;
          if (!dinc && wt + 5'd1 < n_q) begin
            wt      <= wt + 5'd1;
            wk      <= '0;
            aw_done <= 1'b0;
            w_done  <= 1'b0;
            state   <= S_AW;
          end else begin
            last  <= cur;
            state <= S_IDLE;
          end
        end
        default: state <= S_IDLE;
      endcase
    end
  end

  // ---------------- channel registers and block completion
  logic blk_end;
  assign blk_end = state == S_B && m_bvalid && !( !dinc && wt + 5'd1 < n_q);

  always_ff @(posedge clk) begin
    if (rst) begin
      for (int c = 0; c < NCH; c++) begin
        ctrl_q[c] <= '0;
        src_q[c]  <= '0;
        dst_q[c]  <= '0;
        cnt_q[c]  <= '0;
      end
      busy_q <= '0;
      done_q <= '0;
      err_q  <= '0;
    end else begin
      if (wr) begin
        for (int c = 0; c < NCH; c++) if (rch == c[$clog2(NCH)-1:0]) begin
          unique case (roff)
            3'd0: if (!busy_q[c]) begin
              ctrl_q[c] <= reg_wdata[8:0];
              if (reg_wdata[0]) begin
                if (cnt_q[c] == 16'd0) done_q[c] <= 1'b1;
                else                    busy_q[c] <= 1'b1;
              end
            end
            3'd1: if (!busy_q[c]) src_q[c] <= reg_wdata;
            3'd2: if (!busy_q[c]) dst_q[c] <= reg_wdata;
            3'd3: if (!busy_q[c]) cnt_q[c] <= reg_wdata[15:0];
            3'd4: begin
              if (reg_wdata[1]) done_q[c] <= 1'b0;
              if (reg_wdata[2]) err_q[c]  <= 1'b0;
            end
            default: ;
          endcase
        end
      end
      if (blk_end) begin
        src_q[cur] <= src + (sinc ? 32'(n_q) * 32'(ssz) : 32'd0);
        dst_q[cur] <= dst + (dinc ? 32'(n_q) * 32'(dsz) : 32'd0);
        cnt_q[cur] <= cnt_q[cur] - 16'(n_q);
        if (blk_err || m_bresp != 2'b00) begin
          busy_q[cur] <= 1'b0;
          err_q[cur]  <= 1'b1;
        end else if (cnt_q[cur] == 16'(n_q)) begin
          busy_q[cur] <= 1'b0;
          done_q[cur] <= 1'b1;
        end
      end
    end
  end

  // ---------------- read-back
  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (roff)
        3'd0:    reg_rdata <= {23'b0, ctrl_q[rch][8:1], busy_q[rch]};
        3'd1:    reg_rdata <= src_q[rch];
        3'd2:    reg_rdata <= dst_q[rch];
        3'd3:    reg_rdata <= {16'b0, cnt_q[rch]};
        3'd4:    reg_rdata <= {29'b0, err_q[rch], done_q[rch], busy_q[rch]};
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  always_comb begin
    irq = 1'b0;
    for (int c = 0; c < NCH; c++) irq |= ctrl_q[c][1] && (done_q[c] || err_q[c]);
  end

  logic unused;
  assign unused = ^{reg_addr[31:6], reg_addr[1:0], reg_wdata[31:9], reg_wstrb, rk[4]};
  assign busy = any_busy || state != S_IDLE;
endmodule
