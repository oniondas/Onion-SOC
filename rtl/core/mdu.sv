// =============================================================================
// mdu.sv — RV32M divide unit (multi-cycle, lives in EX)
// -----------------------------------------------------------------------------
// v2: multiplies moved out to mul.sv (pipelined across EX/MEM, no stall), so
// this unit only sees DIV/DIVU/REM/REMU (`req` is only raised for those).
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
  typedef enum logic [1:0] { S_IDLE, S_DIV, S_DONE } state_e;
  state_e state;

  logic        a_signed, b_signed;

  logic [32:0] rem_q;
  logic [31:0] quo_q;
  logic [31:0] divisor_q;
  logic [5:0]  count_q;
  logic        neg_q, neg_r, want_rem;
  logic [31:0] res_q;

  assign a_signed = (op == onion_pkg::MDU_DIV) || (op == onion_pkg::MDU_REM);
  assign b_signed = a_signed;

  // one restoring step
  logic [32:0] shifted, trial;
  assign shifted = {rem_q[31:0], quo_q[31]};
  assign trial   = shifted - {1'b0, divisor_q};

  logic [31:0] abs_a, abs_b;
  assign abs_a = (a_signed && a[31]) ? (~a + 32'd1) : a;
  assign abs_b = (b_signed && b[31]) ? (~b + 32'd1) : b;

  // v2 clock gating: the ~140 datapath flops are clocked only while a divide
  // is being started or iterating; the 2-bit state stays on the free clock
  // (it must see kill/rst at any time).
  logic dp_en, dp_clk, start, kill_any;
  assign kill_any = rst || kill;
  assign start    = (state == S_IDLE) && req && !kill_any;
  assign dp_en    = start || ((state == S_DIV) && !kill_any);
  clk_gate u_cg (.clk, .en(dp_en), .gclk(dp_clk));

  always_ff @(posedge clk) begin
    if (kill_any) begin
      state <= S_IDLE;
    end else begin
      unique case (state)
        S_IDLE:  if (req) state <= S_DIV;
        S_DIV:   if (count_q == 6'd0) state <= S_DONE;
        S_DONE:  if (ack) state <= S_IDLE;
        default: state <= S_IDLE;
      endcase
    end
  end

  always_ff @(posedge dp_clk) begin
    if (onion_pkg::CG || dp_en) begin
      if (state == S_IDLE) begin
        rem_q     <= 33'd0;
        quo_q     <= abs_a;
        divisor_q <= abs_b;
        count_q   <= 6'd32;
        want_rem  <= op[1];
        neg_q     <= a_signed && (a[31] != b[31]) && (b != 32'd0);
        neg_r     <= a_signed && a[31];
      end else if (count_q != 6'd0) begin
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
      end
    end
  end

  assign done    = (state == S_DONE);
  assign result  = res_q;
endmodule
