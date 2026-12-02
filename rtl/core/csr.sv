// =============================================================================
// csr.sv — CSR file, privilege state, trap entry/exit and interrupt arbitration
// -----------------------------------------------------------------------------
// v2.2: two privilege modes, M and U (privileged spec 1.12). The current mode
// is one flop (priv_m). mstatus gains MPP (WARL {U, M}), MPRV and TW, plus
// mcounteren and the PMP registers (8 entries, checked in pmp.sv).
//   CSR access from U: illegal unless the address is a user CSR
//     (addr[9:8] = 00) and, for cycle/time/instret[h], the matching
//     mcounteren bit is set. Debug-module accesses always have M rights.
//   Trap entry: MPP ← priv, priv ← M.   MRET: priv ← MPP, MPP ← U,
//     MPRV ← 0 if the new mode is not M.
//   Interrupts: an M-mode interrupt is always enabled while running in U
//     ("interrupts for higher-privilege modes are globally enabled").
//
// Interrupt decision (combinational, used by EX):
//   pending = mip & mie,   take = mstatus.MIE && |pending
//   priority MEI(11) > MSI(3) > MTI(7)  (privileged spec §3.1.9)
// Trap entry (one clock edge):
//   mepc ← pc,  mcause ← {irq, cause},  mtval ← tval
//   mstatus.MPIE ← MIE,  MIE ← 0
//   next pc = mtvec.BASE (+ 4·cause if vectored and interrupt)
// MRET: MIE ← MPIE, MPIE ← 1, next pc = mepc.
// =============================================================================
module csr
(
  input  logic        clk,
  input  logic        rst,
  // CSR instruction (EX)
  input  logic        csr_valid,     // EX holds a CSR instr that commits this cycle
  input  onion_pkg::csr_op_e     csr_op,
  input  logic        csr_wr,
  input  logic [11:0] csr_addr,
  input  logic [31:0] csr_operand,   // rs1 value or zimm
  output logic [31:0] csr_rdata,
  output logic        csr_illegal,
  // trap / mret
  input  logic        trap_take,
  input  logic        trap_irq,
  input  logic [4:0]  trap_cause,
  input  logic [31:0] trap_pc,
  input  logic [31:0] trap_tval,
  input  logic        mret_take,
  output logic [31:0] trap_vector,   // target for the trap being taken now
  output logic [31:0] mepc_o,
  // interrupts
  input  logic        irq_msip,
  input  logic        irq_mtip,
  input  logic        irq_meip,
  output logic        irq_pending,
  output logic        irq_wake,      // v2: enabled interrupt pending, ignoring mstatus.MIE (WFI wake-up)
  output logic [4:0]  irq_cause,
  // v2.2 privilege / protection
  input  logic        dbg_access,    // CSR access from the Debug Module (M rights)
  input  logic        priv_set,      // debug resume: priv ← priv_set_m
  input  logic        priv_set_m,
  output logic        priv_m_o,      // current privilege is M
  output logic        dpriv_m_o,     // effective privilege of loads/stores (MPRV)
  output logic        tw_o,          // mstatus.TW
  output logic [63:0] pmp_cfg_o,     // pmpcfg0..1 (8 entries)
  output logic [255:0] pmp_addr_o,   // pmpaddr0..7
  // counters
  input  logic        instret_inc,
  input  logic        hold,          // v2.2: core asleep (WFI); only used by the FPGA build
  input  logic [63:0] mtime
);
  logic        mie_bit, mpie_bit;
  logic        priv_m, mpp_m, mprv, tw;           // v2.2
  logic [2:0]  mcounteren_q;
  logic [7:0]  pmpcfg_q [8];
  logic [31:0] pmpaddr_q [8];
  logic [31:0] mie_q, mtvec_q, mscratch_q, mepc_q, mcause_q, mtval_q;
  logic [63:0] mcycle_q, minstret_q;
  logic [31:0] mip_w;

  assign mip_w = {20'b0, irq_meip, 3'b0, irq_mtip, 3'b0, irq_msip, 3'b0};

  // ------------------------------------------------------------------ read
  logic known;
  always_comb begin
    known     = 1'b1;
    csr_rdata = 32'd0;
    unique case (csr_addr)
      onion_pkg::CSR_MSTATUS:   csr_rdata = {10'b0, tw, 3'b0, mprv, 4'b0, {2{mpp_m}}, 3'b0, mpie_bit,
                                             3'b0, mie_bit, 3'b0};
      onion_pkg::CSR_MISA:      csr_rdata = 32'h4010_1100;           // RV32 + I + M + U
      onion_pkg::CSR_MCOUNTEREN: csr_rdata = {29'b0, mcounteren_q};
      onion_pkg::CSR_PMPCFG0:   csr_rdata = {pmpcfg_q[3], pmpcfg_q[2], pmpcfg_q[1], pmpcfg_q[0]};
      onion_pkg::CSR_PMPCFG1:   csr_rdata = {pmpcfg_q[7], pmpcfg_q[6], pmpcfg_q[5], pmpcfg_q[4]};
      onion_pkg::CSR_MIE:       csr_rdata = mie_q;
      onion_pkg::CSR_MTVEC:     csr_rdata = mtvec_q;
      onion_pkg::CSR_MSCRATCH:  csr_rdata = mscratch_q;
      onion_pkg::CSR_MEPC:      csr_rdata = mepc_q;
      onion_pkg::CSR_MCAUSE:    csr_rdata = mcause_q;
      onion_pkg::CSR_MTVAL:     csr_rdata = mtval_q;
      onion_pkg::CSR_MIP:       csr_rdata = mip_w;
      onion_pkg::CSR_MCYCLE,   onion_pkg::CSR_CYCLE:    csr_rdata = mcycle_q[31:0];
      onion_pkg::CSR_MCYCLEH,  onion_pkg::CSR_CYCLEH:   csr_rdata = mcycle_q[63:32];
      onion_pkg::CSR_MINSTRET, onion_pkg::CSR_INSTRET:  csr_rdata = minstret_q[31:0];
      onion_pkg::CSR_MINSTRETH,onion_pkg::CSR_INSTRETH: csr_rdata = minstret_q[63:32];
      onion_pkg::CSR_TIME:      csr_rdata = mtime[31:0];
      onion_pkg::CSR_TIMEH:     csr_rdata = mtime[63:32];
      onion_pkg::CSR_MVENDORID, onion_pkg::CSR_MARCHID, onion_pkg::CSR_MHARTID: csr_rdata = 32'd0;
      onion_pkg::CSR_MIMPID:    csr_rdata = 32'd1;
      default: begin
        // pmpaddr0..7 implemented; pmpcfg2..15 and pmpaddr8..63 exist
        // (spec 1.12: all 64 entries' CSRs are accessible) but read as 0
        if (csr_addr[11:3] == 9'b0011_1011_0)                    csr_rdata = pmpaddr_q[csr_addr[2:0]];
        else if (csr_addr[11:4] == 8'h3A || (csr_addr >= 12'h3B8 && csr_addr <= 12'h3EF)) csr_rdata = 32'd0;
        else known = 1'b0;
      end
    endcase
  end

  // privilege check for U-mode: only user CSRs (addr[9:8] = 00), and the
  // counters only where mcounteren allows (cycle = bit 0, time = 1, instret = 2)
  logic priv_bad, is_ucnt;
  assign is_ucnt  = csr_addr[11:8] == 4'hC && csr_addr[6:2] == 5'd0 && csr_addr[1:0] != 2'b11;
  assign priv_bad = !priv_m && !dbg_access &&
                    (csr_addr[9:8] != 2'b00 || (is_ucnt && !mcounteren_q[csr_addr[1:0]]));

  // illegal: unknown CSR, or a write to the read-only space (addr[11:10]==11)
  assign csr_illegal = (csr_op != onion_pkg::CSR_NONE) &&
                       (!known || priv_bad || (csr_wr && csr_addr[11:10] == 2'b11));

  logic [31:0] wval;
  always_comb begin
    unique case (csr_op)
      onion_pkg::CSR_RW:  wval = csr_operand;
      onion_pkg::CSR_RS:  wval = csr_rdata | csr_operand;
      onion_pkg::CSR_RC:  wval = csr_rdata & ~csr_operand;
      default: wval = csr_rdata;
    endcase
  end

  logic do_write;
  assign do_write = csr_valid && csr_wr && !csr_illegal;

  // ------------------------------------------------------------------ interrupts
  logic [31:0] pend;
  assign pend        = mip_w & mie_q;
  assign irq_pending = (mie_bit || !priv_m) && (pend != 32'd0);
  assign irq_wake    = (pend != 32'd0);
  always_comb begin
    if (pend[11])      irq_cause = onion_pkg::IRQ_MEI;
    else if (pend[3])  irq_cause = onion_pkg::IRQ_MSI;
    else               irq_cause = onion_pkg::IRQ_MTI;
  end

  assign trap_vector = (trap_irq && mtvec_q[0]) ? ({mtvec_q[31:2], 2'b00} + {25'b0, trap_cause, 2'b00})
                                                : {mtvec_q[31:2], 2'b00};
  assign mepc_o = mepc_q;
  assign priv_m_o  = priv_m;
  assign dpriv_m_o = priv_m && (!mprv || mpp_m);
  assign tw_o      = tw;
  for (genvar i = 0; i < 8; i++) begin : g_pmp_o
    assign pmp_cfg_o[8*i +: 8]   = pmpcfg_q[i];
    assign pmp_addr_o[32*i +: 32] = pmpaddr_q[i];
  end

  // PMP write rules (WARL): a locked entry ignores writes to its cfg and addr;
  // pmpaddr[i] is also locked when entry i+1 is a locked TOR entry (its lower
  // bound). cfg keeps R, W, X, A, L (bits 6:5 read 0), and the reserved
  // combination R = 0, W = 1 is stored as W = 0.
  function automatic logic [7:0] cfg_legal(input logic [7:0] v);
    return {v[7], 2'b00, v[4:3], v[2], v[1] & v[0], v[0]};
  endfunction
  logic [7:0] pmp_lock;
  for (genvar i = 0; i < 8; i++) begin : g_lock
    if (i < 7) begin : g_n
      assign pmp_lock[i] = pmpcfg_q[i][7] || (pmpcfg_q[i+1][7] && pmpcfg_q[i+1][4:3] == 2'd1);
    end else begin : g_l
      assign pmp_lock[i] = pmpcfg_q[i][7];
    end
  end

  // ------------------------------------------------------------------ state
  // v2 clock gating: the six 32-bit trap/config CSRs change only on reset, a
  // trap or a CSR write, so they share one ICG (192 flops clocked on a few
  // cycles per thousand). mcycle/minstret and the two mstatus bits stay on
  // the free-running clock (mcycle changes every cycle anyway).
  logic cfg_en, cfg_clk;
  assign cfg_en = rst || trap_take || do_write;
  clk_gate u_cg_cfg (.clk, .en(cfg_en), .gclk(cfg_clk));

  always_ff @(posedge cfg_clk) begin
    if (rst) begin
      mie_q      <= 32'd0;
      mtvec_q    <= 32'd0;
      mscratch_q <= 32'd0;
      mepc_q     <= 32'd0;
      mcause_q   <= 32'd0;
      mtval_q    <= 32'd0;
      mcounteren_q <= 3'd0;
      for (int i = 0; i < 8; i++) begin
        pmpcfg_q[i]  <= 8'd0;
        pmpaddr_q[i] <= 32'd0;
      end
    end else if (trap_take) begin
      mepc_q   <= {trap_pc[31:2], 2'b00};
      mcause_q <= {trap_irq, 26'b0, trap_cause};
      mtval_q  <= trap_tval;
    end else if (do_write && !mret_take) begin
      unique case (csr_addr)
        onion_pkg::CSR_MIE:      mie_q      <= wval & 32'h0000_0888;
        onion_pkg::CSR_MTVEC:    mtvec_q    <= {wval[31:2], 1'b0, wval[0]};
        onion_pkg::CSR_MSCRATCH: mscratch_q <= wval;
        onion_pkg::CSR_MEPC:     mepc_q     <= {wval[31:2], 2'b00};
        onion_pkg::CSR_MCAUSE:   mcause_q   <= wval;
        onion_pkg::CSR_MTVAL:    mtval_q    <= wval;
        onion_pkg::CSR_MCOUNTEREN: mcounteren_q <= wval[2:0];
        onion_pkg::CSR_PMPCFG0, onion_pkg::CSR_PMPCFG1:
          for (int b = 0; b < 4; b++)
            if (!pmpcfg_q[{csr_addr[0], 2'(b)}][7])
              pmpcfg_q[{csr_addr[0], 2'(b)}] <= cfg_legal(wval[8*b +: 8]);
        default:
          if (csr_addr[11:3] == 9'b0011_1011_0 && !pmp_lock[csr_addr[2:0]])
            pmpaddr_q[csr_addr[2:0]] <= wval;
      endcase
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      mie_bit    <= 1'b0;
      mpie_bit   <= 1'b0;
      priv_m     <= 1'b1;
      mpp_m      <= 1'b0;
      mprv       <= 1'b0;
      tw         <= 1'b0;
      mcycle_q   <= 64'd0;
      minstret_q <= 64'd0;
    end else begin
      // a CSR write to either half of a counter replaces that cycle's
      // increment (privileged spec §3.1.10: "the write is done instead of
      // the increment"; riscv-tests rv32mi-instret_overflow checks it)
      // v2.2: on the FPGA build the core clock is never stopped, so the sleep
      // state stops mcycle explicitly ("the hart executes no cycles while asleep").
      if ((onion_pkg::CG || !hold) &&
          !(do_write && (csr_addr == onion_pkg::CSR_MCYCLE || csr_addr == onion_pkg::CSR_MCYCLEH)))
        mcycle_q <= mcycle_q + 64'd1;
      if (instret_inc && !(do_write && (csr_addr == onion_pkg::CSR_MINSTRET ||
                                        csr_addr == onion_pkg::CSR_MINSTRETH)))
        minstret_q <= minstret_q + 64'd1;
      if (priv_set) begin
        priv_m   <= priv_set_m;
      end else if (trap_take) begin
        mpie_bit <= mie_bit;
        mie_bit  <= 1'b0;
        mpp_m    <= priv_m;
        priv_m   <= 1'b1;
      end else if (mret_take) begin
        mie_bit  <= mpie_bit;
        mpie_bit <= 1'b1;
        priv_m   <= mpp_m;
        mpp_m    <= 1'b0;
        if (!mpp_m) mprv <= 1'b0;
      end else if (do_write) begin
        unique case (csr_addr)
          onion_pkg::CSR_MSTATUS:  begin
            mie_bit <= wval[3]; mpie_bit <= wval[7];
            mpp_m   <= wval[12:11] == 2'b11;          // WARL: S/reserved → U
            mprv    <= wval[17];
            tw      <= wval[21];
          end
          onion_pkg::CSR_MCYCLE:   mcycle_q[31:0]    <= wval;
          onion_pkg::CSR_MCYCLEH:  mcycle_q[63:32]   <= wval;
          onion_pkg::CSR_MINSTRET: minstret_q[31:0]  <= wval;
          onion_pkg::CSR_MINSTRETH:minstret_q[63:32] <= wval;
          default: ;
        endcase
      end
    end
  end
endmodule
