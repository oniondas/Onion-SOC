// =============================================================================
// axil_reg_bridge.sv — AXI4-Lite slave → simple register/RAM request port
// -----------------------------------------------------------------------------
// Every peripheral and memory in OnionSoC sits behind one of these, so the AXI
// handshake logic exists exactly once and is verified once.
//
//   reg_req   : 1-cycle strobe, the access happens this cycle
//   reg_we    : 1 = write (reg_wdata/reg_wstrb valid), 0 = read
//   reg_addr  : byte address; held stable until the response completes, so a
//               synchronous RAM addressed by reg_addr keeps its output stable
//   reg_rdata : must be valid the cycle AFTER a read strobe and stay stable
//               until the next strobe (registered read data / sync RAM)
//
// Timing: AR accepted in cycle 0 → RVALID in cycle 1 (2 cycles per read with
// an always-ready master). AW+W accepted together → BVALID next cycle.
// Reads have priority over writes if both arrive in the same cycle.
// =============================================================================
module axil_reg_bridge (
  input  logic        clk,
  input  logic        rst,
  input  logic        s_awvalid,
  output logic        s_awready,
  input  logic [31:0] s_awaddr,
  input  logic        s_wvalid,
  output logic        s_wready,
  input  logic [31:0] s_wdata,
  input  logic [3:0]  s_wstrb,
  output logic        s_bvalid,
  input  logic        s_bready,
  output logic [1:0]  s_bresp,
  input  logic        s_arvalid,
  output logic        s_arready,
  input  logic [31:0] s_araddr,
  output logic        s_rvalid,
  input  logic        s_rready,
  output logic [31:0] s_rdata,
  output logic [1:0]  s_rresp,
  // register side
  output logic        reg_req,
  output logic        reg_we,
  output logic [31:0] reg_addr,
  output logic [31:0] reg_wdata,
  output logic [3:0]  reg_wstrb,
  input  logic [31:0] reg_rdata
);
  typedef enum logic [1:0] { S_IDLE, S_R, S_B } state_e;
  state_e      state;
  logic [31:0] addr_q;
  logic        rd_acc, wr_acc;

  assign rd_acc = (state == S_IDLE) && s_arvalid;
  assign wr_acc = (state == S_IDLE) && !s_arvalid && s_awvalid && s_wvalid;

  assign s_arready = (state == S_IDLE);
  assign s_awready = wr_acc;
  assign s_wready  = wr_acc;

  assign reg_req   = rd_acc || wr_acc;
  assign reg_we    = wr_acc;
  assign reg_addr  = rd_acc ? s_araddr : (wr_acc ? s_awaddr : addr_q);
  assign reg_wdata = s_wdata;
  assign reg_wstrb = s_wstrb;

  assign s_rvalid = (state == S_R);
  assign s_rdata  = reg_rdata;
  assign s_rresp  = 2'b00;
  assign s_bvalid = (state == S_B);
  assign s_bresp  = 2'b00;

  always_ff @(posedge clk) begin
    if (rst) begin
      state  <= S_IDLE;
      addr_q <= 32'd0;
    end else begin
      unique case (state)
        S_IDLE: begin
          if (rd_acc)      begin state <= S_R; addr_q <= s_araddr; end
          else if (wr_acc) begin state <= S_B; addr_q <= s_awaddr; end
        end
        S_R:     if (s_rready) state <= S_IDLE;
        S_B:     if (s_bready) state <= S_IDLE;
        default: state <= S_IDLE;
      endcase
    end
  end
endmodule
