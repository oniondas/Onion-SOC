// =============================================================================
// core.sv — OnionSoC RV32IM 5-stage in-order pipeline
// -----------------------------------------------------------------------------
//   IF ─► ID ─► EX ─► MEM ─► WB
//
//   IF : PC, I-cache lookup, BHT/BTB prediction (next-PC chosen in same cycle)
//   ID : decode, register read (write-through), load-use hazard detection
//   EX : operand forwarding, ALU, branch resolve, MDU, CSR access,
//        exception/interrupt commit point (precise traps), D-cache index read
//   MEM: D-cache tag check/data, store write, uncached peripheral access,
//        load alignment, FENCE.I (D-flush + I-invalidate + refetch)
//   WB : register write, retirement trace
//
// Stall/flush priority (evaluated every cycle):
//   1. g_stall  (D-cache busy in MEM)  → whole pipeline frozen, WB gets bubble
//   2. mem_redirect (FENCE.I complete) → flush IF/ID/EX, refetch pc+4
//   3. EX redirect (trap, MRET, mispredict) → flush IF/ID (and EX if trap)
//   4. mdu_stall (M-op busy in EX)     → hold IF/ID/EX, bubble into MEM
//   5. ld_use   (load in EX feeds ID)  → hold IF/ID, bubble into EX
//   6. IF miss                         → bubble into ID
//
// Why EX is the commit point: every instruction older than EX can no longer
// fault (MEM accesses are already address-checked, bus errors are not
// reported in v1), so killing EX and younger stages gives precise traps with
// no reorder buffer.
// =============================================================================
module core
(
  input  logic        clk,
  input  logic        rst,
  // ---- I-cache
  output logic [31:0] ic_addr_next,   // address the I-cache arrays read this edge
  output logic [31:0] ic_addr_cur,    // PC currently in IF
  input  logic        ic_valid,       // instruction for ic_addr_cur available
  input  logic [31:0] ic_instr,
  input  logic        ic_fault,       // fetch from non-executable region
  output logic        ic_invalidate,
  // ---- D-cache
  output logic [31:0] dc_addr_next,
  output logic        dc_req,         // MEM stage has load/store
  output logic        dc_we,
  output logic [3:0]  dc_be,
  output logic [31:0] dc_addr,
  output logic [31:0] dc_wdata,
  output logic        dc_flush,       // FENCE.I in MEM
  input  logic [31:0] dc_rdata,
  input  logic        dc_stall,
  // ---- interrupts / time
  input  logic        irq_msip,
  input  logic        irq_mtip,
  input  logic        irq_meip,
  input  logic [63:0] mtime,
  output logic        sleep_o,        // v2: core clock stopped by WFI
  output logic        wake_o,         // v2.2: an enabled interrupt is pending (PMU stop exit)
  input  logic        sleep_on_exit,  // v2.2: PMU CTRL.SLEEPONEXIT
  // ---- v2.2 CLIC (rtl/periph/clic.sv): best pending interrupt, registered
  input  logic        clic_valid,
  input  logic [4:0]  clic_id,
  input  logic [7:0]  clic_level,
  input  logic        clic_shv,
  output logic        clic_ack,
  output logic [4:0]  clic_ack_id,
  // ---- v2 debug (RISC-V External Debug Support 0.13: halt / resume / step,
  //      abstract register access; driven by rtl/debug/dm.sv)
  input  logic        dbg_haltreq,
  input  logic        dbg_resumereq,  // level, held by the DM until dbg_resumeack
  output logic        dbg_halted,     // halted, pipeline drained, D-cache written back
  output logic        dbg_resumeack,  // one-cycle pulse when the hart resumes
  input  logic        dbg_reg_req,    // register access, only while dbg_halted
  input  logic        dbg_reg_we,
  input  logic [15:0] dbg_reg_addr,   // abstract regno: 0x1000+i GPR, 0x0000-0x0FFF CSR
  input  logic [31:0] dbg_reg_wdata,
  output logic [31:0] dbg_reg_rdata,  // combinational, same cycle as dbg_reg_req
  output logic        dbg_reg_err     // unknown register / read-only CSR written
);

  // ===========================================================================
  // Pipeline registers
  // ===========================================================================
  typedef struct packed {
    logic        valid;
    logic [31:0] pc;
    logic [31:0] instr;
    logic        pred_taken;
    logic [31:0] pred_target;
    logic        fault;
    logic        bht_t;      // v2.1: BHT direction bit, read in IF even on a BTB miss
    logic        vec;        // v2.2: failed CLIC vector-table fetch (fault = 1)
  } if_id_t;

  typedef struct packed {
    logic        valid;
    logic [31:0] pc;
    logic [31:0] instr;
    onion_pkg::ctrl_t       c;
    logic [31:0] rs1_val;
    logic [31:0] rs2_val;
    logic [31:0] rs3_val;    // v2.2: rd, the accumulator of a SIMD dot product
    logic        pred_taken;
    logic [31:0] pred_target;
    logic        fault;
    logic        vec;        // v2.2: see if_id_t
    logic        late;       // v2.1: branch whose operand comes from the load ahead of it
    logic        late_a;     //       rs1 / rs2 is that load's rd
    logic        late_b;
  } id_ex_t;

  typedef struct packed {
    logic        valid;
    logic [31:0] pc;
    logic [31:0] instr;
    logic        rf_we;
    logic [4:0]  rd;
    logic [31:0] result;     // ALU / PC+4 / CSR / MDU result
    logic        is_load;
    logic        is_store;
    logic [1:0]  mem_size;
    logic        mem_unsigned;
    logic [31:0] addr;
    logic [31:0] wdata;      // lane-replicated store data
    logic [3:0]  be;
    logic        is_fencei;
    logic        is_mul;     // v2: product in {addr, result}, selected in MEM
    logic        mul_hi;
    logic [63:0] mul_c;      // v2.1: carry vector; {addr, result} holds the sum vector
    logic        late;       // v2.1: late branch, resolved in MEM: result = pc+4,
    logic        late_a;     //       addr = taken target, wdata = the operand that is
    logic        late_b;     //       not the load's (late_a/b: which one IS the load's)
    logic        pred_taken; //       prediction it was fetched with
    logic        tgt_ok;     //       predicted target == pc + imm (checked in EX)
    logic        pmp_bad;    // v2.2: load/store denied by the PMP (checked in EX, trapped in MEM)
    logic        ls_mis;     // v2.2: load/store address misaligned (same: trapped in MEM)
  } ex_mem_t;

  typedef struct packed {
    logic        valid;
    logic [31:0] pc;
    logic [31:0] instr;
    logic        rf_we;
    logic [4:0]  rd;
    logic [31:0] data;
  } mem_wb_t;

  if_id_t  d_q;
  id_ex_t  e_q;
  ex_mem_t m_q;
  mem_wb_t w_q;
  logic [31:0] pc_f;

  // control wires (declared early; driven below)
  logic g_stall, mem_redirect, take_trap, mret_take, mispredict, mdu_stall, ld_use;
  logic ex_redirect;
  logic m_late_v, mis_m_u, mis_m, late_hold_u, late_hold, y_replay_u;   // v2.1 late branches
  logic [31:0] m_redirect_pc;
  // "_u" = the same decision assuming the D-cache is NOT stalling. The real
  // signal is `_u && !g_stall`. The I-cache address is driven from the _u
  // versions so the D-cache hit/miss logic is not in the I-cache RAM address
  // path (that was the critical path, see docs/modules/core.md §timing).
  logic mem_redirect_u, take_trap_u, mret_u, mispredict_u, ex_redirect_u, mdu_stall_u;
  logic [31:0] ic_next;
  logic [31:0] ex_redirect_pc, mem_redirect_pc;
  logic ex_commit, ex_advance;
  logic redir_q, mdu_busy;            // v2: registered EX redirect
  logic vf_start, vf_arm_q, vf_wait_q, vf_go_q, vf_dead_q, vec_done;   // v2.2 CLIC vectoring
  logic [31:0] vf_tgt_q;
  logic trap_shv, mret_vec, mret_base;
  logic [31:0] redir_pc_q, exc_pc_q;
  logic        exc_ovr_q;
  // v2 debug state (see the "Debug" section below)
  logic        halted_q, flushed_q, step_armed_q, step_done_q, ebreakm_q, step_q;
  logic [2:0]  dcause_q;
  logic        dprv_m_q;     // v2.2: dcsr.prv, the privilege the hart resumes in
  logic [31:0] dpc_q;
  logic        dbg_take_u, dbg_take, resume_go, id_hold;

  // v2.2: the FPGA build (ONION_NO_CG) has no clock gate to stop the core during WFI,
  // so there "asleep" is a whole-pipeline stall instead: the same freeze a D-cache miss
  // already causes (every pipeline, PC, predictor and CSR update is qualified by
  // !g_stall), and mcycle is held too (csr.sv `hold`). sleep_q is a flop, so this adds
  // one LUT input to g_stall and no logic level. The only behavioural difference to the
  // gated clock: the core resumes one cycle after the wake-up interrupt rises (sleep_q
  // clears on that edge) instead of on it. That cycle exists only on the FPGA and only
  // on a wake-up; CoreMark and every non-WFI program are cycle-identical.
