// =============================================================================
// timer.sv — CLINT-style machine timer + software interrupt
// -----------------------------------------------------------------------------
// mtime increments once every PRESCALE+1 clocks; mtip = (mtime >= mtimecmp),
// an unsigned 64-bit compare, exactly the RISC-V privileged-spec semantics, so
// the interrupt stays asserted until software moves mtimecmp forward.
// mtimecmp resets to all-ones so no timer interrupt fires before software
// programs it. 32-bit halves are written separately; software writes HI to
// 0xFFFF_FFFF first to avoid a spurious compare match (standard idiom).
// =============================================================================
module timer (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        mtip,
  output logic        msip,
  output logic [63:0] mtime
);
  logic [63:0] mtime_q, cmp_q;
  logic [31:0] pre_q, pre_cnt;
  logic        msip_q;
  logic [2:0]  off;
  logic        wr, rd;
  assign off = reg_addr[4:2];
  assign wr  = reg_req && reg_we;
  assign rd  = reg_req && !reg_we;

  always_ff @(posedge clk) begin
    if (rst) begin
      mtime_q <= 64'd0;
      cmp_q   <= '1;
      pre_q   <= 32'd0;
      pre_cnt <= 32'd0;
      msip_q  <= 1'b0;
    end else begin
      if (pre_cnt >= pre_q) begin
        pre_cnt <= 32'd0;
        mtime_q <= mtime_q + 64'd1;
      end else begin
        pre_cnt <= pre_cnt + 32'd1;
      end
      if (wr) begin
        unique case (off)
          3'd0: msip_q <= reg_wdata[0];
          3'd2: cmp_q[31:0]    <= reg_wdata;
          3'd3: cmp_q[63:32]   <= reg_wdata;
          3'd4: mtime_q[31:0]  <= reg_wdata;
          3'd5: mtime_q[63:32] <= reg_wdata;
          3'd6: pre_q <= reg_wdata;
          default: ;
        endcase
      end
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        3'd0:    reg_rdata <= {31'b0, msip_q};
        3'd2:    reg_rdata <= cmp_q[31:0];
        3'd3:    reg_rdata <= cmp_q[63:32];
        3'd4:    reg_rdata <= mtime_q[31:0];
        3'd5:    reg_rdata <= mtime_q[63:32];
        3'd6:    reg_rdata <= pre_q;
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign mtip  = (mtime_q >= cmp_q);
  assign msip  = msip_q;
  assign mtime = mtime_q;

  logic unused;
  assign unused = ^{reg_addr[31:5], reg_addr[1:0], reg_wstrb};
endmodule
