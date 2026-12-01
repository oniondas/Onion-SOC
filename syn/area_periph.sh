#!/bin/sh
# Same-library synthesis area of the v2 blocks (and UART/SPI for scale).
# Method as syn/area_sky130.sh: yowasp-yosys flattens SV, yosys 0.33 maps to
# Sky130 HD tt. Synthesis only: use for relative sizes, not layout.
set -e
cd "$(dirname "$0")"
mkdir -p build reports
LIB=pdk/sky130_fd_sc_hd__tt_025C_1v80.lib
OUT=reports/area_periph.txt
printf "%-10s %8s %12s %6s\n" block cells "area(um2)" flops > $OUT
for spec in "i2c:periph/i2c" "pwm:periph/pwm" "wdt:periph/wdt" "dma:periph/dma" \
            "jtag_dtm:debug/jtag_dtm" "dm:debug/dm" "uart:periph/uart" "spi:periph/spi"; do
  top=${spec%%:*}; f=../rtl/${spec#*:}.sv
  extra="../rtl/periph/sync2.sv"; [ "$top" = uart ] && extra="$extra ../rtl/periph/fifo.sv"
  yowasp-yosys -q -p "read_verilog -sv -DSYNTHESIS $extra $f; hierarchy -top $top; proc; opt_clean; memory -nomap; opt_clean; write_verilog -noattr build/${top}_flat.v"
  yosys -q -p "read_liberty -lib $LIB; read_verilog build/${top}_flat.v; synth -top $top -flatten; dfflibmap -liberty $LIB; abc -D 10000 -liberty $LIB; opt_clean; tee -o reports/area_$top.txt stat -liberty $LIB" >/dev/null
  cells=$(grep -m1 "Number of cells" reports/area_$top.txt | awk '{print $NF}')
  area=$(grep "Chip area" reports/area_$top.txt | awk '{print $NF}')
  ff=$(grep -E 'sky130_fd_sc_hd__(df|ed|sdf)' reports/area_$top.txt | awk '{s+=$2} END {print s+0}')
  printf "%-10s %8s %12s %6s\n" $top $cells $area $ff >> $OUT
done
cat $OUT
