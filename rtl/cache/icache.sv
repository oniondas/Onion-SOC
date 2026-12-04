// =============================================================================
// icache.sv — 4 KB direct-mapped, read-only instruction cache, AXI-Lite master
// -----------------------------------------------------------------------------
// Geometry (all powers of two so indexing is pure bit-slicing):
//   capacity C = 4096 B, line L = 16 B (4 words), lines N = C/L = 256
//   offset = addr[3:2] (word in line), index = addr[11:4], tag = addr[31:12]
//
// Timing: arrays are read with `addr_next` at the clock edge that loads the PC
// into IF, so tag compare + instruction mux happen in IF on registered RAM
// outputs (1-cycle hit, no bubble). Valid bits are flip-flops so FENCE.I can
// clear all 256 in one cycle.
//
// Miss (v2): ONE AXI4 WRAP burst of 4 beats starting at the missing word
// (critical word first): AR, then a beat per cycle, each written into the
// data RAM and into a 4-word fill buffer. "Early restart": while the line is
// being filled, IF is served from the fill buffer for every word that has
// already arrived, so the core resumes as soon as the critical word lands.
// After the last beat the tag + valid are written and one REREAD cycle lets
// the RAM output reflect the new line (RAM is read-first); the fill buffer
// still serves IF during REREAD.
//   v1: 4 × (AR + R) + 2 ≈ 10 cycles until the line is usable.
//   v2: AR + 1 cycle to the critical word ≈ 2–3 cycles until the core
//       restarts; the whole line is in after ≈ 6.
//
// FENCE.I during a refill sets `kill_fill`, so the line being filled (which
// may contain stale bytes read before the D-cache write-back) is not marked
// valid.
// =============================================================================
module icache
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
  typedef enum logic [1:0] { S_IDLE, S_AR, S_R, S_REREAD } state_e;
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

  sdp_ram #(.WIDTH(20), .DEPTH(256)) u_tag (
    .clk, .raddr(addr_next[11:4]), .rdata(tag_q),
    .we(tag_we), .wbe(1'b1), .waddr(line_q[7:0]), .wdata(line_q[27:8])
  );
  sdp_ram #(.WIDTH(32), .DEPTH(1024)) u_data (
    .clk, .raddr(addr_next[11:2]), .rdata(data_q),
    .we(data_we), .wbe(1'b1), .waddr({line_q[7:0], word_q}), .wdata(m_rdata)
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
  assign fill_hit = (state == S_R || state == S_REREAD) && !kill_fill && !invalidate &&
                    (addr_cur[31:4] == line_q) && fhave[addr_cur[3:2]];

  assign valid = ((state == S_IDLE) && cacheable && hit && rd_match) || fill_hit;
  assign instr = fill_hit ? fbuf[addr_cur[3:2]] : data_q;
  assign fault = (state == S_IDLE) && !cacheable;

  assign data_we = (state == S_R) && m_rvalid;
  assign tag_we  = data_we && m_rlast;

  assign m_arvalid = (state == S_AR);
  assign m_araddr  = {line_q, word_q, 2'b00};     // word_q = critical word
  assign m_arlen   = 8'd3;                        // 4 beats
  assign m_arburst = 2'b10;                       // WRAP
  assign m_rready  = (state == S_R);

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
        S_IDLE: if (cacheable && rd_match && !hit && !invalidate) begin
          line_q <= addr_cur[31:4];
          word_q <= addr_cur[3:2];          // critical word first
          fhave  <= 4'b0000;
          state  <= S_AR;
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


`ifndef SYNTHESIS
  // ---- simulation-only statistics (printed at $finish) --------------------
  longint st_cyc, st_miss, st_wait, st_rdm, st_deliv;
  initial begin st_cyc = 0; st_miss = 0; st_wait = 0; st_rdm = 0; st_deliv = 0; end
  always_ff @(posedge clk) if (!rst) begin
    st_cyc <= st_cyc + 1;
    if (state == S_IDLE && cacheable && rd_match && !hit && !invalidate) st_miss <= st_miss + 1;
    if (!valid && !fault && !(state == S_IDLE && !rd_match)) st_wait <= st_wait + 1;
    if (state == S_IDLE && !rd_match) st_rdm <= st_rdm + 1;
    if (valid) st_deliv <= st_deliv + 1;
  end
  final $display("[icstat] variant=dm4k cycles=%0d misses=%0d miss_wait=%0d rdmismatch=%0d valid_cycles=%0d prefetches=0 pf_hits=0",
                 st_cyc, st_miss, st_wait, st_rdm, st_deliv);
`endif

  // rresp is ignored in v1 (ROM/SRAM never error); documented limitation.
  logic unused;
  assign unused = ^m_rresp;
endmodule
