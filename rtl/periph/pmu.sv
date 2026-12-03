// =============================================================================
// pmu.sv — power management unit, v2.2: sleep, stop, sleep-on-exit, clock enables
// -----------------------------------------------------------------------------
// Three low-power states, modelled on Cortex-M SLEEP / SLEEPDEEP:
//
//   sleep  WFI. The core stops its own clock (core.sv, sleep_q). The bus,
//          memories and every peripheral keep running. Wakes on any enabled
//          interrupt (irq_wake ignores mstatus.MIE), or a debug halt request.
//   stop   WFI with CTRL.DEEP = 1. Once the core is asleep, this unit also stops
//          the clock of the "stop domain": core, caches, crossbar, bus bridges,
//          ROM/SRAM/scratchpad, accelerator, SPI, I2C, PWM, DMA. The always-on
//          domain (timer, CLIC, interrupt controller, GPIO, UART, watchdog,
//          debug, this unit) keeps the free-running clock, so its interrupts
//          can wake the chip. Same clock, so there is no clock-domain crossing.
//   sleep-on-exit  CTRL.SLEEPONEXIT = 1: an MRET that returns to the base level
//          (CLINT mode: any MRET; CLIC mode: one that restores mil = 0) puts
//          the core straight back to sleep instead of running the code at
//          mepc, so an interrupt-driven program never runs its idle loop.
//
// Stop entry and exit (one flop, stop_q):
//   enter when  DEEP & core asleep & no wake-up pending & no debug request
//               & no system-bus access from the debugger & DMA idle
//   leave when  a wake-up is pending, or the debugger wants the bus or the hart
// The DMA rule: a transfer in progress holds stop off (the core still sleeps;
// STATUS.HELDOFF records it) and stop starts when the DMA finishes. The other
// choice, freezing the DMA, would make "start a transfer, stop until its
// done-interrupt" hang, because a frozen DMA never raises that interrupt.
//
// Why freezing the rest of the bus at any moment is safe: everything that
// takes part in a bus transaction (masters, crossbar, bridges, memories) is in
// the stop domain and stops on the same edge. The only signals that cross into
// the always-on domain are the bridges' register strobes (reg_req). soc_top
// masks them with stop_q, so a strobe that is frozen high is seen once, on
// the first edge after wake-up, not on every cycle of the stop.
//
// Clock enables (CLKEN, the "RCC" register of every MCU): one bit per block.
// A gated block keeps its state. Its register reads return 0 and writes are
// ignored while it's off. The DMA's gate stays open while it is busy (a master
// frozen in the middle of a handshake would break the bus protocol).
//
// Register map (0x2000_A000):
//   0x00 CTRL      [0] DEEP  [1] SLEEPONEXIT
//   0x04 CLKEN     [0] UART [1] GPIO [2] SPI [3] ACC [4] I2C [5] PWM [6] DMA (reset: all on)
//   0x08 STATUS    RO [0] LASTSTOP: the last sleep reached stop
//                     [1] HELDOFF : the DMA held stop off during the last sleep
//   0x0C SLEEPCYC  cycles the core spent asleep (sleep or stop); write sets it
//   0x10 STOPCYC   cycles the stop domain's clock was off; write sets it
//   0x14 WAKES     number of wake-ups (asleep → awake); write sets it
// =============================================================================
module pmu (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  // status of the rest of the chip
  input  logic        core_sleep,   // core.sleep_o: the hart is asleep (WFI or sleep-on-exit)
  input  logic        wake,         // core.wake_o: an enabled interrupt is pending
  input  logic        dbg_req,      // debug halt request or debugger bus access
  input  logic        dma_busy,
  // control
  output logic        stop_o,       // stop domain clock is off
  output logic        deep_o,
  output logic        sleep_on_exit_o,
  output logic [6:0]  clken_o
);
  logic        deep_q, soe_q, stop_q, last_stop_q, heldoff_q, sleep_d;
  logic [6:0]  clken_q;
  logic [31:0] sleep_cyc, stop_cyc, wakes;

  logic wr, rd;
  logic [2:0] off;
  assign wr  = reg_req && reg_we;
  assign rd  = reg_req && !reg_we;
  assign off = reg_addr[4:2];

  always_ff @(posedge clk) begin
    if (rst) begin
      deep_q      <= 1'b0;
      soe_q       <= 1'b0;
      clken_q     <= 7'h7F;
      stop_q      <= 1'b0;
      last_stop_q <= 1'b0;
      heldoff_q   <= 1'b0;
      sleep_d     <= 1'b0;
      sleep_cyc   <= 32'd0;
      stop_cyc    <= 32'd0;
      wakes       <= 32'd0;
    end else begin
      // stop state machine
      if (stop_q) stop_q <= !(wake || dbg_req);
      else        stop_q <= deep_q && core_sleep && !wake && !dbg_req && !dma_busy;

      sleep_d <= core_sleep;
      if (core_sleep && !sleep_d) begin           // a new sleep starts
        last_stop_q <= 1'b0;
        heldoff_q   <= 1'b0;
      end else begin
        if (stop_q) last_stop_q <= 1'b1;
        if (deep_q && core_sleep && !stop_q && dma_busy) heldoff_q <= 1'b1;
      end

      if (core_sleep)              sleep_cyc <= sleep_cyc + 32'd1;
      if (stop_q)                  stop_cyc  <= stop_cyc + 32'd1;
      if (sleep_d && !core_sleep)  wakes     <= wakes + 32'd1;

      if (wr && reg_wstrb[0]) begin
        unique case (off)
          3'd0: begin deep_q <= reg_wdata[0]; soe_q <= reg_wdata[1]; end
          3'd1: clken_q   <= reg_wdata[6:0];
          3'd3: sleep_cyc <= reg_wdata;
          3'd4: stop_cyc  <= reg_wdata;
          3'd5: wakes     <= reg_wdata;
          default: ;
        endcase
      end
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        3'd0:    reg_rdata <= {30'd0, soe_q, deep_q};
        3'd1:    reg_rdata <= {25'd0, clken_q};
        3'd2:    reg_rdata <= {30'd0, heldoff_q, last_stop_q};
        3'd3:    reg_rdata <= sleep_cyc;
        3'd4:    reg_rdata <= stop_cyc;
        3'd5:    reg_rdata <= wakes;
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign stop_o          = stop_q;
  assign deep_o          = deep_q;
  assign sleep_on_exit_o = soe_q;
  assign clken_o         = clken_q;

  logic unused;
  assign unused = ^{reg_addr[31:5], reg_addr[1:0], reg_wstrb[3:1]};
endmodule