`ifdef ONION_NO_CG
  assign g_stall = dc_stall || sleep_q;
`else
  assign g_stall = dc_stall;
`endif

  // ===========================================================================
  // v2: WFI sleep and the core clock gate
  // ===========================================================================
  // WFI commits like a NOP, but if no enabled interrupt is pending (mip & mie,
  // regardless of mstatus.MIE, as the privileged spec requires) the core then
  // stops its own clock: every core flop except `sleep_q` is on `cclk`, which
  // is gated by "not asleep, or an enabled interrupt is pending". On wake the
  // pipeline simply continues with the instruction after WFI (and takes the
  // interrupt there if MIE = 1). The caches and the rest of the SoC keep their
  // clock, so a refill or bus transaction already in flight completes.
  // WFI only commits when the D-cache is not stalling (ex_advance), so no
  // load/store is half-done when the clock stops. mcycle does not count while
  // asleep (the hart executes no cycles).
  logic sleep_q, irq_wake, cclk, cclk_en;
  assign cclk_en = !sleep_q || irq_wake || dbg_haltreq || rst;
  clk_gate u_cg_core (.clk, .en(cclk_en), .gclk(cclk));
  always_ff @(posedge clk) begin
    if (rst)               sleep_q <= 1'b0;
    else if (sleep_q)      sleep_q <= !irq_wake && !dbg_haltreq;
    else if (ex_advance && e_q.c.is_wfi && !irq_wake && !dbg_haltreq && !step_armed_q) sleep_q <= 1'b1;
    // v2.2 sleep-on-exit: an MRET back to the base level sleeps instead of
    // running the code at mepc. The redirect to mepc is already registered
    // (redir_q), so on wake-up fetch simply continues there, and the
    // interrupt that woke the hart is taken on the first instruction.
    else if (mret_take && sleep_on_exit && mret_base && !irq_wake && !dbg_haltreq && !step_armed_q)
      sleep_q <= 1'b1;
  end
  assign sleep_o = sleep_q;
  assign wake_o  = irq_wake;

  // ===========================================================================
  // IF
  // ===========================================================================
  logic        bp_taken, bp_dir;
  logic [31:0] bp_target;
  logic        fetch_ok;
  logic [31:0] pc_next;

  // branch-predictor update signals from EX
  logic        bpu_valid, bpu_cond, bpu_uncond, bpu_taken, bpu_inval;
  logic [31:0] bpu_pc, bpu_target;
  logic        bpu_call, bpu_ret, ex_is_call, ex_is_ret, ex_is_mul;
  logic [31:0] pc_plus4, ras_top;
  logic        id_redirect_u, id_redirect;
  logic [31:0] id_redirect_pc;

  bpred u_bpred (
    .clk(cclk), .rst,
    .pc            (pc_f),
    .pred_taken    (bp_taken),
    .pred_dir      (bp_dir),
    .pred_target   (bp_target),
    .upd_valid     (bpu_valid),
    .upd_pc        (bpu_pc),
    .upd_is_cond   (bpu_cond),
    .upd_is_uncond (bpu_uncond),
    .upd_taken     (bpu_taken),
    .upd_target    (bpu_target),
    .upd_invalidate(bpu_inval),
    .upd_is_call   (bpu_call),
    .upd_is_ret    (bpu_ret),
    .upd_link      (pc_plus4),
    .ex_call       (e_q.valid && ex_is_call),
    .ex_ret        (e_q.valid && ex_is_ret),
    .ex_link       (pc_plus4),
    .ras_top_o     (ras_top)
  );

  assign fetch_ok = ic_valid || ic_fault;

  // v2.2: PMP check of the fetch (execute permission, current privilege).
  // Only consulted when the I-cache has the word: a refill of a line the
  // hart may not execute is a harmless read of ROM/SRAM, and keeping the
  // check out of fetch_ok keeps the PMP out of the I-cache address path.
  // A denied fetch becomes a NOP marked `fault`, which EX turns into an
  // instruction access fault (cause 1), exactly like ic_fault.
  logic        priv_m, dpriv_m, mstatus_tw, if_fault, pmp_x_ok;
  logic [63:0] pmp_cfg;
  logic [255:0] pmp_addr;
  pmp #(.NREG(8)) u_pmp_if (.cfg(pmp_cfg), .addr_r(pmp_addr), .addr(pc_f), .priv_m(priv_m),
                            .acc(3'b100), .ok(pmp_x_ok));
  assign if_fault = ic_fault || (ic_valid && !pmp_x_ok);

  // speculative (stall-independent) next PC for the I-cache RAM read
  // v2: the EX redirect (mispredict / trap / MRET) is REGISTERED (redir_q)
  // before it steers fetch. In v1 the post-route critical path was
  //   e_q → forwarding → branch compare → mispredict → next-PC mux → I-cache
  //   RAM address (36-38 levels, 11.0 ns of 12.5 ns at tt)
  // Registering cuts it after the compare; the cost is one extra bubble per
  // EX redirect (2 → 3 cycles). EX still flushes ID/EX combinationally in the
  // detecting cycle (those paths end at local valid flops), and the
  // wrong-path instruction fetched during that cycle is dropped one cycle
  // later by redir_q. Nothing in this mux now depends on the EX compare.
  always_comb begin
    if (rst)                 ic_next = onion_pkg::RESET_PC;
    else if (mem_redirect_u) ic_next = mem_redirect_pc;
    else if (redir_q)        ic_next = exc_ovr_q ? exc_pc_q : redir_pc_q;
    else if (vf_go_q)        ic_next = vf_tgt_q;           // v2.2: CLIC vector pointer
    else if (vf_wait_q || vf_dead_q) ic_next = pc_f;       //       table word in IF
    else if (mdu_busy || id_hold || late_hold_u) ic_next = pc_f;
    else if (id_redirect_u)  ic_next = id_redirect_pc;
    else if (!fetch_ok)      ic_next = pc_f;
    else if (bp_taken)       ic_next = bp_target;
    else                     ic_next = pc_f + 32'd4;
  end

  // architectural next PC: identical to ic_next unless the D-cache stalls
  assign pc_next = (g_stall && !rst) ? pc_f : ic_next;

  always_ff @(posedge cclk) begin
    if (rst) pc_f <= onion_pkg::RESET_PC;
    else     pc_f <= pc_next;
  end

  always_ff @(posedge cclk) begin
    if (rst)            redir_q <= 1'b0;
    else if (!g_stall)  redir_q <= ex_redirect && !mem_redirect;
    if (!g_stall) begin
      redir_pc_q <= ex_redirect_pc;
      // exception trap or late-branch replay: target chosen here, not in EX
      exc_ovr_q  <= ex_act_u && !mis_m_u && !dbg_take_u && exc;
      exc_pc_q   <= m_late_v ? e_q.pc : tvec_exc;
    end
  end

  assign ic_addr_next = ic_next;
  assign ic_addr_cur  = pc_f;

  // ---- v2.2: CLIC hardware vectoring (Smclicshv)
  // A hardware-vectored interrupt (or an MRET with mcause.minhv = 1) redirects
  // fetch to the table entry (mtvt + 4·id, or mepc). The word fetched there is
  // a pointer, not an instruction: it is captured into vf_tgt_q and fetch is
  // redirected once more, to the handler. Registering the pointer keeps the
  // I-cache data output out of the I-cache address path (the critical path of
  // v1). Timing, trap in EX at t: t+1 redirect, t+2 table word in IF,
  // t+3 redirect to the handler, t+4 handler in IF, t+6 handler in EX
  // (two cycles more than a jump to a fixed vector, and no software dispatch).
  // The pipeline is empty during this (everything younger was flushed by the
  // trap), so nothing else can redirect fetch meanwhile. If the table fetch
  // faults (PMP, or a non-executable region), the word goes down the pipe as a
  // faulting NOP marked `vec`, EX raises an instruction access fault with
  // mepc = table address, and mcause.minhv stays 1 so MRET can retry.
  assign vec_done = vf_wait_q && fetch_ok && !if_fault && !g_stall;
  always_ff @(posedge cclk) begin
    if (rst) begin
      vf_arm_q  <= 1'b0;
      vf_wait_q <= 1'b0;
      vf_go_q   <= 1'b0;
      vf_dead_q <= 1'b0;
    end else if (!g_stall) begin
      vf_arm_q <= vf_start;
      vf_go_q  <= 1'b0;
      if (mem_redirect || (ex_redirect && !vf_start)) begin
        vf_wait_q <= 1'b0;
        vf_dead_q <= 1'b0;
      end else if (vf_arm_q) begin
        vf_wait_q <= 1'b1;
      end else if (vf_wait_q && fetch_ok) begin
        vf_wait_q <= 1'b0;
        vf_go_q   <= !if_fault;
        vf_dead_q <= if_fault;
      end
    end
    if (vec_done) vf_tgt_q <= {ic_instr[31:1], 1'b0};
  end

  // IF → ID
  always_ff @(posedge cclk) begin
    if (rst) begin
      d_q.valid <= 1'b0;
    end else if (g_stall) begin
      d_q <= d_q;
    end else if (mem_redirect || ex_redirect || redir_q) begin
      d_q.valid <= 1'b0;
    end else if (mdu_stall || id_hold || late_hold) begin
      d_q <= d_q;
    end else if (id_redirect) begin
      d_q.valid <= 1'b0;      // the instruction in IF is the wrong path
    end else if (vf_wait_q || vf_go_q || vf_dead_q || vf_arm_q) begin
      // v2.2: a vector-table word is not an instruction; only a failed
      // table fetch goes down the pipe (as a fault)
      d_q.valid       <= vf_wait_q && fetch_ok && if_fault;
      d_q.pc          <= pc_f;
      d_q.instr       <= onion_pkg::NOP_INSTR;
      d_q.pred_taken  <= 1'b0;
      d_q.fault       <= 1'b1;
      d_q.vec         <= 1'b1;
    end else if (fetch_ok) begin
      d_q.valid       <= 1'b1;
      d_q.pc          <= pc_f;
      d_q.instr       <= if_fault ? onion_pkg::NOP_INSTR : ic_instr;
      d_q.pred_taken  <= bp_taken && !if_fault;
      d_q.pred_target <= bp_target;
      d_q.fault       <= if_fault;
      d_q.vec         <= 1'b0;
      d_q.bht_t       <= bp_dir;
    end else begin
      d_q.valid <= 1'b0;
    end
  end

  // ===========================================================================
  // ID
  // ===========================================================================
  onion_pkg::ctrl_t       d_ctrl;
  logic [31:0] rf_rd1, rf_rd2, rf_rd3;

  decoder u_dec (.instr(d_q.instr), .ctrl(d_ctrl));

  // debug: while halted, ID is frozen, so read port 1 and the write port are
  // lent to the Debug Module (abstract command "access register")
  logic dbg_gpr, dbg_gpr_we;
  assign dbg_gpr    = halted_q && dbg_reg_req && dbg_reg_addr[15:5] == 11'h080;   // 0x1000..0x101F
  assign dbg_gpr_we = dbg_gpr && dbg_reg_we;
  regfile u_rf (
    .clk(cclk),
    .ra1 (halted_q ? dbg_reg_addr[4:0] : d_ctrl.rs1), .ra2 (d_ctrl.rs2), .ra3 (d_ctrl.rd),
    .rd1 (rf_rd1),     .rd2 (rf_rd2),     .rd3 (rf_rd3),
    .we  ((w_q.valid && w_q.rf_we) || dbg_gpr_we),
    .wa  (dbg_gpr_we ? dbg_reg_addr[4:0] : w_q.rd),
    .wd  (dbg_gpr_we ? dbg_reg_wdata : w_q.data)
  );

  // load-use: the load in EX produces data at the end of MEM, so a consumer in
  // ID must wait one cycle and then receives it via the WB→EX forward.
  // v2.1: a multiply no longer uses this interlock. Its full product is
  // already in the EX/MEM register at the start of MEM, so it is forwarded
  // from MEM like an ALU result (see m_fwd_val below).
  logic lu_a, lu_b, lu_c, late_ok;
  assign lu_a   = d_ctrl.use_rs1 && d_ctrl.rs1 == e_q.c.rd;
  assign lu_b   = d_ctrl.use_rs2 && d_ctrl.rs2 == e_q.c.rd;
  assign lu_c   = d_ctrl.use_rs3 && d_ctrl.rd  == e_q.c.rd;    // v2.2: SIMD accumulator
  // v2.1: a conditional branch fed by the load directly ahead of it does NOT
  // wait here. It enters EX marked `late`, rides through EX unresolved, and is
  // resolved one stage later in MEM, where the load's data is already in the
  // MEM/WB register (see "Late branches" below). Profiling: 66 % of v2's
  // CoreMark load-use stall cycles were exactly this pair (`lw; beqz`).
  // Excluded (they stall as before): a branch whose target is misaligned
  // (it would have to trap if taken, which needs the direction in EX), an
  // illegal encoding, a fetch fault, and single-step mode.
  assign late_ok = d_q.valid && e_q.valid && e_q.c.is_load && (e_q.c.rd != 5'd0) && (lu_a || lu_b) &&
                   d_ctrl.is_branch && !d_ctrl.illegal && !d_ctrl.imm[1] && !d_q.fault &&
                   !step_armed_q && !step_done_q;
  assign ld_use = d_q.valid && e_q.valid && (e_q.c.is_load || (ex_is_mul && mul_hi)) && (e_q.c.rd != 5'd0) &&
                  (lu_a || lu_b || lu_c) && !late_ok;

  // ---- v2: ID-stage redirect for JAL and returns the BTB did not predict
  // A JAL's target (pc + imm) and a return's target (RAS top) are known in ID,
  // one cycle before EX. If IF did not already predict them taken (BTB miss,
  // usually a conflict in the 32-entry direct-mapped BTB), redirect fetch from
  // ID: 1 bubble instead of the 2 an EX redirect costs. The instruction then
  // enters EX marked "predicted taken" with that target, so EX's mispredict
  // check still guards it (a wrong RAS entry is caught and corrected there).
  // Only done when ID actually advances this cycle (no ld_use / MDU stall /
  // older redirect), so there is no "redirect already done" state to keep.
  logic id_rd_link, id_rs1_link, id_is_ret, id_try;
  assign id_rd_link  = (d_ctrl.rd  == 5'd1) || (d_ctrl.rd  == 5'd5);
  assign id_rs1_link = (d_ctrl.rs1 == 5'd1) || (d_ctrl.rs1 == 5'd5);
  assign id_is_ret   = d_ctrl.is_jalr && id_rs1_link && !id_rd_link;
  // v2.1: also conditional branches that missed the BTB but whose BHT counter
  // says "taken". The BHT is indexed by pc alone, so IF reads it even on a BTB
  // miss; the bit rides along in d_q.bht_t. Profiling showed 58 % of v2's
  // CoreMark mispredicts were exactly this case (taken branch, BTB conflict,
  // predicted not-taken): each cost the full 3-cycle EX redirect, and now
  // costs the 1-cycle ID redirect when the BHT is right. If the BHT is wrong
  // the branch enters EX predicted taken and EX corrects it as before, so the
  // change only moves cost, it cannot break correctness. Target = pc + imm,
  // the adder JAL already uses here.
  assign id_try      = d_q.valid && !d_q.pred_taken && !d_q.fault &&
                       (d_ctrl.is_jal || id_is_ret || (d_ctrl.is_branch && d_q.bht_t));
  assign id_redirect_pc = (d_ctrl.is_jal || d_ctrl.is_branch) ? (d_q.pc + d_ctrl.imm) : ras_top;
  // (no ex_redirect term: if EX redirects this cycle it flushes ID/EX anyway,
  // and redir_q overrides fetch next cycle; keeps the EX compare out of here)
  assign id_redirect_u  = id_try && !mem_redirect_u && !redir_q && !mdu_busy && !id_hold && !late_hold_u;
  assign id_redirect    = id_redirect_u && !g_stall;

  // ===========================================================================
  // EX
  // ===========================================================================
  logic [31:0] fwd_a, fwd_b, fwd_c;   // forwarded rs1 / rs2 / rd (accumulator) values
  logic [31:0] op_a, op_b, alu_y;
  logic        m_fwd_ok;

  // MEM-stage result is forwardable unless it is a load (data not ready yet).
  // v2.1 (variant C2): a MUL (low word) IS forwardable from MEM. Its EX/MEM
  // register holds the carry-save pair (S in {addr, result}, C in mul_c), and
  // the low 32 bits of S + C need only a 32-bit add of two flop outputs,
  // which is cheaper than the 64-bit add that feeds the load-data path. The
  // high word (MULH/MULHSU/MULHU) needs the carry out of the low half, i.e.
  // the full 64-bit add, so it keeps load latency (ld_use above). Post-route
  // global-route STA (tt) showed this add is not on the critical path
  // (reg-to-reg slack at 12.5 ns: 4.14 ns vs 3.93 ns without it), and it
  // recovers the -O2 cost of the split multiplier (CoreMark -O2 +2.7 %).
  assign m_fwd_ok = m_q.valid && m_q.rf_we && !m_q.is_load && !(m_q.is_mul && m_q.mul_hi);
  logic [31:0] m_fwd_val;
  assign m_fwd_val = m_q.is_mul ? (m_q.result + m_q.mul_c[31:0]) : m_q.result;

  always_comb begin
    fwd_a = e_q.rs1_val;
    if (m_fwd_ok && m_q.rd == e_q.c.rs1)                    fwd_a = m_fwd_val;
    else if (w_q.valid && w_q.rf_we && w_q.rd == e_q.c.rs1) fwd_a = w_q.data;
    if (e_q.c.rs1 == 5'd0) fwd_a = 32'd0;
    fwd_b = e_q.rs2_val;
    if (m_fwd_ok && m_q.rd == e_q.c.rs2)                    fwd_b = m_fwd_val;
    else if (w_q.valid && w_q.rf_we && w_q.rd == e_q.c.rs2) fwd_b = w_q.data;
    if (e_q.c.rs2 == 5'd0) fwd_b = 32'd0;
    fwd_c = e_q.rs3_val;
    if (m_fwd_ok && m_q.rd == e_q.c.rd)                     fwd_c = m_fwd_val;
    else if (w_q.valid && w_q.rf_we && w_q.rd == e_q.c.rd)  fwd_c = w_q.data;
    if (e_q.c.rd == 5'd0) fwd_c = 32'd0;
  end

  always_comb begin
    unique case (e_q.c.src_a)
      onion_pkg::SRCA_PC:   op_a = e_q.pc;
      onion_pkg::SRCA_ZERO: op_a = 32'd0;
      default:   op_a = fwd_a;
    endcase
    op_b = (e_q.c.src_b == onion_pkg::SRCB_IMM) ? e_q.c.imm : fwd_b;
  end

  alu u_alu (.op(e_q.c.alu_op), .a(op_a), .b(op_b), .y(alu_y));

  // ---- v2: Zba/Zbb unit (result joins the EX result mux only)
  logic [31:0] bmu_y;
  logic        eq, lt, ltu;
  bmu u_bmu (.op(e_q.c.bmu_op), .a(fwd_a), .b(op_b), .lt(lt), .ltu(ltu), .y(bmu_y));

  // ---- branch / jump resolution
  logic        br_cond, act_taken, is_ctrl;
  logic [31:0] br_target, act_target;

  assign eq  = (fwd_a == fwd_b);
  assign lt  = ($signed(fwd_a) < $signed(fwd_b));
  assign ltu = (fwd_a < fwd_b);
  always_comb begin
    unique case (e_q.c.funct3)
      3'b000:  br_cond = eq;
      3'b001:  br_cond = !eq;
      3'b100:  br_cond = lt;
      3'b101:  br_cond = !lt;
      3'b110:  br_cond = ltu;
      default: br_cond = !ltu;   // 3'b111 (010/011 are illegal)
    endcase
  end

  assign pc_plus4   = e_q.pc + 32'd4;
  assign br_target  = e_q.pc + e_q.c.imm;                          // JAL & branches
  assign is_ctrl    = e_q.c.is_branch || e_q.c.is_jal || e_q.c.is_jalr;
  assign act_taken  = e_q.c.is_jal || e_q.c.is_jalr || (e_q.c.is_branch && br_cond);
  assign act_target = e_q.c.is_jalr ? ((fwd_a + e_q.c.imm) & ~32'd1) : br_target;

  // ---- MDU
  logic        mdu_done;
  logic [31:0] mdu_res;
  logic        mdu_req;
  logic        mul_hi, booth_hi;
  logic [63:0] mul_s, mul_c, booth_s, booth_c;
  mul u_mul (.op(e_q.c.mdu_op), .a(fwd_a), .b(fwd_b), .sum(booth_s), .carry(booth_c), .want_hi(booth_hi));
  // v2.2 packed SIMD (simd.sv). Lane ops return in EX through ex_result; dot
  // products leave EX as a carry-save pair in the multiplier's fields, so
  // MEM's adder, the MUL forward and the MUL result select finish them.
  logic [31:0] simd_y, simd_s, simd_c;
  simd u_simd (.op(e_q.c.simd_op), .bmode(e_q.c.simd_b), .su(e_q.c.simd_su), .acc(e_q.c.use_rs3),
               .a(fwd_a), .b(op_b), .c(fwd_c), .y(simd_y), .mac_s(simd_s), .mac_c(simd_c));
  assign ex_is_mul = (e_q.c.is_mdu && !e_q.c.mdu_op[2]) || e_q.c.is_pmac;
  assign mul_hi    = booth_hi && !e_q.c.is_pmac;
  assign mul_s     = e_q.c.is_pmac ? {32'd0, simd_s} : booth_s;
  assign mul_c     = e_q.c.is_pmac ? {32'd0, simd_c} : booth_c;
  assign mdu_req   = e_q.valid && e_q.c.is_mdu && e_q.c.mdu_op[2] && !late_hold_u;   // divides only
  assign mdu_stall_u = mdu_req && !mdu_done && !take_trap_u && !dbg_take_u && !mem_redirect_u;
  assign mdu_stall   = mdu_stall_u && !g_stall;
  assign mdu_busy    = mdu_req && !mdu_done;    // fetch hold (no trap terms: see ic_next)

  mdu u_mdu (
    .clk(cclk), .rst,
    .req    (mdu_req && !g_stall && !take_trap && !dbg_take && !mem_redirect),
    .op     (e_q.c.mdu_op),
    .a      (fwd_a),
    .b      (fwd_b),
    .kill   (!g_stall && (take_trap || dbg_take || mem_redirect || mis_m)),
    .ack    (ex_advance),
    .done   (mdu_done),
    .result (mdu_res)
  );

  // ---- CSR + traps
  logic [31:0] csr_rdata, tvec_exc, tvec_irq, mepc;
  logic        csr_illegal, irq_pending;
  logic [4:0]  irq_cause;
  logic        exc;
  logic [4:0]  exc_cause;
  logic [31:0] exc_tval;
  logic        misalign_ls, misalign_tgt;
  logic [31:0] ls_addr;

  assign ls_addr = alu_y;     // base + offset computed by the ALU (ADD)
  always_comb begin
    unique case (e_q.c.mem_size)
      2'd1:    misalign_ls = ls_addr[0];
      2'd2:    misalign_ls = |ls_addr[1:0];
      default: misalign_ls = 1'b0;
    endcase
    misalign_ls = misalign_ls && (e_q.c.is_load || e_q.c.is_store);
  end
  assign misalign_tgt = act_taken && (act_target[1:0] != 2'b00);

  // v2.2: PMP check of loads/stores, at the effective privilege (MPRV).
  // The comparators sit behind the address adder, so their result is only
  // registered here (m_q.pmp_bad) and the access fault is raised from MEM,
  // one cycle later (see mem_trap below). In EX the check would have fed the
  // trap decision and everything it fans out to: the first Vivado run of M1
  // lost 18 % of Fmax that way.
  // A misaligned load/store (misalign_ls above) is handled the same way
  // (m_q.ls_mis): the Vivado run of M2 showed the next worst path running
  // MEM forward -> address adder -> exc -> pipeline flush. With both in MEM,
  // `exc` in EX no longer depends on a load/store address at all. Priority
  // is kept: misaligned beats access fault (privileged spec, Table 3.7).
  logic pmp_d_ok, pmp_fault, priv_illegal, pmp_csr_wr;
  pmp #(.NREG(8)) u_pmp_d (.cfg(pmp_cfg), .addr_r(pmp_addr), .addr(ls_addr), .priv_m(dpriv_m),
                           .acc({1'b0, e_q.c.is_store, !e_q.c.is_store}), .ok(pmp_d_ok));
  assign pmp_fault = (e_q.c.is_load || e_q.c.is_store) && !pmp_d_ok;
  // MRET in U-mode, and WFI in U-mode with mstatus.TW = 1, are illegal
  assign priv_illegal = !priv_m && (e_q.c.is_mret || (e_q.c.is_wfi && mstatus_tw));
  // a write to a PMP CSR changes what may be fetched: refetch everything
  // younger (the spec requires PMP changes to apply to the next instruction)
  assign pmp_csr_wr = e_q.c.csr_wr && e_q.c.csr_op != onion_pkg::CSR_NONE &&
                      e_q.c.csr_addr[11:5] == 7'b0011_101;          // 0x3A0..0x3BF

  // exception priority within one instruction (privileged spec Table 3.7)
  always_comb begin
    exc       = 1'b1;
    exc_cause = onion_pkg::EXC_ILLEGAL;
    exc_tval  = 32'd0;
    if (e_q.fault) begin
      exc_cause = onion_pkg::EXC_IACCESS;  exc_tval = e_q.pc;
    end else if (e_q.c.illegal || csr_illegal || priv_illegal) begin
      exc_cause = onion_pkg::EXC_ILLEGAL;  exc_tval = e_q.instr;
    end else if (e_q.c.is_ecall) begin
      exc_cause = priv_m ? onion_pkg::EXC_ECALL_M : onion_pkg::EXC_ECALL_U;
    end else if (e_q.c.is_ebreak) begin
      exc_cause = onion_pkg::EXC_BREAKPOINT; exc_tval = e_q.pc;
    end else if (misalign_tgt) begin
      exc_cause = onion_pkg::EXC_IADDR_MISALIGN; exc_tval = act_target;
    end else begin
      exc = 1'b0;
    end
  end

  logic ex_act_u, ex_commit_u;
  assign ex_act_u    = e_q.valid && !mem_redirect_u && !late_hold_u;
  // debug entry has priority over exceptions and interrupts (the instruction
  // in EX is not executed and becomes dpc); interrupts are masked while
  // single-stepping (dcsr.stepie = 0)
  assign dbg_take_u  = ex_act_u && !halted_q && !m_late_v &&
                       (dbg_haltreq || step_done_q || (e_q.c.is_ebreak && ebreakm_q));
  assign dbg_take    = dbg_take_u && !g_stall;
  assign take_trap_u = ex_act_u && !dbg_take_u && !m_late_v &&
                       (exc || (irq_pending && !step_armed_q && !step_done_q));
  // v2.1: an instruction behind an unresolved late branch that would trap is
  // flushed and refetched (it traps for real once the branch has resolved).
  assign y_replay_u  = ex_act_u && m_late_v && exc;
  assign mret_u      = ex_act_u && !take_trap_u && !dbg_take_u && e_q.c.is_mret;
  assign ex_commit_u = ex_act_u && !take_trap_u && !dbg_take_u && !mis_m_u && !y_replay_u;
  assign take_trap   = take_trap_u && !g_stall;
  assign mret_take   = mret_u && !g_stall;
  assign ex_commit   = ex_commit_u && !g_stall;
  assign ex_advance= ex_commit && !mdu_stall;

  // mispredict: wrong direction, wrong target, or a non-control instruction
  // that the BTB claimed was a taken branch.
  assign mispredict_u = ex_commit_u && !e_q.late && (
      is_ctrl ? ((act_taken != e_q.pred_taken) || (act_taken && act_target != e_q.pred_target))
              : e_q.pred_taken);
  assign mispredict    = mispredict_u && !g_stall;

  logic pmp_refetch_u;
  assign pmp_refetch_u = ex_commit_u && pmp_csr_wr;
  assign ex_redirect_u = take_trap_u || mret_u || mispredict_u || dbg_take_u || mis_m_u || y_replay_u ||
                         pmp_refetch_u;
  assign ex_redirect   = ex_redirect_u && !g_stall;
  // Redirect target. v2.2: everything that depends on `exc` (an exception in
  // EX; of the address-dependent ones only a misaligned jump target is left) is resolved one
  // cycle later. ex_redirect_pc assumes no exception; exc_ovr_q / exc_pc_q
  // record that an exception (or a late-branch replay, which also depends on
  // exc) overrides it, and IF picks between the two registered values. The
  // only exc-dependent logic left in EX ends at single flops (redir_q,
  // exc_ovr_q, the CSR trap updates), not at a 32-bit target mux behind the
  // trap-vector adder.
  always_comb begin
    if (mis_m_u)        ex_redirect_pc = m_redirect_pc;   // older than anything in EX
    else if (dbg_take_u) ex_redirect_pc = e_q.pc;          // refetched later
    else if (irq_pending && !m_late_v && !step_armed_q && !step_done_q) ex_redirect_pc = tvec_irq;
    else if (e_q.c.is_mret) ex_redirect_pc = mepc;
    else                ex_redirect_pc = act_taken ? act_target : pc_plus4;
  end

  // debug: while halted (EX holds a bubble) the CSR port is lent to the DM
  logic dbg_csr, dbg_dcsr, dbg_dpc;
  assign dbg_dcsr = dbg_reg_addr == 16'h07B0;
  assign dbg_dpc  = dbg_reg_addr == 16'h07B1;
  assign dbg_csr  = halted_q && dbg_reg_req && dbg_reg_addr[15:12] == 4'h0 && !dbg_dcsr && !dbg_dpc;
  csr u_csr (
    .clk(cclk), .rst,
    .csr_valid   (dbg_csr ? dbg_reg_we : (ex_commit && e_q.c.csr_op != onion_pkg::CSR_NONE)),
    .csr_op      (dbg_csr ? (dbg_reg_we ? onion_pkg::CSR_RW : onion_pkg::CSR_RS) : e_q.c.csr_op),
    .csr_wr      (dbg_csr ? dbg_reg_we : e_q.c.csr_wr),
    .csr_addr    (dbg_csr ? dbg_reg_addr[11:0] : e_q.c.csr_addr),
    .csr_operand (dbg_csr ? (dbg_reg_we ? dbg_reg_wdata : 32'd0) :
                  (e_q.c.csr_imm ? {27'b0, e_q.c.rs1} : fwd_a)),
    .csr_rdata   (csr_rdata),
    .csr_illegal (csr_illegal),
    .trap_take   (take_trap || mem_trap),
    .trap_irq    (!exc && !mem_trap_u),
    .trap_cause  (mem_trap_u ? (m_q.ls_mis ? (m_q.is_store ? onion_pkg::EXC_SADDR_MISALIGN : onion_pkg::EXC_LADDR_MISALIGN)
                                           : (m_q.is_store ? onion_pkg::EXC_SACCESS : onion_pkg::EXC_LACCESS)) :
                  exc ? exc_cause : irq_cause),
    .trap_pc     (mem_trap_u ? m_q.pc : e_q.pc),
    .trap_tval   (mem_trap_u ? m_q.addr : exc ? exc_tval : 32'd0),
    .mret_take   (mret_take),
    .tvec_exc    (tvec_exc),
    .tvec_irq    (tvec_irq),
    .mepc_o      (mepc),
    .irq_msip, .irq_mtip, .irq_meip,
    .irq_pending (irq_pending),
    .irq_wake    (irq_wake),
    .irq_cause   (irq_cause),
    .instret_inc (ex_advance),
    .instret_dec (mem_trap),
    .hold        (sleep_q),
    .mtime,
    .dbg_access  (dbg_csr),
    .priv_set    (resume_go && !g_stall),
    .priv_set_m  (dprv_m_q),
    .priv_m_o    (priv_m),
    .dpriv_m_o   (dpriv_m),
    .tw_o        (mstatus_tw),
    .pmp_cfg_o   (pmp_cfg),
    .pmp_addr_o  (pmp_addr),
    .clic_valid, .clic_id, .clic_level, .clic_shv, .clic_ack, .clic_ack_id,
    .trap_shv_o  (trap_shv),
    .mret_vec_o  (mret_vec),
    .mret_base_o (mret_base),
    .trap_minhv  (!mem_trap_u && exc && e_q.fault && e_q.vec),
    .vec_done    (vec_done)
  );
  assign vf_start = (take_trap && !exc && trap_shv) || (mret_take && mret_vec);

  // branch predictor training
  // v2.1: a late branch trains the predictor from MEM when it resolves. The
  // port is free in that cycle: the instruction then in EX is either held
  // (late_hold) or a non-control instruction that was not predicted taken,
  // and neither of those writes the predictor.
  logic act_m;
  assign bpu_valid  = (m_late_v && !g_stall) || (ex_commit && !e_q.late && (is_ctrl || e_q.pred_taken));
  assign bpu_pc     = m_late_v ? m_q.pc   : e_q.pc;
  assign bpu_cond   = m_late_v ? 1'b1     : e_q.c.is_branch;
  assign bpu_uncond = m_late_v ? 1'b0     : (e_q.c.is_jal || e_q.c.is_jalr);
  assign bpu_taken  = m_late_v ? act_m    : act_taken;
  assign bpu_target = m_late_v ? m_q.addr : act_target;
  assign bpu_inval  = !m_late_v && !is_ctrl && e_q.pred_taken;
  // call/return hints (RISC-V unprivileged spec, JALR hint table): link
  // registers are x1 (ra) and x5 (t0). A JALR with rd = link and rs1 = link
  // (co-routine swap) is treated as a call only.
  logic ex_rd_link, ex_rs1_link;
  assign ex_rd_link  = (e_q.c.rd  == 5'd1) || (e_q.c.rd  == 5'd5);
  assign ex_rs1_link = (e_q.c.rs1 == 5'd1) || (e_q.c.rs1 == 5'd5);
  assign ex_is_call  = (e_q.c.is_jal || e_q.c.is_jalr) && ex_rd_link;
  assign ex_is_ret   = e_q.c.is_jalr && ex_rs1_link && !ex_rd_link;
  assign bpu_call    = ex_is_call && !m_late_v;
  assign bpu_ret     = ex_is_ret && !m_late_v;

  // ---- EX result & store formatting
  logic [31:0] ex_result, st_data;
  logic [3:0]  st_be;
  always_comb begin
    unique case (e_q.c.wb_sel)
      onion_pkg::WB_PC4:  ex_result = pc_plus4;
      onion_pkg::WB_CSR:  ex_result = csr_rdata;
      onion_pkg::WB_MDU:  ex_result = mdu_res;
      onion_pkg::WB_BMU:  ex_result = bmu_y;
      onion_pkg::WB_SIMD: ex_result = simd_y;
      default: ex_result = alu_y;
    endcase
    unique case (e_q.c.mem_size)
      2'd0: begin st_data = {4{fwd_b[7:0]}};  st_be = 4'b0001 << ls_addr[1:0]; end
      2'd1: begin st_data = {2{fwd_b[15:0]}}; st_be = ls_addr[1] ? 4'b1100 : 4'b0011; end
      default: begin st_data = fwd_b;         st_be = 4'b1111; end
    endcase
  end

  // ID → EX
  always_ff @(posedge cclk) begin
    if (rst) begin
      e_q.valid <= 1'b0;
    end else if (g_stall || ((mdu_stall || late_hold) && !ex_redirect)) begin
      // hold, but refresh operands so values forwarded from MEM/WB are not
      // lost when those stages move on (see docs/modules/core.md §hazards)
      e_q.rs1_val <= fwd_a;
      e_q.rs2_val <= fwd_b;
      e_q.rs3_val <= fwd_c;
    end else if (mem_redirect || ex_redirect || id_hold || !d_q.valid) begin
      e_q.valid <= 1'b0;
    end else begin
      e_q.valid       <= 1'b1;
      e_q.pc          <= d_q.pc;
      e_q.instr       <= d_q.instr;
      e_q.c           <= d_ctrl;
      e_q.rs1_val     <= rf_rd1;
      e_q.rs2_val     <= rf_rd2;
      e_q.rs3_val     <= rf_rd3;
      e_q.pred_taken  <= d_q.pred_taken || id_redirect;
      e_q.pred_target <= id_redirect ? id_redirect_pc : d_q.pred_target;
      e_q.fault       <= d_q.fault;
      e_q.vec         <= d_q.vec;
      e_q.late        <= late_ok;
      e_q.late_a      <= late_ok && lu_a;
      e_q.late_b      <= late_ok && lu_b;
    end
  end

  // EX → MEM
  always_ff @(posedge cclk) begin
    if (rst) begin
      m_q.valid <= 1'b0;
    end else if (g_stall) begin
      m_q <= m_q;
    end else if (ex_advance) begin
      m_q.valid        <= 1'b1;
      m_q.pc           <= e_q.pc;
      m_q.instr        <= e_q.instr;
      m_q.rf_we        <= e_q.c.rf_we;
      m_q.rd           <= e_q.c.rd;
      m_q.result       <= ex_is_mul ? mul_s[31:0] : ex_result;
      m_q.is_load      <= e_q.c.is_load;
      m_q.is_store     <= e_q.c.is_store;
      m_q.mem_size     <= e_q.c.mem_size;
      m_q.mem_unsigned <= e_q.c.mem_unsigned;
      m_q.addr         <= ex_is_mul ? mul_s[63:32] : ls_addr;
      m_q.wdata        <= st_data;
      m_q.be           <= st_be;
      m_q.is_fencei    <= e_q.c.is_fencei;
      m_q.is_mul       <= ex_is_mul;
      m_q.mul_hi       <= mul_hi;
      m_q.mul_c        <= mul_c;
      m_q.late         <= e_q.late;
      m_q.late_a       <= e_q.late_a;
      m_q.late_b       <= e_q.late_b;
      m_q.pred_taken   <= e_q.pred_taken;
      m_q.tgt_ok       <= (br_target == e_q.pred_target);
      m_q.pmp_bad      <= pmp_fault;
      m_q.ls_mis       <= misalign_ls;
      if (e_q.late) begin
        m_q.result     <= pc_plus4;
        m_q.addr       <= br_target;
        m_q.wdata      <= e_q.late_a ? fwd_b : fwd_a;   // the operand that is ready
      end
    end else begin
      m_q.valid <= 1'b0;
    end
  end

  // ===========================================================================
  // MEM
  // ===========================================================================
  // The D-cache only consumes addr_next in IDLE; any stall moves it out of IDLE
  // (its FSM then supplies its own RAM address), so no g_stall mux is needed.
  assign dc_addr_next = ls_addr;
  assign dc_req       = m_q.valid && (m_q.is_load || m_q.is_store) && !m_q.pmp_bad && !m_q.ls_mis;
  assign dc_we        = m_q.is_store;
  assign dc_be        = m_q.be;
  assign dc_addr      = m_q.addr;
  assign dc_wdata     = m_q.wdata;
  // debug: once halted and MEM is empty, write back + invalidate the D-cache
  // (as FENCE.I does), so the DM's system-bus accesses see true memory
  logic dbg_fl_go;
  assign dbg_fl_go    = halted_q && !flushed_q && !m_q.valid;
  assign dc_flush     = (m_q.valid && m_q.is_fencei) || dbg_fl_go;

  // resume = a FENCE.I-like redirect to dpc: refetches with the I-cache
  // invalidated, so instructions or software breakpoints the debugger wrote
  // to memory are picked up
  assign resume_go       = dbg_halted && dbg_resumereq;
  // v2.2: PMP access fault, taken in MEM. The load/store never reaches the
  // D-cache (dc_req is blocked), so a denied store writes nothing and a denied
  // I/O load has no side effect. Everything younger is flushed like a FENCE.I
  // redirect, the instruction's write-back is dropped, and the CSRs take the
  // trap with MEM's pc/address. The instruction did pass EX's commit point,
  // so minstret takes back the count it got there (csr.sv instret_dec), which
  // keeps the architectural state identical to a trap in EX (traces still match
  // the ISS). A debug step that ends on it halts at the handler, as it should.
  logic mem_trap_u, mem_trap;
  assign mem_trap_u      = m_q.valid && (m_q.pmp_bad || m_q.ls_mis);
  assign mem_trap        = mem_trap_u && !g_stall;
  assign mem_redirect_u  = (m_q.valid && m_q.is_fencei) || resume_go || mem_trap_u;
  assign mem_redirect    = mem_redirect_u && !g_stall;
  assign mem_redirect_pc = resume_go ? dpc_q : mem_trap_u ? tvec_exc : m_q.pc + 32'd4;
  assign ic_invalidate   = mem_redirect && !mem_trap_u;

  // ===========================================================================
  // v2.1: Late branches (resolved in MEM)
  // ===========================================================================
  // A conditional branch whose operand is the result of the load directly
  // ahead of it skips the load-use stall. When it reaches MEM, that load is in
  // WB and its (aligned, extended) data is the flop w_q.data, so the compare
  // here starts at a register: w_q.data → 32-bit compare → redirect, shorter
  // than EX's own branch path (which starts behind the forwarding mux).
  //   * the target (pc + imm) and its check against the predicted target were
  //     done in EX; only the direction is decided here.
  //   * a mispredict is handled exactly like an EX one (mis_m_u is OR-ed into
  //     ex_redirect_u, registered redirect, IF/ID/EX flushed), so it costs one
  //     cycle more than an EX mispredict (4 instead of 3).
  //   * the instruction Y behind the branch is in EX during this cycle and is
  //     allowed to proceed speculatively only if everything it does in EX can
  //     be undone by not writing EX/MEM: an ALU op, a load, a store, a
  //     multiply, with no prediction attached. Control transfers, CSR and
  //     system instructions, divides, illegal/faulting instructions and
  //     anything the BTB predicted taken wait one cycle in EX (late_hold),
  //     decided from EX's flops only so the fetch-hold path stays short.
  //     Interrupts and debug halts are not taken during this cycle; a Y that
  //     raises an exception (misaligned load/store) is flushed and refetched.
  // Gain, CoreMark: the 1-cycle stall disappears for every load→branch pair;
  // the price is the extra mispredict cycle and the occasional late_hold.
  logic [31:0] lb_a, lb_b;
  logic        lb_eq, lb_lt, lb_ltu, lb_cond;
  assign m_late_v = m_q.valid && m_q.late;
  assign lb_a   = m_q.late_a ? w_q.data : m_q.wdata;
  assign lb_b   = m_q.late_b ? w_q.data : m_q.wdata;
  assign lb_eq  = (lb_a == lb_b);
  assign lb_lt  = ($signed(lb_a) < $signed(lb_b));
  assign lb_ltu = (lb_a < lb_b);
  always_comb begin
    unique case (m_q.instr[14:12])
      3'b000:  lb_cond = lb_eq;
      3'b001:  lb_cond = !lb_eq;
      3'b100:  lb_cond = lb_lt;
      3'b101:  lb_cond = !lb_lt;
      3'b110:  lb_cond = lb_ltu;
      default: lb_cond = !lb_ltu;
    endcase
  end
  assign act_m         = lb_cond;
  assign mis_m_u       = m_late_v && ((act_m != m_q.pred_taken) || (act_m && !m_q.tgt_ok));
  assign mis_m         = mis_m_u && !g_stall;
  assign m_redirect_pc = act_m ? m_q.addr : m_q.result;
  assign late_hold_u   = m_late_v && e_q.valid && (
      e_q.c.is_branch || e_q.c.is_jal || e_q.c.is_jalr || e_q.c.csr_op != onion_pkg::CSR_NONE ||
      e_q.c.is_ecall || e_q.c.is_ebreak || e_q.c.is_mret || e_q.c.is_wfi || e_q.c.is_fencei ||
      (e_q.c.is_mdu && e_q.c.mdu_op[2]) || e_q.c.illegal || e_q.fault || e_q.pred_taken);
  assign late_hold     = late_hold_u && !g_stall;

  // ===========================================================================
  // Debug (v2): halt, resume, single step, ebreak → debug mode
  // ===========================================================================
  // Entry happens in EX like a trap: the instruction in EX is not executed,
  // its PC becomes dpc, EX and younger stages are flushed. Then IF/ID are
  // frozen (id_hold), older instructions drain from MEM/WB, the D-cache is
  // flushed, and only then is the hart reported halted to the DM.
  // Step: after resume with dcsr.step, the first instruction that completes
  // in EX (or traps) arms step_done, and the NEXT instruction to reach EX
  // enters debug mode with cause 4 (so exactly one instruction executes, and
  // a trap during the step halts at the handler's first instruction).
  assign id_hold       = ld_use || halted_q;
  assign dbg_halted    = halted_q && flushed_q && !w_q.valid;
  assign dbg_resumeack = resume_go;

  logic [31:0] dcsr_val;
  assign dcsr_val = {4'd4, 12'd0, ebreakm_q, 3'b000, 3'b000, dcause_q, 3'b000, step_q, {2{dprv_m_q}}};

  always_ff @(posedge cclk) begin
    if (rst) begin
      halted_q     <= 1'b0;
      flushed_q    <= 1'b0;
      step_armed_q <= 1'b0;
      step_done_q  <= 1'b0;
      ebreakm_q    <= 1'b0;
      step_q       <= 1'b0;
      dcause_q     <= 3'd0;
      dpc_q        <= 32'd0;
      dprv_m_q     <= 1'b1;
    end else begin
      if (dbg_take) begin
        halted_q     <= 1'b1;
        dprv_m_q     <= priv_m;
        dpc_q        <= e_q.pc;
        dcause_q     <= (e_q.c.is_ebreak && ebreakm_q) ? 3'd1 : dbg_haltreq ? 3'd3 : 3'd4;
        step_armed_q <= 1'b0;
        step_done_q  <= 1'b0;
      end else if (step_armed_q && !g_stall && (ex_advance || take_trap)) begin
        step_armed_q <= 1'b0;
        step_done_q  <= 1'b1;
      end
      if (dbg_fl_go && !dc_stall) flushed_q <= 1'b1;
      if (resume_go && !g_stall) begin
        halted_q     <= 1'b0;
        flushed_q    <= 1'b0;
        step_armed_q <= step_q;
      end
      if (dbg_halted && dbg_reg_req && dbg_reg_we) begin
        if (dbg_dcsr) begin
          ebreakm_q <= dbg_reg_wdata[15];
          step_q    <= dbg_reg_wdata[2];
          dprv_m_q  <= dbg_reg_wdata[1:0] == 2'b11;   // WARL: U or M
        end
        if (dbg_dpc) dpc_q <= {dbg_reg_wdata[31:2], 2'b00};
      end
    end
  end

  always_comb begin
    dbg_reg_err = 1'b0;
    if (dbg_reg_addr[15:5] == 11'h080)  dbg_reg_rdata = rf_rd1;
    else if (dbg_dcsr)                   dbg_reg_rdata = dcsr_val;
    else if (dbg_dpc)                    dbg_reg_rdata = dpc_q;
    else begin
      dbg_reg_rdata = csr_rdata;
      dbg_reg_err   = dbg_reg_addr[15:12] != 4'h0 || csr_illegal;
    end
  end

  // load alignment: shift the addressed byte/half down to bit 0, then extend
  logic [31:0] ld_shift, ld_data, m_data;
  // v2.1: the multiply's carry-propagate add (mul.sv): product = S + C
  logic [63:0] mul_p;
  assign mul_p = {m_q.addr, m_q.result} + m_q.mul_c;
  assign ld_shift = dc_rdata >> {m_q.addr[1:0], 3'b000};
  always_comb begin
    unique case (m_q.mem_size)
      2'd0:    ld_data = m_q.mem_unsigned ? {24'b0, ld_shift[7:0]}  : {{24{ld_shift[7]}},  ld_shift[7:0]};
      2'd1:    ld_data = m_q.mem_unsigned ? {16'b0, ld_shift[15:0]} : {{16{ld_shift[15]}}, ld_shift[15:0]};
      default: ld_data = dc_rdata;
    endcase
    m_data = m_q.is_load ? ld_data : m_q.is_mul ? (m_q.mul_hi ? mul_p[63:32] : mul_p[31:0]) : m_q.result;
  end

  // MEM → WB
  always_ff @(posedge cclk) begin
    if (rst || g_stall || !m_q.valid || m_q.pmp_bad || m_q.ls_mis) begin
      w_q.valid <= 1'b0;
    end else begin
      w_q.valid <= 1'b1;
      w_q.pc    <= m_q.pc;
      w_q.instr <= m_q.instr;
      w_q.rf_we <= m_q.rf_we;
      w_q.rd    <= m_q.rd;
      w_q.data  <= m_data;
    end
  end

  // ===========================================================================
  // Simulation-only: retirement trace + performance counters
  // ===========================================================================
`ifndef SYNTHESIS
  int    trace_fd = 0;
  bit    mp_log = 0;
  longint unsigned perf_cycles, perf_instret, perf_mispred, perf_ctrl, perf_lduse,
                   perf_mdu, perf_gstall, perf_ifbubble, perf_traps, perf_idred, perf_late, perf_lhold;
  initial begin
    string fn;
    if ($value$plusargs("trace=%s", fn)) trace_fd = $fopen(fn, "w");
    mp_log = $test$plusargs("mplog");
    perf_cycles = 0; perf_instret = 0; perf_mispred = 0; perf_ctrl = 0; perf_lduse = 0;
    perf_mdu = 0; perf_gstall = 0; perf_ifbubble = 0; perf_traps = 0; perf_idred = 0;
    perf_late = 0; perf_lhold = 0;
  end
  always_ff @(posedge clk) begin
    if (!rst) begin
      perf_cycles <= perf_cycles + 1;
      if (w_q.valid) perf_instret <= perf_instret + 1;
      if (mispredict || mis_m) perf_mispred <= perf_mispred + 1;
      if (m_late_v && !g_stall) perf_late <= perf_late + 1;
      if (late_hold) perf_lhold <= perf_lhold + 1;
      if (mispredict && mp_log) $display("[mp] %08x %08x pred=%0d/%08x act=%0d/%08x", e_q.pc, e_q.instr,
                                       e_q.pred_taken, e_q.pred_target, act_taken, act_target);
      if (ex_commit && is_ctrl) perf_ctrl <= perf_ctrl + 1;
      if (ld_use && !g_stall && !mdu_stall && !ex_redirect && !mem_redirect) begin
        perf_lduse <= perf_lduse + 1;
        // +mplog also lists each load-use stall (load pc, consumer pc, consumer)
        if (mp_log) $display("[lu] %08x %08x %08x", e_q.pc, d_q.pc, d_q.instr);
      end
      if (mdu_stall) perf_mdu <= perf_mdu + 1;
      if (g_stall) perf_gstall <= perf_gstall + 1;
      if (!fetch_ok && !g_stall && !mdu_stall && !ld_use) perf_ifbubble <= perf_ifbubble + 1;
      if (take_trap) perf_traps <= perf_traps + 1;
      if (id_redirect) perf_idred <= perf_idred + 1;
      if (trace_fd != 0 && w_q.valid)
        $fwrite(trace_fd, "%08x %08x %02d %08x\n", w_q.pc, w_q.instr,
                w_q.rf_we ? w_q.rd : 5'd0, w_q.rf_we ? w_q.data : 32'd0);
    end
  end
  final begin
    if (trace_fd != 0) $fclose(trace_fd);
    $display("[perf] cycles=%0d instret=%0d CPI=%0.3f", perf_cycles, perf_instret,
             perf_instret != 0 ? real'(perf_cycles) / real'(perf_instret) : 0.0);
    $display("[perf] ctrl=%0d mispredict=%0d (%.2f%%) lduse=%0d mdu_stall=%0d dmem_stall=%0d if_bubble=%0d traps=%0d",
             perf_ctrl, perf_mispred,
             perf_ctrl != 0 ? 100.0 * real'(perf_mispred) / real'(perf_ctrl) : 0.0,
             perf_lduse, perf_mdu, perf_gstall, perf_ifbubble, perf_traps);
    $display("[perf] id_redirect=%0d late_branch=%0d late_hold=%0d", perf_idred, perf_late, perf_lhold);
  end
`endif

endmodule
