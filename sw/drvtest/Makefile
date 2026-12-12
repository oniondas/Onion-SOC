# drvtest — firmware half of the driver tests (tb/cocotb_sys/test_drivers.py)
COMMON  := ../common
DRV     := ../drivers
include $(DRV)/drivers.mk
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) $(DRV_CFLAGS) -DCONSOLE_SIM $(EXTRA) -T$(COMMON)/link.ld
all: build/drvtest.hex
build/drvtest.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h $(DRV_SRCS) $(DRV_HDRS)
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c $(DRV_SRCS) main.c -lgcc -o $@
	riscv64-unknown-elf-size $@
build/drvtest.hex: build/drvtest.elf
	riscv64-unknown-elf-objcopy -O binary $< build/drvtest.bin
	python3 ../../scripts/elf2hex.py build/drvtest.bin $@
clean:
	rm -rf build
