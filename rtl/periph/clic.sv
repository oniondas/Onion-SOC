// =============================================================================
// clic.sv — Core-Local Interrupt Controller, v2.2 (subset of the RISC-V CLIC,
//           Smclic + Smclicshv, v0.9 draft; not ratified)
// -----------------------------------------------------------------------------
// The RISC-V counterpart of a Cortex-M NVIC: every interrupt has its own
// level/priority, enable, trigger type and a "hardware vectored" bit. This
// block holds those per-interrupt registers and picks the best pending
// interrupt each cycle; the core (csr.sv) compares its level against the
// current interrupt level and threshold, takes the trap, and does the
// vector-table fetch (core.sv).
//
// Interrupt IDs (NINT = 32): 3 MSI, 7 MTI, 11 MEI (the old PLIC-lite output,
// kept so CLINT-mode software keeps working), 16 UART, 17 GPIO, 18 SPI,
// 19 accelerator, 20 I2C, 21 PWM, 22 watchdog, 23 DMA. The others have no
// source and act as software interrupts when set to edge-triggered (software
// writes clicintip = 1).
//
// Register map (8 KB window, CLIC layout):
//   0x0000 cliccfg   [3:0] mnlbits (WARL 0..8): how many of the 8 clicintctl
//                    bits are level; the rest are priority.  nmbits = 0 (M only)
//   0x0004 clicinfo  RO: [12:0] NINT, [20:13] version (0x09), [24:21] CTLBITS
//   0x1000 + 4·i     byte 0 clicintip[i]   [0] pending
//                    byte 1 clicintie[i]   [0] enable
//                    byte 2 clicintattr[i] [0] shv, [2:1] trig, [7:6] mode (= 11, RO)
//                    byte 3 clicintctl[i]  [7:5] implemented, [4:0] read as 1
//   trig: [1] edge (1) / level (0), [2] active low/falling (1) / high/rising (0)
//
// Pending:
//   level-triggered: ip = src XOR polarity, re-sampled every cycle; writes ignored
//   edge-triggered : set on the selected edge of src (src sampled once into
//                    src_q, edge = src & ~src_q), set or cleared by software
//                    writes, cleared by the core's ack (hardware-vectored entry,
//                    or an mnxti that claims it)
//
// Arbitration (registered, one cycle):
//   key[i] = {ip & ie, ctl[7:5], i}; the largest key wins. Comparing ctl first
//   compares level and then priority (level is the top mnlbits of ctl), and
//   the id breaks ties (higher id wins, as the spec says). A 5-level binary
//   tree of 9-bit compares, then a register, so it never sits on a core path.
//   Level of the winner: the top mnlbits of {ctl[7:5], 5'b11111}, the bits
//   below filled with ones; mnlbits = 0 gives level 255 for everyone.
// Ack: the core acks the id it just took (shv) or claimed (mnxti). The edge
//   pending bit clears at the end of that cycle, but the registered winner is
//   one cycle old, so `out_valid` is masked for one cycle after any ack: the
//   core never sees the interrupt it has just acknowledged a second time.
// =============================================================================
module clic #(
  parameter int NINT = 32
) (
  input  logic            clk,
  input  logic            rst,
  input  logic            reg_req,
  input  logic            reg_we,
  input  logic [31:0]     reg_addr,
  input  logic [31:0]     reg_wdata,
  input  logic [3:0]      reg_wstrb,
  output logic [31:0]     reg_rdata,
  input  logic [NINT-1:0] src,
  // to / from the core
  output logic            irq_valid,
  output logic [4:0]      irq_id,
  output logic [7:0]      irq_level,
  output logic            irq_shv,
  input  logic            ack,
  input  logic [4:0]      ack_id
);
  logic [NINT-1:0] ip_q, ie_q, shv_q, edge_q, neg_q, src_q;
  logic [2:0]      ctl_q [NINT];
  logic [3:0]      nlbits_q;

  logic wr, rd, is_int;
  logic [4:0] idx;
  assign wr     = reg_req && reg_we;
  assign rd     = reg_req && !reg_we;
  assign is_int = reg_addr[12] && reg_addr[11:7] == 5'd0;   // 0x1000..0x107F
  assign idx    = reg_addr[6:2];

  // ------------------------------------------------------------ registers
  always_ff @(posedge clk) begin
    if (rst) begin
      ip_q     <= '0;
      ie_q     <= '0;
      shv_q    <= '0;
      edge_q   <= '0;
      neg_q    <= '0;
      src_q    <= '0;
      nlbits_q <= 4'd0;
      for (int i = 0; i < NINT; i++) ctl_q[i] <= 3'd0;
    end else begin
      src_q <= src;
      for (int i = 0; i < NINT; i++) begin
        if (!edge_q[i]) begin
          ip_q[i] <= src[i] ^ neg_q[i];
        end else begin
          if (neg_q[i] ? (!src[i] && src_q[i]) : (src[i] && !src_q[i])) ip_q[i] <= 1'b1;
          if (ack && ack_id == 5'(i)) ip_q[i] <= 1'b0;
          if (wr && is_int && idx == 5'(i) && reg_wstrb[0]) ip_q[i] <= reg_wdata[0];
        end
      end
      if (wr && is_int) begin
        if (reg_wstrb[1]) ie_q[idx] <= reg_wdata[8];
        if (reg_wstrb[2]) begin
          shv_q[idx]  <= reg_wdata[16];
          edge_q[idx] <= reg_wdata[17];
          neg_q[idx]  <= reg_wdata[18];
        end
        if (reg_wstrb[3]) ctl_q[idx] <= reg_wdata[31:29];
      end
      if (wr && reg_addr[12:2] == 11'd0 && reg_wstrb[0])
        nlbits_q <= (reg_wdata[3:0] > 4'd8) ? 4'd8 : reg_wdata[3:0];
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      if (is_int)
        reg_rdata <= {ctl_q[idx], 5'b11111, 2'b11, 3'b000, neg_q[idx], edge_q[idx], shv_q[idx],
                      7'd0, ie_q[idx], 7'd0, ip_q[idx]};
      else if (reg_addr[12:2] == 11'd0)
        reg_rdata <= {28'd0, nlbits_q};
      else if (reg_addr[12:2] == 11'd1)
        reg_rdata <= {7'd0, 4'd3, 8'h09, 13'(NINT)};
      else
        reg_rdata <= 32'd0;
    end
  end

  // ------------------------------------------------------------ arbitration
  // key = {valid, ctl[2:0], id[4:0]}; tree of max() over 32 leaves
  logic [8:0] lvl0 [32];
  for (genvar i = 0; i < 32; i++) begin : g_leaf
    if (i < NINT) begin : g_v
      assign lvl0[i] = {ip_q[i] & ie_q[i], ctl_q[i], 5'(i)};
    end else begin : g_z
      assign lvl0[i] = 9'd0;
    end
  end
  logic [8:0] lvl1 [16], lvl2 [8], lvl3 [4], lvl4 [2], best;
  for (genvar i = 0; i < 16; i++) begin : g_l1
    assign lvl1[i] = (lvl0[2*i] > lvl0[2*i+1]) ? lvl0[2*i] : lvl0[2*i+1];
  end
  for (genvar i = 0; i < 8; i++) begin : g_l2
    assign lvl2[i] = (lvl1[2*i] > lvl1[2*i+1]) ? lvl1[2*i] : lvl1[2*i+1];
  end
  for (genvar i = 0; i < 4; i++) begin : g_l3
    assign lvl3[i] = (lvl2[2*i] > lvl2[2*i+1]) ? lvl2[2*i] : lvl2[2*i+1];
  end
  for (genvar i = 0; i < 2; i++) begin : g_l4
    assign lvl4[i] = (lvl3[2*i] > lvl3[2*i+1]) ? lvl3[2*i] : lvl3[2*i+1];
  end
  assign best = (lvl4[0] > lvl4[1]) ? lvl4[0] : lvl4[1];

  logic       win_v_q, win_shv_q, ack_q;
  logic [4:0] win_id_q;
  logic [2:0] win_ctl_q;
  always_ff @(posedge clk) begin
    if (rst) begin
      win_v_q <= 1'b0;
      ack_q   <= 1'b0;
    end else begin
      win_v_q <= best[8];
      ack_q   <= ack;
    end
    win_ctl_q <= best[7:5];
    win_id_q  <= best[4:0];
    win_shv_q <= shv_q[best[4:0]];
  end

  logic [7:0] ctl8, lmask;
  assign ctl8  = {win_ctl_q, 5'b11111};
  assign lmask = ~(8'hFF >> nlbits_q);        // top nlbits ones
  assign irq_valid = win_v_q && !ack_q;
  assign irq_id    = win_id_q;
  assign irq_level = (ctl8 & lmask) | ~lmask;
  assign irq_shv   = win_shv_q;

  logic unused;
  assign unused = ^{reg_addr[31:13], reg_addr[1:0], reg_wdata[28:19], reg_wdata[15:9], reg_wdata[7:4]};
endmodule
