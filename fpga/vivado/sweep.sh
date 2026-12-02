#!/bin/bash
# sweep.sh - build the Arty bitstream at several PLL dividers, in parallel.
#   fpga/vivado/sweep.sh "20 16 14 12" [strategy] [jobs]
# Each divider is a full synth + place + route (see build.tcl for why).
# Results: fpga/vivado/build/div<N>/{summary.txt,util.rpt,timing.rpt,...,*.bit}
set -e
cd "$(dirname "$0")"
DIVS=${1:-"20 16 14 12"}
STRAT=${2:-perf}
JOBS=${3:-3}
export VIV_THREADS=$(( $(nproc) / JOBS ))
mkdir -p build
for d in $DIVS; do
  echo "$d"
done | xargs -P "$JOBS" -I{} sh -c \
  'mkdir -p build/div{} && vivado -mode batch -nojournal -log build/div{}/vivado.log \
     -source build.tcl -tclargs {} build/div{} '"$STRAT"' > /dev/null 2>&1; \
   echo "div{}: $(cat build/div{}/summary.txt 2>/dev/null || echo failed)"'
