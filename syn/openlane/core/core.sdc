# OnionSoC core (rtl/core) hardened alone as a macro, Sky130 HD.
# Target 100 MHz. The core's neighbours (I-cache, D-cache) are outside this macro, so the
# cache <-> core paths are budgeted with I/O delays: 30 % of the period on each side.
set period 10.0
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

# ic_addr_next / dc_addr_next are the *read addresses of the cache RAMs* (synchronous read,
# sdp_ram): in the SoC they end at the RAM's address register, not in more logic. Only bits 11:2
# are connected (icache.sv:55-68, dcache.sv:93); the rest are unused by the caches.
# Budget: RAM address setup + wire = 0.5 ns (I-cache), + the D-cache's 2:1 address mux = 0.8 ns.
set_output_delay 0.5 -clock clk [get_ports {ic_addr_next[*]}]
set_output_delay 0.8 -clock clk [get_ports {dc_addr_next[*]}]
set_false_path -to [get_ports {ic_addr_next[0] ic_addr_next[1] dc_addr_next[0] dc_addr_next[1]}]
for {set i 12} {$i < 32} {incr i} {
  set_false_path -to [get_ports "ic_addr_next[$i] dc_addr_next[$i]"]
}
