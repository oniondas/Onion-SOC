# rtosdemo — FreeRTOS multi-task demo on OnionSoC (tb/cocotb_sys/test_rtosdemo.py)
#   make            debug build (asserts, stack-overflow check, run-time stats) -> build/
#   make release    the same without them (-DRTOS_RELEASE)                      -> build-rel/
COMMON  := ../common
DRV     := ../drivers
RTOS    := ../rtos
include $(DRV)/drivers.mk
include $(RTOS)/rtos.mk
B       ?= build
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -O2 -ffunction-sections -fdata-sections -ffreestanding \
           -nostdlib -nostartfiles -Wall -I$(COMMON) $(DRV_CFLAGS) $(RTOS_CFLAGS) -DCONSOLE_SIM $(EXTRA) -T$(COMMON)/link.ld
all: $(B)/rtosdemo.hex
release:
	$(MAKE) B=build-rel EXTRA="-DRTOS_RELEASE $(EXTRA)"
$(B)/rtosdemo.elf: main.c $(COMMON)/crt0.S $(COMMON)/lib.c $(DRV_SRCS) $(DRV_HDRS) $(RTOS_SRCS) $(RTOS_HDRS)
	mkdir -p $(B)
	$(CC) $(CFLAGS) $(COMMON)/crt0.S $(COMMON)/lib.c $(DRV_SRCS) $(RTOS_SRCS) main.c -lgcc -Wl,--gc-sections -Wl,-Map,$(B)/rtosdemo.map -o $@
	riscv64-unknown-elf-size $@
$(B)/rtosdemo.hex: $(B)/rtosdemo.elf
	riscv64-unknown-elf-objcopy -O binary $< $(B)/rtosdemo.bin
	python3 ../../scripts/elf2hex.py $(B)/rtosdemo.bin $@
clean:
	rm -rf build build-rel
.PHONY: all release clean
