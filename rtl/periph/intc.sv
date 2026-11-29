// =============================================================================
// intc.sv — minimal platform interrupt controller (PLIC-lite)
// -----------------------------------------------------------------------------
// NSRC level-sensitive sources (source 0 reserved = "no interrupt").
//   pending = src (registered once to cut the combinational path from every
//             peripheral into the core's trap logic)
//   meip    = |(pending & enable)
//   CLAIM   = lowest-numbered enabled pending source (fixed priority encoder)
// Completion is implicit: handlers clear the cause inside the peripheral.
// Why fixed priority: with 4 sources and short handlers, starvation is not a
// concern; a programmable-priority PLIC is a v2 item.
// =============================================================================
module intc #(
  parameter int NSRC = 8
) (
  input  logic            clk,
  input  logic            rst,
  input  logic            reg_req,
  input  logic            reg_we,
  input  logic [31:0]     reg_addr,
  input  logic [31:0]     reg_wdata,
  input  logic [3:0]      reg_wstrb,
  output logic [31:0]     reg_rdata,
  input  logic [NSRC-1:0] src,
  output logic            meip
);
  logic [NSRC-1:0] pend_q, en_q, active;
  logic [1:0] off;
  logic wr, rd;
  assign off = reg_addr[3:2];
  assign wr  = reg_req && reg_we;
  assign rd  = reg_req && !reg_we;
  assign active = pend_q & en_q;

  logic [31:0] claim;
  always_comb begin
    claim = 32'd0;
    for (int i = NSRC - 1; i >= 1; i--) if (active[i]) claim = i;
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      pend_q <= '0;
      en_q   <= '0;
    end else begin
      pend_q <= src & ~NSRC'(1);         // source 0 never pends
      if (wr && off == 2'd1) en_q <= reg_wdata[NSRC-1:0];
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        2'd0:    reg_rdata <= 32'(pend_q);
        2'd1:    reg_rdata <= 32'(en_q);
        2'd2:    reg_rdata <= claim;
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign meip = |active;

  logic unused;
  assign unused = ^{reg_addr[31:4], reg_addr[1:0], reg_wstrb, reg_wdata[31:NSRC]};
endmodule
