# OnionSoC v1 timing constraints (SDC; also valid as a Vivado XDC subset).
# Single clock domain: every flop runs on clk.

# ---------------------------------------------------------------- clock
# 100 MHz target (Artix-7). For Sky130 use -period 15.0 (66 MHz) or 20.0.
create_clock -name clk -period 10.000 [get_ports clk]
set_clock_uncertainty 0.200 [get_clocks clk]

# ---------------------------------------------------------------- async inputs
# uart_rx_i, spi_miso_i, gpio_i[*] and rst_ni are asynchronous to clk and
# enter through 2-FF synchronisers (sync2 / reset synchroniser in soc_top).
# The path from the pad to the first synchroniser flop has no meaningful
# timing requirement, so it is cut. (The flop-to-flop path inside the
# synchroniser is still timed; ASYNC_REG keeps the pair adjacent.)
set_false_path -from [get_ports rst_ni]
set_false_path -from [get_ports uart_rx_i]
set_false_path -from [get_ports spi_miso_i]
set_false_path -from [get_ports {gpio_i[*]}]

# ---------------------------------------------------------------- outputs
# SPI SCK/MOSI/CS and GPIO out/oe are driven directly by flops; UART TX is a
# 2:1 mux of two flops (tx_busy ? tx_sh[0] : 1). Budget 40 % of the period
# for the board.
set_output_delay -clock clk -max 4.000 [get_ports {uart_tx_o spi_sck_o spi_mosi_o spi_cs_n_o}]
set_output_delay -clock clk -min 0.000 [get_ports {uart_tx_o spi_sck_o spi_mosi_o spi_cs_n_o}]
set_output_delay -clock clk -max 4.000 [get_ports {gpio_o[*] gpio_oe[*]}]
set_output_delay -clock clk -min 0.000 [get_ports {gpio_o[*] gpio_oe[*]}]

# Simulation-only exit port (simctrl); not bonded out on a board.
set_false_path -to [get_ports sim_exit_valid]
set_false_path -to [get_ports {sim_exit_code[*]}]
