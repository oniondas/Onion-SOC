# drvbench — firmware half of the driver benchmarks (tb/cocotb_sys/test_bench.py)
#   make            simulation build (console on the simulator's PUTC register)
#   make BOARD=1    Arty build -> build-board/: results buffered, printed on the UART at the end
COMMON  := ../common
DRV     := ../drivers
include $(DRV)/drivers.mk
B       := $(if $(BOARD),build-board,build)
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
           -I$(COMMON) $(DRV_CFLAGS) $(if $(BOARD),-DBOARD,-DCONSOLE_SIM) $(EXTRA) -T$(COMMON)/link.ld
all: $(B)/drvbench.hex
$(B)/drvbench.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(COMMON)/soc.h $(DRV_SRCS) $(DRV_HDRS)
	mkdir -p $(B)
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c $(DRV_SRCS) main.c -lgcc -o $@
	riscv64-unknown-elf-size $@
$(B)/drvbench.hex: $(B)/drvbench.elf
	riscv64-unknown-elf-objcopy -O binary $< $(B)/drvbench.bin
	python3 ../../scripts/elf2hex.py $(B)/drvbench.bin $@
clean:
	rm -rf build build-board
