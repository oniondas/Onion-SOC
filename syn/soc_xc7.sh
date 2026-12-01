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
awk '$2 ~ /^LUT[1-6]$/ {l+=$1} $2 ~ /^FD[CPRS]E?$/ {f+=$1} $2 ~ /^RAM(32|64)M$/ {r+=$1}
     $2 ~ /^RAMB18/ {b18+=$1} $2 ~ /^RAMB36/ {b36+=$1} $2 ~ /^DSP48/ {d+=$1}
     END {printf "LUTs %d  FFs %d  LUT-RAM cells %d  RAMB36 %d  RAMB18 %d  DSP48 %d\n", l, f, r, b36, b18, d}' reports/soc_xc7_stat.txt
