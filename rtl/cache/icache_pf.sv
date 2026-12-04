// =============================================================================
// icache_pf.sv — experiment: icache.sv + a one-line next-line prefetch buffer
// -----------------------------------------------------------------------------
// Same 4 KB direct-mapped arrays and port list as icache.sv (drop-in), plus a
// 16 B prefetch buffer (PB) that sits beside the cache, not in it, so a useless
// prefetch never evicts a live line:
//   * a demand refill of line X ends -> PB fetches line X+1 (4-beat burst)
//   * IF misses the cache but the line is in PB -> PB is copied into the fill
//     buffer in one cycle and written into the data RAM over 4 cycles (S_COPY,
//     IF served from the fill buffer meanwhile), and PB starts on the next line
//     (stream continuation)
//   * IF misses on a line PB is still fetching -> served word by word as the
//     beats arrive (same early restart as a demand fill)
//   * a demand miss to another line while PB owns the bus waits for that burst
//     to end: this is the price of a wrong prefetch
// Only one burst is ever outstanding (the I-cache master has one AR stream).
// FENCE.I drops PB, or poisons an in-flight PB burst.
// =============================================================================
module icache_pf
(
  input  logic        clk,
  input  logic        rst,
  input  logic [31:0] addr_next,
  input  logic [31:0] addr_cur,
  output logic        valid,
  output logic [31:0] instr,
  output logic        fault,
  input  logic        invalidate,
  // AXI-Lite read channels (master)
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
  typedef enum logic [2:0] { S_IDLE, S_AR, S_R, S_REREAD, S_COPY } state_e;
  typedef enum logic [1:0] { P_IDLE, P_AR, P_R, P_FULL } pstate_e;
  pstate_e pstate;
  logic [27:0] pb_line;
  logic [31:0] pb_data [4];
  logic [3:0]  pb_have;
  logic [1:0]  pb_word;
  logic        pb_kill, pb_err;
  state_e state;

  logic [255:0] valid_q;
  logic [19:0]  tag_q;
  logic [31:0]  data_q;
  logic [27:0]  line_q;       // addr[31:4] of the line being filled
  logic [1:0]   word_q;
  logic         kill_fill;
  logic [31:0]  fbuf [4];     // fill buffer (early restart)
  logic [3:0]   fhave;        // which words of line_q have arrived

  // tag RAM write and data RAM write (refill only)
  logic         tag_we, data_we;
  logic [31:0]  data_wd;
  assign data_wd = (state == S_COPY) ? fbuf[word_q] : m_rdata;

  sdp_ram #(.WIDTH(20), .DEPTH(256)) u_tag (
    .clk, .raddr(addr_next[11:4]), .rdata(tag_q),
    .we(tag_we), .wbe(1'b1), .waddr(line_q[7:0]), .wdata(line_q[27:8])
  );
  sdp_ram #(.WIDTH(32), .DEPTH(1024)) u_data (
    .clk, .raddr(addr_next[11:2]), .rdata(data_q),
    .we(data_we), .wbe(1'b1), .waddr({line_q[7:0], word_q}), .wdata(data_wd)
  );

  // The core drives addr_next speculatively (it does not wait for the D-cache
  // stall decision), so the RAM may have been read at a different index than
  // addr_cur. `rd_match` detects that; the core then simply holds one cycle.
  logic [9:0] raddr_q;
  logic       rd_match;
  always_ff @(posedge clk) raddr_q <= addr_next[11:2];
  assign rd_match = (raddr_q == addr_cur[11:2]);

  logic cacheable, hit;
  assign cacheable = onion_pkg::is_cacheable(addr_cur);
  assign hit       = valid_q[addr_cur[11:4]] && (tag_q == addr_cur[31:12]);

  // early restart: the word IF wants is already in the fill buffer
  logic fill_hit;
  assign fill_hit = (state == S_R || state == S_REREAD || state == S_COPY) && !kill_fill && !invalidate &&
                    (addr_cur[31:4] == line_q) && fhave[addr_cur[3:2]];

  // the line IF wants is (partly) in the prefetch buffer
  logic pb_match, pb_hit, pb_busy;
  assign pb_match = (pstate != P_IDLE) && !pb_kill && (addr_cur[31:4] == pb_line);
  assign pb_hit   = pb_match && !invalidate && (pstate == P_R || pstate == P_FULL) &&
                    pb_have[addr_cur[3:2]] && (state == S_IDLE) && cacheable;
  assign pb_busy  = (pstate == P_AR) || (pstate == P_R);

  assign valid = ((state == S_IDLE) && cacheable && hit && rd_match) || fill_hit || pb_hit;
  assign instr = fill_hit ? fbuf[addr_cur[3:2]] : pb_hit ? pb_data[addr_cur[3:2]] : data_q;

  // next-line prefetch request (issued from the FSM below)
  logic        pf_go;
  logic [27:0] pf_line;
  logic        dmiss, pb_take;
  assign dmiss   = (state == S_IDLE) && cacheable && rd_match && !hit && !invalidate;
  assign pb_take = dmiss && pb_match && (pstate == P_FULL);
  assign fault = (state == S_IDLE) && !cacheable;

  assign data_we = ((state == S_R) && m_rvalid) || (state == S_COPY);
  assign tag_we  = ((state == S_R) && m_rvalid && m_rlast) || ((state == S_COPY) && word_q == 2'd3);

  assign m_arvalid = (state == S_AR) || (pstate == P_AR);
  assign m_araddr  = (pstate == P_AR) ? {pb_line, 4'b0000} : {line_q, word_q, 2'b00};
  assign m_arlen   = 8'd3;                        // 4 beats
  assign m_arburst = 2'b10;                       // WRAP (PB starts at word 0 = INCR order)
  assign m_rready  = (state == S_R) || (pstate == P_R);

  always_ff @(posedge clk) begin
    if (rst) begin
      state     <= S_IDLE;
      valid_q   <= '0;
      kill_fill <= 1'b0;
      word_q    <= 2'd0;
      line_q    <= '0;
      fhave     <= 4'b0000;
    end else begin
      if (invalidate) begin
        valid_q <= '0;
        if (state != S_IDLE) kill_fill <= 1'b1;
      end
      unique case (state)
        S_IDLE: if (pb_take) begin          // line is in PB: copy it in, no bus
          line_q <= pb_line;
          word_q <= 2'd0;
          fhave  <= 4'b1111;
          for (int i = 0; i < 4; i++) fbuf[i] <= pb_data[i];
          state  <= S_COPY;
        end else if (dmiss && !pb_match && !pb_busy) begin
          line_q <= addr_cur[31:4];
          word_q <= addr_cur[3:2];          // critical word first
          fhave  <= 4'b0000;
          state  <= S_AR;
        end
        S_COPY: begin
          word_q <= word_q + 2'd1;
          if (word_q == 2'd3) begin
            if (!kill_fill && !invalidate) valid_q[line_q[7:0]] <= 1'b1;
            kill_fill <= 1'b0;
            state     <= S_REREAD;
          end
        end
        S_AR: if (m_arready) state <= S_R;
        S_R: if (m_rvalid) begin
          word_q <= word_q + 2'd1;          // wraps inside the line, like the burst
          fbuf[word_q]  <= m_rdata;
          fhave[word_q] <= 1'b1;
          if (m_rlast) begin
            if (!kill_fill && !invalidate) valid_q[line_q[7:0]] <= 1'b1;
            kill_fill <= 1'b0;
            state     <= S_REREAD;
          end
        end
        default: state <= S_IDLE;   // S_REREAD
      endcase
    end
  end


  // ------------------------------------------------------------ prefetch FSM
  assign pf_line = pb_take ? pb_line + 28'd1 : line_q + 28'd1;
  assign pf_go   = (pb_take || ((state == S_R) && m_rvalid && m_rlast && !kill_fill && !invalidate)) &&
                   onion_pkg::is_cacheable({pf_line, 4'b0000}) &&
                   !(pb_line == pf_line && pstate != P_IDLE && !pb_kill);
  always_ff @(posedge clk) begin
    if (rst) begin
      pstate  <= P_IDLE;
      pb_have <= 4'b0000;
      pb_kill <= 1'b0;
      pb_err  <= 1'b0;
      pb_word <= 2'd0;
      pb_line <= '0;
    end else begin
      unique case (pstate)
        P_IDLE, P_FULL: if (pf_go) begin
          pb_line <= pf_line;
          pb_have <= 4'b0000;
          pb_word <= 2'd0;
          pb_err  <= 1'b0;
          pstate  <= P_AR;
        end else if (pb_take || invalidate) pstate <= P_IDLE;
        P_AR: if (m_arready) pstate <= P_R;
        default: if (m_rvalid) begin      // P_R
          pb_data[pb_word] <= m_rdata;
          pb_have[pb_word] <= 1'b1;
          pb_word <= pb_word + 2'd1;
          if (m_rresp[1]) pb_err <= 1'b1;
          if (m_rlast) begin
            pstate  <= (pb_kill || invalidate || pb_err || m_rresp[1]) ? P_IDLE : P_FULL;
            pb_kill <= 1'b0;
          end
        end
      endcase
      if (invalidate && pb_busy && !(pstate == P_R && m_rvalid && m_rlast)) pb_kill <= 1'b1;
    end
  end

`ifndef SYNTHESIS
  // ---- simulation-only statistics (printed at $finish) --------------------
  longint st_cyc, st_miss, st_wait, st_rdm, st_deliv, st_pf, st_pfh;
  initial begin st_cyc = 0; st_miss = 0; st_wait = 0; st_rdm = 0; st_deliv = 0; st_pf = 0; st_pfh = 0; end
  always_ff @(posedge clk) if (!rst) begin
    st_cyc <= st_cyc + 1;
    if (dmiss && !pb_match && !pb_busy) st_miss <= st_miss + 1;
    if (pf_go && pstate inside {P_IDLE, P_FULL}) st_pf <= st_pf + 1;
    if (pb_take) st_pfh <= st_pfh + 1;
    if (!valid && !fault && !(state == S_IDLE && !rd_match)) st_wait <= st_wait + 1;
    if (state == S_IDLE && !rd_match) st_rdm <= st_rdm + 1;
    if (valid) st_deliv <= st_deliv + 1;
  end
  final $display("[icstat] variant=dm4k_pf cycles=%0d misses=%0d miss_wait=%0d rdmismatch=%0d valid_cycles=%0d prefetches=%0d pf_hits=%0d",
                 st_cyc, st_miss, st_wait, st_rdm, st_deliv, st_pf, st_pfh);
`endif

  // rresp is ignored in v1 (ROM/SRAM never error); documented limitation.
  logic unused;
  assign unused = ^m_rresp;
endmodule
