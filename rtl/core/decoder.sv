// =============================================================================
// decoder.sv — RV32IM + Zicsr + machine-mode system instruction decoder
// -----------------------------------------------------------------------------
// Pure combinational. Produces one ctrl_t bundle per instruction. Any encoding
// not listed in the ISA tables raises `illegal`, which the EX stage turns into
// an illegal-instruction exception (mcause=2, mtval=instruction).
// =============================================================================
module decoder
  import onion_pkg::*;
(
  input  logic [31:0] instr,
  output ctrl_t       ctrl
);
  logic [6:0] opcode;
  logic [2:0] f3;
  logic [6:0] f7;
  logic [31:0] imm_i, imm_s, imm_b, imm_u, imm_j;

  assign opcode = instr[6:0];
  assign f3     = instr[14:12];
  assign f7     = instr[31:25];

  // Immediate formats (ISA spec Fig. 2.4). Bit 31 is always the sign bit.
  assign imm_i = {{20{instr[31]}}, instr[31:20]};
  assign imm_s = {{20{instr[31]}}, instr[31:25], instr[11:7]};
  assign imm_b = {{19{instr[31]}}, instr[31], instr[7], instr[30:25], instr[11:8], 1'b0};
  assign imm_u = {instr[31:12], 12'b0};
  assign imm_j = {{11{instr[31]}}, instr[31], instr[19:12], instr[20], instr[30:21], 1'b0};

  always_comb begin
    ctrl              = '0;
    ctrl.alu_op       = ALU_ADD;
    ctrl.src_a        = SRCA_RS1;
    ctrl.src_b        = SRCB_RS2;
    ctrl.mdu_op       = mdu_op_e'(f3);
    ctrl.csr_op       = CSR_NONE;
    ctrl.wb_sel       = WB_ALU;
    ctrl.rd           = instr[11:7];
    ctrl.rs1          = instr[19:15];
    ctrl.rs2          = instr[24:20];
    ctrl.funct3       = f3;
    ctrl.csr_addr     = instr[31:20];
    ctrl.mem_size     = f3[1:0];
    ctrl.mem_unsigned = f3[2];

    unique case (opcode)
      OPC_LUI: begin
        ctrl.rf_we  = 1'b1;
        ctrl.src_b  = SRCB_IMM;
        ctrl.imm    = imm_u;
        ctrl.alu_op = ALU_PASSB;
      end
      OPC_AUIPC: begin
        ctrl.rf_we  = 1'b1;
        ctrl.src_a  = SRCA_PC;
        ctrl.src_b  = SRCB_IMM;
        ctrl.imm    = imm_u;
      end
      OPC_JAL: begin
        ctrl.rf_we  = 1'b1;
        ctrl.is_jal = 1'b1;
        ctrl.imm    = imm_j;
        ctrl.wb_sel = WB_PC4;
      end
      OPC_JALR: begin
        ctrl.rf_we   = 1'b1;
        ctrl.is_jalr = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.imm     = imm_i;
        ctrl.wb_sel  = WB_PC4;
        ctrl.illegal = (f3 != 3'b000);
      end
      OPC_BRANCH: begin
        ctrl.is_branch = 1'b1;
        ctrl.use_rs1   = 1'b1;
        ctrl.use_rs2   = 1'b1;
        ctrl.imm       = imm_b;
        ctrl.illegal   = (f3 == 3'b010) || (f3 == 3'b011);
      end
      OPC_LOAD: begin
        ctrl.rf_we   = 1'b1;
        ctrl.is_load = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.src_b   = SRCB_IMM;
        ctrl.imm     = imm_i;
        ctrl.wb_sel  = WB_MEM;
        // legal: LB LH LW LBU LHU
        ctrl.illegal = (f3 == 3'b011) || (f3 == 3'b110) || (f3 == 3'b111);
      end
      OPC_STORE: begin
        ctrl.is_store = 1'b1;
        ctrl.use_rs1  = 1'b1;
        ctrl.use_rs2  = 1'b1;
        ctrl.src_b    = SRCB_IMM;
        ctrl.imm      = imm_s;
        ctrl.illegal  = f3[2] || (f3[1:0] == 2'b11);
      end
      OPC_OPIMM: begin
        ctrl.rf_we   = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.src_b   = SRCB_IMM;
        ctrl.imm     = imm_i;
        unique case (f3)
          3'b000: ctrl.alu_op = ALU_ADD;
          3'b010: ctrl.alu_op = ALU_SLT;
          3'b011: ctrl.alu_op = ALU_SLTU;
          3'b100: ctrl.alu_op = ALU_XOR;
          3'b110: ctrl.alu_op = ALU_OR;
          3'b111: ctrl.alu_op = ALU_AND;
          3'b001: begin
            ctrl.alu_op  = ALU_SLL;
            ctrl.illegal = (f7 != 7'b0000000);
          end
          default: begin // 3'b101
            ctrl.alu_op  = f7[5] ? ALU_SRA : ALU_SRL;
            ctrl.illegal = (f7 != 7'b0000000) && (f7 != 7'b0100000);
          end
        endcase
      end
      OPC_OP: begin
        ctrl.rf_we   = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.use_rs2 = 1'b1;
        if (f7 == 7'b0000001) begin
          ctrl.is_mdu = 1'b1;
          ctrl.wb_sel = WB_MDU;
        end else begin
          unique case (f3)
            3'b000: ctrl.alu_op = f7[5] ? ALU_SUB : ALU_ADD;
            3'b001: ctrl.alu_op = ALU_SLL;
            3'b010: ctrl.alu_op = ALU_SLT;
            3'b011: ctrl.alu_op = ALU_SLTU;
            3'b100: ctrl.alu_op = ALU_XOR;
            3'b101: ctrl.alu_op = f7[5] ? ALU_SRA : ALU_SRL;
            3'b110: ctrl.alu_op = ALU_OR;
            default: ctrl.alu_op = ALU_AND;
          endcase
          // only SUB and SRA may set funct7[5]
          ctrl.illegal = !((f7 == 7'b0000000) ||
                           (f7 == 7'b0100000 && (f3 == 3'b000 || f3 == 3'b101)));
        end
      end
      OPC_FENCE: begin
        // FENCE is a no-op on a single in-order hart with coherent bus order.
        // FENCE.I flushes the D-cache and invalidates the I-cache.
        ctrl.is_fencei = (f3 == 3'b001);
        ctrl.illegal   = (f3 != 3'b000) && (f3 != 3'b001);
      end
      OPC_SYSTEM: begin
        if (f3 == 3'b000) begin
          unique case (instr)
            32'h0000_0073: ctrl.is_ecall  = 1'b1;
            32'h0010_0073: ctrl.is_ebreak = 1'b1;
            32'h3020_0073: ctrl.is_mret   = 1'b1;
            32'h1050_0073: ;                       // WFI → no-op (legal)
            default:       ctrl.illegal   = 1'b1;
          endcase
        end else if (f3 == 3'b100) begin
          ctrl.illegal = 1'b1;
        end else begin
          ctrl.csr_op  = csr_op_e'(f3[1:0]);
          ctrl.csr_imm = f3[2];
          ctrl.use_rs1 = !f3[2];
          ctrl.rf_we   = 1'b1;
          ctrl.wb_sel  = WB_CSR;
          // CSRRW always writes; CSRRS/C write only if rs1/zimm != 0
          ctrl.csr_wr  = (f3[1:0] == 2'b01) || (instr[19:15] != 5'd0);
        end
      end
      default: ctrl.illegal = 1'b1;
    endcase

    // Writes to x0 are discarded; clearing rf_we here simplifies forwarding.
    if (ctrl.rd == 5'd0) ctrl.rf_we = 1'b0;
    // An illegal instruction must have no side effects.
    if (ctrl.illegal) begin
      ctrl.rf_we    = 1'b0;
      ctrl.is_load  = 1'b0;
      ctrl.is_store = 1'b0;
      ctrl.csr_op   = CSR_NONE;
      ctrl.csr_wr   = 1'b0;
      ctrl.is_mdu   = 1'b0;
    end
  end

endmodule
