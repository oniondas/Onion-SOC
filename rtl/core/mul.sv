// =============================================================================
// mul.sv — RV32M multiplier, pipelined across EX and MEM (v2)
// -----------------------------------------------------------------------------
// v1 ran MUL* inside the multi-cycle MDU: product registered at the end of
// the first EX cycle, result muxed out in the second, so EVERY multiply cost
// one stall cycle (CoreMark: 98 959 MDU stall cycles at 10 iterations, nearly
// all of them multiplies).
//
// v2 keeps exactly the same two-cycle split but lets the pipeline carry it:
//   EX : P = sx(a)·sx(b), one 33×33 signed multiply (this module, combinational)
//        → the full 64-bit product is written into the EX/MEM register, reusing
//          its `result` (P[31:0]) and `addr` (P[63:32]) fields, which a multiply
//          does not otherwise need, so no new pipeline flops.
//   MEM: select P[31:0] (MUL) or P[63:32] (MULH/MULHSU/MULHU), like load data.
// So the multiplier path is the same as v1's (forwarded operands → multiplier
// → flop) and a multiply now behaves like a load: no stall at all unless the
// very next instruction uses the result (then one bubble, from the existing
// load-use interlock, and the value arrives through the WB→EX forward).
//
// Sign handling (unchanged from v1): extend each operand to 33 bits with its
// sign (signed operand) or a 0 (unsigned operand); then one signed multiply
// covers all four ops:   P = sx(a)·sx(b) (66 bits, top 2 redundant)
//   MUL = P[31:0], MULH = P[63:32] (s×s), MULHSU = P[63:32] (s×u),
//   MULHU = P[63:32] (u×u).
// =============================================================================
module mul
(
  input  onion_pkg::mdu_op_e op,      // MUL / MULH / MULHSU / MULHU
  input  logic [31:0] a,
  input  logic [31:0] b,
  output logic [63:0] product,
  output logic        want_hi         // MEM must select product[63:32]
);
  logic        a_signed, b_signed;
  logic [32:0] a_ext, b_ext;
  logic signed [65:0] p;
  assign a_signed = (op == onion_pkg::MDU_MULH) || (op == onion_pkg::MDU_MULHSU);
  assign b_signed = (op == onion_pkg::MDU_MULH);
  assign a_ext    = {a_signed & a[31], a};
  assign b_ext    = {b_signed & b[31], b};
  assign p        = $signed(a_ext) * $signed(b_ext);
  assign product  = p[63:0];
  assign want_hi  = (op != onion_pkg::MDU_MUL);
endmodule
