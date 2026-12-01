// =============================================================================
// bmu.sv — Zba + Zbb bit-manipulation unit (RV32, v2), combinational, in EX
// -----------------------------------------------------------------------------
// Why: CoreMark/Dhrystone code is full of idioms that take 2–3 base-ISA
// instructions: address = base + (i << k) (sh1add/sh2add/sh3add), x & ~mask
// (andn), byte/half extension (sext.b/sext.h/zext.h), min/max, rotates.
// GCC emits these automatically with -march=..._zba_zbb.
//
// Why a separate unit, not more ALU cases: the ALU output also forms the
// load/store address (EX → dc_addr_next → D-cache RAM address, a tight path),
// so nothing new is put in front of it. The BMU result only joins the EX
// result mux (wb_sel = WB_BMU) that already selects ALU / PC+4 / CSR / MDU.
//
// MIN/MAX reuse the core's branch comparator (eq/lt/ltu of rs1 vs rs2), which
// exists anyway, so they cost one 32-bit 2:1 mux.
//
// Maths:
//   CLZ  = number of leading zeros, 32 for 0: priority encoder from the MSB.
//   CTZ  = CLZ of the bit-reversed operand (one priority encoder shared in
//          structure, the reversal is wiring).
//   CPOP = Σ a[i]: a 32-input population count (adder tree, 6-bit result).
//   ROL/ROR by s: (a << s) | (a >> (32−s)), s = b[4:0]; RORI takes s from the
//          immediate. Built as one 64-bit funnel shift {a,a} >> s', where
//          s' = s (ROR) or (32 − s) mod 32 (ROL).
//   ORC.B: each byte → 0xFF if non-zero, else 0x00.  REV8: byte reversal.
//   SHnADD: (a << n) + b, n ∈ {1,2,3}: its own 32-bit adder (the ALU adder is
//          kept off this path on purpose, see above).
// =============================================================================
module bmu
(
  input  onion_pkg::bmu_op_e op,
  input  logic [31:0] a,
  input  logic [31:0] b,
  input  logic        lt,      // signed   a < b (from the core's comparator)
  input  logic        ltu,     // unsigned a < b
  output logic [31:0] y
);
  // ---- count leading zeros (priority encoder), shared form for CTZ
  function automatic logic [5:0] clz32(input logic [31:0] v);
    clz32 = 6'd32;
    for (int i = 0; i < 32; i++)
      if (v[i]) clz32 = 6'(31 - i);      // last assignment wins → highest set bit
  endfunction
  function automatic logic [31:0] rev32(input logic [31:0] v);
    for (int i = 0; i < 32; i++) rev32[i] = v[31-i];
  endfunction
  function automatic logic [5:0] popcnt(input logic [31:0] v);
    popcnt = 6'd0;
    for (int i = 0; i < 32; i++) popcnt = popcnt + {5'd0, v[i]};
  endfunction

  logic        is_ctz;
  logic [5:0]  cnt_z, cnt_p;
  assign is_ctz = (op == onion_pkg::BMU_CTZ);
  assign cnt_z  = clz32(is_ctz ? rev32(a) : a);
  assign cnt_p  = popcnt(a);

  // ---- rotate: 64-bit funnel shift right
  logic [4:0]  s, sr;
  logic [63:0] funnel;
  assign s      = b[4:0];
  assign sr     = (op == onion_pkg::BMU_ROL) ? (5'd0 - s) : s;
  assign funnel = {a, a} >> sr;

  // ---- shift-and-add
  logic [31:0] sha;
  always_comb begin
    unique case (op)
      onion_pkg::BMU_SH1ADD: sha = {a[30:0], 1'b0};
      onion_pkg::BMU_SH2ADD: sha = {a[29:0], 2'b0};
      default:               sha = {a[28:0], 3'b0};
    endcase
  end

  always_comb begin
    unique case (op)
      onion_pkg::BMU_ANDN:  y = a & ~b;
      onion_pkg::BMU_ORN:   y = a | ~b;
      onion_pkg::BMU_XNOR:  y = ~(a ^ b);
      onion_pkg::BMU_CLZ,
      onion_pkg::BMU_CTZ:   y = {26'd0, cnt_z};
      onion_pkg::BMU_CPOP:  y = {26'd0, cnt_p};
      onion_pkg::BMU_MAX:   y = lt  ? b : a;
      onion_pkg::BMU_MAXU:  y = ltu ? b : a;
      onion_pkg::BMU_MIN:   y = lt  ? a : b;
      onion_pkg::BMU_MINU:  y = ltu ? a : b;
      onion_pkg::BMU_SEXTB: y = {{24{a[7]}}, a[7:0]};
      onion_pkg::BMU_SEXTH: y = {{16{a[15]}}, a[15:0]};
      onion_pkg::BMU_ZEXTH: y = {16'd0, a[15:0]};
      onion_pkg::BMU_ROL,
      onion_pkg::BMU_ROR:   y = funnel[31:0];
      onion_pkg::BMU_ORCB:  y = {{8{|a[31:24]}}, {8{|a[23:16]}}, {8{|a[15:8]}}, {8{|a[7:0]}}};
      onion_pkg::BMU_REV8:  y = {a[7:0], a[15:8], a[23:16], a[31:24]};
      default:              y = sha + b;           // SH1ADD / SH2ADD / SH3ADD
    endcase
  end
endmodule
