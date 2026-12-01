#!/bin/sh
# Same-library area check (method of benchmark/COMPARISON.md §3):
#   1. yowasp-yosys flattens the SystemVerilog core into plain Verilog (apt yosys 0.33 cannot parse the structs)
#   2. yosys 0.33: synth -flatten; dfflibmap; abc -D 12500; stat -liberty (Sky130 HD tt 25C 1.8V)
# Synthesis only (no wires); use it for before/after deltas, not as a layout number.
# v2: the clock gates are the library ICG (-DSKY130 → sky130_fd_sc_hd__dlclkp_1), as in OpenLane.
#     Set NOCG=1 for the ungated build (enables instead of gates).
set -e
cd "$(dirname "$0")"
mkdir -p build reports
CORE="onion_pkg clk_gate decoder alu regfile mul bmu mdu bpred csr core"
SRCS=""; for f in $CORE; do SRCS="$SRCS ../rtl/core/$f.sv"; done
if [ -n "$NOCG" ]; then DEFS="-DONION_NO_CG"; TAG=_nocg; else DEFS="-DSKY130"; TAG=""; fi
yowasp-yosys -q -p "read_verilog -lib stubs/sky130_icg_stub.v; read_verilog -sv -DSYNTHESIS $DEFS $SRCS; hierarchy -top core; proc; opt_clean; memory -nomap; opt_clean; write_verilog -noattr build/core_flat$TAG.v"
LIB=pdk/sky130_fd_sc_hd__tt_025C_1v80.lib
yosys -q -p "read_liberty -lib $LIB; read_verilog build/core_flat$TAG.v; synth -top core -flatten; dfflibmap -liberty $LIB; abc -D 12500 -liberty $LIB; opt_clean; tee -o reports/area_sky130$TAG.txt stat -liberty $LIB; write_verilog -noattr build/core_mapped$TAG.v" >/dev/null
grep -E "Number of cells|Chip area" reports/area_sky130$TAG.txt
echo "flops: $(grep -E 'sky130_fd_sc_hd__(df|ed|sdf)' reports/area_sky130$TAG.txt | awk '{s+=$2} END {print s}')  ICGs: $(grep -E 'dlclkp' reports/area_sky130$TAG.txt | awk '{s+=$2} END {print s+0}')"
