# Tiny ML demo: int8 MNIST CNN, scalar vs packed SIMD (docs/v2.2/tinyml.md)
#   make         firmware for the SoC (build/tinyml.hex for Verilator, .bin for the board)
#   make quick   build-quick/tinyml.hex: 4 images instead of 40 (the regression runs this)
#   make host    the same kernels on the host, checked on all 10,000 test images
COMMON  := ../common
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) -DUART_DIV=$(UART_DIV) $(EXTRA) -T$(COMMON)/link.ld
SRC     := main.c nn.c
DEPS    := $(SRC) nn.h model_weights.h test_vectors.h $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h $(COMMON)/simd.h
all: build/tinyml.hex
build/tinyml.elf: $(DEPS)
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c $(SRC) -lgcc -o $@
	riscv64-unknown-elf-size $@
build/tinyml.hex: build/tinyml.elf
	riscv64-unknown-elf-objcopy -O binary $< build/tinyml.bin
	python3 ../../scripts/elf2hex.py build/tinyml.bin $@
quick: $(DEPS)
	mkdir -p build-quick
	$(CC) $(CFLAGS) -DN_RUN=4 $(COMMON)/crt0.S $(COMMON)/lib.c $(SRC) -lgcc -o build-quick/tinyml.elf
	riscv64-unknown-elf-objcopy -O binary build-quick/tinyml.elf build-quick/tinyml.bin
	python3 ../../scripts/elf2hex.py build-quick/tinyml.bin build-quick/tinyml.hex
host: build/host_test
	./build/host_test ../../model/tinyml
build/host_test: host_test.c nn.c nn.h simd_host.h model_weights.h
	mkdir -p build
	gcc -O2 -Wall -DNN_HOST -I. host_test.c nn.c -lz -o $@
clean:
	rm -rf build build-quick
.PHONY: all quick host clean
