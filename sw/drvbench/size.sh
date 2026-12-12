#!/bin/sh
# size.sh — code size of the same application written raw vs with the drivers,
# at -O2 and -Os, plus the size of every driver function. Prints "#S" lines.
set -e
cd "$(dirname "$0")"
C=../common; D=../drivers
CC="riscv64-unknown-elf-gcc -march=rv32im_zba_zbb_zicsr_zifencei -mabi=ilp32 -ffreestanding -nostdlib -nostartfiles"
CC="$CC -ffunction-sections -fdata-sections -Wl,--gc-sections -Wl,--no-warn-rwx-segments -I$C -I$D -T$C/link.ld"
DRV="$D/irq.c $D/irq_entry.S $D/timer.c $D/gpio.c $D/uart.c $D/spi.c $D/i2c.c $D/pwm.c $D/wdt.c $D/dma.c $D/pmu.c"
mkdir -p build
for O in O2 Os; do
  $CC -$O $C/crt0.S size_raw.c -lgcc -o build/size_raw_$O.elf
  $CC -$O $C/crt0.S $DRV size_drv.c -lgcc -o build/size_drv_$O.elf
  $CC -$O $C/crt0.S -x c /dev/null -Wl,--defsym=main=0 -o build/size_crt_$O.elf 2>/dev/null || true
  for v in raw drv; do
    echo "#S app_${v}_${O}_text $(riscv64-unknown-elf-size -A build/size_${v}_$O.elf | awk '$1==".text"{print $2}')"
    echo "#S app_${v}_${O}_bss $(riscv64-unknown-elf-size -A build/size_${v}_$O.elf | awk '$1==".bss"{print $2}')"
  done
  # whole driver library, every function kept
  for f in $DRV; do
    b=$(basename $f); b=${b%.*}
    $CC -$O -c $f -o build/lib_${b}_$O.o
    echo "#S lib_${b}_${O}_text $(riscv64-unknown-elf-size -A build/lib_${b}_$O.o | awk '$1 ~ /^\.text/ {s+=$2} END{print s+0}')"
  done
done
