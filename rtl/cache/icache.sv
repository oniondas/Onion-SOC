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
// Miss: 4 single-beat AXI-Lite reads (AXI-Lite has no bursts), written into
// the data RAM as they return; then the tag+valid is written and one REREAD
// cycle lets the RAM output reflect the new line (RAM is read-first).
// Miss penalty ≈ 4 × (AR + R) + 2 ≈ 10–12 cycles with an idle interconnect.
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
  input  logic        m_rvalid,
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

  assign valid = (state == S_IDLE) && cacheable && hit && rd_match;
  assign instr = data_q;
  assign fault = (state == S_IDLE) && !cacheable;

  assign data_we = (state == S_R) && m_rvalid;
  assign tag_we  = data_we && (word_q == 2'd3);

  assign m_arvalid = (state == S_AR);
  assign m_araddr  = {line_q, word_q, 2'b00};
  assign m_rready  = (state == S_R);

  always_ff @(posedge clk) begin
    if (rst) begin
      state     <= S_IDLE;
      valid_q   <= '0;
      kill_fill <= 1'b0;
      word_q    <= 2'd0;
      line_q    <= '0;
    end else begin
      if (invalidate) begin
        valid_q <= '0;
        if (state != S_IDLE) kill_fill <= 1'b1;
      end
      unique case (state)
        S_IDLE: if (cacheable && rd_match && !hit && !invalidate) begin
          line_q <= addr_cur[31:4];
          word_q <= 2'd0;
          state  <= S_AR;
        end
        S_AR: if (m_arready) state <= S_R;
        S_R: if (m_rvalid) begin
          word_q <= word_q + 2'd1;
          if (word_q == 2'd3) begin
            if (!kill_fill && !invalidate) valid_q[line_q[7:0]] <= 1'b1;
            kill_fill <= 1'b0;
            state     <= S_REREAD;
          end else begin
            state <= S_AR;
          end
        end
        default: state <= S_IDLE;   // S_REREAD
      endcase
    end
  end

  // rresp is ignored in v1 (ROM/SRAM never error); documented limitation.
  logic unused;
  assign unused = ^m_rresp;
endmodule
