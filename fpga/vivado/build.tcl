# =============================================================================
# build.tcl - OnionSoC v2.1 on the Digilent Arty A7-35T with AMD Vivado
# -----------------------------------------------------------------------------
# Non-project batch flow:  synth_design -> opt -> place -> phys_opt -> route
# -> phys_opt -> write_bitstream.  The RTL (rtl/files.f) and the board wrapper
# (fpga/arty/arty_top.sv) are the same files the open-source openXC7 build uses,
# so the two flows are compared on identical input.
#
#   vivado -mode batch -source build.tcl -tclargs <PLL_DIV> <outdir> [strategy]
#
#   PLL_DIV   core clock = 1000 MHz VCO / PLL_DIV  (20 -> 50 MHz, 15 -> 66.7 MHz)
#   strategy  "perf"    : synth  -directive PerformanceOptimized, -retiming
#                         place  -directive ExtraTimingOpt
#                         phys_opt AggressiveExplore (post-place and post-route)
#                         route  -directive AggressiveExplore
#             "default" : every step with its default directive
#
# Why the clock is swept and not just reported: Vivado optimises toward the
# constraint it is given.  A design built for 50 MHz that shows +3 ns of slack
# does not mean it would close at 1/(20 ns - 3 ns); the tools stop trying once
# the target is met.  So each PLL divider is a separate full build, and the
# result is the fastest divider whose routed design has WNS >= 0 and WHS >= 0.
# =============================================================================
set PLL_DIV  [lindex $argv 0]
set OUT      [lindex $argv 1]
set STRAT    [expr {[llength $argv] > 2 ? [lindex $argv 2] : "perf"}]
# v2.2: optional VCO multiplier (env PLL_MULT, default 10): clk = 100 MHz * PLL_MULT / PLL_DIV
set PLL_MULT [expr {[info exists ::env(PLL_MULT)] ? $::env(PLL_MULT) : 10}]
set TAG      [expr {$PLL_MULT == 10 ? "div$PLL_DIV" : "m${PLL_MULT}d$PLL_DIV"}]
set ROOT     [file normalize [file dirname [info script]]/../..]
set PART     xc7a35tcsg324-1
file mkdir $OUT
set_param general.maxThreads [expr {[info exists ::env(VIV_THREADS)] ? $::env(VIV_THREADS) : 8}]

# --------------------------------------------------------------- sources
set fp [open $ROOT/rtl/files.f r]
foreach f [split [string trim [read $fp]] "\n"] { read_verilog -sv $ROOT/$f }
close $fp
read_verilog -sv $ROOT/fpga/arty/arty_top.sv
read_mem         $ROOT/sw/bootrom/build/bootrom.hex   ;# built by: make -C sw/bootrom
read_xdc         $ROOT/fpga/arty/arty.xdc

# --------------------------------------------------------------- synthesis
# SYNTHESIS removes simulation-only code; ONION_NO_CG turns the core's clock
# gates into clock enables (an FPGA has no glitch-free gate in the fabric that
# Vivado would time correctly through a LUT, and BUFGCE count is tiny).
set syn_opts [list -top arty_top -part $PART -generic PLL_DIV=$PLL_DIV -generic PLL_MULT=$PLL_MULT \
                   -verilog_define SYNTHESIS -verilog_define ONION_NO_CG]
if {$STRAT eq "perf"} { lappend syn_opts -directive PerformanceOptimized -retiming }
set t0 [clock seconds]
synth_design {*}$syn_opts
report_utilization -file $OUT/util_synth.rpt
write_checkpoint -force $OUT/synth.dcp

# --------------------------------------------------------------- implementation
if {$STRAT eq "perf"} {
  opt_design  -directive ExploreWithRemap
  place_design -directive ExtraTimingOpt
  phys_opt_design -directive AggressiveExplore
  route_design -directive AggressiveExplore
  phys_opt_design -directive AggressiveExplore
} else {
  opt_design; place_design; route_design
}
set t1 [clock seconds]
write_checkpoint -force $OUT/routed.dcp
report_utilization                -file $OUT/util.rpt
report_utilization -hierarchical  -file $OUT/util_hier.rpt
report_timing_summary -max_paths 10 -file $OUT/timing.rpt
report_timing -max_paths 5 -nworst 1 -input_pins -file $OUT/critical_paths.rpt
report_clock_utilization          -file $OUT/clocks.rpt
report_power                      -file $OUT/power.rpt
report_drc                        -file $OUT/drc.rpt
report_methodology                -file $OUT/methodology.rpt

# --------------------------------------------------------------- summary line
set wns [get_property SLACK [get_timing_paths -delay_type max -max_paths 1]]
set whs [get_property SLACK [get_timing_paths -delay_type min -max_paths 1]]
set per [get_property PERIOD [get_clocks -of_objects [get_pins u_bufg/O]]]
set fmax [format %.2f [expr {1000.0 / ($per - $wns)}]]
set fp [open $OUT/summary.txt w]
puts $fp "pll_mult=$PLL_MULT pll_div=$PLL_DIV strategy=$STRAT period_ns=$per wns_ns=$wns whs_ns=$whs fmax_est_mhz=$fmax impl_s=[expr {$t1 - $t0}]"
close $fp

if {$wns >= 0 && $whs >= 0} {
  write_bitstream -force $OUT/onion_arty_$TAG.bit
}
