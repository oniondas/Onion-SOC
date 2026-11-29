// =============================================================================
// regfile.sv — 32 × 32 register file, 2 async read ports, 1 write port
// -----------------------------------------------------------------------------
// x0 is hard-wired to zero by never writing it (decoder clears rf_we when rd=0)
// and by masking the read. Writes happen at the end of WB; a read in ID of the
// same register in the same cycle returns the *new* value (write-through
// bypass), which removes the need for a WB→ID forwarding path elsewhere.
// Asynchronous read maps to distributed LUT-RAM on Xilinx 7-series
// (RAM32M primitives), which is far cheaper than 1024 flip-flops.
// =============================================================================
module regfile (
  input  logic        clk,
  input  logic [4:0]  ra1,
  input  logic [4:0]  ra2,
  output logic [31:0] rd1,
  output logic [31:0] rd2,
  input  logic        we,
  input  logic [4:0]  wa,
  input  logic [31:0] wd
);
  logic [31:0] mem [32];

  always_ff @(posedge clk) begin
    if (we && wa != 5'd0) mem[wa] <= wd;
  end

  always_comb begin
    if (ra1 == 5'd0)                 rd1 = 32'd0;
    else if (we && wa == ra1)        rd1 = wd;
    else                             rd1 = mem[ra1];
    if (ra2 == 5'd0)                 rd2 = 32'd0;
    else if (we && wa == ra2)        rd2 = wd;
    else                             rd2 = mem[ra2];
  end

`ifndef SYNTHESIS
  // Deterministic start for simulation (hardware leaves RAM undefined; the
  // boot code initialises every register it uses).
  initial for (int i = 0; i < 32; i++) mem[i] = 32'd0;
`endif
endmodule
