# Build the Verilator system model:  make [COVERAGE=1] [TRACE=1]
ROOT    := $(abspath ../..)
OBJ     := obj_dir$(if $(COVERAGE),_cov)
VFLAGS  := --cc --exe --build -j 4 -O3 -sv --top-module soc_top -Wno-fatal \
           -Wno-UNUSEDSIGNAL -Wno-UNUSEDPARAM --x-assign fast --x-initial fast \
           -GBOOTROM_FILE='"$(ROOT)/sw/bootrom/build/bootrom.hex"' \
           -CFLAGS -O2 --Mdir $(OBJ)
ifdef COVERAGE
VFLAGS  += --coverage-line --coverage-toggle
endif
ifdef TRACE
VFLAGS  += --trace-fst
endif
SRCS    := $(addprefix $(ROOT)/,$(shell cat $(ROOT)/rtl/files.f))

$(OBJ)/Vsoc_top: $(SRCS) sim_main.cpp
	verilator $(VFLAGS) $(SRCS) sim_main.cpp -o Vsoc_top
clean:
	rm -rf obj_dir obj_dir_cov
