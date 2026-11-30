COMMON  := ../common
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) -DUART_DIV=$(UART_DIV) -T$(COMMON)/link.ld
all: build/toggle.hex
build/toggle.elf: toggle.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c toggle.c -lgcc -o $@
	riscv64-unknown-elf-size $@
build/toggle.hex: build/toggle.elf
	riscv64-unknown-elf-objcopy -O binary $< build/toggle.bin
	python3 ../../scripts/elf2hex.py build/toggle.bin $@
clean:
	rm -rf build
