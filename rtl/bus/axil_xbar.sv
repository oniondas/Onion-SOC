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
// v2.2: the grant is decided on the idle cycle and registered; routing uses only
// the registered grant (one arbitration cycle per transaction, see "current
// routing" below; `ONION_XBAR_COMB_GRANT restores the v2.1 combinational grant).
// The grant is held until the transaction's last handshake (R for a read,
// B for a write), so a master always sees a complete transaction.
//
// Decode: slave i is selected when (addr & MASK[i]) == BASE[i]. If no slave
// matches, an internal default slave answers with DECERR (resp = 2'b11) and
// RDATA = 0, so a bad pointer can never hang the bus.
//
// v2: AXI4 burst subset passed through (ARLEN/ARBURST/RLAST, AWLEN/AWBURST/
// WLAST); the grant is held until the R beat with RLAST (or B), so a burst is
// never interleaved. The default slave answers every beat of a burst with
// DECERR and RLAST on the last one.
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
  input  logic [NM*8-1:0]     m_awlen,
  input  logic [NM*2-1:0]     m_awburst,
  input  logic [NM-1:0]       m_wvalid,
  output logic [NM-1:0]       m_wready,
  input  logic [NM*32-1:0]    m_wdata,
  input  logic [NM*4-1:0]     m_wstrb,
  input  logic [NM-1:0]       m_wlast,
  output logic [NM-1:0]       m_bvalid,
  input  logic [NM-1:0]       m_bready,
  output logic [NM*2-1:0]     m_bresp,
  input  logic [NM-1:0]       m_arvalid,
  output logic [NM-1:0]       m_arready,
  input  logic [NM*32-1:0]    m_araddr,
  input  logic [NM*8-1:0]     m_arlen,
  input  logic [NM*2-1:0]     m_arburst,
  output logic [NM-1:0]       m_rvalid,
  input  logic [NM-1:0]       m_rready,
  output logic [NM*32-1:0]    m_rdata,
  output logic [NM*2-1:0]     m_rresp,
  output logic [NM-1:0]       m_rlast,
  // ---------------- slaves (master ports of the xbar)
  output logic [NS-1:0]       s_awvalid,
  input  logic [NS-1:0]       s_awready,
  output logic [31:0]         s_awaddr,
  output logic [7:0]          s_awlen,
  output logic [1:0]          s_awburst,
  output logic [NS-1:0]       s_wvalid,
  input  logic [NS-1:0]       s_wready,
  output logic [31:0]         s_wdata,
  output logic [3:0]          s_wstrb,
  output logic                s_wlast,
  input  logic [NS-1:0]       s_bvalid,
  output logic [NS-1:0]       s_bready,
  input  logic [NS*2-1:0]     s_bresp,
  output logic [NS-1:0]       s_arvalid,
  input  logic [NS-1:0]       s_arready,
  output logic [31:0]         s_araddr,
  output logic [7:0]          s_arlen,
  output logic [1:0]          s_arburst,
  input  logic [NS-1:0]       s_rvalid,
  output logic [NS-1:0]       s_rready,
  input  logic [NS*32-1:0]    s_rdata,
  input  logic [NS*2-1:0]     s_rresp,
  input  logic [NS-1:0]       s_rlast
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

  // grant decision (idle cycle only): winner, direction and target slave. These
  // only feed the grant registers below.
  logic          g_wr;
  logic [31:0]   g_addr;
  logic [SW-1:0] g_s;
  always_comb begin
    g_wr   = m_awvalid[win];            // a master issues either a read or a write
    g_addr = g_wr ? m_awaddr[win*32 +: 32] : m_araddr[win*32 +: 32];
    g_s    = decode(g_addr);
  end

  // current routing.
`ifdef ONION_XBAR_COMB_GRANT
  // v2.1 behaviour: registered while busy, combinational on the idle cycle (no
  // arbitration bubble, but READY then depends on arbiter + address decode).
  logic          cur_act, cur_wr;
  logic [MW-1:0] cur_m;
  logic [SW-1:0] cur_s;
  assign cur_act = busy_q ? 1'b1  : any_req;
  assign cur_m   = busy_q ? own_q : win;
  assign cur_wr  = busy_q ? wr_q  : g_wr;
  assign cur_s   = busy_q ? slv_q : g_s;
`else
  // v2.2 (FPGA timing): routing comes only from the grant registers. On the idle
  // cycle the winner and its slave are latched and nothing is forwarded; the
  // handshakes start on the next cycle. In v2.1 the path
  //   cache FSM → AWVALID → round-robin → address mux → decode → slave select
  //   → slave WREADY mux → master WREADY → cache FSM
  // closed a combinational loop through two modules in one cycle: 21 LUT levels,
  // 15.5 ns, the worst path after the accelerator (fails at 66.7 MHz). Now that loop
  // is cut at slv_q/own_q: request → grant register (≈ 8 levels) and
  // grant register → READY mux → master (≈ 4 levels).
  // Cost: one cycle per bus transaction (one cache refill burst, or one uncached
  // load/store), not per beat.
  logic          cur_act, cur_wr;
  logic [MW-1:0] cur_m;
  logic [SW-1:0] cur_s;
  assign cur_act = busy_q;
  assign cur_m   = own_q;
  assign cur_wr  = wr_q;
  assign cur_s   = slv_q;
