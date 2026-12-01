# Build riscv-tests (rv32ui + rv32um + v2: rv32uzba + rv32uzbb) for OnionSoC.
RVTESTS ?= $(abspath ../../third_party/riscv-tests)
CC      := riscv64-unknown-elf-gcc
OBJCOPY := riscv64-unknown-elf-objcopy
CFLAGS  := -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -static -mcmodel=medany -fvisibility=hidden \
           -nostdlib -nostartfiles -Ienv -I$(RVTESTS)/isa/macros/scalar -Tenv/link.ld
UI := simple add addi and andi auipc beq bge bgeu blt bltu bne fence_i jal jalr \
      lb lbu lh lhu lw ld_st lui or ori sb sh sw st_ld sll slli slt slti sltiu sltu \
      sra srai srl srli sub xor xori
UM := div divu mul mulh mulhsu mulhu rem remu
ZBA := sh1add sh2add sh3add
ZBB := andn clz cpop ctz max maxu min minu orc_b orn rev8 rol ror rori sext_b sext_h xnor zext_h
ON := csr_all late_branch
OUT := build
HEX := $(addprefix $(OUT)/rv32ui-,$(addsuffix .hex,$(UI))) $(addprefix $(OUT)/rv32um-,$(addsuffix .hex,$(UM))) \
       $(addprefix $(OUT)/rv32uzba-,$(addsuffix .hex,$(ZBA))) $(addprefix $(OUT)/rv32uzbb-,$(addsuffix .hex,$(ZBB))) \
       $(addprefix $(OUT)/onion-,$(addsuffix .hex,$(ON)))
all: $(HEX)
$(OUT)/rv32ui-%.elf: $(RVTESTS)/isa/rv32ui/%.S env/riscv_test.h | $(OUT)
	$(CC) $(CFLAGS) $< -o $@
$(OUT)/rv32um-%.elf: $(RVTESTS)/isa/rv32um/%.S env/riscv_test.h | $(OUT)
	$(CC) $(CFLAGS) $< -o $@
$(OUT)/rv32uzba-%.elf: $(RVTESTS)/isa/rv32uzba/%.S env/riscv_test.h | $(OUT)
	$(CC) $(CFLAGS) $< -o $@
$(OUT)/rv32uzbb-%.elf: $(RVTESTS)/isa/rv32uzbb/%.S env/riscv_test.h | $(OUT)
	$(CC) $(CFLAGS) $< -o $@
$(OUT)/onion-%.elf: onion/%.S | $(OUT)
	$(CC) $(CFLAGS) $< -o $@
$(OUT)/%.hex: $(OUT)/%.elf
	$(OBJCOPY) -O binary $< $(OUT)/$*.bin
	python3 ../../scripts/elf2hex.py $(OUT)/$*.bin $@
$(OUT):
	mkdir -p $@
clean:
	rm -rf $(OUT)
.SECONDARY:
