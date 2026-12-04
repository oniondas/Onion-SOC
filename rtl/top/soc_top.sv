// =============================================================================
// soc_top.sv — OnionSoC top level (v2: + I2C, PWM, watchdog, DMA)
// -----------------------------------------------------------------------------
//            ┌──────────── core (RV32IM, 5-stage) ────────────┐
//            │   I-cache 4 KB            D-cache 4 KB (WB)    │
//            └──────┬─────────────────────────┬───────────────┘
//                   │ M1 (AXI-Lite)           │ M0 (AXI-Lite)
//            ┌──────┴─────────────────────────┴───────┐   M2 (AXI4)
//            │        axil_xbar (RR arbiter + decoder) │◄──── DMA
//            └─┬────┬────┬────┬────┬────┬────┬────┬───┘
//             ROM SRAM UART GPIO TMR  SPI INTC ACC SIM  I2C PWM WDT DMA-regs SPM
// v2.1: SPM = 8 KB uncached scratchpad at 0x2001_0000 (see docs/v2/dma.md):
// DMA/accelerator buffers that need no cache maintenance.
//
// Single clock domain. The external active-low reset is synchronised
// (assert asynchronously-safe via 2 flops, de-assert synchronously) and then
// used as a *synchronous* active-high reset everywhere inside.
// v2: `por` (the synchronised pin) resets only the watchdog; everything else
// uses rst = por | watchdog reset, so the watchdog's CAUSE survives its own
// reset.
// =============================================================================
module soc_top #(
  parameter BOOTROM_FILE = "bootrom.hex"
) (
  input  logic        clk,
  input  logic        clk_root,   // FPGA only: the PLL output in front of clk's BUFG (see "clocks")
  input  logic        rst_ni,
  // UART
  input  logic        uart_rx_i,
  output logic        uart_tx_o,
  // GPIO
  input  logic [31:0] gpio_i,
  output logic [31:0] gpio_o,
  output logic [31:0] gpio_oe,
  // SPI
  output logic        spi_sck_o,
  output logic        spi_mosi_o,
  input  logic        spi_miso_i,
  output logic        spi_cs_n_o,
  // I2C (open drain: *_oe = 1 pulls the pad low)
  input  logic        i2c_scl_i,
  input  logic        i2c_sda_i,
  output logic        i2c_scl_oe,
  output logic        i2c_sda_oe,
  // PWM
  output logic [3:0]  pwm_o,
  output logic [3:0]  pwm_n_o,
  // JTAG debug port (RISC-V debug: OpenOCD / GDB)
  input  logic        jtag_tck,
  input  logic        jtag_tms,
  input  logic        jtag_tdi,
  output logic        jtag_tdo,
  // v2.2 power state, for an LED: core awake / stop domain clock off
  output logic        awake_o,
  output logic        stop_o,
  // simulation control (unused in hardware)
  output logic        sim_exit_valid,
  output logic [30:0] sim_exit_code
);
  // ------------------------------------------------------------ clocks (v2.2)
  // Every clock in the SoC is `clk` through one gate: aclk (always-on, never
  // gated), sclk (the PMU's stop domain) and the per-block clocks. All of them
  // have the same depth from `clk`, so on the FPGA (one BUFGCE each) they get
  // the same insertion delay and paths between them see no extra skew. The
  // board can feed `clk` straight from the PLL, without a BUFG of its own.
  //
  // On the FPGA the gates are BUFGCEs and they are fed from `clk_root`, the PLL
  // output, not from `clk`. A BUFG can drive only one cascaded BUFG over the
  // dedicated route, so nine BUFGCEs behind clk's BUFG cannot be placed (Vivado
  // Place 30-120, rule_cascaded_bufg). From the PLL every domain, `clk` included,
  // is exactly one global buffer deep, so there is no skew between them either.
  // Everywhere else (ASIC, Verilator) the gates hang off `clk` and clk_root is
  // unused.
  logic aclk, groot;
`ifdef ONION_NO_CG
`ifndef VERILATOR
  assign groot = clk_root;
