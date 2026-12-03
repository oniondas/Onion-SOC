COMMON  := ../common
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) -DUART_DIV=$(UART_DIV) $(EXTRA) -T$(COMMON)/link.ld
all: build/pmutest.hex
build/pmutest.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c main.c -lgcc -o $@
	riscv64-unknown-elf-size $@
build/pmutest.hex: build/pmutest.elf
	riscv64-unknown-elf-objcopy -O binary $< build/pmutest.bin
	python3 ../../scripts/elf2hex.py build/pmutest.bin $@
clean:
	rm -rf build
