// Test wrapper: exposes selected ctrl_t fields of the decoder as plain ports.
module decoder_wrap import onion_pkg::*; (
  input  logic [31:0] instr,
  output logic        illegal,
  output logic [31:0] imm,
  output logic        rf_we,
  output logic        is_load,
  output logic        is_store,
  output logic        is_mdu,
  output logic        is_bmu,
  output logic [4:0]  bmu_op
);
  ctrl_t c;
  decoder u (.instr, .ctrl(c));
  assign illegal  = c.illegal;
  assign imm      = c.imm;
  assign rf_we    = c.rf_we;
  assign is_load  = c.is_load;
  assign is_store = c.is_store;
  assign is_mdu   = c.is_mdu;
  assign is_bmu   = (c.wb_sel == WB_BMU);
  assign bmu_op   = c.bmu_op;
endmodule
