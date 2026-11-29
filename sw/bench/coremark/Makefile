# CoreMark for OnionSoC (benchmark sources fetched by scripts/fetch_third_party.sh)
CM      := ../../../third_party/coremark
COMMON  := ../../common
ITER    ?= 10
UART_DIV?= 4
CC      := riscv64-unknown-elf-gcc
CFLAGS  := -march=rv32im_zicsr -mabi=ilp32 -O2 -ffreestanding -nostdlib -nostartfiles \
           -I. -I$(CM) -I$(COMMON) -DITERATIONS=$(ITER) -DUART_DIV=$(UART_DIV) \
           -DCOMPILER_FLAGS='"-O2 -march=rv32im"' -T$(COMMON)/link.ld
SRC     := $(COMMON)/crt0.S $(COMMON)/lib.c core_portme.c \
           $(CM)/core_list_join.c $(CM)/core_main.c $(CM)/core_matrix.c $(CM)/core_state.c $(CM)/core_util.c
all: build/coremark.hex
build/coremark.elf: $(SRC) core_portme.h
	mkdir -p build
	$(CC) $(CFLAGS) $(SRC) -lgcc -o $@
build/coremark.hex: build/coremark.elf
	riscv64-unknown-elf-objcopy -O binary $< build/coremark.bin
	python3 ../../../scripts/elf2hex.py build/coremark.bin $@
clean:
	rm -rf build
