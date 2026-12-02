// =============================================================================
// arty_top.sv — OnionSoC v2.1 on a Digilent Arty A7-35T (XC7A35T-1CSG324)
// -----------------------------------------------------------------------------
// Board glue only: the SoC (rtl/top/soc_top.sv) is used unchanged.
//
//   100 MHz crystal ─► PLLE2_BASE ─► BUFG ─► clk (CLK_MHZ, default 50)
//       VCO = 100 MHz × PLL_MULT (default 10 → 1000 MHz; the -1 part allows
//       800–1600 MHz), clk = VCO / PLL_DIV.  The PLL is used even at 100 MHz so
//       every frequency point shares one clock structure.  v2.2: PLL_MULT gives
//       the steps between the 1000/N points, e.g. 8/10 → 80 MHz.
//
//   reset: SoC rst_ni = PLL locked AND reset button (C2, active low) AND a
//       16-bit power-on counter (655 µs at 100 MHz) so the core starts only
//       after the configuration has settled.  soc_top synchronises it again.
//
//   UART: the FTDI chip (USB serial) — uart_txd_in A9 → SoC rx, SoC tx → D10.
//       The boot ROM starts at BAUDDIV 867, i.e. f_clk / 868 baud:
//       115 200 at 100 MHz, 57 600 at 50 MHz.
//
//   Boot strap: gpio_i[0] = 1 → boot ROM UART loader (prints "OSOC", waits for
//       an image).  Firmware is sent over the serial port, so one bitstream
//       runs every program (CoreMark, demo, LED show) without a rebuild.
//
//   Loop-backs, the same "board" the Verilator testbench models:
//       gpio_i[31:1] = rotl(gpio_o, 8)[31:1]   spi_miso = spi_mosi
//       I2C lines pulled up (no device on the board: an I2C access NACKs).
//
//   LEDs (what the camera sees):
//       LD4..LD7          = gpio_o[3:0]
//       LD0..LD3 green    = gpio_o[7:4]       (8-LED chaser = gpio_o[7:0])
//       LD0 red / blue    = gpio_o[8] / gpio_o[9]  (LD0 is the LED the fpgas.online
//                           camera sees best, so firmware can set any colour on it)
//       LD1 blue          = heartbeat, clk / 2^25 (shows the clock runs)
//       LD3 blue / red    = sim-exit seen with code 0 / code ≠ 0
//   The RGB LEDs are very bright, so the wrapper drives them at 1/16 duty.
// =============================================================================
module arty_top #(
  parameter int PLL_DIV  = 20,        // clk = 100 MHz × PLL_MULT / PLL_DIV  (10/20 → 50 MHz)
  parameter int PLL_MULT = 10
) (
  input  logic       CLK100MHZ,
  input  logic       ck_rst,          // reset button, active low
  input  logic       uart_txd_in,     // from the FTDI chip (host → FPGA)
  output logic       uart_rxd_out,    // to the FTDI chip   (FPGA → host)
  output logic [3:0] led,             // LD4..LD7
  output logic [3:0] led_r,           // LD0..LD3 red
  output logic [3:0] led_g,           // LD0..LD3 green
  output logic [3:0] led_b            // LD0..LD3 blue
);
  // ---------------------------------------------------------------- clock
  logic clkfb, clk_pll, clk, locked;
  PLLE2_BASE #(
    .CLKIN1_PERIOD (10.0),
    .CLKFBOUT_MULT (PLL_MULT),
    .DIVCLK_DIVIDE (1),
    .CLKOUT0_DIVIDE(PLL_DIV)
  ) u_pll (
    .CLKIN1(CLK100MHZ), .CLKFBIN(clkfb), .CLKFBOUT(clkfb),
    .CLKOUT0(clk_pll), .CLKOUT1(), .CLKOUT2(), .CLKOUT3(), .CLKOUT4(), .CLKOUT5(),
    .LOCKED(locked), .PWRDWN(1'b0), .RST(1'b0)
  );
  BUFG u_bufg (.I(clk_pll), .O(clk));

  // ---------------------------------------------------------------- reset
  logic [15:0] por_cnt = '0;
  logic        rst_n   = 1'b0;
  logic        btn_s1, btn_s2;
  always_ff @(posedge clk) begin
    btn_s1 <= ck_rst;
    btn_s2 <= btn_s1;
    if (!locked || !btn_s2) begin
      por_cnt <= '0;
      rst_n   <= 1'b0;
    end else if (!(&por_cnt)) begin
      por_cnt <= por_cnt + 16'd1;
    end else begin
      rst_n   <= 1'b1;
    end
  end

  // ---------------------------------------------------------------- SoC
  logic [31:0] gpio_o, gpio_oe, gpio_i;
  logic        spi_mosi, i2c_scl_oe, i2c_sda_oe, exit_valid;
  logic [30:0] exit_code;

  assign gpio_i = {gpio_o[23:0], gpio_o[31:25], 1'b1};   // rotl 8, bit 0 = boot strap

  soc_top #(.BOOTROM_FILE("bootrom.hex")) u_soc (
    .clk,
    .clk_root      (clk_pll),     // v2.2: feeds the SoC's BUFGCEs directly (no BUFG cascade)
    .rst_ni        (rst_n),
    .uart_rx_i     (uart_txd_in),
    .uart_tx_o     (uart_rxd_out),
    .gpio_i,
    .gpio_o,
    .gpio_oe,
    .spi_sck_o     (),
    .spi_mosi_o    (spi_mosi),
    .spi_miso_i    (spi_mosi),
    .spi_cs_n_o    (),
    .i2c_scl_i     (~i2c_scl_oe),
    .i2c_sda_i     (~i2c_sda_oe),
    .i2c_scl_oe,
    .i2c_sda_oe,
    .pwm_o         (),
    .pwm_n_o       (),
    .jtag_tck      (1'b0),
    .jtag_tms      (1'b1),
    .jtag_tdi      (1'b1),
    .jtag_tdo      (),
    .sim_exit_valid(exit_valid),
    .sim_exit_code (exit_code)
  );

  // ---------------------------------------------------------------- LEDs
  logic [25:0] beat;
  always_ff @(posedge clk) beat <= beat + 26'd1;
  logic dim;
  assign dim = (beat[3:0] == 4'd0);                     // 1/16 duty for the RGB LEDs

  logic pass, fail;
  assign pass = exit_valid && exit_code == '0;
  assign fail = exit_valid && exit_code != '0;

  assign led   = gpio_o[3:0];
  assign led_g = gpio_o[7:4] & {4{dim}};
  assign led_b = {pass, 1'b0, beat[25], gpio_o[9]} & {4{dim}};
  assign led_r = {fail, 2'b00, gpio_o[8]} & {4{dim}};
endmodule
