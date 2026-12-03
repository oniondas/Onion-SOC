// =============================================================================
// onion_pkg.sv — shared types and constants for the OnionSoC RV32IM core
// -----------------------------------------------------------------------------
// Every encoding here comes straight from the RISC-V Unprivileged ISA (v20191213)
// and Privileged ISA (v20211203) tables. Nothing is derived from any other core.
// =============================================================================
package onion_pkg;

  // ---------------------------------------------------------------- opcodes
  localparam logic [6:0] OPC_LUI    = 7'b0110111;
  localparam logic [6:0] OPC_AUIPC  = 7'b0010111;
  localparam logic [6:0] OPC_JAL    = 7'b1101111;
  localparam logic [6:0] OPC_JALR   = 7'b1100111;
  localparam logic [6:0] OPC_BRANCH = 7'b1100011;
  localparam logic [6:0] OPC_LOAD   = 7'b0000011;
  localparam logic [6:0] OPC_STORE  = 7'b0100011;
  localparam logic [6:0] OPC_OPIMM  = 7'b0010011;
  localparam logic [6:0] OPC_OP     = 7'b0110011;
  localparam logic [6:0] OPC_FENCE  = 7'b0001111;
  localparam logic [6:0] OPC_SYSTEM = 7'b1110011;

  localparam logic [31:0] NOP_INSTR = 32'h0000_0013;   // addi x0,x0,0

  // ---------------------------------------------------------------- ALU ops
  typedef enum logic [3:0] {
    ALU_ADD  = 4'd0,
    ALU_SUB  = 4'd1,
    ALU_SLL  = 4'd2,
    ALU_SLT  = 4'd3,
    ALU_SLTU = 4'd4,
    ALU_XOR  = 4'd5,
    ALU_SRL  = 4'd6,
    ALU_SRA  = 4'd7,
    ALU_OR   = 4'd8,
    ALU_AND  = 4'd9,
    ALU_PASSB= 4'd10
  } alu_op_e;

  // ---------------------------------------------------------------- MDU ops (= funct3)
  typedef enum logic [2:0] {
    MDU_MUL    = 3'd0,
    MDU_MULH   = 3'd1,
    MDU_MULHSU = 3'd2,
    MDU_MULHU  = 3'd3,
    MDU_DIV    = 3'd4,
    MDU_DIVU   = 3'd5,
    MDU_REM    = 3'd6,
    MDU_REMU   = 3'd7
  } mdu_op_e;

  // v2: Zba + Zbb (RV32) operations, executed by bmu.sv
  typedef enum logic [4:0] {
    BMU_ANDN = 5'd0,  BMU_ORN  = 5'd1,  BMU_XNOR  = 5'd2,  BMU_CLZ   = 5'd3,
    BMU_CTZ  = 5'd4,  BMU_CPOP = 5'd5,  BMU_MAX   = 5'd6,  BMU_MAXU  = 5'd7,
    BMU_MIN  = 5'd8,  BMU_MINU = 5'd9,  BMU_SEXTB = 5'd10, BMU_SEXTH = 5'd11,
    BMU_ZEXTH= 5'd12, BMU_ROL  = 5'd13, BMU_ROR   = 5'd14, BMU_ORCB  = 5'd15,
    BMU_REV8 = 5'd16, BMU_SH1ADD = 5'd17, BMU_SH2ADD = 5'd18, BMU_SH3ADD = 5'd19
  } bmu_op_e;

  typedef enum logic [1:0] { SRCA_RS1 = 2'd0, SRCA_PC = 2'd1, SRCA_ZERO = 2'd2 } srca_e;
  typedef enum logic [0:0] { SRCB_RS2 = 1'b0, SRCB_IMM = 1'b1 } srcb_e;
  typedef enum logic [2:0] { WB_ALU = 3'd0, WB_PC4 = 3'd1, WB_CSR = 3'd2,
                             WB_MDU = 3'd3, WB_MEM = 3'd4, WB_BMU = 3'd5,
                             WB_SIMD = 3'd6 } wbsel_e;

  // v2.2 packed SIMD (simd.sv): lane-ALU operation; the width is a separate bit
  typedef enum logic [3:0] {
    SIMD_ADD = 4'd0, SIMD_SUB = 4'd1, SIMD_SADD = 4'd2, SIMD_SSUB = 4'd3, SIMD_SADDU = 4'd4,
    SIMD_MIN = 4'd5, SIMD_MAX = 4'd6, SIMD_MINU = 4'd7, SIMD_MAXU = 4'd8,
    SIMD_SLL = 4'd9, SIMD_SRL = 4'd10, SIMD_SRA = 4'd11, SIMD_SEXTB = 4'd12
  } simd_op_e;
  localparam logic [6:0] OPC_OPIMM32 = 7'b0011011;   // v2.2: P extension (bit 31 = 1)
  localparam logic [6:0] OPC_OP32    = 7'b0111011;

  // CSR operation (funct3[1:0])
  typedef enum logic [1:0] { CSR_NONE = 2'd0, CSR_RW = 2'd1, CSR_RS = 2'd2, CSR_RC = 2'd3 } csr_op_e;

  // ---------------------------------------------------------------- decoded control
  typedef struct packed {
    alu_op_e     alu_op;
    srca_e       src_a;
    srcb_e       src_b;
    logic [31:0] imm;
    logic        rf_we;
    logic [4:0]  rd;
    logic [4:0]  rs1;
    logic [4:0]  rs2;
    logic        use_rs1;
    logic        use_rs2;
    logic        is_load;
    logic        is_store;
    logic [1:0]  mem_size;     // 0=byte 1=half 2=word
    logic        mem_unsigned;
    logic        is_branch;
    logic        is_jal;
    logic        is_jalr;
    logic [2:0]  funct3;
    logic        is_mdu;
    mdu_op_e     mdu_op;
    bmu_op_e     bmu_op;       // v2: valid when wb_sel == WB_BMU
    csr_op_e     csr_op;       // CSR_NONE when not a CSR instruction
    logic        csr_imm;      // use zimm (rs1 field) instead of rs1 value
    logic        csr_wr;       // instruction actually writes the CSR
    logic [11:0] csr_addr;
    logic        is_ecall;
    logic        is_ebreak;
    logic        is_mret;
    logic        is_fencei;
    logic        is_wfi;       // v2: WFI sleeps (core clock gated) until an enabled irq is pending
    logic        illegal;
    wbsel_e      wb_sel;
    simd_op_e    simd_op;      // v2.2: valid when wb_sel == WB_SIMD
    logic        simd_b;       //       8-bit lanes (else 16)
    logic [1:0]  simd_su;      //       dot product: {rs1 signed, rs2 signed}
    logic        is_pmac;      //       dot product (finished in MEM, like MUL)
    logic        use_rs3;      //       reads rd as the accumulator
  } ctrl_t;

  // ---------------------------------------------------------------- CSR addresses
  localparam logic [11:0] CSR_MSTATUS   = 12'h300;
  localparam logic [11:0] CSR_MISA      = 12'h301;
  localparam logic [11:0] CSR_MIE       = 12'h304;
  localparam logic [11:0] CSR_MTVEC     = 12'h305;
  localparam logic [11:0] CSR_MCOUNTEREN = 12'h306;   // v2.2
  localparam logic [11:0] CSR_MTVT      = 12'h307;    // v2.2 CLIC
  localparam logic [11:0] CSR_MNXTI     = 12'h345;
  localparam logic [11:0] CSR_MINTTHRESH = 12'h347;
  localparam logic [11:0] CSR_MSCRATCHCSW  = 12'h348;
  localparam logic [11:0] CSR_MSCRATCHCSWL = 12'h349;
  localparam logic [11:0] CSR_MINTSTATUS = 12'hFB1;
  localparam logic [11:0] CSR_PMPCFG0   = 12'h3A0;    // v2.2 PMP
  localparam logic [11:0] CSR_PMPCFG1   = 12'h3A1;
  localparam logic [11:0] CSR_PMPADDR0  = 12'h3B0;
  localparam logic [11:0] CSR_MSCRATCH  = 12'h340;
  localparam logic [11:0] CSR_MEPC      = 12'h341;
  localparam logic [11:0] CSR_MCAUSE    = 12'h342;
  localparam logic [11:0] CSR_MTVAL     = 12'h343;
  localparam logic [11:0] CSR_MIP       = 12'h344;
  localparam logic [11:0] CSR_MCYCLE    = 12'hB00;
  localparam logic [11:0] CSR_MINSTRET  = 12'hB02;
  localparam logic [11:0] CSR_MCYCLEH   = 12'hB80;
  localparam logic [11:0] CSR_MINSTRETH = 12'hB82;
  localparam logic [11:0] CSR_CYCLE     = 12'hC00;
  localparam logic [11:0] CSR_TIME      = 12'hC01;
  localparam logic [11:0] CSR_INSTRET   = 12'hC02;
  localparam logic [11:0] CSR_CYCLEH    = 12'hC80;
  localparam logic [11:0] CSR_TIMEH     = 12'hC81;
  localparam logic [11:0] CSR_INSTRETH  = 12'hC82;
  localparam logic [11:0] CSR_MVENDORID = 12'hF11;
  localparam logic [11:0] CSR_MARCHID   = 12'hF12;
  localparam logic [11:0] CSR_MIMPID    = 12'hF13;
  localparam logic [11:0] CSR_MHARTID   = 12'hF14;

  // exception causes (mcause, interrupt bit clear)
  localparam logic [4:0] EXC_IADDR_MISALIGN = 5'd0;
  localparam logic [4:0] EXC_IACCESS        = 5'd1;
  localparam logic [4:0] EXC_ILLEGAL        = 5'd2;
  localparam logic [4:0] EXC_BREAKPOINT     = 5'd3;
  localparam logic [4:0] EXC_LADDR_MISALIGN = 5'd4;
  localparam logic [4:0] EXC_LACCESS        = 5'd5;    // v2.2: PMP
  localparam logic [4:0] EXC_SADDR_MISALIGN = 5'd6;
  localparam logic [4:0] EXC_SACCESS        = 5'd7;    // v2.2: PMP
  localparam logic [4:0] EXC_ECALL_U        = 5'd8;    // v2.2: U-mode
  localparam logic [4:0] EXC_ECALL_M        = 5'd11;
  // interrupt causes
  localparam logic [4:0] IRQ_MSI = 5'd3;
  localparam logic [4:0] IRQ_MTI = 5'd7;
  localparam logic [4:0] IRQ_MEI = 5'd11;

  // ---------------------------------------------------------------- memory map
  localparam logic [31:0] RESET_PC  = 32'h0000_0000;

  // v2 clock gating: CG = 1 → gated registers have no enable mux (their clock
  // only ticks when they are written); CG = 0 (FPGA build) → plain enables.
`ifdef ONION_NO_CG
  localparam bit CG = 1'b0;
`else
  localparam bit CG = 1'b1;
`endif
  localparam logic [31:0] ROM_BASE  = 32'h0000_0000;
  localparam logic [31:0] SRAM_BASE = 32'h1000_0000;

  // Cacheable = top nibble 0x0 (ROM) or 0x1 (SRAM)
  function automatic logic is_cacheable(input logic [31:0] a);
    is_cacheable = (a[31:29] == 3'b000);
  endfunction

endpackage
