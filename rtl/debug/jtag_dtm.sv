// =============================================================================
// jtag_dtm.sv — IEEE 1149.1 TAP + RISC-V JTAG Debug Transport Module, v2
// (golden model: model/jtag_model.py)
// -----------------------------------------------------------------------------
// TAP: the standard 16-state controller, 5-bit IR.
//   IR 0x01 IDCODE (reset value)  0x10 DTMCS  0x11 DMI  0x1F BYPASS (and any
//   other value)
// DTMCS (32 bit): version 1 (0.13), abits 7, idle hint, dmistat, and the
//   dmireset / dmihardreset bits that clear a sticky error.
// DMI (41 bit): {addr[6:0], data[31:0], op[1:0]}
//   Update-DR with op 1 (read) / 2 (write) launches a Debug-Module access;
//   Capture-DR returns {addr, data of the LAST completed access, status}
//   with status 0 ok, 2 failed, 3 "still busy" (sticky until dmireset).
//
// Clock-domain crossing (TCK is asynchronous to the SoC clock):
//   request : TCK domain loads addr/data/op, THEN flips req_tgl; the clk
//             domain double-flops req_tgl and, on a change, issues one DM
//             access with the (by then long stable) request fields
//   response: the clk domain stores rdata/resp, THEN flips ack_tgl; the TCK
//             domain double-flops it. busy = req_tgl != ack_tgl_synced.
// This is the standard toggle (4-phase-free) handshake: only one bit crosses
// per direction, the multi-bit bundles are never sampled while changing.
// The debugger spaces DMI accesses with Run-Test/Idle cycles (DTMCS.idle) so
// the response is back before the next Capture-DR.
//
// TDO changes on the falling edge of TCK, as 1149.1 requires.
// =============================================================================
module jtag_dtm #(
  parameter logic [31:0] IDCODE = 32'h1051_0D1B    // version 1, part 0x0510, bit 0 = 1
) (
  // JTAG (TCK domain)
  input  logic        tck,
  input  logic        tms,
  input  logic        tdi,
  output logic        tdo,
  input  logic        trst,          // asynchronous TAP reset (power-on)
  // DMI (clk domain)
  input  logic        clk,
  input  logic        rst,
  output logic        dmi_req,
  output logic [6:0]  dmi_addr,
  output logic [31:0] dmi_wdata,
  output logic [1:0]  dmi_op,
  input  logic        dmi_resp,
  input  logic [31:0] dmi_rdata,
  input  logic [1:0]  dmi_resp_op
);
  typedef enum logic [3:0] {
    TLR, RTI, SEL_DR, CAP_DR, SH_DR, EX1_DR, PA_DR, EX2_DR, UPD_DR,
    SEL_IR, CAP_IR, SH_IR, EX1_IR, PA_IR, EX2_IR, UPD_IR
  } tap_e;
  tap_e st, st_n;

  always_comb begin
    unique case (st)
      TLR:    st_n = tms ? TLR    : RTI;
      RTI:    st_n = tms ? SEL_DR : RTI;
      SEL_DR: st_n = tms ? SEL_IR : CAP_DR;
      CAP_DR: st_n = tms ? EX1_DR : SH_DR;
      SH_DR:  st_n = tms ? EX1_DR : SH_DR;
      EX1_DR: st_n = tms ? UPD_DR : PA_DR;
      PA_DR:  st_n = tms ? EX2_DR : PA_DR;
      EX2_DR: st_n = tms ? UPD_DR : SH_DR;
      UPD_DR: st_n = tms ? SEL_DR : RTI;
      SEL_IR: st_n = tms ? TLR    : CAP_IR;
      CAP_IR: st_n = tms ? EX1_IR : SH_IR;
      SH_IR:  st_n = tms ? EX1_IR : SH_IR;
      EX1_IR: st_n = tms ? UPD_IR : PA_IR;
      PA_IR:  st_n = tms ? EX2_IR : PA_IR;
      EX2_IR: st_n = tms ? UPD_IR : SH_IR;
      default: st_n = tms ? SEL_DR : RTI;   // UPD_IR
    endcase
  end

  localparam logic [4:0] IR_IDCODE = 5'h01, IR_DTMCS = 5'h10, IR_DMI = 5'h11;

  logic [4:0]  ir, ir_sr;
  logic [40:0] dr;
  logic [5:0]  dr_len;               // shift length of the selected DR
  // DMI request (TCK domain, stable while busy)
  logic [6:0]  rq_addr;
  logic [31:0] rq_data;
  logic [1:0]  rq_op;
  logic        req_tgl, ack_s1, ack_s2, sticky_busy, sticky_fail;
  logic        busy;
  // response (clk domain), read in TCK domain only when !busy
  logic [31:0] rs_data;
  logic [1:0]  rs_op;
  logic        ack_tgl;

  assign busy = req_tgl != ack_s2;

  always_comb begin
    unique case (ir)
      IR_IDCODE, IR_DTMCS: dr_len = 6'd32;
      IR_DMI:              dr_len = 6'd41;
      default:             dr_len = 6'd1;
    endcase
  end

  logic [1:0] dmistat;
  assign dmistat = sticky_busy ? 2'd3 : sticky_fail ? 2'd2 : 2'd0;

  always_ff @(posedge tck or posedge trst) begin
    if (trst) begin
      st          <= TLR;
      ir          <= IR_IDCODE;
      ir_sr       <= '0;
      dr          <= '0;
      rq_addr     <= '0;
      rq_data     <= '0;
      rq_op       <= '0;
      req_tgl     <= 1'b0;
      ack_s1      <= 1'b0;
      ack_s2      <= 1'b0;
      sticky_busy <= 1'b0;
      sticky_fail <= 1'b0;
    end else begin
      st     <= st_n;
      ack_s1 <= ack_tgl;
      ack_s2 <= ack_s1;
      unique case (st)
        TLR:    ir <= IR_IDCODE;
        CAP_IR: ir_sr <= 5'b00001;                       // 1149.1: LSBs = 01
        SH_IR:  ir_sr <= {tdi, ir_sr[4:1]};
        UPD_IR: ir <= ir_sr;
        CAP_DR: begin
          unique case (ir)
            IR_IDCODE: dr <= {9'b0, IDCODE};
            IR_DTMCS:  dr <= {9'b0, 14'b0, 1'b0, 1'b0, 1'b0, 3'd2, dmistat, 6'd7, 4'd1};
            IR_DMI: begin
              // a capture while the previous access is still running makes
              // the busy condition sticky (the debugger must dmireset)
              if (busy) sticky_busy <= 1'b1;
              dr <= {rq_addr, rs_data,
                     (busy || sticky_busy) ? 2'd3 : sticky_fail ? 2'd2 : rs_op};
            end
            default:   dr <= '0;                         // BYPASS
          endcase
        end
        SH_DR: begin
          dr <= dr >> 1;
          dr[dr_len - 6'd1] <= tdi;
        end
        UPD_DR: begin
          if (ir == IR_DTMCS && (dr[16] || dr[17])) begin   // dmireset / dmihardreset
            sticky_busy <= 1'b0;
            sticky_fail <= 1'b0;
          end
          if (ir == IR_DMI && (dr[1:0] == 2'd1 || dr[1:0] == 2'd2)) begin
            if (busy)                              sticky_busy <= 1'b1;
            else if (!sticky_busy && !sticky_fail) begin
              rq_addr <= dr[40:34];
              rq_data <= dr[33:2];
              rq_op   <= dr[1:0];
              req_tgl <= !req_tgl;
            end
          end
        end
        default: ;
      endcase
    end
  end

  // TDO on the falling edge
  always_ff @(negedge tck or posedge trst) begin
    if (trst) tdo <= 1'b0;
    else      tdo <= (st == SH_IR) ? ir_sr[0] : (st == SH_DR) ? dr[0] : 1'b0;
  end

  // ---------------- clk domain side
  logic req_s1, req_s2, req_s3;
  always_ff @(posedge clk) begin
    if (rst) begin
      req_s1  <= 1'b0;
      req_s2  <= 1'b0;
      req_s3  <= 1'b0;
      ack_tgl <= 1'b0;
      rs_data <= '0;
      rs_op   <= '0;
    end else begin
      req_s1 <= req_tgl;
      req_s2 <= req_s1;
      req_s3 <= req_s2;
      if (dmi_resp) begin
        rs_data <= dmi_rdata;
        rs_op   <= dmi_resp_op;
        ack_tgl <= !ack_tgl;
      end
    end
  end
  assign dmi_req   = req_s2 != req_s3;
  assign dmi_addr  = rq_addr;
  assign dmi_wdata = rq_data;
  assign dmi_op    = rq_op;
endmodule
