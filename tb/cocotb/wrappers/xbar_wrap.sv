// Test wrapper (v2: with AXI4 burst signals): axil_xbar with 2 masters and 2 SRAM slaves (1 KB each) behind
// axil_reg_bridge, at 0x0000_0000 and 0x1000_0000. Everything else → DECERR.
module xbar_wrap (
  input  logic        clk,
  input  logic        rst,
  input  logic [1:0]  m_awvalid, output logic [1:0] m_awready, input logic [63:0] m_awaddr,
  input  logic [15:0] m_awlen,   input  logic [3:0] m_awburst,
  input  logic [1:0]  m_wvalid,  output logic [1:0] m_wready,  input logic [63:0] m_wdata,
  input  logic [7:0]  m_wstrb,   input  logic [1:0] m_wlast,
  output logic [1:0]  m_bvalid,  input  logic [1:0] m_bready,  output logic [3:0] m_bresp,
  input  logic [1:0]  m_arvalid, output logic [1:0] m_arready, input logic [63:0] m_araddr,
  input  logic [15:0] m_arlen,   input  logic [3:0] m_arburst,
  output logic [1:0]  m_rvalid,  input  logic [1:0] m_rready,  output logic [63:0] m_rdata,
  output logic [3:0]  m_rresp,   output logic [1:0] m_rlast
);
  localparam int NS = 2;
  logic [NS-1:0] s_awvalid, s_awready, s_wvalid, s_wready, s_bvalid, s_bready;
  logic [NS-1:0] s_arvalid, s_arready, s_rvalid, s_rready;
  logic [31:0] s_awaddr, s_wdata, s_araddr;
  logic [3:0]  s_wstrb;
  logic [NS*32-1:0] s_rdata;
  logic [NS*2-1:0]  s_bresp, s_rresp;
  logic [7:0] s_awlen, s_arlen; logic [1:0] s_awburst, s_arburst; logic s_wlast;
  logic [NS-1:0] s_rlast;

  axil_xbar #(.NM(2), .NS(NS),
              .SLV_BASE({32'h1000_0000, 32'h0000_0000}),
              .SLV_MASK({32'hFFFF_FC00, 32'hFFFF_FC00})) u_x (.*);

  for (genvar s = 0; s < NS; s++) begin : g
    logic req, we; logic [31:0] addr, wdata, rdata; logic [3:0] wstrb;
    axil_reg_bridge u_b (.clk, .rst,
      .s_awvalid(s_awvalid[s]), .s_awready(s_awready[s]), .s_awaddr(s_awaddr),
      .s_awlen(s_awlen), .s_awburst(s_awburst), .s_wlast(s_wlast),
      .s_arlen(s_arlen), .s_arburst(s_arburst), .s_rlast(s_rlast[s]),
      .s_wvalid(s_wvalid[s]), .s_wready(s_wready[s]), .s_wdata(s_wdata), .s_wstrb(s_wstrb),
      .s_bvalid(s_bvalid[s]), .s_bready(s_bready[s]), .s_bresp(s_bresp[s*2 +: 2]),
      .s_arvalid(s_arvalid[s]), .s_arready(s_arready[s]), .s_araddr(s_araddr),
      .s_rvalid(s_rvalid[s]), .s_rready(s_rready[s]), .s_rdata(s_rdata[s*32 +: 32]),
      .s_rresp(s_rresp[s*2 +: 2]),
      .reg_req(req), .reg_we(we), .reg_addr(addr), .reg_wdata(wdata), .reg_wstrb(wstrb),
      .reg_rdata(rdata));
    sram #(.BYTES(1024)) u_m (.clk, .reg_req(req), .reg_we(we), .reg_addr(addr),
      .reg_wdata(wdata), .reg_wstrb(wstrb), .reg_rdata(rdata));
  end
endmodule
