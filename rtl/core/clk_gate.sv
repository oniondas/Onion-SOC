// =============================================================================
// clk_gate.sv — integrated clock gate (ICG), v2
// -----------------------------------------------------------------------------
//   gclk = clk & en_latched,  en_latched = en captured while clk is LOW
// The latch is what makes it glitch-free: `en` may change at any time after a
// rising edge (it comes from logic clocked by that edge), but the latch is
// closed while clk is high, so gclk can only go high at a clk rising edge and
// only for a whole high phase.
//
// Why gate: a flip-flop's clock pin burns energy on EVERY clock edge, even if
// D = Q. In v1 all 4 413 core flops were clocked every cycle (≥ 207 µW/MHz of
// clock-pin power alone, COMPARISON.md §5). Register-file words, BTB/BHT
// entries, the RAS, the divider and most CSRs change on a few % of cycles, so
// their clock is gated with the same condition that already enables their
// write. A gated flop then needs no enable mux either (the clock only ticks
// when it is written), which also saves area.
//
// Builds:
//   default       behavioural latch + AND (Verilator simulation)
//   `SKY130       sky130_fd_sc_hd__dlclkp_1 library ICG (OpenLane; CTS and STA
//                 treat it as a clock gate with setup/hold checks on GATE)
//   `ONION_NO_CG  gclk = clk; every gated register keeps its enable instead
//                 (FPGA: clocks must stay on the global clock network)
// =============================================================================
module clk_gate (
  input  logic clk,
  input  logic en,
  output logic gclk
);
`ifdef ONION_NO_CG
  assign gclk = clk;
  logic unused;
  assign unused = en;
`elsif SKY130
  sky130_fd_sc_hd__dlclkp_1 u_icg (.CLK(clk), .GATE(en), .GCLK(gclk));
`else
  logic en_l;
  always_latch if (!clk) en_l = en;
  assign gclk = clk & en_l;
`ifndef SYNTHESIS
  // sim-only activity counters for the clock-power estimate (scripts/cg_power.py)
  longint unsigned n_clk = 0, n_gclk = 0;
  always @(posedge clk)  n_clk  <= n_clk + 1;
  always @(posedge gclk) n_gclk <= n_gclk + 1;
  final if ($test$plusargs("cglog")) $display("[cg] %m %0d %0d", n_gclk, n_clk);
`endif
`endif
endmodule
