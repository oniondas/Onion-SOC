# CoreMark for OnionSoC (benchmark sources fetched by scripts/fetch_third_party.sh)
CM      := ../../../third_party/coremark
COMMON  := ../../common
# ITER=40 runs > 10 M cycles (v2 needs ~0.31 M cycles/iteration), i.e. > 10 "seconds" at the 1 tick = 1 us convention of core_portme.c,
# so CoreMark's own 10 s validity rule passes and it prints "Correct operation validated".
ITER    ?= 40
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
# OPT: v1 used plain -O2 (2.71 CoreMark/MHz). v2's published build uses OPT_V2, chosen by the
# sweep in docs/report/compiler_flags.md. Override with `make OPT=-O2` to reproduce the v1 build.
OPT_V2  := -O3 -funroll-all-loops -fschedule-insns -fsched-pressure
OPT     ?= $(OPT_V2)
MARCH   ?= rv32im_zba_zbb_zicsr
CFLAGS  := -march=$(MARCH) -mabi=ilp32 $(OPT) -ffreestanding -nostdlib -nostartfiles \
           -I. -I$(CM) -I$(COMMON) -DITERATIONS=$(ITER) -DUART_DIV=$(UART_DIV) \
           -DCOMPILER_FLAGS='"$(OPT) -march=$(MARCH)"' -T$(COMMON)/link.ld
SRC     := $(COMMON)/crt0.S $(COMMON)/lib.c core_portme.c \
           $(CM)/core_list_join.c $(CM)/core_main.c $(CM)/core_matrix.c $(CM)/core_state.c $(CM)/core_util.c
all: build/coremark.hex
build/coremark.elf: $(SRC) core_portme.h
	mkdir -p build
	$(CC) $(CFLAGS) $(SRC) -lgcc -o $@
build/coremark.hex: build/coremark.elf
	riscv64-unknown-elf-objcopy -O binary $< build/coremark.bin
	python3 ../../../scripts/elf2hex.py build/coremark.bin $@
clean:
	rm -rf build
