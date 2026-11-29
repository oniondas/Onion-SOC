// =============================================================================
// alu.sv — RV32I integer ALU (combinational)
// -----------------------------------------------------------------------------
// One shared 33-bit adder/subtractor serves ADD, SUB, SLT and SLTU:
//   diff = {1'b0,a} + {1'b0,~b} + 1  = a - b   (33 bits)
//   SLTU: a < b  ⇔ borrow  ⇔ diff[32] == 0 … expressed below as ~carry
//   SLT : signs differ ? a[31] : diff[31]
// Sharing the adder saves ~32 LUTs vs. three separate comparators.
// The shifter is a single right-shifter; SLL is computed by bit-reversing the
// input and output (classic trick, saves a second 32×5 barrel shifter).
// =============================================================================
module alu
  import onion_pkg::*;
(
  input  alu_op_e     op,
  input  logic [31:0] a,
  input  logic [31:0] b,
  output logic [31:0] y
);
  logic        sub;
  logic [32:0] sum;
  logic        lt_s, lt_u;
  logic [31:0] sh_in, sh_rev_out, shr;
  logic        sh_fill;
  logic [4:0]  shamt;

  assign sub  = (op == ALU_SUB) || (op == ALU_SLT) || (op == ALU_SLTU);
  assign sum  = {1'b0, a} + {1'b0, (sub ? ~b : b)} + {32'b0, sub};
  // For a - b computed as a + ~b + 1, carry-out = 1 means no borrow (a >= b).
  assign lt_u = ~sum[32];
  assign lt_s = (a[31] != b[31]) ? a[31] : sum[31];

  // ---- shifter: right shift; left shift via bit reversal
  function automatic logic [31:0] rev32(input logic [31:0] v);
    for (int i = 0; i < 32; i++) rev32[i] = v[31-i];
  endfunction

  assign shamt   = b[4:0];
  assign sh_in   = (op == ALU_SLL) ? rev32(a) : a;
  assign sh_fill = (op == ALU_SRA) & a[31];
  assign shr     = 32'($signed({sh_fill, sh_in}) >>> shamt);
  assign sh_rev_out = rev32(shr);

  always_comb begin
    unique case (op)
      ALU_ADD, ALU_SUB: y = sum[31:0];
      ALU_SLL:          y = sh_rev_out;
      ALU_SLT:          y = {31'b0, lt_s};
      ALU_SLTU:         y = {31'b0, lt_u};
      ALU_XOR:          y = a ^ b;
      ALU_SRL, ALU_SRA: y = shr;
      ALU_OR:           y = a | b;
      ALU_AND:          y = a & b;
      ALU_PASSB:        y = b;
      default:          y = sum[31:0];
    endcase
  end
endmodule
