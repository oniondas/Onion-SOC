// =============================================================================
// sync2.sv — 2-flip-flop synchroniser for asynchronous external inputs
// -----------------------------------------------------------------------------
// MTBF ≈ e^(t_r/τ) / (T_w · f_clk · f_data). With one full clock period of
// resolution time (10 ns at 100 MHz) and τ ≈ 50 ps for 7-series/Sky130 flops,
// e^(200) makes metastability failures practically impossible; one flop
// (resolution ≈ 0) would not be safe. The ASYNC_REG attribute keeps both flops
// in the same slice on Xilinx parts. Only for single-bit, level signals.
// =============================================================================
module sync2 #(
  parameter int   W     = 1,
  parameter logic [W-1:0] RESET = '0
) (
  input  logic         clk,
  input  logic         rst,
  input  logic [W-1:0] d,
  output logic [W-1:0] q
);
  (* ASYNC_REG = "TRUE" *) logic [W-1:0] s1, s2;
  always_ff @(posedge clk) begin
    if (rst) begin
      s1 <= RESET;
      s2 <= RESET;
    end else begin
      s1 <= d;
      s2 <= s1;
    end
  end
  assign q = s2;
endmodule
