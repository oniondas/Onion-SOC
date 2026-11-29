# Generic cocotb + Verilator runner for one unit test:
#   make TOPLEVEL=alu MODULE=test_alu
# Line + toggle coverage is always collected into cov/$(TOPLEVEL).dat
ROOT            := $(abspath ../..)
SIM             ?= verilator
TOPLEVEL_LANG   := verilog
VERILOG_SOURCES := $(addprefix $(ROOT)/,$(shell cat $(ROOT)/rtl/files.f)) $(EXTRA_SOURCES)
SIM_BUILD       := sim_build/$(TOPLEVEL)
EXTRA_ARGS      += --coverage-line --coverage-toggle -Wno-fatal -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM \
                   -Wno-WIDTHTRUNC -Wno-WIDTHEXPAND $(PARAMS)
export PYTHONPATH := $(ROOT)/model:$(abspath .):$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
