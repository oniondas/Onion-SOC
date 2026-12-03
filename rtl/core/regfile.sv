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
  input  logic [4:0]  ra3,      // v2.2: third read port (SIMD accumulator = rd)
  output logic [31:0] rd1,
  output logic [31:0] rd2,
  output logic [31:0] rd3,
  input  logic        we,
  input  logic [4:0]  wa,
  input  logic [31:0] wd
);
  logic [31:0] raw1, raw2, raw3;     // array read data before the x0 / write-through muxes

`ifdef ONION_NO_CG
  // v2.1, FPGA build: a plain synchronous-write / asynchronous-read array.
  // Written this way Yosys (and Vivado) recognise a memory and map it to
  // distributed LUT-RAM (RAM32M: 32 x 2 bits, 2+ read ports) instead of 992
  // flip-flops plus a 32:1 read mux per bit. v2 used the per-word ICG form
  // below in every build; with ONION_NO_CG that degraded to 992 enable flops
  // and was most of the Artix-7 flop growth from v1 to v2. Word 0 may hold
  // garbage here, the read logic below forces x0 to zero, and the decoder
  // never writes it.
  logic [31:0] ram [32];
  always_ff @(posedge clk) if (we) ram[wa] <= wd;
  // read straight from the array (two read ports); going through mem[] would
  // read all 32 words and hide the memory from the RAM mapper
  assign raw1 = ram[ra1];
  assign raw2 = ram[ra2];
  assign raw3 = ram[ra3];   // RAM32M has 3 read ports + 1 write: still one LUT-RAM copy
`ifndef SYNTHESIS
  initial for (int i = 0; i < 32; i++) ram[i] = 32'd0;
`endif
`else
  logic [31:0] mem [32];
  assign mem[0] = 32'd0;
  assign raw1 = mem[ra1];
  assign raw2 = mem[ra2];
  assign raw3 = mem[ra3];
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

`endif

  always_comb begin
    if (ra1 == 5'd0)                 rd1 = 32'd0;
    else if (we && wa == ra1)        rd1 = wd;
    else                             rd1 = raw1;
    if (ra2 == 5'd0)                 rd2 = 32'd0;
    else if (we && wa == ra2)        rd2 = wd;
    else                             rd2 = raw2;
    if (ra3 == 5'd0)                 rd3 = 32'd0;
    else if (we && wa == ra3)        rd3 = wd;
    else                             rd3 = raw3;
  end

  // (simulation: each word starts at 0 for a deterministic start; hardware
  //  leaves them undefined and the boot code initialises what it uses)
endmodule
