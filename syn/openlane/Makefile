# Regenerate core/src/core_rtl.v from rtl/core (needs a Yosys with SystemVerilog struct support,
# e.g. yowasp-yosys >= 0.40)
YOSYS ?= yowasp-yosys
CORE  := onion_pkg clk_gate decoder alu regfile mul bmu mdu bpred csr core
core/src/core_rtl.v: $(foreach f,$(CORE),../../rtl/core/$(f).sv)
	$(YOSYS) -q -p "read_verilog -sv $^; hierarchy -top core; proc; opt_clean; memory -nomap; opt_clean; write_verilog -noattr $@"
