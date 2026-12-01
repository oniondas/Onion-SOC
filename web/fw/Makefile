# Web-board demo firmware, each built for two board clocks.
COMMON := ../../sw/common
CC     := riscv64-unknown-elf-gcc
CFLAGS := -march=rv32im_zba_zbb_zicsr -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles -Wall \
          -I$(COMMON) -I. -T$(COMMON)/link.ld
DEMOS  := chaser buttons fir shell v2board
CLKS   := 40 80
OUT    := build
HEX    := $(foreach d,$(DEMOS),$(foreach c,$(CLKS),$(OUT)/$(d)_$(c).hex))
all: $(HEX)
tables.h: gen_tables.py
	python3 gen_tables.py $@
$(OUT)/%.elf: board.h tables.h $(COMMON)/crt0.S $(COMMON)/lib.c $(DEMOS:=.c)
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
