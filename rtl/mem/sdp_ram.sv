// =============================================================================
// sdp_ram.sv — simple dual-port RAM: 1 synchronous read port, 1 write port
// -----------------------------------------------------------------------------
// Written in the template every FPGA/ASIC flow recognises, so it maps onto
// Xilinx RAMB18/36 (SDP mode) or an OpenRAM/DFFRAM macro without vendor
// primitives. Read-during-write to the same address returns the OLD data
// ("read-first"); callers that need the new data add their own bypass.
// NB_BYTES > 1 gives per-byte write enables (WIDTH must be NB_BYTES*8).
// =============================================================================
module sdp_ram #(
  parameter int WIDTH    = 32,
  parameter int DEPTH    = 1024,
  parameter int NB_BYTES = 1,
  parameter     INIT_FILE = ""
) (
  input  logic                     clk,
  input  logic [$clog2(DEPTH)-1:0] raddr,
  output logic [WIDTH-1:0]         rdata,
  input  logic                     we,
  input  logic [NB_BYTES-1:0]      wbe,
  input  logic [$clog2(DEPTH)-1:0] waddr,
  input  logic [WIDTH-1:0]         wdata
);
  localparam int LANE = WIDTH / NB_BYTES;
  logic [WIDTH-1:0] mem [DEPTH];

  always_ff @(posedge clk) begin
    for (int i = 0; i < NB_BYTES; i++)
      if (we && wbe[i]) mem[waddr][i*LANE +: LANE] <= wdata[i*LANE +: LANE];
  end

  always_ff @(posedge clk) rdata <= mem[raddr];

  initial begin
`ifndef SYNTHESIS
    for (int i = 0; i < DEPTH; i++) mem[i] = '0;
`endif
    if (INIT_FILE != "") $readmemh(INIT_FILE, mem);
  end
endmodule
