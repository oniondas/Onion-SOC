# Build the Verilator system model:  make [COVERAGE=1] [TRACE=1 | TRACE=vcd]
#   TRACE=1 -> FST waveforms (small),  TRACE=vcd -> VCD (opens anywhere, used by scripts/demo.sh)
ROOT    := $(abspath ../..)
OBJ     := obj_dir$(if $(COVERAGE),_cov)$(if $(TRACE),_trace$(TRACE))
VFLAGS  := --cc --exe --build -j 4 -O3 -sv --top-module soc_top -Wno-fatal --timescale 1ns/1ns \
           -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM --x-assign fast --x-initial fast \
           -GBOOTROM_FILE='"$(ROOT)/sw/bootrom/build/bootrom.hex"' \
           -CFLAGS -O2 --Mdir $(OBJ)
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
