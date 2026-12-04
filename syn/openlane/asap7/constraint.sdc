# OnionSoC core, ASAP7 (time unit ps, capacitance fF). Same budget as the Sky130 SDC,
# scaled with the period: 30 % I/O delay on the cache-side ports, 5 % / 8 % on the
# cache RAM read addresses, 10 % on rst / mtime.
set period 1500
create_clock -name clk -period $period [get_ports clk]
set_clock_uncertainty [expr 0.025 * $period] [get_clocks clk]
set in_ports [delete_from_list [all_inputs] [get_ports clk]]
set_input_delay  [expr 0.3 * $period] -clock clk $in_ports
set_output_delay [expr 0.3 * $period] -clock clk [all_outputs]
set_input_transition 20 $in_ports
set_load 2 [all_outputs]
set_input_delay [expr 0.1 * $period] -clock clk [get_ports {rst mtime[*]}]
set_output_delay [expr 0.05 * $period] -clock clk [get_ports {ic_addr_next[*]}]
set_output_delay [expr 0.08 * $period] -clock clk [get_ports {dc_addr_next[*]}]
set_false_path -to [get_ports {ic_addr_next[0] ic_addr_next[1] dc_addr_next[0] dc_addr_next[1]}]
for {set i 12} {$i < 32} {incr i} {
  set_false_path -to [get_ports "ic_addr_next[$i] dc_addr_next[$i]"]
}
