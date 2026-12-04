# Regenerate core/src/core_rtl.v from rtl/core (needs a Yosys with SystemVerilog struct support,
# e.g. yowasp-yosys >= 0.40). -DSKY130 makes clk_gate.sv instantiate the library ICG
# sky130_fd_sc_hd__dlclkp_1, which LibreLane resolves from the standard-cell library.
YOSYS ?= yowasp-yosys
CORE  := onion_pkg clk_gate decoder alu regfile mul bmu mdu bpred csr pmp simd core
core/src/core_rtl.v: $(foreach f,$(CORE),../../rtl/core/$(f).sv)
	$(YOSYS) -q -p "read_verilog -lib ../stubs/sky130_icg_stub.v; read_verilog -sv -DSKY130 $^; hierarchy -top core; proc; opt_clean; memory -nomap; opt_clean; write_verilog -noattr $@"
