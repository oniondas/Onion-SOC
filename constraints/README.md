# Constraints

* `soc.sdc` — generic SDC (OpenSTA / OpenLane / Vivado): 100 MHz clock, false paths on the
  asynchronous inputs that pass a 2-FF synchroniser, output delays on registered outputs.
* No pin assignments: v1 is not tied to a specific board. For an Arty A7-35T add
  `set_property PACKAGE_PIN ...` lines for `clk` (E3), `rst_ni`, `uart_rx_i`/`uart_tx_o` (A9/D10).
