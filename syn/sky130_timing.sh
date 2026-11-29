#!/bin/sh
# Pre-layout Sky130 HD (tt_025C_1v80) critical path of the core, using ABC's
# liberty-based delay model. No wire load, no placement, no clock skew.
cd "$(dirname "$0")"
yosys-abc -c "read_lib -w pdk/sky130_fd_sc_hd__tt_025C_1v80.lib; read_blif build/core_ks.blif; strash; dch; map -B 0.9; topo; stime -c; buffer -c; upsize -c; stime -p" 
