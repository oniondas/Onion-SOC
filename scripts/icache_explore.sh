#!/bin/bash
# I-cache organisation experiment: run the firmware set on one Verilator build and print
# cycles, score, CPI and the I-cache [icstat] counters. Build first, e.g.
#   make -C tb/verilator NOCG=1 IC=PF   ->  scripts/icache_explore.sh tb/verilator/obj_dir_nocg_icPF/Vsoc_top pf
# usage: run.sh <sim binary> <tag>
SIM=$1; TAG=$2; cd "$(dirname "$0")/.."; mkdir -p build/icx/$TAG
declare -A FW=( [coremark]=sw/bench/coremark/build/coremark.hex [dhrystone]=sw/bench/dhrystone/build/dhrystone.hex
 [tinyml]=sw/tinyml/build-quick/tinyml.hex [demo]=sw/demo/build/demo.hex [v2demo]=sw/v2demo/build/v2demo.hex
 [simdbench]=sw/simdbench/build/simdbench.hex [clictest]=sw/clictest/build/clictest.hex )
for k in "${!FW[@]}"; do
  ( $SIM +sram=${FW[$k]} +uart_div=4 +max_cycles=100000000 > build/icx/$TAG/$k.log 2>&1; echo "rc=$?" >> build/icx/$TAG/$k.log ) &
done; wait
for k in coremark dhrystone tinyml demo v2demo simdbench clictest; do
  l=build/icx/$TAG/$k.log
  printf "%-10s %s | %s | %s | %s\n" $k "$(grep -o 'EXIT code=[0-9]* after [0-9]* cycles' $l)" "$(grep -oE 'CoreMark/MHz=[0-9.]+|DMIPS/MHz=[0-9.]+' $l | head -1)" "$(grep -o 'CPI=[0-9.]*' $l|head -1)" "$(grep -o 'misses=.*' $l)"
done