`else
  assign groot = clk;
`endif
  clk_gate_root u_cg_aon (.clk(groot), .en(1'b1), .gclk(aclk));   // FPGA: a BUFGCE like the others
`else
  assign groot = clk;
  assign aclk  = clk;                                       // ASIC: CTS balances the ICGs
`endif

  // ------------------------------------------------------------ reset sync
  logic rst_s1, por, rst, wdt_rst, ndmreset;
  always_ff @(posedge aclk) begin
    rst_s1 <= ~rst_ni;
    por    <= rst_s1;
    rst    <= rst_s1 | wdt_rst | ndmreset;   // registered: no combinational reset path
  end

  // ------------------------------------------------------------ core + caches
  logic [31:0] ic_addr_next, ic_addr_cur, ic_instr;
  logic        ic_valid, ic_fault, ic_inval;
  logic [31:0] dc_addr_next, dc_addr, dc_wdata, dc_rdata;
  logic        dc_req, dc_we, dc_flush, dc_stall;
  logic [3:0]  dc_be;
  logic        irq_msip, irq_mtip, irq_meip;
  logic [63:0] mtime;
  logic        core_sleep, core_wake;
  // v2.2 PMU: stop domain clock and per-block clock enables (docs/v2.2/pmu.md)
  logic        sclk, pmu_stop, pmu_soe, dma_busy;
  logic [6:0]  pmu_clken;
  clk_gate_root u_cg_stop (.clk(groot), .en(!pmu_stop || rst), .gclk(sclk));
  assign awake_o = !core_sleep;
  assign stop_o  = pmu_stop;
  logic        clic_valid, clic_shv, clic_ack;      // v2.2 CLIC
  logic [4:0]  clic_id, clic_ack_id;
  logic [7:0]  clic_level;
  // debug: core <-> Debug Module
  logic        dbg_haltreq, dbg_resumereq, dbg_halted, dbg_resumeack;
  logic        dbg_reg_req, dbg_reg_we, dbg_reg_err;
  logic [15:0] dbg_reg_addr;
  logic [31:0] dbg_reg_wdata, dbg_reg_rdata;

  core u_core (
    .clk(sclk), .rst,
    .ic_addr_next, .ic_addr_cur, .ic_valid, .ic_instr, .ic_fault,
    .ic_invalidate (ic_inval),
    .dc_addr_next, .dc_req, .dc_we, .dc_be, .dc_addr, .dc_wdata, .dc_flush,
    .dc_rdata, .dc_stall,
    .irq_msip, .irq_mtip, .irq_meip, .mtime,
    .sleep_o (core_sleep), .wake_o (core_wake), .sleep_on_exit (pmu_soe),
    .clic_valid, .clic_id, .clic_level, .clic_shv, .clic_ack, .clic_ack_id,
    .dbg_haltreq, .dbg_resumereq, .dbg_halted, .dbg_resumeack,
    .dbg_reg_req, .dbg_reg_we, .dbg_reg_addr, .dbg_reg_wdata, .dbg_reg_rdata, .dbg_reg_err
  );

  localparam int NM = 4;
  localparam int NS = 16;
  // master 0 = D-cache, master 1 = I-cache, master 2 = DMA, master 3 = debug SBA
  logic [NM-1:0]    m_awvalid, m_awready, m_wvalid, m_wready, m_bvalid, m_bready;
  logic [NM-1:0]    m_arvalid, m_arready, m_rvalid, m_rready;
  logic [NM*32-1:0] m_awaddr, m_wdata, m_araddr, m_rdata;
  logic [NM*4-1:0]  m_wstrb;
  logic [NM*2-1:0]  m_bresp, m_rresp;
  logic [NM*8-1:0]  m_awlen, m_arlen;
  logic [NM*2-1:0]  m_awburst, m_arburst;
  logic [NM-1:0]    m_wlast, m_rlast;

  // I-cache organisation experiments (docs/icache_explore.md); default = icache.sv
`ifdef ONION_IC_PF
  icache_pf u_icache (
`elsif ONION_IC_2W
  icache_2w u_icache (
`else
  icache u_icache (
`endif
    .clk(sclk), .rst,
    .addr_next (ic_addr_next), .addr_cur (ic_addr_cur),
    .valid (ic_valid), .instr (ic_instr), .fault (ic_fault), .invalidate (ic_inval),
    .m_arvalid (m_arvalid[1]), .m_arready (m_arready[1]), .m_araddr (m_araddr[63:32]),
    .m_arlen   (m_arlen[15:8]), .m_arburst (m_arburst[3:2]),
    .m_rvalid  (m_rvalid[1]),  .m_rready  (m_rready[1]),  .m_rdata  (m_rdata[63:32]),
    .m_rresp   (m_rresp[3:2]), .m_rlast   (m_rlast[1])
  );
  assign m_awlen[15:8]  = 8'd0;
  assign m_awburst[3:2] = 2'b01;
  assign m_wlast[1]     = 1'b1;
  assign m_awvalid[1] = 1'b0;
  assign m_awaddr[63:32] = 32'd0;
  assign m_wvalid[1]  = 1'b0;
  assign m_wdata[63:32] = 32'd0;
  assign m_wstrb[7:4] = 4'd0;
  assign m_bready[1]  = 1'b1;

  dcache u_dcache (
    .clk(sclk), .rst,
    .addr_next (dc_addr_next), .req (dc_req), .we (dc_we), .be (dc_be),
    .addr (dc_addr), .wdata (dc_wdata), .flush (dc_flush),
    .rdata (dc_rdata), .stall (dc_stall),
    .m_awvalid (m_awvalid[0]), .m_awready (m_awready[0]), .m_awaddr (m_awaddr[31:0]),
    .m_awlen   (m_awlen[7:0]),  .m_awburst (m_awburst[1:0]),
    .m_wvalid  (m_wvalid[0]),  .m_wready  (m_wready[0]),  .m_wdata  (m_wdata[31:0]),
    .m_wstrb   (m_wstrb[3:0]), .m_wlast   (m_wlast[0]),
    .m_bvalid  (m_bvalid[0]),  .m_bready  (m_bready[0]),  .m_bresp  (m_bresp[1:0]),
    .m_arvalid (m_arvalid[0]), .m_arready (m_arready[0]), .m_araddr (m_araddr[31:0]),
    .m_arlen   (m_arlen[7:0]),  .m_arburst (m_arburst[1:0]),
    .m_rvalid  (m_rvalid[0]),  .m_rready  (m_rready[0]),  .m_rdata  (m_rdata[31:0]),
    .m_rresp   (m_rresp[1:0]), .m_rlast   (m_rlast[0])
  );

  // ------------------------------------------------------------ interconnect
  localparam logic [NS*32-1:0] SLV_BASE = {
    32'h2000_A000,   // 15 PMU (v2.2)
    32'h2002_0000,   // 14 CLIC (v2.2), 8 KB
    32'h2001_0000,   // 13 scratchpad 8 KB (uncached)
    32'h2000_9000,   // 12 dma registers
    32'h2000_8000,   // 11 wdt
    32'h2000_7000,   // 10 pwm
    32'h2000_6000,   // 9 i2c
    32'h2000_F000,   // 8 simctrl
    32'h2000_5000,   // 7 accel
    32'h2000_4000,   // 6 intc
    32'h2000_3000,   // 5 spi
    32'h2000_2000,   // 4 timer
    32'h2000_1000,   // 3 gpio
    32'h2000_0000,   // 2 uart
    32'h1000_0000,   // 1 sram
    32'h0000_0000    // 0 rom
  };
  localparam logic [NS*32-1:0] SLV_MASK = {
    32'hFFFF_F000,   // PMU
    32'hFFFF_E000,   // CLIC 8 KB
    32'hFFFF_E000,   // scratchpad 8 KB
    {11{32'hFFFF_F000}},
    32'hFFFF_0000,   // sram 64 KB
    32'hFFFF_F000    // rom 4 KB
  };

  logic [NS-1:0]    s_awvalid, s_awready, s_wvalid, s_wready, s_bvalid, s_bready;
  logic [NS-1:0]    s_arvalid, s_arready, s_rvalid, s_rready;
  logic [31:0]      s_awaddr, s_wdata, s_araddr;
  logic [3:0]       s_wstrb;
  logic [NS*32-1:0] s_rdata;
  logic [NS*2-1:0]  s_bresp, s_rresp;
  logic [7:0]       s_awlen, s_arlen;
  logic [1:0]       s_awburst, s_arburst;
  logic             s_wlast;
  logic [NS-1:0]    s_rlast;

  axil_xbar #(.NM(NM), .NS(NS), .SLV_BASE(SLV_BASE), .SLV_MASK(SLV_MASK)) u_xbar (
    .clk(sclk), .rst,
    .m_awvalid, .m_awready, .m_awaddr, .m_awlen, .m_awburst, .m_wvalid, .m_wready, .m_wdata, .m_wstrb,
    .m_wlast, .m_bvalid, .m_bready, .m_bresp, .m_arvalid, .m_arready, .m_araddr, .m_arlen, .m_arburst,
    .m_rvalid, .m_rready, .m_rdata, .m_rresp, .m_rlast,
    .s_awvalid, .s_awready, .s_awaddr, .s_awlen, .s_awburst, .s_wvalid, .s_wready, .s_wdata, .s_wstrb,
    .s_wlast, .s_bvalid, .s_bready, .s_bresp, .s_arvalid, .s_arready, .s_araddr, .s_arlen, .s_arburst,
    .s_rvalid, .s_rready, .s_rdata, .s_rresp, .s_rlast
  );

  // ------------------------------------------------------------ slaves
  logic [NS-1:0]    r_req, r_we;
  logic [NS*32-1:0] r_addr, r_wdata, r_rdata, p_rdata;
  logic [NS-1:0]    r_req_m, s_on;
  logic [NS*4-1:0]  r_wstrb;

  for (genvar s = 0; s < NS; s++) begin : g_bridge
    axil_reg_bridge u_br (
      .clk(sclk), .rst,
      .s_awvalid (s_awvalid[s]), .s_awready (s_awready[s]), .s_awaddr (s_awaddr),
      .s_awlen   (s_awlen),      .s_awburst (s_awburst),    .s_wlast  (s_wlast),
      .s_arlen   (s_arlen),      .s_arburst (s_arburst),    .s_rlast  (s_rlast[s]),
      .s_wvalid  (s_wvalid[s]),  .s_wready  (s_wready[s]),  .s_wdata  (s_wdata),
      .s_wstrb   (s_wstrb),
      .s_bvalid  (s_bvalid[s]),  .s_bready  (s_bready[s]),  .s_bresp  (s_bresp[s*2 +: 2]),
      .s_arvalid (s_arvalid[s]), .s_arready (s_arready[s]), .s_araddr (s_araddr),
      .s_rvalid  (s_rvalid[s]),  .s_rready  (s_rready[s]),  .s_rdata  (s_rdata[s*32 +: 32]),
      .s_rresp   (s_rresp[s*2 +: 2]),
      .reg_req   (r_req[s]), .reg_we (r_we[s]), .reg_addr (r_addr[s*32 +: 32]),
      .reg_wdata (r_wdata[s*32 +: 32]), .reg_wstrb (r_wstrb[s*4 +: 4]),
      .reg_rdata (r_rdata[s*32 +: 32])
    );
  end

`define SLV(i) .reg_req(r_req_m[i]), .reg_we(r_we[i]), .reg_addr(r_addr[i*32 +: 32]), \
               .reg_wdata(r_wdata[i*32 +: 32]), .reg_wstrb(r_wstrb[i*4 +: 4]),      \
               .reg_rdata(p_rdata[i*32 +: 32])

  logic irq_uart, irq_gpio, irq_spi, irq_acc, irq_i2c, irq_pwm, irq_wdt, irq_dma;

  // v2.2 clocks. Stop domain (sclk): core, caches, crossbar, bridges, memories,
  // and the SPI/accelerator/I2C/PWM/DMA, each also behind its CLKEN bit. Always-on
  // (clk): timer, CLIC, intc, GPIO and UART (behind CLKEN), watchdog, PMU, debug.
  // Every gate hangs directly off the clock root (no cascaded gates: on the FPGA
  // each is one BUFGCE fed by the PLL, see "clocks"). rst opens every gate so a
  // reset always lands.
  logic uart_clk, gpio_clk, spi_clk, acc_clk, i2c_clk, pwm_clk, dma_clk;
  logic [6:0] blk_en;
  assign blk_en[0] = pmu_clken[0];                                  // UART (always-on)
  assign blk_en[1] = pmu_clken[1];                                  // GPIO (always-on)
  assign blk_en[5:2] = pmu_clken[5:2] & {4{!pmu_stop}};             // SPI, ACC, I2C, PWM
  assign blk_en[6] = (pmu_clken[6] || dma_busy) && !pmu_stop;       // DMA: never mid-transfer
  clk_gate_root u_cg_uart (.clk(groot), .en(blk_en[0] || rst), .gclk(uart_clk));
  clk_gate_root u_cg_gpio (.clk(groot), .en(blk_en[1] || rst), .gclk(gpio_clk));
  clk_gate_root u_cg_spi  (.clk(groot), .en(blk_en[2] || rst), .gclk(spi_clk));
  clk_gate_root u_cg_acc  (.clk(groot), .en(blk_en[3] || rst), .gclk(acc_clk));
  clk_gate_root u_cg_i2c  (.clk(groot), .en(blk_en[4] || rst), .gclk(i2c_clk));
  clk_gate_root u_cg_pwm  (.clk(groot), .en(blk_en[5] || rst), .gclk(pwm_clk));
  clk_gate_root u_cg_dma  (.clk(groot), .en(blk_en[6] || rst), .gclk(dma_clk));

  // Register strobes: a bridge frozen by stop must not strobe an always-on
  // block every cycle, so all strobes are masked while stopped (pmu.sv).
  // A block whose clock is off by CLKEN reads as 0.
  assign r_req_m = r_req & {NS{!pmu_stop}};
  always_comb begin
    s_on     = '1;
    s_on[2]  = pmu_clken[0];                    // uart
    s_on[3]  = pmu_clken[1];                    // gpio
    s_on[5]  = pmu_clken[2];                    // spi
    s_on[7]  = pmu_clken[3];                    // accel
    s_on[9]  = pmu_clken[4];                    // i2c
    s_on[10] = pmu_clken[5];                    // pwm
    s_on[12] = pmu_clken[6] || dma_busy;        // dma
  end
  for (genvar i = 0; i < NS; i++) begin : g_rmask
    assign r_rdata[i*32 +: 32] = p_rdata[i*32 +: 32] & {32{s_on[i]}};
  end

  bootrom #(.INIT_FILE(BOOTROM_FILE)) u_rom (.clk(sclk), `SLV(0));
  sram    u_sram  (.clk(sclk), `SLV(1));
  sram #(.BYTES(8192), .PRELOAD(0)) u_spm (.clk(sclk), `SLV(13));
  uart    u_uart  (.clk(uart_clk), .rst, `SLV(2), .irq(irq_uart), .rx_i(uart_rx_i), .tx_o(uart_tx_o));
  gpio    u_gpio  (.clk(gpio_clk), .rst, `SLV(3), .irq(irq_gpio), .gpio_i, .gpio_o, .gpio_oe);
  timer   u_timer (.clk(aclk), .rst, `SLV(4), .mtip(irq_mtip), .msip(irq_msip), .mtime);
  spi     u_spi   (.clk(spi_clk), .rst, `SLV(5), .irq(irq_spi), .sck_o(spi_sck_o), .mosi_o(spi_mosi_o),
                   .miso_i(spi_miso_i), .cs_n_o(spi_cs_n_o));
  intc #(.NSRC(9)) u_intc (.clk(aclk), .rst, `SLV(6),
                   .src({irq_dma, irq_wdt, irq_pwm, irq_i2c, irq_acc, irq_spi, irq_gpio, irq_uart, 1'b0}),
                   .meip(irq_meip));
  mac_accel u_acc (.clk(acc_clk), .rst, `SLV(7), .irq(irq_acc));
  // v2.2: CLIC. MSI/MTI/MEI keep their standard ids (3/7/11; MEI is the old
  // PLIC-lite, so CLINT-mode software is unchanged), peripherals from id 16.
  clic #(.NINT(32)) u_clic (.clk(aclk), .rst, `SLV(14),
    .src({8'd0, irq_dma, irq_wdt, irq_pwm, irq_i2c, irq_acc, irq_spi, irq_gpio, irq_uart,
          4'd0, irq_meip, 3'd0, irq_mtip, 3'd0, irq_msip, 3'd0}),
    .irq_valid (clic_valid), .irq_id (clic_id), .irq_level (clic_level), .irq_shv (clic_shv),
    .ack (clic_ack), .ack_id (clic_ack_id));
  pmu     u_pmu   (.clk(aclk), .rst, `SLV(15), .core_sleep, .wake(core_wake),
                   .dbg_req(dbg_haltreq || m_arvalid[3] || m_awvalid[3] || m_wvalid[3]),
                   .dma_busy, .stop_o(pmu_stop), .deep_o(), .sleep_on_exit_o(pmu_soe),
                   .clken_o(pmu_clken));
  simctrl u_sim   (.clk(aclk), .rst, `SLV(8), .exit_valid(sim_exit_valid), .exit_code(sim_exit_code));
  i2c     u_i2c   (.clk(i2c_clk), .rst, `SLV(9), .irq(irq_i2c), .scl_i(i2c_scl_i), .sda_i(i2c_sda_i),
                   .scl_oe(i2c_scl_oe), .sda_oe(i2c_sda_oe));
  pwm     u_pwm   (.clk(pwm_clk), .rst, `SLV(10), .irq(irq_pwm), .pwm_o, .pwm_n_o);
  wdt     u_wdt   (.clk(aclk), .rst(por), .halt(dbg_halted), `SLV(11), .irq(irq_wdt), .rst_o(wdt_rst));
  dma     u_dma   (.clk(dma_clk), .rst, `SLV(12), .irq(irq_dma), .busy(dma_busy),
    .m_awvalid (m_awvalid[2]), .m_awready (m_awready[2]), .m_awaddr (m_awaddr[95:64]),
    .m_awlen   (m_awlen[23:16]), .m_awburst (m_awburst[5:4]),
    .m_wvalid  (m_wvalid[2]),  .m_wready  (m_wready[2]),  .m_wdata  (m_wdata[95:64]),
    .m_wstrb   (m_wstrb[11:8]), .m_wlast   (m_wlast[2]),
    .m_bvalid  (m_bvalid[2]),  .m_bready  (m_bready[2]),  .m_bresp  (m_bresp[5:4]),
    .m_arvalid (m_arvalid[2]), .m_arready (m_arready[2]), .m_araddr (m_araddr[95:64]),
    .m_arlen   (m_arlen[23:16]), .m_arburst (m_arburst[5:4]),
    .m_rvalid  (m_rvalid[2]),  .m_rready  (m_rready[2]),  .m_rdata  (m_rdata[95:64]),
    .m_rresp   (m_rresp[5:4]), .m_rlast   (m_rlast[2]));

`undef SLV

  // ------------------------------------------------------------ debug (v2)
  // JTAG TAP/DTM → DMI → Debug Module; both are reset by power-on only, so a
  // debugger survives ndmreset / watchdog resets of the rest of the SoC.
  logic        dmi_req, dmi_resp;
  logic [6:0]  dmi_addr;
  logic [31:0] dmi_wdata, dmi_rdata;
  logic [1:0]  dmi_op, dmi_resp_op;
  jtag_dtm u_dtm (
    .tck(jtag_tck), .tms(jtag_tms), .tdi(jtag_tdi), .tdo(jtag_tdo), .trst(~rst_ni),
    .clk(aclk), .rst(por),
    .dmi_req, .dmi_addr, .dmi_wdata, .dmi_op, .dmi_resp, .dmi_rdata, .dmi_resp_op
  );
  dm u_dm (
    .clk(aclk), .rst(por),
    .dmi_req, .dmi_addr, .dmi_wdata, .dmi_op, .dmi_resp, .dmi_rdata, .dmi_resp_op,
    .hart_rst  (rst),
    .haltreq   (dbg_haltreq), .resumereq (dbg_resumereq),
    .halted    (dbg_halted),  .resumeack (dbg_resumeack),
    .reg_req   (dbg_reg_req), .reg_we (dbg_reg_we), .reg_addr (dbg_reg_addr),
    .reg_wdata (dbg_reg_wdata), .reg_rdata (dbg_reg_rdata), .reg_err (dbg_reg_err),
    .ndmreset_o (ndmreset),
    .m_awvalid (m_awvalid[3]), .m_awready (m_awready[3]), .m_awaddr (m_awaddr[127:96]),
    .m_wvalid  (m_wvalid[3]),  .m_wready  (m_wready[3]),  .m_wdata  (m_wdata[127:96]),
    .m_wstrb   (m_wstrb[15:12]),
    .m_bvalid  (m_bvalid[3]),  .m_bready  (m_bready[3]),  .m_bresp  (m_bresp[7:6]),
    .m_arvalid (m_arvalid[3]), .m_arready (m_arready[3]), .m_araddr (m_araddr[127:96]),
    .m_rvalid  (m_rvalid[3]),  .m_rready  (m_rready[3]),  .m_rdata  (m_rdata[127:96]),
    .m_rresp   (m_rresp[7:6])
  );
  assign m_awlen[31:24]   = 8'd0;
  assign m_arlen[31:24]   = 8'd0;
  assign m_awburst[7:6]   = 2'b01;
  assign m_arburst[7:6]   = 2'b01;
  assign m_wlast[3]       = 1'b1;
endmodule
