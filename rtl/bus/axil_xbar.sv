// =============================================================================
// axil_xbar.sv — AXI4-Lite interconnect: NM masters × NS slaves, shared-path
// -----------------------------------------------------------------------------
// Topology: a single shared address/data path with an arbiter in front and a
// decoder behind it ("shared bus" crossbar). One transaction is in flight at a
// time. For a single-issue core with two caches this costs almost nothing:
// the I- and D-cache rarely miss in the same cycle, and when they do one waits
// a few cycles. A full crossbar (parallel paths) is a v2 item.
//
// Arbitration: round-robin between masters that present ARVALID or AWVALID.
// The grant is *combinational* while idle (no arbitration bubble) and is then
// locked in a register until the transaction's last handshake (R for a read,
// B for a write), so a master always sees a complete transaction.
//
// Decode: slave i is selected when (addr & MASK[i]) == BASE[i]. If no slave
// matches, an internal default slave answers with DECERR (resp = 2'b11) and
// RDATA = 0, so a bad pointer can never hang the bus.
//
// AXI rules respected: VALID never depends on READY (masters/slaves here), and
// READY of the default slave is a pure function of its own state.
// =============================================================================
module axil_xbar #(
  parameter int NM = 2,
  parameter int NS = 9,
  parameter logic [NS*32-1:0] SLV_BASE = '0,
  parameter logic [NS*32-1:0] SLV_MASK = '0
) (
  input  logic                clk,
  input  logic                rst,
  // ---------------- masters (slave ports of the xbar)
  input  logic [NM-1:0]       m_awvalid,
  output logic [NM-1:0]       m_awready,
  input  logic [NM*32-1:0]    m_awaddr,
  input  logic [NM-1:0]       m_wvalid,
  output logic [NM-1:0]       m_wready,
  input  logic [NM*32-1:0]    m_wdata,
  input  logic [NM*4-1:0]     m_wstrb,
  output logic [NM-1:0]       m_bvalid,
  input  logic [NM-1:0]       m_bready,
  output logic [NM*2-1:0]     m_bresp,
  input  logic [NM-1:0]       m_arvalid,
  output logic [NM-1:0]       m_arready,
  input  logic [NM*32-1:0]    m_araddr,
  output logic [NM-1:0]       m_rvalid,
  input  logic [NM-1:0]       m_rready,
  output logic [NM*32-1:0]    m_rdata,
  output logic [NM*2-1:0]     m_rresp,
  // ---------------- slaves (master ports of the xbar)
  output logic [NS-1:0]       s_awvalid,
  input  logic [NS-1:0]       s_awready,
  output logic [31:0]         s_awaddr,
  output logic [NS-1:0]       s_wvalid,
  input  logic [NS-1:0]       s_wready,
  output logic [31:0]         s_wdata,
  output logic [3:0]          s_wstrb,
  input  logic [NS-1:0]       s_bvalid,
  output logic [NS-1:0]       s_bready,
  input  logic [NS*2-1:0]     s_bresp,
  output logic [NS-1:0]       s_arvalid,
  input  logic [NS-1:0]       s_arready,
  output logic [31:0]         s_araddr,
  input  logic [NS-1:0]       s_rvalid,
  output logic [NS-1:0]       s_rready,
  input  logic [NS*32-1:0]    s_rdata,
  input  logic [NS*2-1:0]     s_rresp
);
  localparam int MW = (NM > 1) ? $clog2(NM) : 1;
  localparam int SW = $clog2(NS + 1);          // +1 for the default slave
  localparam logic [SW-1:0] DEF_SLV = SW'(NS);

  // ------------------------------------------------------------ arbitration
  logic          busy_q, wr_q;
  logic [MW-1:0] own_q, rr_q;           // owner, round-robin pointer (last winner)
  logic [SW-1:0] slv_q;

  logic [NM-1:0] reqs;
  logic          any_req;
  logic [MW-1:0] win;
  always_comb begin
    for (int m = 0; m < NM; m++) reqs[m] = m_arvalid[m] | m_awvalid[m];
    any_req = |reqs;
    win     = rr_q;
    // search starting after the last winner → fair round-robin
    for (int k = NM; k >= 1; k--) begin
      int cand;
      cand = (int'(rr_q) + k) % NM;
      if (reqs[cand]) win = MW'(cand);
    end
  end

  function automatic logic [SW-1:0] decode(input logic [31:0] a);
    decode = DEF_SLV;
    for (int s = NS - 1; s >= 0; s--)
      if ((a & SLV_MASK[s*32 +: 32]) == SLV_BASE[s*32 +: 32]) decode = SW'(s);
  endfunction

  // current routing: registered while busy, combinational on the idle cycle
  logic          cur_act, cur_wr;
  logic [MW-1:0] cur_m;
  logic [SW-1:0] cur_s;
  logic [31:0]   cur_addr;
  always_comb begin
    if (busy_q) begin
      cur_act = 1'b1;
      cur_m   = own_q;
      cur_wr  = wr_q;
    end else begin
      cur_act = any_req;
      cur_m   = win;
      cur_wr  = m_awvalid[win];         // a master issues either a read or a write
    end
    cur_addr = cur_wr ? m_awaddr[cur_m*32 +: 32] : m_araddr[cur_m*32 +: 32];
    cur_s    = busy_q ? slv_q : decode(cur_addr);
  end

  // ------------------------------------------------------------ default slave
  logic def_rv_q, def_bv_q, def_aw_q, def_w_q;

  // ------------------------------------------------------------ routing
  logic sel_def;
  assign sel_def = (cur_s == DEF_SLV);

  assign s_awaddr = m_awaddr[cur_m*32 +: 32];
  assign s_araddr = m_araddr[cur_m*32 +: 32];
  assign s_wdata  = m_wdata [cur_m*32 +: 32];
  assign s_wstrb  = m_wstrb [cur_m*4  +: 4];

  logic aw_hs, w_hs, ar_hs, r_hs, b_hs;
  logic cur_awready, cur_wready, cur_arready, cur_rvalid, cur_bvalid;
  logic [31:0] cur_rdata;
  logic [1:0]  cur_rresp, cur_bresp;

  always_comb begin
    s_awvalid = '0; s_wvalid = '0; s_arvalid = '0; s_rready = '0; s_bready = '0;
    m_awready = '0; m_wready = '0; m_arready = '0; m_rvalid = '0; m_bvalid = '0;
    m_rdata   = '0; m_rresp  = '0; m_bresp   = '0;

    if (sel_def) begin
      cur_awready = !def_aw_q && !def_bv_q;
      cur_wready  = !def_w_q  && !def_bv_q;
      cur_arready = !def_rv_q;
      cur_rvalid  = def_rv_q;
      cur_bvalid  = def_bv_q;
      cur_rdata   = 32'd0;
      cur_rresp   = 2'b11;
      cur_bresp   = 2'b11;
    end else begin
      cur_awready = s_awready[cur_s];
      cur_wready  = s_wready[cur_s];
      cur_arready = s_arready[cur_s];
      cur_rvalid  = s_rvalid[cur_s];
      cur_bvalid  = s_bvalid[cur_s];
      cur_rdata   = s_rdata[cur_s*32 +: 32];
      cur_rresp   = s_rresp[cur_s*2 +: 2];
      cur_bresp   = s_bresp[cur_s*2 +: 2];
    end

    if (cur_act) begin
      if (!sel_def) begin
        s_awvalid[cur_s] = cur_wr  && m_awvalid[cur_m];
        s_wvalid[cur_s]  = cur_wr  && m_wvalid[cur_m];
        s_arvalid[cur_s] = !cur_wr && m_arvalid[cur_m];
        s_rready[cur_s]  = m_rready[cur_m];
        s_bready[cur_s]  = m_bready[cur_m];
      end
      m_awready[cur_m] = cur_wr  && cur_awready;
      m_wready[cur_m]  = cur_wr  && cur_wready;
      m_arready[cur_m] = !cur_wr && cur_arready;
      m_rvalid[cur_m]  = !cur_wr && cur_rvalid;
      m_bvalid[cur_m]  = cur_wr  && cur_bvalid;
      m_rdata[cur_m*32 +: 32] = cur_rdata;
      m_rresp[cur_m*2 +: 2]   = cur_rresp;
      m_bresp[cur_m*2 +: 2]   = cur_bresp;
    end
  end

  assign aw_hs = cur_act &&  cur_wr && m_awvalid[cur_m] && cur_awready;
  assign w_hs  = cur_act &&  cur_wr && m_wvalid[cur_m]  && cur_wready;
  assign ar_hs = cur_act && !cur_wr && m_arvalid[cur_m] && cur_arready;
  assign r_hs  = cur_act && !cur_wr && cur_rvalid && m_rready[cur_m];
  assign b_hs  = cur_act &&  cur_wr && cur_bvalid && m_bready[cur_m];

  always_ff @(posedge clk) begin
    if (rst) begin
      busy_q <= 1'b0;
      wr_q   <= 1'b0;
      own_q  <= '0;
      rr_q   <= '0;
      slv_q  <= '0;
      def_rv_q <= 1'b0; def_bv_q <= 1'b0; def_aw_q <= 1'b0; def_w_q <= 1'b0;
    end else begin
      if (!busy_q && any_req) begin
        busy_q <= 1'b1;
        own_q  <= win;
        rr_q   <= win;
        wr_q   <= cur_wr;
        slv_q  <= cur_s;
      end
      // transaction ends on R or B handshake (may be the same cycle as grant
      // only if a slave answered combinationally, which none of ours do)
      if (r_hs || b_hs) busy_q <= 1'b0;

      // default (error) slave: 1-cycle latency responses
      if (sel_def) begin
        if (ar_hs) def_rv_q <= 1'b1;
        if (r_hs)  def_rv_q <= 1'b0;
        if (aw_hs) def_aw_q <= 1'b1;
        if (w_hs)  def_w_q  <= 1'b1;
        if ((aw_hs || def_aw_q) && (w_hs || def_w_q) && !def_bv_q) begin
          def_bv_q <= 1'b1;
          def_aw_q <= 1'b0;
          def_w_q  <= 1'b0;
        end
        if (b_hs) def_bv_q <= 1'b0;
      end
    end
  end
endmodule
