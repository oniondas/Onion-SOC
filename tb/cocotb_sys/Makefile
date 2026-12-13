# cocotb + Verilator runner for the firmware-level (driver) tests on the full SoC.
#   make MODULE=test_drivers            (the firmware images are built by run.py)
# No coverage instrumentation here: these runs measure cycle counts, and the
# simulator should be as fast as possible.
ROOT            := $(abspath ../..)
SIM             ?= verilator
TOPLEVEL_LANG   := verilog
TOPLEVEL        := soc_tb
VERILOG_SOURCES := $(addprefix $(ROOT)/,$(shell cat $(ROOT)/rtl/files.f)) $(abspath soc_tb.sv)
SIM_BUILD       := sim_build
EXTRA_ARGS      += -O3 -Wno-fatal -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM -Wno-WIDTHTRUNC -Wno-WIDTHEXPAND \
                   --x-assign fast --x-initial fast -CFLAGS -O2 \
                   +define+BOOTROM='"$(ROOT)/sw/bootrom/build/bootrom.hex"'
ifeq ($(CLK_INTERNAL),1)
EXTRA_ARGS      += --timing +define+CLK_INTERNAL
SIM_BUILD       := sim_build_clk
export CLK_INTERNAL
endif
MODULE          ?= test_drivers
export PYTHONPATH := $(ROOT)/model:$(abspath .):$(PYTHONPATH)
include $(shell cocotb-config --makefiles)/Makefile.sim
