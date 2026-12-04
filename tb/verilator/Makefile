# Build the Verilator system model:  make [COVERAGE=1] [TRACE=1 | TRACE=vcd] [NOCG=1]
#   NOCG=1 -> FPGA-style build: no clock gates, plain register enables (+define+ONION_NO_CG)
#   TRACE=1 -> FST waveforms (small),  TRACE=vcd -> VCD (opens anywhere, used by scripts/demo.sh)
ROOT    := $(abspath ../..)
OBJ     := obj_dir$(if $(COVERAGE),_cov)$(if $(TRACE),_trace$(TRACE))$(if $(NOCG),_nocg)$(if $(IC),_ic$(IC))
VFLAGS  := --cc --exe --build -j 4 -O3 -sv --top-module soc_top -Wno-fatal --timescale 1ns/1ns \
           -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM --x-assign fast --x-initial fast \
           -GBOOTROM_FILE='"$(ROOT)/sw/bootrom/build/bootrom.hex"' \
           -CFLAGS -O2 --Mdir $(OBJ)
ifdef NOCG
VFLAGS  += +define+ONION_NO_CG
endif
# IC=PF | 2W -> I-cache organisation experiments (docs/icache_explore.md)
ifdef IC
VFLAGS  += +define+ONION_IC_$(IC)
endif
ifdef COVERAGE
VFLAGS  += --coverage-line --coverage-toggle
endif
ifeq ($(TRACE),vcd)
VFLAGS  += --trace -CFLAGS -DVM_TRACE_VCD=1
else ifdef TRACE
VFLAGS  += --trace-fst
endif
SRCS    := $(addprefix $(ROOT)/,$(shell cat $(ROOT)/rtl/files.f))

$(OBJ)/Vsoc_top: $(SRCS) sim_main.cpp Makefile
	verilator $(VFLAGS) $(SRCS) sim_main.cpp -o Vsoc_top
clean:
	rm -rf obj_dir obj_dir_cov
