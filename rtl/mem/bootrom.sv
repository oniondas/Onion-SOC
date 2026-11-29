// =============================================================================
// bootrom.sv — 4 KB boot ROM (read-only; writes are ignored, response OKAY)
// -----------------------------------------------------------------------------
// Contents come from sw/bootrom (built to bootrom.hex) via $readmemh at
// elaboration time, which both FPGA tools (BRAM INIT) and Yosys honour.
// Simulation may override with +bootrom=<file.hex>.
// =============================================================================
module bootrom #(
  parameter int BYTES     = 4096,
  parameter     INIT_FILE = "bootrom.hex"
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
  logic [31:0] rom [WORDS];

  always_ff @(posedge clk) reg_rdata <= rom[reg_addr[AW+1:2]];

  initial begin
`ifndef SYNTHESIS
    string fn;
    for (int i = 0; i < WORDS; i++) rom[i] = 32'h0000_0013;
    if ($value$plusargs("bootrom=%s", fn)) $readmemh(fn, rom);
    else
`endif
    if (INIT_FILE != "") $readmemh(INIT_FILE, rom);
  end

  logic unused;
  assign unused = ^{reg_req, reg_we, reg_addr[31:AW+2], reg_addr[1:0], reg_wdata, reg_wstrb};
endmodule