`endif

  // ------------------------------------------------------------ default slave
  logic def_rv_q, def_bv_q, def_aw_q, def_w_q;
  logic [7:0] def_len_q, def_cnt_q;

  // ------------------------------------------------------------ routing
  logic sel_def;
  assign sel_def = (cur_s == DEF_SLV);

  assign s_awaddr = m_awaddr[cur_m*32 +: 32];
  assign s_araddr = m_araddr[cur_m*32 +: 32];
  assign s_wdata  = m_wdata [cur_m*32 +: 32];
  assign s_wstrb  = m_wstrb [cur_m*4  +: 4];
  assign s_wlast  = m_wlast [cur_m];
  assign s_awlen  = m_awlen [cur_m*8 +: 8];
  assign s_awburst= m_awburst[cur_m*2 +: 2];
  assign s_arlen  = m_arlen [cur_m*8 +: 8];
  assign s_arburst= m_arburst[cur_m*2 +: 2];

  logic aw_hs, w_hs, ar_hs, r_hs, b_hs;
  logic cur_awready, cur_wready, cur_arready, cur_rvalid, cur_bvalid, cur_rlast;
  logic [31:0] cur_rdata;
  logic [1:0]  cur_rresp, cur_bresp;

  always_comb begin
    s_awvalid = '0; s_wvalid = '0; s_arvalid = '0; s_rready = '0; s_bready = '0;
    m_awready = '0; m_wready = '0; m_arready = '0; m_rvalid = '0; m_bvalid = '0;
    m_rdata   = '0; m_rresp  = '0; m_bresp   = '0; m_rlast = '0;

    if (sel_def) begin
      cur_awready = !def_aw_q && !def_bv_q;
      cur_wready  = !def_w_q  && !def_bv_q;
      cur_arready = !def_rv_q;
      cur_rvalid  = def_rv_q;
      cur_bvalid  = def_bv_q;
      cur_rdata   = 32'd0;
      cur_rresp   = 2'b11;
      cur_rlast   = (def_cnt_q == def_len_q);
      cur_bresp   = 2'b11;
    end else begin
      cur_awready = s_awready[cur_s];
      cur_wready  = s_wready[cur_s];
      cur_arready = s_arready[cur_s];
      cur_rvalid  = s_rvalid[cur_s];
      cur_bvalid  = s_bvalid[cur_s];
      cur_rdata   = s_rdata[cur_s*32 +: 32];
      cur_rlast   = s_rlast[cur_s];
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
      m_rlast[cur_m]          = !cur_wr && cur_rlast;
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
      def_len_q <= 8'd0; def_cnt_q <= 8'd0;
    end else begin
      if (!busy_q && any_req) begin
        busy_q <= 1'b1;
        own_q  <= win;
        rr_q   <= win;
        wr_q   <= g_wr;
        slv_q  <= g_s;
      end
      // transaction ends on R or B handshake (may be the same cycle as grant
      // only if a slave answered combinationally, which none of ours do)
      if ((r_hs && cur_rlast) || b_hs) busy_q <= 1'b0;

      // default (error) slave: 1-cycle latency responses
      if (sel_def) begin
        if (ar_hs) begin
          def_rv_q  <= 1'b1;
          def_len_q <= s_arlen;
          def_cnt_q <= 8'd0;
        end
        if (r_hs) begin
          if (cur_rlast) def_rv_q <= 1'b0;
          else           def_cnt_q <= def_cnt_q + 8'd1;
        end
        if (aw_hs) def_aw_q <= 1'b1;
        if (w_hs && s_wlast) def_w_q <= 1'b1;   // swallow beats until WLAST
        if ((aw_hs || def_aw_q) && ((w_hs && s_wlast) || def_w_q) && !def_bv_q) begin
          def_bv_q <= 1'b1;
          def_aw_q <= 1'b0;
          def_w_q  <= 1'b0;
        end
        if (b_hs) def_bv_q <= 1'b0;
      end
    end
  end
endmodule
