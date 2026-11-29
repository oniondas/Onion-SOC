CC := riscv64-unknown-elf-gcc
all: build/bootrom.hex
build/bootrom.elf: boot.S link.ld
	mkdir -p build
	$(CC) -march=rv32im_zicsr_zifencei -mabi=ilp32 -nostdlib -nostartfiles -Tlink.ld boot.S -o $@
build/bootrom.hex: build/bootrom.elf
	riscv64-unknown-elf-objcopy -O binary $< build/bootrom.bin
	python3 ../../scripts/elf2hex.py build/bootrom.bin $@ 1024
	riscv64-unknown-elf-objdump -d $< > build/bootrom.dis
clean:
	rm -rf build
