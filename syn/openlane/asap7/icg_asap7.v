// Integrated clock gate for ASAP7: ICGx1_ASAP7_75t_R (scan enable tied low)
module onion_icg (input CLK, input GATE, output GCLK);
  ICGx1_ASAP7_75t_R u_icg (.CLK(CLK), .ENA(GATE), .SE(1'b0), .GCLK(GCLK));
endmodule
