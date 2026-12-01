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
//   pred_target   = btb_ret ? RAS top : BTB target                         (v2)
//
// v2: return-address stack (RAS). A function return (JALR with rs1 = ra/t0,
// rd not a link register) is called from many sites, so the BTB's "last
// target" is wrong whenever the call site changes (v1 Dhrystone: 23.8 %
// mispredicts). The RAS holds the link addresses of the open calls:
//   * push/pop happen when the call/return COMMITS in EX (non-speculative,
//     so wrong-path instructions can never corrupt it, no checkpointing);
//   * IF sees the stack through a 1-deep bypass of the EX instruction:
//       EX holds a call   -> top = EX pc + 4
//       EX holds a return -> top = entry below the current top
//     The shortest call->return distance in a 5-stage pipe with a 1-cycle
//     redirect is "ret fetched while the call is in EX" (callee body of one
//     instruction), so this one bypass covers every case except a callee
//     whose first instruction is the ret (call still in ID; mispredicts, is
//     still correct).
//   * circular: overflow overwrites the oldest entry, underflow wraps. Both
//     only cost a mispredict (prediction-only state, no reset needed except
//     the pointer).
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
  parameter int BTB_BITS = 5,      // 2^5  = 32 entries
  parameter int RAS_DEPTH = 4      // 0 disables the RAS (v1 behaviour)
) (
  input  logic        clk,
  input  logic        rst,
  // lookup (IF)
  input  logic [31:0] pc,
  output logic        pred_taken,
  output logic        pred_dir,        // v2.1: BHT direction alone (valid even on a BTB miss)
  output logic [31:0] pred_target,
  // update (EX)
  input  logic        upd_valid,
  input  logic [31:0] upd_pc,
  input  logic        upd_is_cond,     // conditional branch (trains BHT)
  input  logic        upd_is_uncond,   // JAL / JALR
  input  logic        upd_taken,
  input  logic [31:0] upd_target,
  input  logic        upd_invalidate,  // non-control instruction mispredicted as taken
  input  logic        upd_is_call,     // committing a call  (push upd_link)
  input  logic        upd_is_ret,      // committing a return (pop)
  input  logic [31:0] upd_link,        // pc + 4 of the call
  // RAS bypass: the instruction currently in EX (commits this cycle unless flushed)
  input  logic        ex_call,
  input  logic        ex_ret,
  input  logic [31:0] ex_link,
  output logic [31:0] ras_top_o        // RAS top as IF/ID see it (used by the ID-stage return redirect)
);
  localparam int BHT_N = 1 << BHT_BITS;
  localparam int BTB_N = 1 << BTB_BITS;
  localparam int TAG_W = 32 - BTB_BITS - 2;

  logic [1:0]        bht      [BHT_N];
  logic [TAG_W-1:0]  btb_tag  [BTB_N];
  logic [29:0]       btb_tgt  [BTB_N];
  logic              btb_unc  [BTB_N];
  logic              btb_ret  [BTB_N];
  logic [BTB_N-1:0]  btb_vld;

  // ------------------------------------------------------------------ lookup
  logic [BHT_BITS-1:0] l_bi;
  logic [BTB_BITS-1:0] l_ti;
  logic                l_hit;
  // lookup read data (from flops in the ASIC form, LUT-RAM in the FPGA form)
  logic [TAG_W-1:0]    l_tag;
  logic [29:0]         l_tgt;
  logic                l_unc, l_ret;
  logic [1:0]          l_bht;
  assign l_bi  = pc[BHT_BITS+1:2];
  assign l_ti  = pc[BTB_BITS+1:2];
  assign l_hit = btb_vld[l_ti] && (l_tag == pc[31:BTB_BITS+2]);
  assign pred_taken  = l_hit && (l_unc || l_bht[1]);
  assign pred_dir    = l_bht[1];
  logic [29:0] ras_top;
  assign pred_target = (RAS_DEPTH > 0 && l_ret) ? {ras_top, 2'b00} : {l_tgt, 2'b00};

  // ------------------------------------------------------------------ RAS
  localparam int RAS_N = (RAS_DEPTH > 0) ? RAS_DEPTH : 1;
  localparam int RAS_W = (RAS_N > 1) ? $clog2(RAS_N) : 1;
  logic [29:0]      ras [RAS_N];
  logic [RAS_W-1:0] tos, tos_m1, tos_p1;
  // depth is a power of two in all supported configs (2/4/8/16), so the
  // pointer simply wraps
  assign tos_m1 = tos - 1'b1;
  assign tos_p1 = tos + 1'b1;
  always_comb begin
    if (ex_call)     ras_top = ex_link[31:2];
    else if (ex_ret) ras_top = ras[tos_m1];
    else             ras_top = ras[tos];
  end
  assign ras_top_o = {ras_top, 2'b00};
  always_ff @(posedge clk) begin
    if (rst) tos <= '0;
    else if (upd_valid && upd_is_call) tos <= tos_p1;
    else if (upd_valid && upd_is_ret)  tos <= tos_m1;
  end
  // v2 clock gating: one ICG per RAS entry (written only by a call)
  for (genvar i = 0; i < RAS_N; i++) begin : g_ras
    logic en, gclk;
    assign en = upd_valid && upd_is_call && (tos_p1 == RAS_W'(i));
    logic [29:0] q;
    clk_gate u_cg (.clk, .en, .gclk);
    always_ff @(posedge gclk) if (onion_pkg::CG || en) q <= upd_link[31:2];
    assign ras[i] = q;
`ifndef SYNTHESIS
    initial q = '0;
`endif
  end

  // ------------------------------------------------------------------ update
  logic [BHT_BITS-1:0] u_bi;
  logic [BTB_BITS-1:0] u_ti;
  logic [1:0]          ctr, ctr_next;
  assign u_bi = upd_pc[BHT_BITS+1:2];
  assign u_ti = upd_pc[BTB_BITS+1:2];

  always_comb begin
    ctr_next = ctr;
    if (upd_taken && ctr != 2'b11)       ctr_next = ctr + 2'd1;
    else if (!upd_taken && ctr != 2'b00) ctr_next = ctr - 2'd1;
  end

  // counters / payload: no reset needed (prediction-only state)
  // v2 clock gating:
  //   BTB: one ICG per entry (57 flops), enabled only when that entry is
  //        (re)written by a taken control transfer.
  //   BHT: one ICG per row of 16 counters (32 flops); the counter inside the
  //        row still has its own enable (a 2-flop ICG would cost more than it
  //        saves).
  logic btb_we;
  assign btb_we = upd_valid && upd_taken && (upd_is_cond || upd_is_uncond);
`ifdef ONION_NO_CG
  // v2.1, FPGA build: BTB payload and BHT written as plain arrays with one
  // synchronous write port and asynchronous reads, so they map to LUT-RAM
  // (BTB 32 x 57 bits ~ 29 RAM32M; BHT 256 x 2 bits, read at the lookup pc
  // and at the update pc ~ 4 RAM64M-class cells) instead of the 2 490 enable
  // flops the per-entry clock-gate form below turns into when the gates are
  // removed. Only btb_vld stays in flops: it needs a reset.
  // The BHT update is a read-modify-write of one counter (ctr = bht[u_bi],
  // ctr_next written back), the same as the ASIC form.
  logic [TAG_W+31:0] btb_ram [BTB_N];     // {tag, target[31:2], unc, ret}
  logic [1:0]        bht_ram [BHT_N];
  always_ff @(posedge clk) begin
    if (btb_we) btb_ram[u_ti] <= {upd_pc[31:BTB_BITS+2], upd_target[31:2], upd_is_uncond, upd_is_ret};
    if (upd_valid && upd_is_cond) bht_ram[u_bi] <= ctr_next;
  end
  logic [TAG_W+31:0] btb_rd;
  assign btb_rd = btb_ram[l_ti];
  assign l_tag  = btb_rd[TAG_W+31:32];
  assign l_tgt  = btb_rd[31:2];
  assign l_unc  = btb_rd[1];
  assign l_ret  = btb_rd[0];
  assign l_bht  = bht_ram[l_bi];
  assign ctr    = bht_ram[u_bi];
`ifndef SYNTHESIS
  initial begin
    for (int i = 0; i < BTB_N; i++) btb_ram[i] = '0;
    for (int i = 0; i < BHT_N; i++) bht_ram[i] = 2'b01;
  end
`endif
`else
  for (genvar t = 0; t < BTB_N; t++) begin : g_btb
    logic en, gclk;
    assign en = btb_we && (u_ti == BTB_BITS'(t));
    logic [TAG_W-1:0] tag_q;
    logic [29:0]      tgt_q;
    logic             unc_q, ret_q;
    clk_gate u_cg (.clk, .en, .gclk);
    always_ff @(posedge gclk) begin
      if (onion_pkg::CG || en) begin
        tag_q <= upd_pc[31:BTB_BITS+2];
        tgt_q <= upd_target[31:2];
        unc_q <= upd_is_uncond;
        ret_q <= upd_is_ret;
      end
    end
    assign btb_tag[t] = tag_q;
    assign btb_tgt[t] = tgt_q;
    assign btb_unc[t] = unc_q;
    assign btb_ret[t] = ret_q;
`ifndef SYNTHESIS
    initial begin tag_q = '0; tgt_q = '0; unc_q = 1'b0; ret_q = 1'b0; end
`endif
  end
  localparam int ROW_BITS = (BHT_BITS > 4) ? 4 : BHT_BITS;   // 16 counters per row
  localparam int NROWS    = 1 << (BHT_BITS - ROW_BITS);
  for (genvar r = 0; r < NROWS; r++) begin : g_bht
    logic en, gclk;
    assign en = upd_valid && upd_is_cond && (u_bi[BHT_BITS-1:ROW_BITS] == (BHT_BITS-ROW_BITS)'(r));
    clk_gate u_cg (.clk, .en, .gclk);
    for (genvar c = 0; c < (1 << ROW_BITS); c++) begin : g_ctr
      localparam int IDX = r * (1 << ROW_BITS) + c;
      logic [1:0] q;
      always_ff @(posedge gclk)
        if (en && u_bi[ROW_BITS-1:0] == ROW_BITS'(c)) q <= ctr_next;
      assign bht[IDX] = q;
`ifndef SYNTHESIS
      initial q = 2'b01;                  // weakly not-taken
`endif
    end
  end

  assign l_tag = btb_tag[l_ti];
  assign l_tgt = btb_tgt[l_ti];
  assign l_unc = btb_unc[l_ti];
  assign l_ret = btb_ret[l_ti];
  assign l_bht = bht[l_bi];
  assign ctr   = bht[u_bi];
`endif

  // valid bits must reset so that power-up garbage never redirects fetch
  always_ff @(posedge clk) begin
    if (rst) begin
      btb_vld <= '0;
    end else if (upd_valid) begin
      if (upd_taken && (upd_is_cond || upd_is_uncond)) btb_vld[u_ti] <= 1'b1;
      else if (upd_invalidate)                         btb_vld[u_ti] <= 1'b0;
    end
  end

endmodule
