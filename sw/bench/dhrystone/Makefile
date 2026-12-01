# Dhrystone 2.1 (riscv-tests benchmark sources) for OnionSoC
DH      := ../../../third_party/riscv-tests/benchmarks/dhrystone
COMMON  := ../../common
# dhrystone.h fixes NUMBER_OF_RUNS at 500
RUNS    ?= 500
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
MARCH   ?= rv32im_zba_zbb_zicsr
# Two published builds (ROADMAP_v2 §5):
#   strict : -O2 -fno-inline          (the Dhrystone rules: no inlining across the benchmark's procedures)
#   inline : -O3 -funroll-all-loops   (vendor style: inlining allowed; labelled as such wherever quoted)
BASE    := -march=$(MARCH) -mabi=ilp32 -ffreestanding
COMMONF := -nostdlib -nostartfiles \
           -Wno-implicit-int -Wno-implicit-function-declaration -Wno-return-type \
           -I. -Ishim -I$(COMMON) -I$(DH) -DNUMBER_OF_RUNS_ONION=$(RUNS) -DUART_DIV=$(UART_DIV) \
           -T$(COMMON)/link.ld
CFLAGS  := $(BASE) -O2 -fno-inline $(COMMONF)
CFLAGS_INL := $(BASE) -O3 -funroll-all-loops $(COMMONF)
SRC     := $(COMMON)/crt0.S $(COMMON)/lib.c onion_dhry.c $(DH)/dhrystone.c $(DH)/dhrystone_main.c
all: build/dhrystone.hex build/dhrystone_inl.hex
build/dhrystone.elf: $(SRC) util.h
	mkdir -p build
	$(CC) $(CFLAGS) $(SRC) -lgcc -o $@
build/dhrystone.hex: build/dhrystone.elf
	riscv64-unknown-elf-objcopy -O binary $< build/dhrystone.bin
	python3 ../../../scripts/elf2hex.py build/dhrystone.bin $@
build/dhrystone_inl.elf: $(SRC) util.h
	mkdir -p build
	$(CC) $(CFLAGS_INL) $(SRC) -lgcc -o $@
build/%.hex: build/%.elf
	riscv64-unknown-elf-objcopy -O binary $< build/$*.bin
	python3 ../../../scripts/elf2hex.py build/$*.bin $@
clean:
	rm -rf build
