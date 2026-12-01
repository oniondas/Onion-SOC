// =============================================================================
// regfile.sv — 32 × 32 register file, 2 async read ports, 1 write port
// -----------------------------------------------------------------------------
// x0 is hard-wired to zero by never writing it (decoder clears rf_we when rd=0)
// and by masking the read. Writes happen at the end of WB; a read in ID of the
// same register in the same cycle returns the *new* value (write-through
// bypass), which removes the need for a WB→ID forwarding path elsewhere.
// Asynchronous read maps to distributed LUT-RAM on Xilinx 7-series
// (RAM32M primitives), which is far cheaper than 1024 flip-flops.
// v2: in the ASIC build (CG = 1) each register x1..x31 has its own clock gate
// (clk_gate.sv) enabled by "we && wa == i": a word's 32 flops are clocked only
// in the cycle it is written (CoreMark: ~0.8 writes per cycle spread over 31
// registers, so a given word is clocked on ≈ 3 % of cycles), and the flops
// need no write-enable mux.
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

  assign mem[0] = 32'd0;
  for (genvar i = 1; i < 32; i++) begin : g_word
    logic en, gclk;
    logic [31:0] q;
    assign en = we && (wa == 5'(i));
    clk_gate u_cg (.clk, .en, .gclk);
    always_ff @(posedge gclk) begin
      if (onion_pkg::CG || en) q <= wd;
    end
    assign mem[i] = q;
`ifndef SYNTHESIS
    initial q = 32'd0;
`endif
  end

  always_comb begin
    if (ra1 == 5'd0)                 rd1 = 32'd0;
    else if (we && wa == ra1)        rd1 = wd;
    else                             rd1 = mem[ra1];
    if (ra2 == 5'd0)                 rd2 = 32'd0;
    else if (we && wa == ra2)        rd2 = wd;
    else                             rd2 = mem[ra2];
  end

  // (simulation: each word starts at 0 for a deterministic start; hardware
  //  leaves them undefined and the boot code initialises what it uses)
endmodule
