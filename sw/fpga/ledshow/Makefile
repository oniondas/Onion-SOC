# LED chaser for the Arty board (see fpga/arty/README.md), built on sw/drivers
COMMON  := ../../common
DRV     := ../../drivers
include $(DRV)/drivers.mk
CLK_HZ  ?= 50000000
UART_DIV?= 867
STEP_MS ?= 150
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -ffunction-sections -Wl,--gc-sections -Wl,--no-warn-rwx-segments \
           -I$(COMMON) $(DRV_CFLAGS) -DUART_DIV=$(UART_DIV) -DSOC_CLK_HZ=$(CLK_HZ)u -DSTEP_MS=$(STEP_MS)u -T$(COMMON)/link.ld
all: build/ledshow.bin
build/ledshow.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h $(DRV_SRCS) $(DRV_HDRS)
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c $(DRV_SRCS) main.c -lgcc -o $@
build/ledshow.bin: build/ledshow.elf
	riscv64-unknown-elf-objcopy -O binary $< $@
clean:
	rm -rf build
