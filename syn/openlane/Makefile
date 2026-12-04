# Regenerate core/src/core_rtl.v from rtl/core (needs a Yosys with SystemVerilog struct support,
# e.g. yowasp-yosys >= 0.40). -DSKY130 makes clk_gate.sv instantiate the library ICG
# sky130_fd_sc_hd__dlclkp_1, which LibreLane resolves from the standard-cell library.
YOSYS ?= yowasp-yosys
CORE  := onion_pkg clk_gate decoder alu regfile mul bmu mdu bpred csr pmp simd core
core/src/core_rtl.v: $(foreach f,$(CORE),../../rtl/core/$(f).sv)
	$(YOSYS) -q -p "read_verilog -lib ../stubs/sky130_icg_stub.v; read_verilog -sv -DSKY130 $^; hierarchy -top core; proc; opt_clean; memory -nomap; opt_clean; write_verilog -noattr $@"

# IHP SG13G2 and ASAP7 runs: the same netlist with the library ICG renamed to onion_icg, which
# ihp/icg_ihp.v (sg13g2_lgcp_1) or asap7/icg_asap7.v (ICGx1_ASAP7_75t_R) defines.
core/src/core_rtl_icg.v: core/src/core_rtl.v
	sed 's/sky130_fd_sc_hd__dlclkp_1/onion_icg/' $< > $@
