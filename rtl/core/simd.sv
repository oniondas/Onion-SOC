// =============================================================================
// simd.sv — v2.2 packed-SIMD unit: a subset of the RISC-V Base P extension
//           (John Hauser's draft 020, March 2026; not ratified)
// -----------------------------------------------------------------------------
// Why: the MAC accelerator is 30× faster than software on a long FIR, but it
// needs its buffers filled and a start/poll handshake, which dominates for
// short kernels (a 64-element dot product, one neuron of a small layer, an
// 8-tap filter). Packed SIMD speeds those up inside the normal instruction
// stream: four int8 or two int16 lanes per 32-bit register.
//
// Which subset, and why exactly these encodings: the P extension is still a
// draft, so this implements 37 instructions of one pinned draft (020), with
// its encodings and semantics, and never claims "P compliance" (misa.P stays
// 0). Chosen for DSP / quantised-NN kernels:
//
//   lane ALU (1 cycle, result in EX like the ALU), .B = 4 × 8 bit, .H = 2 × 16 bit
//     PADD PSUB            wrapping add / subtract
//     PSADD PSSUB          signed saturating add / subtract
//     PSADDU               unsigned saturating add
//     PMIN PMINU PMAX PMAXU   (PMAX.B with 0 is an int8 ReLU)
//     PSLLI PSRLI PSRAI    shift every lane by an immediate
//     PSEXT.H.B            sign-extend the low byte of each halfword
//   dot products (result at the end of MEM, like MUL)
//     PM4ADD[A][SU|U].B    rd = [rd +] a0·b0 + a1·b1 + a2·b2 + a3·b3   (int8 lanes)
//     PM2ADD[A][SU|U].H    rd = [rd +] a0·b0 + a1·b1                   (int16 lanes)
//   "A" reads rd as the accumulator; "SU": rs1 lanes signed, rs2 unsigned;
//   "U": both unsigned; neither: both signed. The sums wrap modulo 2^32, as
//   the draft specifies (earlier drafts' KMADA saturated; draft 020's PM2ADDA
//   does not).
//
// The dot products reuse v2.1's split multiplier: EX forms the lane products
// and adds them and the accumulator with carry-save adders, down to two
// 32-bit vectors S and C (S + C = the result). Those go into the same EX/MEM
// fields as a MUL's partial sums, and MEM's existing adder finishes them. So a
// dot product costs no new adder in MEM and forwards exactly like MUL: the
// very next instruction can use it, including the next accumulate into the
// same rd (back-to-back PM4ADDA.B into one register run at 1 per cycle).
//
// Maths, per lane (n = 8 or 16):
//   saturating signed add:  s = a + b (n+1 bits); clamp to [−2^(n−1), 2^(n−1)−1]
//                           overflow iff a and b have the same sign and s does not
//   saturating unsigned:    s = a + b (n+1 bits); carry out → 2^n − 1
//   products: each operand is extended to n+1 bits (sign or zero), so ONE
//             signed (n+1)×(n+1) multiplier covers SS, SU and UU. A product of
//             two int8 fits 16 bits, of two uint16 32 bits, so every term
//             sign-extended (or truncated) to 32 bits is exact modulo 2^32.
//   reduction: terms p0..p3 and the accumulator, 5 → 4 → 3 → 2 with three
//             levels of 3:2 carry-save adders.
// =============================================================================
module simd (
  input  onion_pkg::simd_op_e op,
  input  logic        bmode,     // 1: 4 × 8-bit lanes, 0: 2 × 16-bit lanes
  input  logic [1:0]  su,        // dot products: {rs1 signed, rs2 signed}
  input  logic        acc,       // dot products: add rd
  input  logic [31:0] a,         // rs1
  input  logic [31:0] b,         // rs2, or the immediate shift amount
  input  logic [31:0] c,         // rd (accumulator)
  output logic [31:0] y,         // lane-ALU result
  output logic [31:0] mac_s,     // dot product as a carry-save pair
  output logic [31:0] mac_c
);
  // ------------------------------------------------------------ lane ALU
  logic [31:0] y8, y16;
  logic [3:0]  sh;
  assign sh = b[3:0];

  function automatic logic [7:0] lane8(input onion_pkg::simd_op_e o, input logic [7:0] x, input logic [7:0] z,
                                       input logic [2:0] s);
    logic [8:0] sum, dif;
    sum = {x[7], x} + {z[7], z};
    dif = {x[7], x} - {z[7], z};
    unique case (o)
      onion_pkg::SIMD_ADD:   lane8 = x + z;
      onion_pkg::SIMD_SUB:   lane8 = x - z;
      onion_pkg::SIMD_SADD:  lane8 = (sum[8] != sum[7]) ? (sum[8] ? 8'h80 : 8'h7F) : sum[7:0];
      onion_pkg::SIMD_SSUB:  lane8 = (dif[8] != dif[7]) ? (dif[8] ? 8'h80 : 8'h7F) : dif[7:0];
      onion_pkg::SIMD_SADDU: begin
        sum   = {1'b0, x} + {1'b0, z};
        lane8 = sum[8] ? 8'hFF : sum[7:0];
      end
      onion_pkg::SIMD_MIN:   lane8 = ($signed(x) < $signed(z)) ? x : z;
      onion_pkg::SIMD_MAX:   lane8 = ($signed(x) < $signed(z)) ? z : x;
      onion_pkg::SIMD_MINU:  lane8 = (x < z) ? x : z;
      onion_pkg::SIMD_MAXU:  lane8 = (x < z) ? z : x;
      onion_pkg::SIMD_SLL:   lane8 = x << s;
      onion_pkg::SIMD_SRL:   lane8 = x >> s;
      onion_pkg::SIMD_SRA:   lane8 = 8'($signed(x) >>> s);
      default:               lane8 = 8'd0;
    endcase
  endfunction

  function automatic logic [15:0] lane16(input onion_pkg::simd_op_e o, input logic [15:0] x, input logic [15:0] z,
                                         input logic [3:0] s);
    logic [16:0] sum, dif;
    sum = {x[15], x} + {z[15], z};
    dif = {x[15], x} - {z[15], z};
    unique case (o)
      onion_pkg::SIMD_ADD:   lane16 = x + z;
      onion_pkg::SIMD_SUB:   lane16 = x - z;
      onion_pkg::SIMD_SADD:  lane16 = (sum[16] != sum[15]) ? (sum[16] ? 16'h8000 : 16'h7FFF) : sum[15:0];
      onion_pkg::SIMD_SSUB:  lane16 = (dif[16] != dif[15]) ? (dif[16] ? 16'h8000 : 16'h7FFF) : dif[15:0];
      onion_pkg::SIMD_SADDU: begin
        sum    = {1'b0, x} + {1'b0, z};
        lane16 = sum[16] ? 16'hFFFF : sum[15:0];
      end
      onion_pkg::SIMD_MIN:   lane16 = ($signed(x) < $signed(z)) ? x : z;
      onion_pkg::SIMD_MAX:   lane16 = ($signed(x) < $signed(z)) ? z : x;
      onion_pkg::SIMD_MINU:  lane16 = (x < z) ? x : z;
      onion_pkg::SIMD_MAXU:  lane16 = (x < z) ? z : x;
      onion_pkg::SIMD_SLL:   lane16 = x << s;
      onion_pkg::SIMD_SRL:   lane16 = x >> s;
      onion_pkg::SIMD_SRA:   lane16 = 16'($signed(x) >>> s);
      onion_pkg::SIMD_SEXTB: lane16 = {{8{x[7]}}, x[7:0]};
      default:               lane16 = 16'd0;
    endcase
  endfunction

  for (genvar i = 0; i < 4; i++) begin : g_b
    assign y8[8*i +: 8] = lane8(op, a[8*i +: 8], b[8*i +: 8], sh[2:0]);
  end
  for (genvar i = 0; i < 2; i++) begin : g_h
    assign y16[16*i +: 16] = lane16(op, a[16*i +: 16], b[16*i +: 16], sh);
  end
  assign y = bmode ? y8 : y16;

  // ------------------------------------------------------------ dot products
  logic [31:0] p [4];
  for (genvar i = 0; i < 4; i++) begin : g_p8
    logic signed [8:0]  xa, xb;
    logic signed [17:0] pr;
    assign xa = {su[1] & a[8*i+7], a[8*i +: 8]};
    assign xb = {su[0] & b[8*i+7], b[8*i +: 8]};
    assign pr = xa * xb;
    logic [31:0] p8;
    assign p8 = {{14{pr[17]}}, pr};
    if (i < 2) begin : g_mix
      logic signed [16:0] ha, hb;
      logic signed [33:0] hp;
      assign ha = {su[1] & a[16*i+15], a[16*i +: 16]};
      assign hb = {su[0] & b[16*i+15], b[16*i +: 16]};
      assign hp = ha * hb;
      assign p[i] = bmode ? p8 : hp[31:0];
    end else begin : g_hi
      assign p[i] = bmode ? p8 : 32'd0;
    end
  end

  // 5 → 2 with 3:2 compressors (s = x ^ y ^ z, c = majority << 1)
  function automatic logic [63:0] csa(input logic [31:0] x, input logic [31:0] yy, input logic [31:0] z);
    csa = {((x & yy) | (x & z) | (yy & z)) << 1, x ^ yy ^ z};
  endfunction
  logic [63:0] l1, l2, l3;
  logic [31:0] acc_v;
  assign acc_v = acc ? c : 32'd0;
  assign l1 = csa(p[0], p[1], p[2]);
  assign l2 = csa(p[3], acc_v, l1[31:0]);
  assign l3 = csa(l1[63:32], l2[31:0], l2[63:32]);
  assign mac_s = l3[31:0];
  assign mac_c = l3[63:32];
endmodule
