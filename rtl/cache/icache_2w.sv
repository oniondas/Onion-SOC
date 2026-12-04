// =============================================================================
// icache_2w.sv — experiment: 4 KB 2-way set-associative variant of icache.sv
// -----------------------------------------------------------------------------
// Same capacity, line size, refill (critical-word-first WRAP burst, early
// restart, REREAD) and port list as icache.sv, so it drops into soc_top.
//   sets S = 4096 / (2 ways x 16 B) = 128
//   offset = addr[3:2], index = addr[10:4], tag = addr[31:11] (21 bits)
// Both ways' tag and data RAMs are read in parallel with addr_next. In IF:
//   hit_w = valid[w][set] && tag_w == addr_cur[31:11]   (two comparators)
//   instr = hit_1 ? data_1 : data_0                    (way mux AFTER compare)
// That mux is the timing cost against direct mapped, where instr = data_q
// leaves the RAM with no logic and only `valid` waits for the compare.
// Replacement: 1 LRU bit per set (flip-flops): the victim is an invalid way if
// any, else the least recently used one. A hit or a refill marks its way MRU.
// =============================================================================
module icache_2w
(
  input  logic        clk,
  input  logic        rst,
  input  logic [31:0] addr_next,
  input  logic [31:0] addr_cur,
  output logic        valid,
  output logic [31:0] instr,
  output logic        fault,
  input  logic        invalidate,
  output logic        m_arvalid,
  input  logic        m_arready,
  output logic [31:0] m_araddr,
  output logic [7:0]  m_arlen,
  output logic [1:0]  m_arburst,
  input  logic        m_rvalid,
  input  logic        m_rlast,
  output logic        m_rready,
  input  logic [31:0] m_rdata,
  input  logic [1:0]  m_rresp
);
  typedef enum logic [1:0] { S_IDLE, S_AR, S_R, S_REREAD } state_e;
  state_e state;

  logic [127:0] valid0_q, valid1_q, lru_q;    // lru_q[s] = way to replace next
  logic [20:0]  tag0_q, tag1_q;
  logic [31:0]  data0_q, data1_q;
  logic [27:0]  line_q;
  logic [1:0]   word_q;
  logic         way_q;                        // way being refilled
  logic         kill_fill;
  logic [31:0]  fbuf [4];
  logic [3:0]   fhave;
  logic         data_we, tag_we;

  sdp_ram #(.WIDTH(21), .DEPTH(128)) u_tag0 (
    .clk, .raddr(addr_next[10:4]), .rdata(tag0_q),
    .we(tag_we && !way_q), .wbe(1'b1), .waddr(line_q[6:0]), .wdata(line_q[27:7]));
  sdp_ram #(.WIDTH(21), .DEPTH(128)) u_tag1 (
    .clk, .raddr(addr_next[10:4]), .rdata(tag1_q),
    .we(tag_we && way_q), .wbe(1'b1), .waddr(line_q[6:0]), .wdata(line_q[27:7]));
  sdp_ram #(.WIDTH(32), .DEPTH(512)) u_data0 (
    .clk, .raddr(addr_next[10:2]), .rdata(data0_q),
    .we(data_we && !way_q), .wbe(1'b1), .waddr({line_q[6:0], word_q}), .wdata(m_rdata));
  sdp_ram #(.WIDTH(32), .DEPTH(512)) u_data1 (
    .clk, .raddr(addr_next[10:2]), .rdata(data1_q),
    .we(data_we && way_q), .wbe(1'b1), .waddr({line_q[6:0], word_q}), .wdata(m_rdata));

  logic [8:0] raddr_q;
  logic       rd_match;
  always_ff @(posedge clk) raddr_q <= addr_next[10:2];
  assign rd_match = (raddr_q == addr_cur[10:2]);

  logic [6:0] set;
  logic       cacheable, hit0, hit1, hit;
  assign set       = addr_cur[10:4];
  assign cacheable = onion_pkg::is_cacheable(addr_cur);
  assign hit0      = valid0_q[set] && (tag0_q == addr_cur[31:11]);
  assign hit1      = valid1_q[set] && (tag1_q == addr_cur[31:11]);
  assign hit       = hit0 || hit1;

  logic fill_hit;
  assign fill_hit = (state == S_R || state == S_REREAD) && !kill_fill && !invalidate &&
                    (addr_cur[31:4] == line_q) && fhave[addr_cur[3:2]];

  assign valid = ((state == S_IDLE) && cacheable && hit && rd_match) || fill_hit;
  assign instr = fill_hit ? fbuf[addr_cur[3:2]] : (hit1 ? data1_q : data0_q);
  assign fault = (state == S_IDLE) && !cacheable;

  assign data_we = (state == S_R) && m_rvalid;
  assign tag_we  = data_we && m_rlast;

  assign m_arvalid = (state == S_AR);
  assign m_araddr  = {line_q, word_q, 2'b00};
  assign m_arlen   = 8'd3;
  assign m_arburst = 2'b10;
  assign m_rready  = (state == S_R);

  logic victim;
  assign victim = !valid0_q[set] ? 1'b0 : !valid1_q[set] ? 1'b1 : lru_q[set];

  always_ff @(posedge clk) begin
    if (rst) begin
      state     <= S_IDLE;
      valid0_q  <= '0;
      valid1_q  <= '0;
      lru_q     <= '0;
      kill_fill <= 1'b0;
      word_q    <= 2'd0;
      line_q    <= '0;
      way_q     <= 1'b0;
      fhave     <= 4'b0000;
    end else begin
      if (invalidate) begin
        valid0_q <= '0;
        valid1_q <= '0;
        if (state != S_IDLE) kill_fill <= 1'b1;
      end
      unique case (state)
        S_IDLE: begin
          if (cacheable && rd_match && hit) lru_q[set] <= hit0;   // other way is LRU
          if (cacheable && rd_match && !hit && !invalidate) begin
            line_q <= addr_cur[31:4];
            word_q <= addr_cur[3:2];
            way_q  <= victim;
            fhave  <= 4'b0000;
            state  <= S_AR;
          end
        end
        S_AR: if (m_arready) state <= S_R;
        S_R: if (m_rvalid) begin
          word_q <= word_q + 2'd1;
          fbuf[word_q]  <= m_rdata;
          fhave[word_q] <= 1'b1;
          if (m_rlast) begin
            if (!kill_fill && !invalidate) begin
              if (way_q) valid1_q[line_q[6:0]] <= 1'b1;
              else       valid0_q[line_q[6:0]] <= 1'b1;
              lru_q[line_q[6:0]] <= !way_q;
            end
            kill_fill <= 1'b0;
            state     <= S_REREAD;
          end
        end
        default: state <= S_IDLE;
      endcase
    end
  end

`ifndef SYNTHESIS
  longint st_cyc, st_miss, st_wait, st_rdm, st_deliv;
  initial begin st_cyc = 0; st_miss = 0; st_wait = 0; st_rdm = 0; st_deliv = 0; end
  always_ff @(posedge clk) if (!rst) begin
    st_cyc <= st_cyc + 1;
    if (state == S_IDLE && cacheable && rd_match && !hit && !invalidate) st_miss <= st_miss + 1;
    if (!valid && !fault && !(state == S_IDLE && !rd_match)) st_wait <= st_wait + 1;
    if (state == S_IDLE && !rd_match) st_rdm <= st_rdm + 1;
    if (valid) st_deliv <= st_deliv + 1;
  end
  final $display("[icstat] variant=2w4k cycles=%0d misses=%0d miss_wait=%0d rdmismatch=%0d valid_cycles=%0d prefetches=0 pf_hits=0",
                 st_cyc, st_miss, st_wait, st_rdm, st_deliv);
`endif

  logic unused;
  assign unused = ^m_rresp;
endmodule
