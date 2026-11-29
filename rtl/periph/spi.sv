// =============================================================================
// spi.sv — SPI master, modes 0-3, 8-bit frames, MSB- or LSB-first
// -----------------------------------------------------------------------------
// SCK half-period H = CLKDIV+1 clocks → f_sck = f_clk / (2H).
// A byte is 16 SCK edges. Edge e (0..15): even e = leading edge, odd = trailing.
//   CPHA=0: MOSI valid before the first edge; sample MISO on leading edges,
//           shift MOSI on trailing edges.
//   CPHA=1: shift MOSI on leading edges; sample MISO on trailing edges.
// SCK idles at CPOL; each edge toggles it.
// MISO crosses a 2-FF synchroniser (2-clock latency). The slave changes MISO
// on the opposite edge, H clocks before we sample, so H ≥ 3 (CLKDIV ≥ 2)
// guarantees the synchronised value is settled when sampled.
// =============================================================================
module spi (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        irq,
  output logic        sck_o,
  output logic        mosi_o,
  input  logic        miso_i,
  output logic        cs_n_o
);
  logic [3:0]  ctrl_q;        // [0] CPOL [1] CPHA [2] irq_en [3] lsb_first
  logic [15:0] div_q;
  logic        cs_q, done_q, busy_q;
  logic [7:0]  tx_sh, rx_sh, rx_q;
  logic [4:0]  edge_q;
  logic [15:0] cnt_q;
  logic        sck_q, mosi_q;
  logic        miso_s;

  logic [2:0] off;
  logic wr, rd, start;
  assign off   = reg_addr[4:2];
  assign wr    = reg_req && reg_we;
  assign rd    = reg_req && !reg_we;
  assign start = wr && off == 3'd0 && !busy_q;

  sync2 #(.W(1)) u_sync (.clk, .rst, .d(miso_i), .q(miso_s));

  logic cpol, cpha, lsbf;
  assign cpol = ctrl_q[0];
  assign cpha = ctrl_q[1];
  assign lsbf = ctrl_q[3];

  function automatic logic [7:0] shift_out(input logic [7:0] v, input logic lsb);
    shift_out = lsb ? {1'b0, v[7:1]} : {v[6:0], 1'b0};
  endfunction
  function automatic logic first_bit(input logic [7:0] v, input logic lsb);
    first_bit = lsb ? v[0] : v[7];
  endfunction
  function automatic logic [7:0] shift_in(input logic [7:0] v, input logic b, input logic lsb);
    shift_in = lsb ? {b, v[7:1]} : {v[6:0], b};
  endfunction

  always_ff @(posedge clk) begin
    if (rst) begin
      ctrl_q <= 4'd0;
      div_q  <= 16'd3;
      cs_q   <= 1'b1;
      done_q <= 1'b0;
      busy_q <= 1'b0;
      sck_q  <= 1'b0;
      mosi_q <= 1'b0;
      edge_q <= 5'd0;
      cnt_q  <= 16'd0;
      tx_sh  <= 8'd0;
      rx_sh  <= 8'd0;
      rx_q   <= 8'd0;
    end else begin
      if (wr && off == 3'd2 && !busy_q) begin
        ctrl_q <= reg_wdata[3:0];
        sck_q  <= reg_wdata[0];
      end
      if (wr && off == 3'd3) div_q <= reg_wdata[15:0];
      if (wr && off == 3'd4) cs_q  <= reg_wdata[0];
      if (wr && off == 3'd1 && reg_wdata[1]) done_q <= 1'b0;

      if (start) begin
        busy_q <= 1'b1;
        done_q <= 1'b0;
        edge_q <= 5'd0;
        cnt_q  <= div_q;
        sck_q  <= cpol;
        // CPHA=0 presents the first bit before the first edge
        tx_sh  <= cpha ? reg_wdata[7:0] : shift_out(reg_wdata[7:0], lsbf);
        mosi_q <= cpha ? mosi_q : first_bit(reg_wdata[7:0], lsbf);
      end else if (busy_q) begin
        if (cnt_q != 16'd0) begin
          cnt_q <= cnt_q - 16'd1;
        end else begin
          cnt_q <= div_q;
          if (edge_q == 5'd16) begin
            // final half period elapsed after the last edge
            busy_q <= 1'b0;
            done_q <= 1'b1;
            rx_q   <= rx_sh;
          end else begin
            sck_q  <= ~sck_q;
            edge_q <= edge_q + 5'd1;
            if (edge_q[0] == cpha) begin
              // sample edge (leading for CPHA=0, trailing for CPHA=1)
              rx_sh <= shift_in(rx_sh, miso_s, lsbf);
            end else if (!(cpha == 1'b0 && edge_q == 5'd15)) begin
              // shift edge (no shift after the very last CPHA=0 edge)
              mosi_q <= first_bit(tx_sh, lsbf);
              tx_sh  <= shift_out(tx_sh, lsbf);
            end
          end
        end
      end
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        3'd0:    reg_rdata <= {24'b0, rx_q};
        3'd1:    reg_rdata <= {30'b0, done_q, busy_q};
        3'd2:    reg_rdata <= {28'b0, ctrl_q};
        3'd3:    reg_rdata <= {16'b0, div_q};
        3'd4:    reg_rdata <= {31'b0, cs_q};
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign sck_o  = sck_q;
  assign mosi_o = mosi_q;
  assign cs_n_o = cs_q;
  assign irq    = ctrl_q[2] && done_q;

  logic unused;
  assign unused = ^{reg_addr[31:5], reg_addr[1:0], reg_wstrb};
endmodule
