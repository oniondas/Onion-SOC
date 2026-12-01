# Web-board demo firmware, each built for two board clocks.
# Defaults build for the v2 RTL; web/build.sh overrides them for v1 (rv32im, v1 sw/common).
COMMON ?= ../../sw/common
VER    ?= 2
MARCH  ?= rv32im_zba_zbb_zicsr
CC     := riscv64-unknown-elf-gcc
CFLAGS := -march=$(MARCH) -DONION_VER=$(VER) -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
          -I$(COMMON) -I. -T$(COMMON)/link.ld
DEMOS  ?= chaser buttons fir shell v2board
CLKS   := 40 80
OUT    ?= build
HEX    := $(foreach d,$(DEMOS),$(foreach c,$(CLKS),$(OUT)/$(d)_$(c).hex))
all: $(HEX)
tables.h: gen_tables.py
	python3 gen_tables.py $@
$(OUT)/%.elf: board.h tables.h $(COMMON)/crt0.S $(COMMON)/lib.c $(DEMOS:=.c) Makefile
	mkdir -p $(OUT)
	$(CC) $(CFLAGS) -DF_CPU=$(lastword $(subst _, ,$*))000000u $(COMMON)/crt0.S $(COMMON)/lib.c \
	    $(firstword $(subst _, ,$*)).c -lgcc -o $@
$(OUT)/%.hex: $(OUT)/%.elf
	riscv64-unknown-elf-objcopy -O binary $< $(OUT)/$*.bin
	python3 ../../scripts/elf2hex.py $(OUT)/$*.bin $@
	riscv64-unknown-elf-objdump -d $< > $(OUT)/$*.dis
clean:
	rm -rf $(OUT)
.PRECIOUS: $(OUT)/%.elf
