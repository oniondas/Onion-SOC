// =============================================================================
// i2c.sv — I²C master controller, v2 (golden model: model/i2c_model.py)
// -----------------------------------------------------------------------------
// Open-drain: the block never drives a line high. scl_oe/sda_oe = 1 pull the
// line low; 0 releases it to the external pull-up. scl_i/sda_i are the actual
// wired-AND line levels (pad inputs), synchronised with sync2.
//
// Byte-command interface (software writes TXDATA, then CMD):
//   CMD.STA  (repeated) START first      CMD.WR  send TXDATA, read ACK → RXACK
//   CMD.STO  STOP afterwards             CMD.RD  receive into RXDATA, then send
//   CMD.NACK ACK bit sent after RD (1 = NACK, i.e. "last byte")
// so a 24C02 random read is 6 commands, and the CPU only acts once per byte.
//
// Timing: every bus action is 4 phases of (PRESCALE+1) clocks:
//            ph0      ph1      ph2      ph3
//   bit      SCL lo   SCL hi   SCL hi   SCL lo     SDA changes only in ph0
//   START    SDA hi   SCL hi   SDA lo   SCL lo     (works as repeated START too)
//   STOP     SCL lo   SCL hi   SDA hi   (bus free)
// SDA is sampled at the end of ph1 (middle of SCL high).
// Clock stretching: in ph1 the phase counter is held at PRESCALE until the
// synchronised SCL reads high, so a target holding SCL low simply delays the
// high phase, and the high phase always lasts a full quarter after the line
// actually rose. The registered SCL output (1 clock) and sync2 (2 clocks)
// add 3 clocks per SCL period, therefore
//   f_SCL = f_clk / (4 (PRESCALE+1) + 3)      (plus any bus rise time)
//   100 MHz: PRESCALE 249 → 99.7 kHz,  PRESCALE 61 → 398.4 kHz (fast mode)
//
// Arbitration (multi-master): whenever this master releases SDA to send a 1
// (address/data bits, START ph1, STOP ph2) and reads 0 back, another master
// owns the bus: release both lines at once, set STATUS.AL, end the command.
//
// Registers (word offsets):
//   0x00 PRESCALE [15:0]          0x04 CTRL [0] EN [1] IRQ_EN
//   0x08 TXDATA   [7:0]           0x0C CMD  [0] STA [1] WR [2] RD [3] STO [4] NACK
//   0x10 STATUS   [0] BUSY [1] RXACK [2] AL (W1C) [3] DONE (W1C) [4] BUS_BUSY
//   0x14 RXDATA   [7:0]
// irq = IRQ_EN && (DONE || AL)
// =============================================================================
module i2c (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        irq,
  input  logic        scl_i,
  input  logic        sda_i,
  output logic        scl_oe,
  output logic        sda_oe
);
  typedef enum logic [1:0] {S_IDLE, S_START, S_BIT, S_STOP} state_e;
  state_e      state;
  logic [15:0] pre_q, cnt_q;
  logic [1:0]  ctrl_q, ph_q;
  logic [7:0]  tx_q, rx_q, sh_q;
  logic [3:0]  bit_q;                     // 0..8 within a byte, 8 = ACK bit
  logic        c_wr, c_rd, c_sto, c_nack; // latched command
  logic        busy_q, rxack_q, al_q, done_q, bbusy_q;
  logic        scl_q, sda_q;              // 1 = released (high), 0 = pulled low
  logic        scl_s, sda_s, scl_p, sda_p;

  sync2 #(.W(2)) u_sync (.clk, .rst, .d({scl_i, sda_i}), .q({scl_s, sda_s}));

  logic [2:0] off;
  logic wr, rd, cmd_go;
  assign off    = reg_addr[4:2];
  assign wr     = reg_req && reg_we;
  assign rd     = reg_req && !reg_we;
  assign cmd_go = wr && off == 3'd3 && !busy_q && ctrl_q[0];

  // the bit this master puts on SDA during the current byte bit
  logic out_bit, drive_bit;   // drive_bit = this bit is an "arbitrated" 1 we send
  always_comb begin
    if (bit_q == 4'd8) out_bit = c_rd ? c_nack : 1'b1;   // ACK: ours after RD, target's after WR
    else               out_bit = c_wr ? sh_q[7] : 1'b1;   // data: ours on WR, target's on RD
    drive_bit = c_wr && bit_q != 4'd8;
  end

  logic tick, hold, arb_lost, cmd_end;
  assign tick = cnt_q == 16'd0;
  assign hold = ph_q == 2'd1 && !scl_s;           // clock stretching / slow rise
  // we released SDA to send a 1 but the bus reads 0: another master won
  assign arb_lost = state != S_IDLE && tick && !hold &&
                    ((state == S_START && ph_q == 2'd1 && !sda_s) ||
                     (state == S_STOP  && ph_q == 2'd2 && !sda_s) ||
                     (state == S_BIT   && ph_q == 2'd1 && drive_bit && out_bit && !sda_s));
  // last phase of the last bus action of the command
  assign cmd_end = state != S_IDLE && tick && ph_q == 2'd3 &&
                   ((state == S_START && !(c_wr | c_rd | c_sto)) ||
                    (state == S_BIT && bit_q == 4'd8 && !c_sto) || state == S_STOP);

  always_ff @(posedge clk) begin
    if (rst || !ctrl_q[0]) begin
      state   <= S_IDLE;
      ph_q    <= 2'd0;
      cnt_q   <= 16'd0;
      busy_q  <= 1'b0;
      scl_q   <= 1'b1;
      sda_q   <= 1'b1;
      bit_q   <= 4'd0;
      sh_q    <= 8'd0;
      rxack_q <= 1'b0;
      {c_wr, c_rd, c_sto, c_nack} <= 4'b0;
    end else if (cmd_go) begin
      // RD is ignored when WR is also set
      {c_nack, c_sto, c_rd, c_wr} <= {reg_wdata[4:3], reg_wdata[2] & !reg_wdata[1], reg_wdata[1]};
      busy_q <= reg_wdata[3:0] != 4'd0;
      sh_q   <= tx_q;
      bit_q  <= 4'd0;
      ph_q   <= 2'd0;
      cnt_q  <= pre_q;
      state  <= reg_wdata[0]                  ? S_START :
                (reg_wdata[1] | reg_wdata[2]) ? S_BIT   :
                reg_wdata[3]                  ? S_STOP  : S_IDLE;
    end else if (state != S_IDLE) begin
      // ---------------- line levels for the current phase (registered: one
      // clock after the phase starts, the same for every phase)
      unique case (state)
        S_START: begin
          sda_q <= ph_q < 2'd2;
          scl_q <= (ph_q == 2'd0) ? scl_q : ph_q != 2'd3;
        end
        S_BIT: begin
          sda_q <= out_bit;
          scl_q <= ph_q == 2'd1 || ph_q == 2'd2;
        end
        S_STOP: begin
          sda_q <= ph_q >= 2'd2;
          scl_q <= ph_q != 2'd0;
        end
        default: ;
      endcase
      // ---------------- phase timing
      if (hold) begin
        cnt_q <= pre_q;
      end else if (!tick) begin
        cnt_q <= cnt_q - 16'd1;
      end else if (arb_lost) begin
        state  <= S_IDLE;
        busy_q <= 1'b0;
        scl_q  <= 1'b1;
        sda_q  <= 1'b1;
      end else begin
        cnt_q <= pre_q;
        ph_q  <= ph_q + 2'd1;
        if (state == S_BIT && ph_q == 2'd1) begin
          if (bit_q == 4'd8) begin
            if (c_wr) rxack_q <= sda_s;
          end else if (c_rd) begin
            sh_q <= {sh_q[6:0], sda_s};          // RD: shift in at mid-high
          end
        end
        if (ph_q == 2'd3) begin
          unique case (state)
            S_START: state <= (c_wr | c_rd) ? S_BIT : c_sto ? S_STOP : S_IDLE;
            S_BIT: begin
              if (c_wr && bit_q != 4'd8) sh_q <= {sh_q[6:0], 1'b0};  // WR: next bit, SCL low
              bit_q <= bit_q + 4'd1;
              if (bit_q == 4'd8) begin
                bit_q <= 4'd0;
                state <= c_sto ? S_STOP : S_IDLE;
              end
            end
            default: state <= S_IDLE;            // end of STOP
          endcase
          if (cmd_end) busy_q <= 1'b0;
        end
      end
    end
  end

  // ---------------- status flags, registers, bus-busy monitor
  always_ff @(posedge clk) begin
    if (rst) begin
      pre_q   <= 16'd249;
      ctrl_q  <= 2'd0;
      tx_q    <= 8'd0;
      rx_q    <= 8'd0;
      done_q  <= 1'b0;
      al_q    <= 1'b0;
      bbusy_q <= 1'b0;
      scl_p   <= 1'b1;
      sda_p   <= 1'b1;
    end else begin
      scl_p  <= scl_s;
      sda_p  <= sda_s;
      if (wr && off == 3'd0 && !busy_q) pre_q  <= reg_wdata[15:0];
      if (wr && off == 3'd1)            ctrl_q <= reg_wdata[1:0];
      if (wr && off == 3'd2)            tx_q   <= reg_wdata[7:0];
      if (wr && off == 3'd4) begin
        if (reg_wdata[2]) al_q   <= 1'b0;
        if (reg_wdata[3]) done_q <= 1'b0;
      end
      if (cmd_go) done_q <= 1'b0;
      if (arb_lost) al_q <= 1'b1;
      if (cmd_end) begin
        done_q <= 1'b1;
        if (c_rd) rx_q <= sh_q;
      end
      // START/STOP seen on the (synchronised) bus, by anyone
      if (scl_s && scl_p && sda_p && !sda_s) bbusy_q <= 1'b1;
      if (scl_s && scl_p && !sda_p && sda_s) bbusy_q <= 1'b0;
      if (!ctrl_q[0]) bbusy_q <= 1'b0;
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        3'd0:    reg_rdata <= {16'b0, pre_q};
        3'd1:    reg_rdata <= {30'b0, ctrl_q};
        3'd2:    reg_rdata <= {24'b0, tx_q};
        3'd4:    reg_rdata <= {27'b0, bbusy_q, done_q, al_q, rxack_q, busy_q};
        3'd5:    reg_rdata <= {24'b0, rx_q};
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign scl_oe = !scl_q;
  assign sda_oe = !sda_q;
  assign irq    = ctrl_q[1] && (done_q || al_q);

  logic unused;
  assign unused = ^{reg_addr[31:5], reg_addr[1:0], reg_wstrb};
endmodule
