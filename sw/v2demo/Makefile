COMMON  := ../common
DRV     := ../drivers
include $(DRV)/drivers.mk
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) $(DRV_CFLAGS) -DUART_DIV=$(UART_DIV) $(EXTRA) -T$(COMMON)/link.ld
all: build/v2demo.hex
build/v2demo.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h $(DRV_SRCS) $(DRV_HDRS)
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c $(DRV_SRCS) main.c -lgcc -o $@
	riscv64-unknown-elf-size $@
build/v2demo.hex: build/v2demo.elf
	riscv64-unknown-elf-objcopy -O binary $< build/v2demo.bin
	python3 ../../scripts/elf2hex.py build/v2demo.bin $@
clean:
	rm -rf build
