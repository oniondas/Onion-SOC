// =============================================================================
// pwm.sv — 4-channel PWM timer with complementary outputs and dead time, v2
// (golden model: model/pwm_model.py, cycle-exact; read it for the maths)
// -----------------------------------------------------------------------------
// Counter, one step per prescaler tick (every PRESC+1 clocks):
//   edge-aligned   0..TOP, 0..           period TOP+1 ticks, duty CMP/(TOP+1)
//   center-aligned 0..TOP..1, 0..        period 2·TOP ticks,  duty CMP/TOP
// Center-aligned PWM puts every channel's pulse symmetrically around the same
// instant (count 0), which halves the ripple-frequency harmonics seen by a
// motor and gives an ADC a quiet sampling point.
// TOP and CMP are double-buffered: writes land in a buffer that is copied to
// the active register at the PERIOD event (count returns to 0), so changing
// the duty mid-period never makes a runt or a double pulse.
// Dead time (COMP_EN): on every change of the reference both pins go inactive
// for DEADTIME clocks before the new side turns on → no shoot-through in a
// half-bridge. POL inverts both pins of a channel.
//
// Registers:
//   0x00 CTRL    [0] EN [1] CENTER [2] IRQ_EN
//   0x04 PRESC   [15:0]
//   0x08 TOP     [15:0] buffered (reset 0xFFFF)
//   0x0C COUNT   [15:0] (write loads the counter)
//   0x10 STATUS  [0] PERIOD flag (W1C) [1] counting up
//   0x14 DEADTIME[7:0] clocks
//   0x18 CHCTRL  4 bits per channel: [0] EN [1] POL [2] COMP_EN
//   0x20..0x2C CMP0..3 [15:0] buffered
// irq = IRQ_EN && PERIOD
// =============================================================================
module pwm #(
  parameter int NCH = 4
) (
  input  logic           clk,
  input  logic           rst,
  input  logic           reg_req,
  input  logic           reg_we,
  input  logic [31:0]    reg_addr,
  input  logic [31:0]    reg_wdata,
  input  logic [3:0]     reg_wstrb,
  output logic [31:0]    reg_rdata,
  output logic           irq,
  output logic [NCH-1:0] pwm_o,
  output logic [NCH-1:0] pwm_n_o
);
  logic [2:0]  ctrl_q;
  logic [15:0] presc_q, pcnt_q, top_buf, top_sh, cnt_q;
  logic [15:0] cmp_buf [NCH], cmp_sh [NCH];
  logic [15:0] chctrl_q;
  logic [7:0]  dt_q;
  logic        up_q, flag_q;

  logic [5:0] off;
  logic wr, rd;
  assign off = reg_addr[5:0];
  assign wr  = reg_req && reg_we;
  assign rd  = reg_req && !reg_we;

  logic en, center, tick, event_p;
  assign en     = ctrl_q[0];
  assign center = ctrl_q[1];
  assign tick   = en && pcnt_q >= presc_q;

  // ---------------- counter
  logic [15:0] cnt_n;
  logic        up_n;
  always_comb begin
    cnt_n   = cnt_q;
    up_n    = up_q;
    event_p = 1'b0;
    if (!en) begin
      cnt_n = 16'd0;
      up_n  = 1'b1;
    end else if (tick) begin
      if (!center) begin
        if (cnt_q >= top_sh) begin cnt_n = 16'd0; event_p = 1'b1; end
        else                        cnt_n = cnt_q + 16'd1;
      end else if (up_q) begin
        if (cnt_q >= top_sh) begin
          up_n  = 1'b0;
          cnt_n = (cnt_q != 16'd0) ? cnt_q - 16'd1 : 16'd0;
        end else cnt_n = cnt_q + 16'd1;
      end else begin
        if (cnt_q <= 16'd1) begin cnt_n = 16'd0; up_n = 1'b1; event_p = 1'b1; end
        else                        cnt_n = cnt_q - 16'd1;
      end
    end
  end

  logic load;
  assign load = !en || event_p;

  always_ff @(posedge clk) begin
    if (rst) begin
      ctrl_q   <= 3'd0;
      presc_q  <= 16'd0;
      top_buf  <= 16'hFFFF;
      top_sh   <= 16'hFFFF;
      pcnt_q   <= 16'd0;
      cnt_q    <= 16'd0;
      up_q     <= 1'b1;
      flag_q   <= 1'b0;
      dt_q     <= 8'd0;
      chctrl_q <= 16'd0;
      for (int i = 0; i < NCH; i++) begin
        cmp_buf[i] <= 16'd0;
        cmp_sh[i]  <= 16'd0;
      end
    end else begin
      pcnt_q <= (!en || tick) ? 16'd0 : pcnt_q + 16'd1;
      cnt_q  <= cnt_n;
      up_q   <= up_n;
      if (load) begin
        top_sh <= top_buf;
        for (int i = 0; i < NCH; i++) cmp_sh[i] <= cmp_buf[i];
      end
      if (event_p) flag_q <= 1'b1;
      if (wr) begin
        unique casez (off)
          6'h00: ctrl_q   <= reg_wdata[2:0];
          6'h04: presc_q  <= reg_wdata[15:0];
          6'h08: top_buf  <= reg_wdata[15:0];
          6'h0C: cnt_q    <= reg_wdata[15:0];
          6'h10: if (reg_wdata[0] && !event_p) flag_q <= 1'b0;
          6'h14: dt_q     <= reg_wdata[7:0];
          6'h18: chctrl_q <= reg_wdata[15:0];
          6'b10_????: if (32'(off[3:2]) < NCH) cmp_buf[off[3:2]] <= reg_wdata[15:0];
          default: ;
        endcase
      end
    end
  end

  // ---------------- channels: compare, dead time, polarity
  logic [NCH-1:0] oh_q, ol_q;
  for (genvar i = 0; i < NCH; i++) begin : g_ch
    logic       ch_en, pol, comp, hit, raw, r_q;
    logic [7:0] dtc_q;
    assign ch_en = chctrl_q[4*i];
    assign pol   = chctrl_q[4*i+1];
    assign comp  = chctrl_q[4*i+2];
    assign hit   = up_q ? (cnt_q < cmp_sh[i]) : (cmp_sh[i] != 16'd0 && cnt_q <= cmp_sh[i]);
    assign raw   = en && ch_en && hit;

    always_ff @(posedge clk) begin
      if (rst || !ch_en) begin
        r_q <= 1'b0; dtc_q <= 8'd0; oh_q[i] <= 1'b0; ol_q[i] <= 1'b0;
      end else if (!comp) begin
        r_q <= raw; dtc_q <= 8'd0; oh_q[i] <= raw; ol_q[i] <= 1'b0;
      end else if (raw != r_q) begin
        r_q <= raw;
        if (dt_q == 8'd0) begin
          dtc_q <= 8'd0; oh_q[i] <= raw; ol_q[i] <= !raw;
        end else begin
          dtc_q <= dt_q; oh_q[i] <= 1'b0; ol_q[i] <= 1'b0;
        end
      end else if (dtc_q != 8'd0) begin
        dtc_q <= dtc_q - 8'd1;
        if (dtc_q == 8'd1) begin oh_q[i] <= r_q; ol_q[i] <= !r_q; end
      end else begin
        oh_q[i] <= r_q; ol_q[i] <= !r_q;
      end
    end
    assign pwm_o[i]   = oh_q[i] ^ pol;
    assign pwm_n_o[i] = ol_q[i] ^ pol;
  end

  // ---------------- read-back
  always_ff @(posedge clk) begin
    if (rd) begin
      unique casez (off)
        6'h00:      reg_rdata <= {29'b0, ctrl_q};
        6'h04:      reg_rdata <= {16'b0, presc_q};
        6'h08:      reg_rdata <= {16'b0, top_buf};
        6'h0C:      reg_rdata <= {16'b0, cnt_q};
        6'h10:      reg_rdata <= {30'b0, up_q, flag_q};
        6'h14:      reg_rdata <= {24'b0, dt_q};
        6'h18:      reg_rdata <= {16'b0, chctrl_q};
        6'b10_????: reg_rdata <= (32'(off[3:2]) < NCH) ? {16'b0, cmp_buf[off[3:2]]} : 32'd0;
        default:    reg_rdata <= 32'd0;
      endcase
    end
  end

  assign irq = ctrl_q[2] && flag_q;

  logic unused;
  assign unused = ^{reg_addr[31:6], reg_wdata[31:16], reg_wstrb, off[1:0]};
endmodule
