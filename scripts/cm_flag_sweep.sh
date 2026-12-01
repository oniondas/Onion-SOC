#!/bin/bash
# Build CoreMark with the given flags (10 iterations) and run it on the Verilator SoC model.
# usage: [MARCH=rv32im_zba_zbb_zicsr] scripts/cm_flag_sweep.sh "<flags>"
# prints score, CRC matches (3 = all good), .text size, CPI
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT/sw/bench/coremark"
CM=../../../third_party/coremark; COMMON=../../common
MARCH=${MARCH:-rv32im_zicsr}
OUT="$ROOT/build/cmsweep"
mkdir -p "$OUT"
riscv64-unknown-elf-gcc -march=$MARCH -mabi=ilp32 $1 -ffreestanding -nostdlib -nostartfiles -I. -I$CM -I$COMMON \
  -DITERATIONS=10 -DUART_DIV=4 "-DCOMPILER_FLAGS=\"x\"" -T$COMMON/link.ld $COMMON/crt0.S $COMMON/lib.c core_portme.c \
  $CM/core_list_join.c $CM/core_main.c $CM/core_matrix.c $CM/core_state.c $CM/core_util.c -lgcc \
  -o "$OUT/cm.elf" 2>"$OUT/err" || { echo "BUILD FAIL $1"; head -3 "$OUT/err"; exit; }
riscv64-unknown-elf-objcopy -O binary "$OUT/cm.elf" "$OUT/cm.bin"
python3 ../../../scripts/elf2hex.py "$OUT/cm.bin" "$OUT/cm.hex"
out=$(cd ../../.. && tb/verilator/obj_dir/Vsoc_top +sram="$OUT/cm.hex" +uart_div=4 +max_cycles=100000000 2>&1)
sz=$(riscv64-unknown-elf-size "$OUT/cm.elf" | tail -1 | awk '{print $1}')
crc=$(echo "$out" | grep -cE 'crclist       : 0xe714|crcmatrix     : 0x1fd7|crcstate      : 0x8e3a')
echo "$1 | $(echo "$out" | grep -oE 'CoreMark/MHz=[0-9.]+') | crc_ok=$crc | text=$sz | $(echo "$out" | grep -oE 'CPI=[0-9.]+' | head -1)"
