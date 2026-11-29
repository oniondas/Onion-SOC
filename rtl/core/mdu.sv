// =============================================================================
// mdu.sv — RV32M multiply/divide unit (multi-cycle, lives in EX)
// -----------------------------------------------------------------------------
// MUL*  : one 33×33 signed multiply, registered; result muxed out in the
//         next cycle → 2 EX cycles (1 stall cycle).
//         Sign handling: operands are extended to 33 bits with their sign
//         (signed operand) or a zero (unsigned operand), so a single signed
//         multiplier covers MUL, MULH, MULHSU and MULHU:
//             P = sx(a)·sx(b) (66 bits), MUL = P[31:0], MULH* = P[63:32]
//         Maps onto 4 DSP48E1 slices on Artix-7.
// DIV*  : restoring division on magnitudes, 1 quotient bit per cycle
//         (32 iterations + 1 setup + 1 result = 34 cycles), then sign fix:
//             q = (sa<0) xor (sb<0) ? −|q| : |q|   (skipped if b == 0)
//             r = (sa<0) ? −|r| : |r|
//         Division by zero falls out of the algorithm naturally:
//             every trial subtraction succeeds → q = 0xFFFF_FFFF, r = a,
//         which is exactly the RISC-V mandated result. Overflow
//         (−2^31 / −1) gives |q| = 2^31, sign fix leaves 0x8000_0000 = a,
//         and r = 0 — again the mandated result, no special case needed.
//         (Both facts are checked against model/rv32.py:iterative_div.)
// Handshake: `req` is held high while EX holds an M instruction. `done` rises
// with a valid `result` and stays high until `ack` (EX advances) or `kill`.
// =============================================================================
module mdu
(
  input  logic        clk,
  input  logic        rst,
  input  logic        req,
  input  onion_pkg::mdu_op_e     op,
  input  logic [31:0] a,
  input  logic [31:0] b,
  input  logic        kill,
  input  logic        ack,
  output logic        done,
  output logic [31:0] result
);
  typedef enum logic [1:0] { S_IDLE, S_MUL, S_DIV, S_DONE } state_e;
  state_e state;

  logic        is_div;
  logic        a_signed, b_signed;
  logic [32:0] a_ext, b_ext;
  logic signed [65:0] prod_full;
  logic [63:0] prod_q;

  logic [32:0] rem_q;
  logic [31:0] quo_q;
  logic [31:0] divisor_q;
  logic [5:0]  count_q;
  logic        neg_q, neg_r, want_rem, want_hi;
  logic [31:0] res_q;
  logic [31:0] mul_res;

  assign is_div   = op[2];
  assign a_signed = (op == onion_pkg::MDU_MULH) || (op == onion_pkg::MDU_MULHSU) || (op == onion_pkg::MDU_DIV) || (op == onion_pkg::MDU_REM);
  assign b_signed = (op == onion_pkg::MDU_MULH) || (op == onion_pkg::MDU_DIV) || (op == onion_pkg::MDU_REM);
  assign a_ext    = {a_signed & a[31], a};
  assign b_ext    = {b_signed & b[31], b};
  assign prod_full = $signed(a_ext) * $signed(b_ext);

  // one restoring step
  logic [32:0] shifted, trial;
  assign shifted = {rem_q[31:0], quo_q[31]};
  assign trial   = shifted - {1'b0, divisor_q};

  logic [31:0] abs_a, abs_b;
  assign abs_a = (a_signed && a[31]) ? (~a + 32'd1) : a;
  assign abs_b = (b_signed && b[31]) ? (~b + 32'd1) : b;

  always_ff @(posedge clk) begin
    if (rst || kill) begin
      state <= S_IDLE;
    end else begin
      unique case (state)
        S_IDLE: if (req) begin
          if (!is_div) begin
            prod_q  <= prod_full[63:0];
            want_hi <= (op != onion_pkg::MDU_MUL);
            state   <= S_MUL;
          end else begin
            rem_q     <= 33'd0;
            quo_q     <= abs_a;
            divisor_q <= abs_b;
            count_q   <= 6'd32;
            want_rem  <= op[1];
            neg_q     <= a_signed && (a[31] != b[31]) && (b != 32'd0);
            neg_r     <= a_signed && a[31];
            state     <= S_DIV;
          end
        end
        S_MUL: begin
          // result is already visible combinationally this cycle
          res_q <= mul_res;
          state <= ack ? S_IDLE : S_DONE;
        end
        S_DIV: begin
          if (count_q != 6'd0) begin
            if (!trial[32]) begin          // no borrow → subtract succeeds
              rem_q <= trial;
              quo_q <= {quo_q[30:0], 1'b1};
            end else begin
              rem_q <= shifted;
              quo_q <= {quo_q[30:0], 1'b0};
            end
            count_q <= count_q - 6'd1;
          end else begin
            if (want_rem) res_q <= neg_r ? (~rem_q[31:0] + 32'd1) : rem_q[31:0];
            else          res_q <= neg_q ? (~quo_q + 32'd1)       : quo_q;
            state <= S_DONE;
          end
        end
        S_DONE: if (ack) state <= S_IDLE;
        default: state <= S_IDLE;
      endcase
    end
  end

  assign mul_res = want_hi ? prod_q[63:32] : prod_q[31:0];
  assign done    = (state == S_DONE) || (state == S_MUL);
  assign result  = (state == S_MUL) ? mul_res : res_q;
endmodule
