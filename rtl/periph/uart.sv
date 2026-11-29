// =============================================================================
// uart.sv — 8N1 UART with 16-byte TX and RX FIFOs
// -----------------------------------------------------------------------------
// Baud generation: one bit lasts D = BAUDDIV+1 clocks.  BAUDDIV = f_clk/baud − 1
//   100 MHz / 115200 = 868.06 → BAUDDIV = 867, error = 0.007 % (≪ 2 % budget
//   for 8N1, which tolerates ≈ ±5 % cumulative over 10 bits split between ends).
// RX: input passes a 2-FF synchroniser. A falling edge starts a frame; the
//   start bit is re-checked at its middle (D/2) to reject glitches, then every
//   data bit is sampled at its centre (D clocks apart), giving ±D/2 margin.
// TX: 10-bit shift {stop=1, data[7:0], start=0}, LSB first.
// =============================================================================
module uart (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        irq,
  input  logic        rx_i,
  output logic        tx_o
);
  // ---------------- registers
  logic [3:0]  ctrl_q;        // [0] tx_en [1] rx_en [2] rx_irq_en [3] tx_empty_irq_en
  logic [15:0] div_q;
  logic        overrun_q;

  logic        txf_push, txf_pop, txf_empty, txf_full;
  logic [7:0]  txf_rdata;
  logic        rxf_push, rxf_pop, rxf_empty, rxf_full;
  logic [7:0]  rxf_rdata, rx_byte;
  logic [4:0]  txf_cnt, rxf_cnt;

  fifo #(.W(8), .DEPTH(16)) u_txf (.clk, .rst, .push(txf_push), .wdata(reg_wdata[7:0]),
    .pop(txf_pop), .rdata(txf_rdata), .empty(txf_empty), .full(txf_full), .count(txf_cnt));
  fifo #(.W(8), .DEPTH(16)) u_rxf (.clk, .rst, .push(rxf_push), .wdata(rx_byte),
    .pop(rxf_pop), .rdata(rxf_rdata), .empty(rxf_empty), .full(rxf_full), .count(rxf_cnt));

  logic [3:0] off;
  assign off = reg_addr[5:2];
  logic wr, rd;
  assign wr = reg_req && reg_we;
  assign rd = reg_req && !reg_we;

  assign txf_push = wr && off == 4'd0 && reg_wstrb[0];
  assign rxf_pop  = rd && off == 4'd1;

  // ---------------- TX engine
  logic [9:0]  tx_sh;
  logic [3:0]  tx_bits;       // bits remaining
  logic [15:0] tx_cnt;
  logic        tx_busy;
  assign tx_busy = (tx_bits != 4'd0);
  assign txf_pop = !tx_busy && !txf_empty && ctrl_q[0];

  always_ff @(posedge clk) begin
    if (rst) begin
      tx_sh   <= 10'h3FF;
      tx_bits <= 4'd0;
      tx_cnt  <= 16'd0;
    end else if (txf_pop) begin
      tx_sh   <= {1'b1, txf_rdata, 1'b0};
      tx_bits <= 4'd10;
      tx_cnt  <= div_q;
    end else if (tx_busy) begin
      if (tx_cnt == 16'd0) begin
        tx_sh   <= {1'b1, tx_sh[9:1]};
        tx_bits <= tx_bits - 4'd1;
        tx_cnt  <= div_q;
      end else begin
        tx_cnt <= tx_cnt - 16'd1;
      end
    end
  end
  assign tx_o = tx_busy ? tx_sh[0] : 1'b1;

  // ---------------- RX engine
  logic rx_s, rx_prev;
  sync2 #(.W(1), .RESET(1'b1)) u_sync (.clk, .rst, .d(rx_i), .q(rx_s));

  typedef enum logic [1:0] { R_IDLE, R_START, R_DATA, R_STOP } rstate_e;
  rstate_e     rst_q;
  logic [15:0] rx_cnt;
  logic [2:0]  rx_idx;
  logic [7:0]  rx_sh;

  always_ff @(posedge clk) begin
    if (rst) begin
      rst_q   <= R_IDLE;
      rx_prev <= 1'b1;
      rx_cnt  <= 16'd0;
      rx_idx  <= 3'd0;
      rx_sh   <= 8'd0;
    end else begin
      rx_prev <= rx_s;
      unique case (rst_q)
        R_IDLE: if (ctrl_q[1] && rx_prev && !rx_s) begin
          rx_cnt <= {1'b0, div_q[15:1]};        // half a bit → centre of start bit
          rst_q  <= R_START;
        end
        R_START: if (rx_cnt == 16'd0) begin
          if (!rx_s) begin rst_q <= R_DATA; rx_cnt <= div_q; rx_idx <= 3'd0; end
          else       rst_q <= R_IDLE;           // glitch, not a start bit
        end else rx_cnt <= rx_cnt - 16'd1;
        R_DATA: if (rx_cnt == 16'd0) begin
          rx_sh  <= {rx_s, rx_sh[7:1]};
          rx_cnt <= div_q;
          rx_idx <= rx_idx + 3'd1;
          if (rx_idx == 3'd7) rst_q <= R_STOP;
        end else rx_cnt <= rx_cnt - 16'd1;
        R_STOP: if (rx_cnt == 16'd0) rst_q <= R_IDLE;   // frame errors ignored in v1
                else rx_cnt <= rx_cnt - 16'd1;
        default: rst_q <= R_IDLE;
      endcase
    end
  end
  assign rx_byte  = rx_sh;
  assign rxf_push = (rst_q == R_STOP) && (rx_cnt == 16'd0) && rx_s && !rxf_full;

  // ---------------- register writes
  always_ff @(posedge clk) begin
    if (rst) begin
      ctrl_q    <= 4'b0011;
      div_q     <= 16'd867;
      overrun_q <= 1'b0;
    end else begin
      if ((rst_q == R_STOP) && (rx_cnt == 16'd0) && rx_s && rxf_full) overrun_q <= 1'b1;
      if (wr && off == 4'd2 && reg_wdata[4]) overrun_q <= 1'b0;
      if (wr && off == 4'd3) ctrl_q <= reg_wdata[3:0];
      if (wr && off == 4'd4) div_q  <= reg_wdata[15:0];
    end
  end

  // ---------------- register reads (registered → valid next cycle)
  logic [31:0] status;
  assign status = {26'b0, tx_busy, overrun_q, rxf_full, !rxf_empty, txf_empty, txf_full};
  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        4'd1:    reg_rdata <= {rxf_empty, 23'b0, rxf_rdata};
        4'd2:    reg_rdata <= status;
        4'd3:    reg_rdata <= {28'b0, ctrl_q};
        4'd4:    reg_rdata <= {16'b0, div_q};
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign irq = (ctrl_q[2] && !rxf_empty) || (ctrl_q[3] && txf_empty && !tx_busy);

  logic unused;
  assign unused = ^{reg_addr[31:6], reg_addr[1:0], reg_wstrb[3:1], txf_cnt, rxf_cnt};
endmodule
