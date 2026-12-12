# drvbench — firmware half of the driver benchmarks (tb/cocotb_sys/test_bench.py)
COMMON  := ../common
DRV     := ../drivers
include $(DRV)/drivers.mk
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) $(DRV_CFLAGS) -DCONSOLE_SIM $(EXTRA) -T$(COMMON)/link.ld
all: build/drvbench.hex
build/drvbench.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h $(DRV_SRCS) $(DRV_HDRS)
	mkdir -p build
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c $(DRV_SRCS) main.c -lgcc -o $@
	riscv64-unknown-elf-size $@
build/drvbench.hex: build/drvbench.elf
	riscv64-unknown-elf-objcopy -O binary $< build/drvbench.bin
	python3 ../../scripts/elf2hex.py build/drvbench.bin $@
clean:
	rm -rf build
