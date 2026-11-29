// =============================================================================
// gpio.sv — 32-bit GPIO with output enable and rising-edge interrupts
// -----------------------------------------------------------------------------
// Inputs pass a 2-FF synchroniser, then one more flop for edge detection:
//   rise[i] = in_s[i] & ~in_d[i]   → IP[i] |= rise[i] & IE[i]  (sticky, W1C)
// SET/CLR registers allow atomic bit updates from interrupt context without a
// read-modify-write race.
// =============================================================================
module gpio (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        irq,
  input  logic [31:0] gpio_i,
  output logic [31:0] gpio_o,
  output logic [31:0] gpio_oe
);
  logic [31:0] out_q, oe_q, ie_q, ip_q, in_s, in_d;
  logic [2:0]  off;
  logic        wr, rd;
  assign off = reg_addr[4:2];
  assign wr  = reg_req && reg_we;
  assign rd  = reg_req && !reg_we;

  sync2 #(.W(32)) u_sync (.clk, .rst, .d(gpio_i), .q(in_s));

  // byte-lane write helper
  function automatic logic [31:0] merge(input logic [31:0] old, input logic [31:0] nw,
                                        input logic [3:0] be);
    for (int i = 0; i < 4; i++) merge[i*8 +: 8] = be[i] ? nw[i*8 +: 8] : old[i*8 +: 8];
  endfunction

  always_ff @(posedge clk) begin
    if (rst) begin
      out_q <= '0; oe_q <= '0; ie_q <= '0; ip_q <= '0; in_d <= '0;
    end else begin
      in_d <= in_s;
      ip_q <= ip_q | (in_s & ~in_d & ie_q);
      if (wr) begin
        unique case (off)
          3'd0: out_q <= merge(out_q, reg_wdata, reg_wstrb);
          3'd1: oe_q  <= merge(oe_q,  reg_wdata, reg_wstrb);
          3'd3: ie_q  <= merge(ie_q,  reg_wdata, reg_wstrb);
          3'd4: ip_q  <= (ip_q | (in_s & ~in_d & ie_q)) & ~reg_wdata;   // W1C
          3'd5: out_q <= out_q | reg_wdata;
          3'd6: out_q <= out_q & ~reg_wdata;
          default: ;
        endcase
      end
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        3'd0:    reg_rdata <= out_q;
        3'd1:    reg_rdata <= oe_q;
        3'd2:    reg_rdata <= in_s;
        3'd3:    reg_rdata <= ie_q;
        3'd4:    reg_rdata <= ip_q;
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign gpio_o  = out_q;
  assign gpio_oe = oe_q;
  assign irq     = |ip_q;

  logic unused;
  assign unused = ^{reg_addr[31:5], reg_addr[1:0]};
endmodule
