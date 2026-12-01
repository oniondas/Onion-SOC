#!/bin/sh
# Pre-layout critical path of the core (Sky130 HD tt_025C_1v80), ABC liberty stime, Kogge-Stone carry trees.
# No wires, no placement: only for before/after comparisons. Post-route numbers come from OpenLane.
# Needs build/core_flat.v from area_sky130.sh.
set -e
cd "$(dirname "$0")"
yosys -q -p "read_verilog build/core_flat.v; hierarchy -top core; synth -top core -flatten -run :fine; opt -fast -full; memory_map; opt -full; techmap -map +/techmap.v -map choices/kogge-stone.v; opt -fast; abc; opt -fast; memory_map; opt -full; techmap; dfflegalize -cell \$_DFF_P_ 01; opt_clean; write_blif build/core_ks.blif" >/dev/null
yosys-abc -c "read_lib -w pdk/sky130_fd_sc_hd__tt_025C_1v80.lib; read_blif build/core_ks.blif; strash; dch; map -B 0.9; topo; stime -c; buffer -c; upsize -c; dnsize -c; stime -p" > reports/timing_sky130.txt 2>&1
grep -E 'WireLoad = "none"' reports/timing_sky130.txt | tail -1
grep -E "Start-point" reports/timing_sky130.txt
