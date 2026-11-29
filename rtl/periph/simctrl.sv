// =============================================================================
// simctrl.sv — simulation control: EXIT and fast PUTC
// -----------------------------------------------------------------------------
// EXIT  (+0x0): write (code<<1)|1 → exit_valid/exit_code pulse (riscv-tests
//               "tohost" convention: code 0 = pass, else failing test number)
// PUTC  (+0x4): byte printed by the simulator ($write), no baud-rate delay.
// In silicon this block is 3 flops and a comparator, harmless; the testbench
// is the only consumer of exit_*.
// =============================================================================
module simctrl (
  input  logic        clk,
  input  logic        rst,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        exit_valid,
  output logic [30:0] exit_code
);
  always_ff @(posedge clk) begin
    if (rst) begin
      exit_valid <= 1'b0;
      exit_code  <= '0;
    end else if (reg_req && reg_we && reg_addr[3:2] == 2'd0 && reg_wdata[0]) begin
      exit_valid <= 1'b1;
      exit_code  <= reg_wdata[31:1];
    end
  end
  assign reg_rdata = 32'd0;

`ifndef SYNTHESIS
  always_ff @(posedge clk) begin
    if (!rst && reg_req && reg_we && reg_addr[3:2] == 2'd1) begin
      $write("%c", reg_wdata[7:0]);
      $fflush();
    end
  end
`endif

  logic unused;
  assign unused = ^{reg_addr[31:4], reg_addr[1:0], reg_wstrb};
endmodule
