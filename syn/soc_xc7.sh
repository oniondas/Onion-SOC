#!/bin/sh
# Whole-SoC Artix-7 synthesis, file list from rtl/files.f. Synthesis only (no Vivado, no place-and-route).
#   1. yowasp-yosys reads the SystemVerilog and writes the elaborated design as plain Verilog
#   2. yosys (0.33) runs synth_xilinx -family xc7 -flatten -abc9 on it
#      (yowasp's abc9 runs out of wasm stack on the v2 SoC, so the mapping step uses native yosys)
# Clock gates are built as enables (-DONION_NO_CG), the usual FPGA mapping.
# LUTs = logic LUTs (LUT1..LUT6); LUT-RAM (RAM32M/RAM64M), BRAM and DSP are listed separately.
set -e
cd "$(dirname "$0")"
mkdir -p build reports
SRCS=$(sed 's#^#../#' ../rtl/files.f | tr '\n' ' ')
yowasp-yosys -q -p "read_verilog -sv -DSYNTHESIS -DONION_NO_CG $SRCS; hierarchy -check -top soc_top; proc; opt_clean; write_verilog -noattr build/soc_flat_xc7.v"
yosys -q -p "read_verilog build/soc_flat_xc7.v; synth_xilinx -family xc7 -top soc_top -flatten -abc9; tee -o reports/soc_xc7_stat.txt stat" >/dev/null
# stat lines are "<cell> <count>" in Yosys >= 0.10 ("<count> <cell>" in older builds): take whichever field is numeric
awk '{ if ($1 ~ /^[0-9]+$/) { n = $1; c = $2 } else { n = $2; c = $1 } }
     c ~ /^LUT[1-6]$/ {l+=n} c ~ /^FD[CPRS]E(_1)?$/ || c ~ /^FD[CPRS](_1)?$/ {f+=n}
     c ~ /^RAM(32|64)M$/ || c ~ /^RAM(32|64|128|256)X1[SD]$/ {r+=n}
     c ~ /^RAMB18/ {b18+=n} c ~ /^RAMB36/ {b36+=n} c ~ /^DSP48/ {d+=n} c ~ /^CARRY4$/ {cy+=n}
     END {printf "LUTs %d  FFs %d  LUT-RAM cells %d  RAMB36 %d  RAMB18 %d  DSP48 %d  CARRY4 %d\n", l, f, r, b36, b18, d, cy}' reports/soc_xc7_stat.txt
