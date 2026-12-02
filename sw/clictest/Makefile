COMMON  := ../common
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) -DUART_DIV=$(UART_DIV) $(EXTRA) -T$(COMMON)/link.ld
all: build/clictest.hex
build/clictest.elf: main.c vec.S $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c vec.S main.c -lgcc -o $@
	riscv64-unknown-elf-size $@
build/clictest.hex: build/clictest.elf
	riscv64-unknown-elf-objcopy -O binary $< build/clictest.bin
	python3 ../../scripts/elf2hex.py build/clictest.bin $@
clean:
	rm -rf build
