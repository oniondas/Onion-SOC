# OnionSoC core (rtl/core) hardened alone as a macro, Sky130 HD.
# Target 100 MHz. The core's neighbours (I-cache, D-cache) are outside this macro, so the
# cache <-> core paths are budgeted with I/O delays: 30 % of the period on each side.
set period 12.5
create_clock -name clk -period $period [get_ports clk]
set_clock_uncertainty 0.25 [get_clocks clk]
set_clock_transition 0.15 [get_clocks clk]
set_propagated_clock [get_clocks clk]
set in_ports [delete_from_list [all_inputs] [get_ports clk]]
set_input_delay  [expr 0.3 * $period] -clock clk $in_ports
set_output_delay [expr 0.3 * $period] -clock clk [all_outputs]
set_input_transition 0.2 $in_ports
set_load 0.02 [all_outputs]
# rst comes from the SoC's 2-flop reset synchroniser, mtime from the timer: both registered
set_input_delay [expr 0.1 * $period] -clock clk [get_ports {rst mtime[*]}]
