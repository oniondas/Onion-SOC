// =============================================================================
// csr.sv — machine-mode CSR file, trap entry/exit and interrupt arbitration
// -----------------------------------------------------------------------------
// Only M-mode exists, so mstatus.MPP is hard-wired to 2'b11 and no privilege
// checks are needed beyond "CSR address in read-only space ⇒ illegal on write".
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
  import onion_pkg::*;
(
  input  logic        clk,
  input  logic        rst,
  // CSR instruction (EX)
  input  logic        csr_valid,     // EX holds a CSR instr that commits this cycle
  input  csr_op_e     csr_op,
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
  output logic [4:0]  irq_cause,
  // counters
  input  logic        instret_inc,
  input  logic [63:0] mtime
);
  logic        mie_bit, mpie_bit;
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
      CSR_MSTATUS:   csr_rdata = {19'b0, 2'b11, 3'b0, mpie_bit, 3'b0, mie_bit, 3'b0};
      CSR_MISA:      csr_rdata = 32'h4000_1100;           // RV32 + I + M
      CSR_MIE:       csr_rdata = mie_q;
      CSR_MTVEC:     csr_rdata = mtvec_q;
      CSR_MSCRATCH:  csr_rdata = mscratch_q;
      CSR_MEPC:      csr_rdata = mepc_q;
      CSR_MCAUSE:    csr_rdata = mcause_q;
      CSR_MTVAL:     csr_rdata = mtval_q;
      CSR_MIP:       csr_rdata = mip_w;
      CSR_MCYCLE,   CSR_CYCLE:    csr_rdata = mcycle_q[31:0];
      CSR_MCYCLEH,  CSR_CYCLEH:   csr_rdata = mcycle_q[63:32];
      CSR_MINSTRET, CSR_INSTRET:  csr_rdata = minstret_q[31:0];
      CSR_MINSTRETH,CSR_INSTRETH: csr_rdata = minstret_q[63:32];
      CSR_TIME:      csr_rdata = mtime[31:0];
      CSR_TIMEH:     csr_rdata = mtime[63:32];
      CSR_MVENDORID, CSR_MARCHID, CSR_MHARTID: csr_rdata = 32'd0;
      CSR_MIMPID:    csr_rdata = 32'd1;
      default:       known = 1'b0;
    endcase
  end

  // illegal: unknown CSR, or a write to the read-only space (addr[11:10]==11)
  assign csr_illegal = (csr_op != CSR_NONE) &&
                       (!known || (csr_wr && csr_addr[11:10] == 2'b11));

  logic [31:0] wval;
  always_comb begin
    unique case (csr_op)
      CSR_RW:  wval = csr_operand;
      CSR_RS:  wval = csr_rdata | csr_operand;
      CSR_RC:  wval = csr_rdata & ~csr_operand;
      default: wval = csr_rdata;
    endcase
  end

  logic do_write;
  assign do_write = csr_valid && csr_wr && !csr_illegal;

  // ------------------------------------------------------------------ interrupts
  logic [31:0] pend;
  assign pend        = mip_w & mie_q;
  assign irq_pending = mie_bit && (pend != 32'd0);
  always_comb begin
    if (pend[11])      irq_cause = IRQ_MEI;
    else if (pend[3])  irq_cause = IRQ_MSI;
    else               irq_cause = IRQ_MTI;
  end

  assign trap_vector = (trap_irq && mtvec_q[0]) ? ({mtvec_q[31:2], 2'b00} + {25'b0, trap_cause, 2'b00})
                                                : {mtvec_q[31:2], 2'b00};
  assign mepc_o = mepc_q;

  // ------------------------------------------------------------------ state
  always_ff @(posedge clk) begin
    if (rst) begin
      mie_bit    <= 1'b0;
      mpie_bit   <= 1'b0;
      mie_q      <= 32'd0;
      mtvec_q    <= 32'd0;
      mscratch_q <= 32'd0;
      mepc_q     <= 32'd0;
      mcause_q   <= 32'd0;
      mtval_q    <= 32'd0;
      mcycle_q   <= 64'd0;
      minstret_q <= 64'd0;
    end else begin
      mcycle_q <= mcycle_q + 64'd1;
      if (instret_inc) minstret_q <= minstret_q + 64'd1;

      if (trap_take) begin
        mepc_q   <= {trap_pc[31:2], 2'b00};
        mcause_q <= {trap_irq, 26'b0, trap_cause};
        mtval_q  <= trap_tval;
        mpie_bit <= mie_bit;
        mie_bit  <= 1'b0;
      end else if (mret_take) begin
        mie_bit  <= mpie_bit;
        mpie_bit <= 1'b1;
      end else if (do_write) begin
        unique case (csr_addr)
          CSR_MSTATUS:  begin mie_bit <= wval[3]; mpie_bit <= wval[7]; end
          CSR_MIE:      mie_q      <= wval & 32'h0000_0888;
          CSR_MTVEC:    mtvec_q    <= {wval[31:2], 1'b0, wval[0]};
          CSR_MSCRATCH: mscratch_q <= wval;
          CSR_MEPC:     mepc_q     <= {wval[31:2], 2'b00};
          CSR_MCAUSE:   mcause_q   <= wval;
          CSR_MTVAL:    mtval_q    <= wval;
          CSR_MCYCLE:   mcycle_q[31:0]    <= wval;
          CSR_MCYCLEH:  mcycle_q[63:32]   <= wval;
          CSR_MINSTRET: minstret_q[31:0]  <= wval;
          CSR_MINSTRETH:minstret_q[63:32] <= wval;
          default: ;
        endcase
      end
    end
  end
endmodule
