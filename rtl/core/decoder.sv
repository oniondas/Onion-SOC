// =============================================================================
// decoder.sv — RV32IM + Zba + Zbb + Zicsr + machine-mode system decoder
// (v2 adds Zba/Zbb: they are decoded first, as a separate table, and leave
//  wb_sel = WB_BMU; every other encoding goes through the v1 tables)
// -----------------------------------------------------------------------------
// Pure combinational. Produces one onion_pkg::ctrl_t bundle per instruction. Any encoding
// not listed in the ISA tables raises `illegal`, which the EX stage turns into
// an illegal-instruction exception (mcause=2, mtval=instruction).
// =============================================================================
module decoder
(
  input  logic [31:0] instr,
  output onion_pkg::ctrl_t       ctrl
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

  // ---- v2: Zba / Zbb table
  logic                zb_hit, zb_unary;
  onion_pkg::bmu_op_e  zb_op;
  logic [4:0]          rs2f;
  assign rs2f = instr[24:20];
  always_comb begin
    zb_hit   = 1'b1;
    zb_unary = 1'b0;
    zb_op    = onion_pkg::BMU_ANDN;
    if (opcode == onion_pkg::OPC_OP) begin
      unique casez ({f7, f3})
        {7'b0100000, 3'b111}: zb_op = onion_pkg::BMU_ANDN;
        {7'b0100000, 3'b110}: zb_op = onion_pkg::BMU_ORN;
        {7'b0100000, 3'b100}: zb_op = onion_pkg::BMU_XNOR;
        {7'b0000101, 3'b100}: zb_op = onion_pkg::BMU_MIN;
        {7'b0000101, 3'b101}: zb_op = onion_pkg::BMU_MINU;
        {7'b0000101, 3'b110}: zb_op = onion_pkg::BMU_MAX;
        {7'b0000101, 3'b111}: zb_op = onion_pkg::BMU_MAXU;
        {7'b0110000, 3'b001}: zb_op = onion_pkg::BMU_ROL;
        {7'b0110000, 3'b101}: zb_op = onion_pkg::BMU_ROR;
        {7'b0010000, 3'b010}: zb_op = onion_pkg::BMU_SH1ADD;
        {7'b0010000, 3'b100}: zb_op = onion_pkg::BMU_SH2ADD;
        {7'b0010000, 3'b110}: zb_op = onion_pkg::BMU_SH3ADD;
        {7'b0000100, 3'b100}: begin zb_op = onion_pkg::BMU_ZEXTH; zb_unary = 1'b1; zb_hit = (rs2f == 5'd0); end
        default: zb_hit = 1'b0;
      endcase
    end else if (opcode == onion_pkg::OPC_OPIMM && f3 == 3'b001) begin
      zb_unary = 1'b1;
      unique case (instr[31:20])
        12'h600: zb_op = onion_pkg::BMU_CLZ;
        12'h601: zb_op = onion_pkg::BMU_CTZ;
        12'h602: zb_op = onion_pkg::BMU_CPOP;
        12'h604: zb_op = onion_pkg::BMU_SEXTB;
        12'h605: zb_op = onion_pkg::BMU_SEXTH;
        default: zb_hit = 1'b0;
      endcase
    end else if (opcode == onion_pkg::OPC_OPIMM && f3 == 3'b101) begin
      zb_unary = 1'b1;
      if (f7 == 7'b0110000)            zb_op = onion_pkg::BMU_ROR;   // RORI
      else if (instr[31:20] == 12'h287) zb_op = onion_pkg::BMU_ORCB;
      else if (instr[31:20] == 12'h698) zb_op = onion_pkg::BMU_REV8;
      else                              zb_hit = 1'b0;
    end else begin
      zb_hit = 1'b0;
    end
  end

  // ---- v2.2: packed SIMD, a subset of Base P draft 020 (simd.sv lists it).
  // RV32 encodings from "Proposed Instruction Encodings for the RISC-V Base P
  // Extension" (J. Hauser, 2026-03-20). All have instr[31] = 1:
  //   OP-32     (0111011): [30:27] f, [26:25] w (00 = .H, 10 = .B), func3 =
  //               000 add/sub family, 110 min/max family, 101 dot products
  //               (f[0] = 1: accumulate, reads rd)
  //   OP-IMM-32 (0011011), [27] = 0, [30:28] f, [26:20] w-uimm:
  //               func3 010, f 000: PSLLI   (0001sss .B, 001ssss .H)
  //               func3 100, f 000: PSRLI, f 100: PSRAI
  //               func3 010, f 110, [26:25] = 00, [24:20] = 00100: PSEXT.H.B
  logic                p_hit, p_mac, p_imm, p_b, p_acc;
  logic [1:0]          p_su;
  onion_pkg::simd_op_e p_op;
  logic [3:0]          pf, pshamt;
  logic [1:0]          pw;
  assign pf = instr[30:27];
  assign pw = instr[26:25];
  always_comb begin
    p_hit = 1'b0; p_mac = 1'b0; p_imm = 1'b0; p_acc = 1'b0;
    p_b   = pw == 2'b10;
    p_su  = 2'b11;
    p_op  = onion_pkg::SIMD_ADD;
    pshamt = 4'd0;
    if (opcode == onion_pkg::OPC_OP32 && instr[31] && (pw == 2'b00 || pw == 2'b10)) begin
      unique case (f3)
        3'b000: begin
          p_hit = 1'b1;
          unique case (pf)
            4'b0000: p_op = onion_pkg::SIMD_ADD;
            4'b0010: p_op = onion_pkg::SIMD_SADD;
            4'b0110: p_op = onion_pkg::SIMD_SADDU;
            4'b1000: p_op = onion_pkg::SIMD_SUB;
            4'b1010: p_op = onion_pkg::SIMD_SSUB;
            default: p_hit = 1'b0;
          endcase
        end
        3'b110: begin
          p_hit = 1'b1;
          unique case (pf)
            4'b1100: p_op = onion_pkg::SIMD_MIN;
            4'b1101: p_op = onion_pkg::SIMD_MINU;
            4'b1110: p_op = onion_pkg::SIMD_MAX;
            4'b1111: p_op = onion_pkg::SIMD_MAXU;
            default: p_hit = 1'b0;
          endcase
        end
        3'b101: begin            // PM4ADD[A][SU|U].B (w = 10), PM2ADD[A][SU|U].H (w = 00)
          p_mac = 1'b1;
          p_acc = pf[0];
          unique case (pf[3:1])
            3'b000:  begin p_hit = 1'b1; p_su = 2'b11; end
            3'b010:  begin p_hit = 1'b1; p_su = 2'b00; end
            3'b110:  begin p_hit = 1'b1; p_su = 2'b10; end
            default: p_hit = 1'b0;
          endcase
        end
        default: ;
      endcase
    end else if (opcode == onion_pkg::OPC_OPIMM32 && instr[31] && !instr[27]) begin
      p_imm = 1'b1;
      if (instr[26:23] == 4'b0001)      begin p_b = 1'b1; pshamt = {1'b0, instr[22:20]}; end
      else if (instr[26:24] == 3'b001)  begin p_b = 1'b0; pshamt = instr[23:20]; end
      if (f3 == 3'b010 && instr[30:28] == 3'b000 && (instr[26:23] == 4'b0001 || instr[26:24] == 3'b001)) begin
        p_hit = 1'b1; p_op = onion_pkg::SIMD_SLL;
      end else if (f3 == 3'b100 && (instr[30:28] == 3'b000 || instr[30:28] == 3'b100) &&
                   (instr[26:23] == 4'b0001 || instr[26:24] == 3'b001)) begin
        p_hit = 1'b1; p_op = instr[30] ? onion_pkg::SIMD_SRA : onion_pkg::SIMD_SRL;
      end else if (f3 == 3'b010 && instr[30:28] == 3'b110 && instr[26:20] == 7'b00_00100) begin
        p_hit = 1'b1; p_b = 1'b0; p_op = onion_pkg::SIMD_SEXTB;
      end
    end
  end

  always_comb begin
    ctrl              = '0;
    ctrl.alu_op       = onion_pkg::ALU_ADD;
    ctrl.src_a        = onion_pkg::SRCA_RS1;
    ctrl.src_b        = onion_pkg::SRCB_RS2;
    ctrl.mdu_op       = onion_pkg::mdu_op_e'(f3);
    ctrl.csr_op       = onion_pkg::CSR_NONE;
    ctrl.wb_sel       = onion_pkg::WB_ALU;
    ctrl.rd           = instr[11:7];
    ctrl.rs1          = instr[19:15];
    ctrl.rs2          = instr[24:20];
    ctrl.funct3       = f3;
    ctrl.csr_addr     = instr[31:20];
    ctrl.mem_size     = f3[1:0];
    ctrl.mem_unsigned = f3[2];

    unique case (opcode)
      onion_pkg::OPC_LUI: begin
        ctrl.rf_we  = 1'b1;
        ctrl.src_b  = onion_pkg::SRCB_IMM;
        ctrl.imm    = imm_u;
        ctrl.alu_op = onion_pkg::ALU_PASSB;
      end
      onion_pkg::OPC_AUIPC: begin
        ctrl.rf_we  = 1'b1;
        ctrl.src_a  = onion_pkg::SRCA_PC;
        ctrl.src_b  = onion_pkg::SRCB_IMM;
        ctrl.imm    = imm_u;
      end
      onion_pkg::OPC_JAL: begin
        ctrl.rf_we  = 1'b1;
        ctrl.is_jal = 1'b1;
        ctrl.imm    = imm_j;
        ctrl.wb_sel = onion_pkg::WB_PC4;
      end
      onion_pkg::OPC_JALR: begin
        ctrl.rf_we   = 1'b1;
        ctrl.is_jalr = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.imm     = imm_i;
        ctrl.wb_sel  = onion_pkg::WB_PC4;
        ctrl.illegal = (f3 != 3'b000);
      end
      onion_pkg::OPC_BRANCH: begin
        ctrl.is_branch = 1'b1;
        ctrl.use_rs1   = 1'b1;
        ctrl.use_rs2   = 1'b1;
        ctrl.imm       = imm_b;
        ctrl.illegal   = (f3 == 3'b010) || (f3 == 3'b011);
      end
      onion_pkg::OPC_LOAD: begin
        ctrl.rf_we   = 1'b1;
        ctrl.is_load = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.src_b   = onion_pkg::SRCB_IMM;
        ctrl.imm     = imm_i;
        ctrl.wb_sel  = onion_pkg::WB_MEM;
        // legal: LB LH LW LBU LHU
        ctrl.illegal = (f3 == 3'b011) || (f3 == 3'b110) || (f3 == 3'b111);
      end
      onion_pkg::OPC_STORE: begin
        ctrl.is_store = 1'b1;
        ctrl.use_rs1  = 1'b1;
        ctrl.use_rs2  = 1'b1;
        ctrl.src_b    = onion_pkg::SRCB_IMM;
        ctrl.imm      = imm_s;
        ctrl.illegal  = f3[2] || (f3[1:0] == 2'b11);
      end
      onion_pkg::OPC_OPIMM: begin
        ctrl.rf_we   = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.src_b   = onion_pkg::SRCB_IMM;
        ctrl.imm     = imm_i;
        unique case (f3)
          3'b000: ctrl.alu_op = onion_pkg::ALU_ADD;
          3'b010: ctrl.alu_op = onion_pkg::ALU_SLT;
          3'b011: ctrl.alu_op = onion_pkg::ALU_SLTU;
          3'b100: ctrl.alu_op = onion_pkg::ALU_XOR;
          3'b110: ctrl.alu_op = onion_pkg::ALU_OR;
          3'b111: ctrl.alu_op = onion_pkg::ALU_AND;
          3'b001: begin
            ctrl.alu_op  = onion_pkg::ALU_SLL;
            ctrl.illegal = (f7 != 7'b0000000);
          end
          default: begin // 3'b101
            ctrl.alu_op  = f7[5] ? onion_pkg::ALU_SRA : onion_pkg::ALU_SRL;
            ctrl.illegal = (f7 != 7'b0000000) && (f7 != 7'b0100000);
          end
        endcase
      end
      onion_pkg::OPC_OP: begin
        ctrl.rf_we   = 1'b1;
        ctrl.use_rs1 = 1'b1;
        ctrl.use_rs2 = 1'b1;
        if (f7 == 7'b0000001) begin
          ctrl.is_mdu = 1'b1;
          ctrl.wb_sel = onion_pkg::WB_MDU;
        end else begin
          unique case (f3)
            3'b000: ctrl.alu_op = f7[5] ? onion_pkg::ALU_SUB : onion_pkg::ALU_ADD;
            3'b001: ctrl.alu_op = onion_pkg::ALU_SLL;
            3'b010: ctrl.alu_op = onion_pkg::ALU_SLT;
            3'b011: ctrl.alu_op = onion_pkg::ALU_SLTU;
            3'b100: ctrl.alu_op = onion_pkg::ALU_XOR;
            3'b101: ctrl.alu_op = f7[5] ? onion_pkg::ALU_SRA : onion_pkg::ALU_SRL;
            3'b110: ctrl.alu_op = onion_pkg::ALU_OR;
            default: ctrl.alu_op = onion_pkg::ALU_AND;
          endcase
          // only SUB and SRA may set funct7[5]
          ctrl.illegal = !((f7 == 7'b0000000) ||
                           (f7 == 7'b0100000 && (f3 == 3'b000 || f3 == 3'b101)));
        end
      end
      onion_pkg::OPC_FENCE: begin
        // FENCE is a no-op on a single in-order hart with coherent bus order.
        // FENCE.I flushes the D-cache and invalidates the I-cache.
        ctrl.is_fencei = (f3 == 3'b001);
        ctrl.illegal   = (f3 != 3'b000) && (f3 != 3'b001);
      end
      onion_pkg::OPC_SYSTEM: begin
        if (f3 == 3'b000) begin
          unique case (instr)
            32'h0000_0073: ctrl.is_ecall  = 1'b1;
            32'h0010_0073: ctrl.is_ebreak = 1'b1;
            32'h3020_0073: ctrl.is_mret   = 1'b1;
            32'h1050_0073: ctrl.is_wfi    = 1'b1;  // WFI (v2: sleep, see core.sv)
            default:       ctrl.illegal   = 1'b1;
          endcase
        end else if (f3 == 3'b100) begin
          ctrl.illegal = 1'b1;
        end else begin
          ctrl.csr_op  = onion_pkg::csr_op_e'(f3[1:0]);
          ctrl.csr_imm = f3[2];
          ctrl.use_rs1 = !f3[2];
          ctrl.rf_we   = 1'b1;
          ctrl.wb_sel  = onion_pkg::WB_CSR;
          // CSRRW always writes; CSRRS/C write only if rs1/zimm != 0
          ctrl.csr_wr  = (f3[1:0] == 2'b01) || (instr[19:15] != 5'd0);
        end
      end
      default: ctrl.illegal = 1'b1;
    endcase

    // ---- v2: Zba / Zbb (RV32). Encodings from the ratified B spec v1.0.0.
    if (zb_hit) begin
      ctrl          = '0;
      ctrl.alu_op   = onion_pkg::ALU_ADD;
      ctrl.mdu_op   = onion_pkg::mdu_op_e'(f3);
      ctrl.csr_op   = onion_pkg::CSR_NONE;
      ctrl.rd       = instr[11:7];
      ctrl.rs1      = instr[19:15];
      ctrl.rs2      = instr[24:20];
      ctrl.funct3   = f3;
      ctrl.csr_addr = instr[31:20];
      ctrl.mem_size = f3[1:0];
      ctrl.mem_unsigned = f3[2];
      ctrl.rf_we    = 1'b1;
      ctrl.use_rs1  = 1'b1;
      ctrl.use_rs2  = (opcode == onion_pkg::OPC_OP) && !zb_unary;
      ctrl.src_a    = onion_pkg::SRCA_RS1;
      ctrl.src_b    = (opcode == onion_pkg::OPC_OP) ? onion_pkg::SRCB_RS2 : onion_pkg::SRCB_IMM;
      ctrl.imm      = imm_i;                     // RORI: shamt = imm[4:0]
      ctrl.wb_sel   = onion_pkg::WB_BMU;
      ctrl.bmu_op   = zb_op;
    end
    // ---- v2.2: packed SIMD
    if (p_hit) begin
      ctrl          = '0;
      ctrl.alu_op   = onion_pkg::ALU_ADD;
      ctrl.mdu_op   = onion_pkg::mdu_op_e'(f3);
      ctrl.csr_op   = onion_pkg::CSR_NONE;
      ctrl.rd       = instr[11:7];
      ctrl.rs1      = instr[19:15];
      ctrl.rs2      = instr[24:20];
      ctrl.funct3   = f3;
      ctrl.csr_addr = instr[31:20];
      ctrl.rf_we    = 1'b1;
      ctrl.use_rs1  = 1'b1;
      ctrl.use_rs2  = !p_imm;
      ctrl.src_a    = onion_pkg::SRCA_RS1;
      ctrl.src_b    = p_imm ? onion_pkg::SRCB_IMM : onion_pkg::SRCB_RS2;
      ctrl.imm      = {28'd0, pshamt};
      ctrl.wb_sel   = onion_pkg::WB_SIMD;
      ctrl.simd_op  = p_op;
      ctrl.simd_b   = p_b;
      ctrl.simd_su  = p_su;
      ctrl.is_pmac  = p_mac;
      ctrl.use_rs3  = p_mac && p_acc;
    end
    // Writes to x0 are discarded; clearing rf_we here simplifies forwarding.
    if (ctrl.rd == 5'd0) ctrl.rf_we = 1'b0;
    // An illegal instruction must have no side effects.
    if (ctrl.illegal) begin
      ctrl.rf_we    = 1'b0;
      ctrl.is_load  = 1'b0;
      ctrl.is_store = 1'b0;
      ctrl.csr_op   = onion_pkg::CSR_NONE;
      ctrl.csr_wr   = 1'b0;
      ctrl.is_mdu   = 1'b0;
      ctrl.is_pmac  = 1'b0;
    end
  end

endmodule
