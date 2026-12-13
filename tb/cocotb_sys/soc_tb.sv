// soc_tb.sv — board-level wrapper of soc_top for the cocotb firmware tests
// -----------------------------------------------------------------------------
// The Python test bench drives the "board" around the chip. To keep the
// simulation fast, everything that has to react within a clock is done here in
// SystemVerilog and selected by a mode input; Python only reacts to slow events
// (a UART frame, an SPI clock edge, an I2C line change).
//   * uart_loop = 1 : TX looped back to RX, else RX comes from uart_rx_drv
//   * spi_loop  = 1 : MOSI looped back to MISO, else MISO comes from spi_miso_drv
//   * gpio_loop = 1 : gpio_i = gpio_o rotated by 8 (as the Verilator bench),
//                     else gpio_i = gpio_drv. Bit 0 is the boot strap and is
//                     forced to 0 (boot from SRAM) during reset.
//   * I2C: wired-AND of the chip's open-drain outputs and the Python target's
//     sda_tgt_low / scl_tgt_low (scl_tgt_low = clock stretching)
// =============================================================================
module soc_tb (
`ifndef CLK_INTERNAL
  input  logic        clk,
`endif
  input  logic        rst_ni,
  input  logic        uart_loop,
  input  logic        uart_rx_drv,
  input  logic        spi_loop,
  input  logic        spi_miso_drv,
  input  logic        gpio_loop,
  input  logic [31:0] gpio_drv,
  input  logic        sda_tgt_low,
  input  logic        scl_tgt_low,
  output logic        uart_tx,
  output logic [31:0] gpio_o,
  output logic [31:0] gpio_oe,
  output logic        spi_sck,
  output logic        spi_mosi,
  output logic        spi_cs_n,
  output logic        scl,
  output logic        sda,
  output logic [3:0]  pwm_o,
  output logic [3:0]  pwm_n_o,
  output logic        awake,
  output logic        stop,
  output logic        sim_exit_valid,
  output logic [30:0] sim_exit_code,
  // console: the firmware's SIM_PUTC writes (sim-control +0x4). con_tog flips
  // once per character, so Python can wait on one edge per character even when
  // two writes are in consecutive cycles.
  output logic        con_tog,
  output logic [7:0]  con_char,
  output logic        pwm0_p,
  output logic        pwm0_n,
  output logic        pwm1_p
);
`ifdef CLK_INTERNAL
  // 100 MHz clock generated inside the simulator (Verilator --timing). A clock
  // driven from Python costs two Python callbacks per cycle and limits the run
  // to ~15 k cycles/s; this one runs at Verilator speed. Make: CLK_INTERNAL=1.
  logic clk = 1'b0;
  always #5 clk = ~clk;
`endif
  logic uart_rx, spi_miso, scl_oe, sda_oe, jtag_tdo;
  logic [31:0] gpio_i;
  assign uart_rx  = uart_loop ? uart_tx : uart_rx_drv;
  assign spi_miso = spi_loop ? spi_mosi : spi_miso_drv;
  assign gpio_i   = gpio_loop ? {gpio_o[23:0], gpio_o[31:25], 1'b0} : {gpio_drv[31:1], gpio_drv[0] & rst_ni};
  assign scl      = !scl_oe && !scl_tgt_low;
  assign sda      = !sda_oe && !sda_tgt_low;

  soc_top #(.BOOTROM_FILE(`BOOTROM)) u_soc (
    .clk, .clk_root(clk), .rst_ni,
    .uart_rx_i(uart_rx), .uart_tx_o(uart_tx),
    .gpio_i, .gpio_o, .gpio_oe,
    .spi_sck_o(spi_sck), .spi_mosi_o(spi_mosi), .spi_miso_i(spi_miso), .spi_cs_n_o(spi_cs_n),
    .i2c_scl_i(scl), .i2c_sda_i(sda), .i2c_scl_oe(scl_oe), .i2c_sda_oe(sda_oe),
    .pwm_o, .pwm_n_o,
    .jtag_tck(1'b0), .jtag_tms(1'b1), .jtag_tdi(1'b0), .jtag_tdo,
    .awake_o(awake), .stop_o(stop),
    .sim_exit_valid, .sim_exit_code
  );

  assign pwm0_p = pwm_o[0];
  assign pwm0_n = pwm_n_o[0];
  assign pwm1_p = pwm_o[1];
  always_ff @(posedge clk) begin
    if (!rst_ni) con_tog <= 1'b0;
    else if (u_soc.u_sim.reg_req && u_soc.u_sim.reg_we && u_soc.u_sim.reg_addr[3:2] == 2'd1) begin
      con_tog  <= !con_tog;
      con_char <= u_soc.u_sim.reg_wdata[7:0];
    end
  end
endmodule
