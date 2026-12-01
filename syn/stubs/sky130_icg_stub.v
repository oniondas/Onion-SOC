// Black-box declaration of the Sky130 HD integrated clock gate used by
// rtl/core/clk_gate.sv when SKY130 is defined. Only for elaborating the core
// to plain Verilog (syn/area_sky130.sh, syn/openlane/Makefile); the real cell
// comes from the Liberty/LEF of the PDK.
(* blackbox *)
module sky130_fd_sc_hd__dlclkp_1 (input CLK, input GATE, output GCLK);
endmodule
