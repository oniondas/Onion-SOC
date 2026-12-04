#!/usr/bin/env bash
# Full regression in one command (used for every v2.2-fpga change):
#   1. riscv-tests + system tests + CoreMark/Dhrystone on the ASIC-style model (clock gates)
#   2. the same on the FPGA-style model (NOCG=1, -DONION_NO_CG), which is what the Arty runs
#   3. every cocotb unit test
# Exit status is non-zero if anything fails. Logs: build/regress/.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
OUT=build/regress; mkdir -p $OUT
rc=0
scripts/fetch_third_party.sh >/dev/null
for d in sw/bootrom sw/tests sw/demo sw/v2demo sw/clictest sw/pmutest sw/simdbench sw/tinyml sw/cov sw/dbgtest sw/bench/coremark sw/bench/dhrystone; do
  make -s -C $d >/dev/null || { echo "build failed: $d"; rc=1; }
done
make -s -C tb/verilator >/dev/null 2>$OUT/verilator.log || { echo "verilator build failed"; rc=1; }
make -s -C tb/verilator NOCG=1 >/dev/null 2>$OUT/verilator_nocg.log || { echo "verilator NOCG build failed"; rc=1; }
echo "== ASIC-style model (clock gates)"
python3 scripts/run_system_tests.py | tee $OUT/system.txt; rc=$((rc | PIPESTATUS[0]))
echo "== FPGA-style model (ONION_NO_CG)"
SIM_OBJ=obj_dir_nocg python3 scripts/run_system_tests.py | tee $OUT/system_nocg.txt; rc=$((rc | PIPESTATUS[0]))
echo "== cocotb unit tests"
( cd tb/cocotb && python3 run_all.py ) > $OUT/cocotb.txt 2>&1; c=$?
tail -40 $OUT/cocotb.txt; rc=$((rc | c))
echo "REGRESSION $([ $rc -eq 0 ] && echo PASSED || echo FAILED)"
exit $rc
