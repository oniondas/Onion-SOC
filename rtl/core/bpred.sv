// =============================================================================
// bpred.sv — dynamic branch predictor: 2-bit BHT + direct-mapped BTB
// -----------------------------------------------------------------------------
// Lookup happens in IF, in the same cycle the PC is used to read the I-cache,
// so the predicted next-PC can be fed straight back into the PC mux (zero-bubble
// prediction for taken branches that hit in the BTB).
//
//   BHT : 256 × 2-bit saturating counters, index = pc[9:2]
//         00 strong-NT, 01 weak-NT, 10 weak-T, 11 strong-T; predict taken = c[1]
//   BTB : 32 entries, index = pc[6:2], tag = pc[31:7] (full tag → no aliasing),
//         payload = target[31:2] + "unconditional" flag (JAL/JALR)
//
//   predict_taken = btb_hit && (uncond || BHT[pc][1])
//
// Update comes from EX (where branches resolve), one cycle per control instr:
//   * conditional branch → BHT counter ±1 (saturating)
//   * any taken control  → BTB entry (re)written with the actual target
//   * non-control instr that was predicted taken (stale/aliased BTB entry)
//     → entry invalidated.
// Why these sizes: CoreMark/Dhrystone inner loops touch < 32 distinct taken
// branches; 256 counters keep BHT aliasing low while fitting in 16 LUT-RAMs.
// =============================================================================
module bpred #(
  parameter int BHT_BITS = 8,      // 2^8  = 256 counters
  parameter int BTB_BITS = 5       // 2^5  = 32 entries
) (
  input  logic        clk,
  input  logic        rst,
  // lookup (IF)
  input  logic [31:0] pc,
  output logic        pred_taken,
  output logic [31:0] pred_target,
  // update (EX)
  input  logic        upd_valid,
  input  logic [31:0] upd_pc,
  input  logic        upd_is_cond,     // conditional branch (trains BHT)
  input  logic        upd_is_uncond,   // JAL / JALR
  input  logic        upd_taken,
  input  logic [31:0] upd_target,
  input  logic        upd_invalidate   // non-control instruction mispredicted as taken
);
  localparam int BHT_N = 1 << BHT_BITS;
  localparam int BTB_N = 1 << BTB_BITS;
  localparam int TAG_W = 32 - BTB_BITS - 2;

  logic [1:0]        bht      [BHT_N];
  logic [TAG_W-1:0]  btb_tag  [BTB_N];
  logic [29:0]       btb_tgt  [BTB_N];
  logic              btb_unc  [BTB_N];
  logic [BTB_N-1:0]  btb_vld;

  // ------------------------------------------------------------------ lookup
  logic [BHT_BITS-1:0] l_bi;
  logic [BTB_BITS-1:0] l_ti;
  logic                l_hit;
  assign l_bi  = pc[BHT_BITS+1:2];
  assign l_ti  = pc[BTB_BITS+1:2];
  assign l_hit = btb_vld[l_ti] && (btb_tag[l_ti] == pc[31:BTB_BITS+2]);
  assign pred_taken  = l_hit && (btb_unc[l_ti] || bht[l_bi][1]);
  assign pred_target = {btb_tgt[l_ti], 2'b00};

  // ------------------------------------------------------------------ update
  logic [BHT_BITS-1:0] u_bi;
  logic [BTB_BITS-1:0] u_ti;
  logic [1:0]          ctr, ctr_next;
  assign u_bi = upd_pc[BHT_BITS+1:2];
  assign u_ti = upd_pc[BTB_BITS+1:2];
  assign ctr  = bht[u_bi];

  always_comb begin
    ctr_next = ctr;
    if (upd_taken && ctr != 2'b11)       ctr_next = ctr + 2'd1;
    else if (!upd_taken && ctr != 2'b00) ctr_next = ctr - 2'd1;
  end

  // counters / payload: no reset needed (prediction-only state)
  always_ff @(posedge clk) begin
    if (upd_valid && upd_is_cond) bht[u_bi] <= ctr_next;
    if (upd_valid && upd_taken && (upd_is_cond || upd_is_uncond)) begin
      btb_tag[u_ti] <= upd_pc[31:BTB_BITS+2];
      btb_tgt[u_ti] <= upd_target[31:2];
      btb_unc[u_ti] <= upd_is_uncond;
    end
  end

  // valid bits must reset so that power-up garbage never redirects fetch
  always_ff @(posedge clk) begin
    if (rst) begin
      btb_vld <= '0;
    end else if (upd_valid) begin
      if (upd_taken && (upd_is_cond || upd_is_uncond)) btb_vld[u_ti] <= 1'b1;
      else if (upd_invalidate)                         btb_vld[u_ti] <= 1'b0;
    end
  end

`ifndef SYNTHESIS
  initial begin
    for (int i = 0; i < BHT_N; i++) bht[i] = 2'b01;   // weakly not-taken
    for (int i = 0; i < BTB_N; i++) begin
      btb_tag[i] = '0; btb_tgt[i] = '0; btb_unc[i] = 1'b0;
    end
  end
`endif
endmodule
