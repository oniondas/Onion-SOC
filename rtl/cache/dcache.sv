// =============================================================================
// dcache.sv — 4 KB direct-mapped, write-back / write-allocate data cache
// -----------------------------------------------------------------------------
// Geometry: 256 lines × 16 B. offset = addr[3:2], index = addr[11:4],
// tag = addr[31:12]. Valid and dirty bits are flip-flops (fast flush scan).
//
// Pipeline contract with the core
//   * EX presents `addr_next`; the tag and data RAMs are read at the EX→MEM
//     edge, so in MEM the tag compare and load data use registered RAM outputs.
//   * In MEM the core drives req/we/be/addr/wdata. `stall` is combinational:
//       stall = req & ¬(cacheable & hit & IDLE)  | uncached-not-done | flush-not-done
//   * A store hit writes the data RAM at the end of its MEM cycle and sets
//     dirty. Because the RAM is read-first, a load that read the same word on
//     that very edge would see stale data → a one-entry store bypass register
//     merges the stored bytes into the next cycle's read data.
//
// Why write-back: with write-through every store would cost a 2–3 cycle bus
// transaction (stores are ~10 % of CoreMark instructions → +0.25 CPI). With
// write-back, stores hit in one cycle and dirty lines are written only on
// eviction or FENCE.I.
//
// Miss sequence (cacheable, v2 = AXI4 bursts):
//   [victim dirty?] WB_RD → WB_SEND (AW, len 4, + 4 W beats, one per cycle,
//   the data RAM is read one word ahead) → WB_RESP (one B)
//   → FILL_AR (len 4, INCR) → FILL_R (4 beats, one per cycle) → REREAD → IDLE
// v1 did 4 separate single-beat transactions each way (≈ 3 cycles per word).
// Uncached (0x2xxx_xxxx): one single-beat read or write (LEN = 0), result in
// `unc_rdata`.
// FENCE.I flush (v2): a 256-bit priority encoder over valid&dirty jumps from one
// dirty line to the next, so the flush costs ~11 cycles per DIRTY line instead of
// a 512-cycle scan of all 256 lines; then every line is invalidated at once, so
// data a DMA wrote to SRAM is re-fetched instead of served stale.
// =============================================================================
module dcache
(
  input  logic        clk,
  input  logic        rst,
  input  logic [31:0] addr_next,
  input  logic        req,
  input  logic        we,
  input  logic [3:0]  be,
  input  logic [31:0] addr,
  input  logic [31:0] wdata,
  input  logic        flush,
  output logic [31:0] rdata,
  output logic        stall,
  // AXI-Lite master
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
  typedef enum logic [3:0] {
    S_IDLE, S_WB_RD, S_WB_SEND, S_WB_RESP, S_FILL_AR, S_FILL_R, S_REREAD,
    S_UNC_SEND, S_UNC_R, S_UNC_B, S_FL_RD, S_FL_CHK
  } state_e;
  state_e state;

  logic [255:0] valid_q, dirty_q;
  logic [19:0]  tag_rd;
  logic [31:0]  data_rd;

  logic [7:0]   idx;
  logic [19:0]  tag;
  assign idx = addr[11:4];
  assign tag = addr[31:12];

  // FSM registers
  logic [7:0]   line_idx;     // line being written back / filled
  // flush: lowest-numbered valid & dirty line
  logic [255:0] fl_dv;
  logic         fl_any;
  logic [7:0]   fl_next;
  assign fl_dv  = valid_q & dirty_q;
  assign fl_any = |fl_dv;
  always_comb begin
    fl_next = 8'd0;
    for (int i = 255; i >= 0; i--) if (fl_dv[i]) fl_next = 8'(i);
  end
  logic [19:0]  wb_tag;       // tag of victim being written back
  logic [1:0]   word_q;
  logic         flushing;     // write-back was started by the flush scan
  logic         aw_done, w_done;
  logic         unc_done, flush_done;
  logic [31:0]  unc_rdata;

  // ------------------------------------------------------------------ RAMs
  logic [9:0]  ram_raddr;
  logic        dram_we;
  logic [3:0]  dram_be;
  logic [9:0]  dram_waddr;
  logic [31:0] dram_wdata;
  logic        tram_we;

  logic w_hs;
  always_comb begin
    unique case (state)
      S_IDLE:            ram_raddr = addr_next[11:2];
      // burst write-back: read one word ahead when a W beat is accepted
      S_WB_SEND:         ram_raddr = {line_idx, word_q + {1'b0, w_hs}};
      S_WB_RD,
      S_WB_RESP:         ram_raddr = {line_idx, word_q};
      S_FL_RD, S_FL_CHK: ram_raddr = {line_idx, 2'b00};
      default:           ram_raddr = addr[11:2];   // REREAD and others: current MEM address
    endcase
  end

  sdp_ram #(.WIDTH(20), .DEPTH(256)) u_tag (
    .clk, .raddr(ram_raddr[9:2]), .rdata(tag_rd),
    .we(tram_we), .wbe(1'b1), .waddr(line_idx), .wdata(tag)
  );
  sdp_ram #(.WIDTH(32), .DEPTH(1024), .NB_BYTES(4)) u_data (
    .clk, .raddr(ram_raddr), .rdata(data_rd),
    .we(dram_we), .wbe(dram_be), .waddr(dram_waddr), .wdata(dram_wdata)
  );

  // ------------------------------------------------------------------ hit logic
  logic cacheable, hit, idle_hit;
  assign cacheable = onion_pkg::is_cacheable(addr);
  assign hit       = valid_q[idx] && (tag_rd == tag);
  assign idle_hit  = (state == S_IDLE) && cacheable && hit;

  // store bypass (see header)
  logic        byp_v;
  logic [9:0]  byp_widx;
  logic [31:0] byp_data;
  logic [3:0]  byp_be;
  logic [31:0] merged;
  always_comb begin
    merged = data_rd;
    if (byp_v && byp_widx == addr[11:2])
      for (int i = 0; i < 4; i++)
        if (byp_be[i]) merged[i*8 +: 8] = byp_data[i*8 +: 8];
  end

  logic store_hit;
  assign store_hit = req && we && idle_hit;

  always_comb begin
    if (flush)           stall = !flush_done;
    else if (!req)       stall = 1'b0;
    else if (cacheable)  stall = !idle_hit;
    else                 stall = !unc_done;
  end

  assign rdata = (!cacheable) ? unc_rdata : merged;

  // data RAM write mux: refill beats vs. store hits
  always_comb begin
    dram_we    = 1'b0;
    dram_be    = 4'hF;
    dram_waddr = {line_idx, word_q};
    dram_wdata = m_rdata;
    tram_we    = 1'b0;
    if (state == S_FILL_R && m_rvalid) begin
      dram_we = 1'b1;
      tram_we = m_rlast;
    end else if (store_hit) begin
      dram_we    = 1'b1;
      dram_be    = be;
      dram_waddr = addr[11:2];
      dram_wdata = wdata;
    end
  end

  // ------------------------------------------------------------------ AXI
  logic wb_phase, unc_phase;
  assign wb_phase  = (state == S_WB_SEND);
  assign unc_phase = (state == S_UNC_SEND) && we;
  assign m_awvalid = (wb_phase || unc_phase) && !aw_done;
  assign m_wvalid  = (wb_phase || unc_phase) && !w_done;
  assign m_awaddr  = wb_phase ? {wb_tag, line_idx, 4'b0000} : {addr[31:2], 2'b00};
  assign m_awlen   = wb_phase ? 8'd3 : 8'd0;
  assign m_awburst = 2'b01;                                   // INCR
  assign m_wdata   = wb_phase ? data_rd : wdata;
  assign m_wstrb   = wb_phase ? 4'hF : be;
  assign m_wlast   = wb_phase ? (word_q == 2'd3) : 1'b1;
  assign m_bready  = (state == S_WB_RESP) || (state == S_UNC_B);
  assign m_arvalid = (state == S_FILL_AR) || ((state == S_UNC_SEND) && !we);
  assign m_araddr  = (state == S_FILL_AR) ? {tag, line_idx, 4'b0000} : {addr[31:2], 2'b00};
  assign m_arlen   = (state == S_FILL_AR) ? 8'd3 : 8'd0;
  assign m_arburst = 2'b01;                                   // INCR
  assign m_rready  = (state == S_FILL_R) || (state == S_UNC_R);
  assign w_hs      = m_wvalid && m_wready;

  logic aw_ok, w_ok;
  assign aw_ok = aw_done || (m_awvalid && m_awready);
  assign w_ok  = w_done  || (m_wvalid  && m_wready);

  // ------------------------------------------------------------------ FSM
  always_ff @(posedge clk) begin
    if (rst) begin
      state      <= S_IDLE;
      valid_q    <= '0;
      dirty_q    <= '0;
      unc_done   <= 1'b0;
      flush_done <= 1'b0;
      byp_v      <= 1'b0;
      aw_done    <= 1'b0;
      w_done     <= 1'b0;
      flushing   <= 1'b0;
      word_q     <= 2'd0;
      line_idx   <= 8'd0;
    end else begin
      byp_v <= store_hit;
      if (store_hit) begin
        byp_widx <= addr[11:2];
        byp_data <= wdata;
        byp_be   <= be;
        dirty_q[idx] <= 1'b1;
      end
      if (!stall) begin
        unc_done   <= 1'b0;
        flush_done <= 1'b0;
      end

      unique case (state)
        S_IDLE: begin
          if (flush && !flush_done) begin
            line_idx <= fl_next;
            flushing <= 1'b1;
            state    <= S_FL_RD;
          end else if (req && cacheable && !hit) begin
            line_idx <= idx;
            wb_tag   <= tag_rd;
            word_q   <= 2'd0;
            flushing <= 1'b0;
            state    <= (valid_q[idx] && dirty_q[idx]) ? S_WB_RD : S_FILL_AR;
          end else if (req && !cacheable && !unc_done) begin
            state <= S_UNC_SEND;
          end
        end
        // ---- victim write-back (one word per iteration)
        S_WB_RD: state <= S_WB_SEND;          // RAM output valid next cycle
        S_WB_SEND: begin
          // AW once; W beats word 0..3, one per accepted handshake
          aw_done <= aw_ok;
          if (w_hs) begin
            word_q <= word_q + 2'd1;
            if (word_q == 2'd3) w_done <= 1'b1;
          end
          if (aw_ok && (w_done || (w_hs && word_q == 2'd3))) begin
            aw_done <= 1'b0;
            w_done  <= 1'b0;
            state   <= S_WB_RESP;
          end
        end
        S_WB_RESP: if (m_bvalid) begin
          word_q <= 2'd0;
          dirty_q[line_idx] <= 1'b0;
          state <= flushing ? S_FL_CHK : S_FILL_AR;
        end
        // ---- refill
        S_FILL_AR: if (m_arready) state <= S_FILL_R;
        S_FILL_R: if (m_rvalid) begin
          word_q <= word_q + 2'd1;
          if (m_rlast) begin
            valid_q[line_idx] <= 1'b1;
            dirty_q[line_idx] <= 1'b0;
            state <= S_REREAD;
          end
        end
        S_REREAD: state <= S_IDLE;
        // ---- uncached single access
        S_UNC_SEND: begin
          if (we) begin
            aw_done <= aw_ok;
            w_done  <= w_ok;
            if (aw_ok && w_ok) begin
              aw_done <= 1'b0;
              w_done  <= 1'b0;
              state   <= S_UNC_B;
            end
          end else if (m_arready) begin
            state <= S_UNC_R;
          end
        end
        S_UNC_R: if (m_rvalid) begin
          unc_rdata <= m_rdata;
          unc_done  <= 1'b1;
          state     <= S_IDLE;
        end
        S_UNC_B: if (m_bvalid) begin
          unc_done <= 1'b1;
          state    <= S_IDLE;
        end
        // ---- FENCE.I flush scan: FL_RD presents the tag address, FL_CHK decides
        S_FL_RD: state <= S_FL_CHK;
        S_FL_CHK: begin
          // On return from a write-back we re-enter FL_CHK with the dirty bit
          // already cleared, so the same line is skipped this time.
          if (valid_q[line_idx] && dirty_q[line_idx]) begin
            wb_tag <= tag_rd;
            word_q <= 2'd0;
            state  <= S_WB_RD;
          end else if (fl_any) begin
            line_idx <= fl_next;               // jump straight to the next dirty line
            state    <= S_FL_RD;
          end else begin
            valid_q    <= '0;                  // nothing dirty left: invalidate all
            flushing   <= 1'b0;
            flush_done <= 1'b1;
            state      <= S_IDLE;
          end
        end
        default: state <= S_IDLE;
      endcase
    end
  end

  logic unused;
  assign unused = ^{m_bresp, m_rresp};
endmodule
