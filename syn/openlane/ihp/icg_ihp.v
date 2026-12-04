// Integrated clock gate for IHP SG13G2: latch-based gate cell sg13g2_lgcp_1
module onion_icg (input CLK, input GATE, output GCLK);
  sg13g2_lgcp_1 u_icg (.CLK(CLK), .GATE(GATE), .GCLK(GCLK));
endmodule
