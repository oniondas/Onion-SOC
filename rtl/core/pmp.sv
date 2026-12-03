// =============================================================================
// pmp.sv — Physical Memory Protection checker, v2.2 (privileged spec §3.7)
// -----------------------------------------------------------------------------
// NREG entries, 4-byte granularity (G = 0), so all three address-matching
// modes are available: TOR, NA4 and NAPOT. The registers themselves live in
// csr.sv; this module is pure combinational matching, instantiated once per
// access port (instruction fetch in IF, load/store in EX).
//
// Address space: pmpaddr[i] holds bits 33:2 of a 34-bit physical address. The
// SoC's addresses are 32 bits, so the word address compared below is
//     w = {2'b00, addr[31:2]}.
// Every access checked here is naturally aligned and at most 4 bytes (a
// misaligned load/store traps before the PMP is consulted, and fetches are
// 4-byte aligned), so with 4-byte granularity an access lies entirely inside
// one granule: it is either completely inside a region or completely outside.
// The spec's "partially matching access fails" case therefore cannot occur.
//
// Matching, entry i with A = cfg[4:3] and y = pmpaddr[i]:
//   OFF   (0)  never
//   TOR   (1)  pmpaddr[i-1] <= w < y          (pmpaddr[-1] = 0)
//   NA4   (2)  w == y
//   NAPOT (3)  y = base | (2^k − 1) with k trailing ones encodes a region of
//              2^(k+3) bytes; w matches if it agrees with y on every bit
//              above bit k:   ((w ^ y) & ~m) == 0,  m = y ^ (y + 1)
//              (m has ones on bits k..0: the k trailing ones plus the 0 above
//              them). m is built here as a prefix-AND of y (m[j] = &y[j-1:0]),
//              which is log-depth and depends only on the pmpaddr flops, so it
//              runs in parallel with the address adder in EX.
//
// Decision (lowest-numbered matching entry wins):
//   matched, priv = M and L = 0          → allowed (M ignores unlocked entries)
//   matched otherwise                    → allowed iff the R/W/X bit is set
//   no match, priv = M                   → allowed
//   no match, priv = U                   → denied (entries are implemented)
// =============================================================================
module pmp #(
  parameter int NREG = 8
) (
  input  logic [NREG*8-1:0]  cfg,      // pmpcfg bytes, entry i in [8i+7:8i]
  input  logic [NREG*32-1:0] addr_r,   // pmpaddr registers
  input  logic [31:0]        addr,     // byte address of the access
  input  logic               priv_m,   // effective privilege is M
  input  logic [2:0]         acc,      // access type one-hot: {X, W, R}
  output logic               ok
);
  logic [31:0] w;
  assign w = {2'b00, addr[31:2]};

  // trailing-ones mask: bit j set iff y[j-1:0] are all ones (bit 0 always)
  function automatic logic [31:0] tmask(input logic [31:0] y);
    logic run;
    run = 1'b1;
    for (int j = 0; j < 32; j++) begin
      tmask[j] = run;
      run = run & y[j];
    end
  endfunction

  logic [NREG-1:0] match;
  for (genvar i = 0; i < NREG; i++) begin : g_e
    logic [31:0] y, m;
    logic [1:0]  a;
    logic        ge_lo;
    assign y = addr_r[32*i +: 32];
    assign a = cfg[8*i+3 +: 2];
    if (i == 0) begin : g_lo0
      assign ge_lo = 1'b1;                  // lower bound of entry 0 is 0
    end else begin : g_lo
      assign ge_lo = w >= addr_r[32*(i-1) +: 32];
    end
    assign m = tmask(y);
    always_comb begin
      unique case (a)
        2'd1:    match[i] = ge_lo && (w < y);
        2'd2:    match[i] = (w == y);
        2'd3:    match[i] = ((w ^ y) & ~m) == 32'd0;
        default: match[i] = 1'b0;
      endcase
    end
  end

  always_comb begin
    ok = priv_m;                          // no matching entry
    for (int i = NREG - 1; i >= 0; i--) begin
      if (match[i]) ok = (priv_m && !cfg[8*i+7]) || ((cfg[8*i +: 3] & acc) != 3'b000);
    end
  end
endmodule
