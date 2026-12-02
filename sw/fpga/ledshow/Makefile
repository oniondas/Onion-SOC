# LED chaser for the Arty board (see fpga/arty/README.md)
COMMON  := ../../common
CLK_HZ  ?= 50000000
UART_DIV?= 867
STEP_MS ?= 150
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zicsr -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) -DUART_DIV=$(UART_DIV) -DCLK_HZ=$(CLK_HZ)u -DSTEP_MS=$(STEP_MS)u -T$(COMMON)/link.ld
all: build/ledshow.bin
build/ledshow.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c main.c -lgcc -o $@
build/ledshow.bin: build/ledshow.elf
	riscv64-unknown-elf-objcopy -O binary $< $@
clean:
	rm -rf build
