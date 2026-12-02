// =============================================================================
// mul.sv — RV32M multiplier: radix-4 Booth + carry-save tree in EX (v2.1)
// -----------------------------------------------------------------------------
// History
//   v1  : multi-cycle MDU, one stall per multiply.
//   v2  : one 33×33 multiply in EX, 64-bit product registered into EX/MEM.
//         No stall, but forwarding mux → full multiplier (partial products,
//         reduction AND the 64-bit carry-propagate add) → flop was the
//         deepest path in the core: 67 logic levels in Sky130 synthesis vs.
//         51 for the next path. It is why registering the EX redirect in v2
//         gained no Fmax: the multiplier was right behind it.
//   v2.1: EX does only the part of a multiply that has logarithmic depth;
//         the carry-propagate add moves to MEM.
//
// Split
//   EX : Booth-encode b, build 17 partial products of a, reduce them with
//        3:2 carry-save adders to TWO 64-bit vectors S and C with S + C = P.
//        Both are registered (S in the EX/MEM result/addr fields that a
//        multiply does not otherwise use, C in one new 64-bit field).
//   MEM: P = S + C (core.sv), then the low or high word is selected, in the
//        same place as load data. The result is therefore ready at the end of
//        MEM, like a load. A MUL (low word) is still forwarded to the very
//        next instruction: its low 32 bits need only a 32-bit add of two flop
//        outputs (core.sv, m_fwd_val). MULH/MULHSU/MULHU need the full 64-bit
//        add, so a consumer directly behind them waits one cycle.
//
// Maths
//   Operands are extended to 33 bits (sign bit for a signed operand, 0 for
//   unsigned), so ONE signed product covers MUL/MULH/MULHSU/MULHU:
//     P = sx(a) · sx(b),  MUL = P[31:0],  MULH* = P[63:32].
//   All arithmetic below is modulo 2^64: P fits in 66 bits, but only bits
//   63:0 are ever used and two's-complement addition mod 2^64 is exact for
//   those bits, so every vector is simply sign-extended (or truncated) to 64.
//
//   Radix-4 Booth: write y = sx(b) (33 bits) as a 34-bit two's-complement
//   number (y33 = y32) and y_-1 = 0. Then
//       y = Σ_{i=0..16} d_i · 4^i,   d_i = −2·y_{2i+1} + y_{2i} + y_{2i−1} ∈ {−2..2}
//   so P = Σ d_i · x · 4^i with x = sx(a): 17 partial products instead of 33,
//   each one of {0, ±x, ±2x} (a shift and a conditional invert, no adder).
//   −m is formed as ~m + 1; the "+1"s of all negative digits are collected
//   into one extra vector (bit 2i set when digit i is negative), giving 18
//   vectors to add.
//
//   Reduction: a 3:2 carry-save adder takes three vectors u, v, w and returns
//       s = u ^ v ^ w,   c = maj(u, v, w) << 1,   s + c = u + v + w  (mod 2^64)
//   with ONE full-adder delay and no carry chain. 18 vectors take six layers:
//       18 → 12 → 8 → 6 → 4 → 3 → 2
//   so EX holds ≈ Booth select (3 gates) + 6 full adders (≈ 12 gates), instead
//   of a full multiplier whose final 64-bit adder alone is ~10+ levels.
// =============================================================================
module mul
(
  input  onion_pkg::mdu_op_e op,      // MUL / MULH / MULHSU / MULHU
  input  logic [31:0] a,
  input  logic [31:0] b,
  output logic [63:0] sum,            // S   (S + C = product mod 2^64)
  output logic [63:0] carry,          // C
  output logic        want_hi         // MEM must select product[63:32]
);
  localparam int NPP = 17;            // Booth digits of a 34-bit multiplier
  localparam int NV  = NPP + 1;       // + the collected "+1" vector

  logic        a_signed, b_signed;
  logic [32:0] a_ext, b_ext;
  assign a_signed = (op == onion_pkg::MDU_MULH) || (op == onion_pkg::MDU_MULHSU);
  assign b_signed = (op == onion_pkg::MDU_MULH);
  assign a_ext    = {a_signed & a[31], a};
  assign b_ext    = {b_signed & b[31], b};
  assign want_hi  = (op != onion_pkg::MDU_MUL);

  // x and 2x, sign-extended to 64 bits
  logic [63:0] x1, x2;
  assign x1 = {{31{a_ext[32]}}, a_ext};
  assign x2 = x1 << 1;

  // y_-1 .. y_33 (y33 = sign copy)
  logic [35:0] y;                     // y[k+1] = bit k of the multiplier, y[0] = y_-1
  assign y = {b_ext[32], b_ext[32], b_ext, 1'b0};

  logic [63:0] v [NV];                // vectors to be summed
  logic [63:0] ones;                  // the collected +1s
  always_comb begin
    ones = '0;
    for (int i = 0; i < NPP; i++) begin
      logic m1, z0, p0;               // y_{2i+1}, y_{2i}, y_{2i-1}
      logic neg, two, one;
      logic [63:0] mag, pp;
      m1  = y[2*i + 2];
      z0  = y[2*i + 1];
      p0  = y[2*i];
      neg = m1 & ~(z0 & p0);          // digit < 0   (100, 101, 110)
      one = z0 ^ p0;                  // |digit| = 1 (001, 010, 101, 110)
      two = (m1 & ~z0 & ~p0) | (~m1 & z0 & p0);   // |digit| = 2 (011, 100)
      mag = one ? x1 : (two ? x2 : 64'd0);
      pp  = neg ? ~mag : mag;         // −m = ~m + 1, the +1 goes into `ones`
      v[i] = pp << (2 * i);
      ones[2*i] = neg;
    end
    v[NPP] = ones;
  end

  // ---- Carry-save reduction: 18 → 12 → 8 → 6 → 4 → 3 → 2
  // Each layer turns every complete group of three vectors into two (s, c)
  // and passes a remainder of one or two vectors through unchanged.
  function automatic void csa(input logic [63:0] u, w, z, output logic [63:0] s, c);
    s = u ^ w ^ z;
    c = ((u & w) | (u & z) | (w & z)) << 1;
  endfunction

  logic [63:0] l1 [12], l2 [8], l3 [6], l4 [4], l5 [3];
  always_comb begin
    for (int g = 0; g < 6; g++) csa(v[3*g], v[3*g+1], v[3*g+2], l1[2*g], l1[2*g+1]);   // 18 → 12
    for (int g = 0; g < 4; g++) csa(l1[3*g], l1[3*g+1], l1[3*g+2], l2[2*g], l2[2*g+1]); // 12 → 8
    for (int g = 0; g < 2; g++) csa(l2[3*g], l2[3*g+1], l2[3*g+2], l3[2*g], l3[2*g+1]); //  8 → 6
    l3[4] = l2[6];  l3[5] = l2[7];
    for (int g = 0; g < 2; g++) csa(l3[3*g], l3[3*g+1], l3[3*g+2], l4[2*g], l4[2*g+1]); //  6 → 4
    csa(l4[0], l4[1], l4[2], l5[0], l5[1]);                                             //  4 → 3
    l5[2] = l4[3];
    csa(l5[0], l5[1], l5[2], sum, carry);                                               //  3 → 2
  end
endmodule
