// =============================================================================
// sram.sv — on-chip SRAM slave (64 KB default), byte-writable
// -----------------------------------------------------------------------------
// One synchronous RAM behind the register bridge: read data appears the cycle
// after the strobe, matching axil_reg_bridge's timing contract. 64 KB = 16
// RAMB36 on Artix-7. In simulation the contents can be preloaded with
// +sram=<file.hex> (one 32-bit word per line, $readmemh format).
// =============================================================================
module sram #(
  parameter int BYTES   = 65536,
  parameter bit PRELOAD = 1        // honour +sram=<hex> (main SRAM only)
) (
  input  logic        clk,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata
);
  localparam int WORDS = BYTES / 4;
  localparam int AW    = $clog2(WORDS);
  logic [31:0] mem [WORDS];

  always_ff @(posedge clk) begin
    for (int i = 0; i < 4; i++)
      if (reg_req && reg_we && reg_wstrb[i]) mem[reg_addr[AW+1:2]][i*8 +: 8] <= reg_wdata[i*8 +: 8];
    reg_rdata <= mem[reg_addr[AW+1:2]];
  end

`ifndef SYNTHESIS
  initial begin
    string fn;
    for (int i = 0; i < WORDS; i++) mem[i] = 32'd0;
    if (PRELOAD && $value$plusargs("sram=%s", fn)) begin
      $display("[sram] loading %s", fn);
      $readmemh(fn, mem);
    end
  end
`endif

  logic unused;
  assign unused = ^{reg_addr[31:AW+2], reg_addr[1:0]};
endmodule
