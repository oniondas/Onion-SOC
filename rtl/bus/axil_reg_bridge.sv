// =============================================================================
// axil_reg_bridge.sv — AXI4 (burst subset) slave → simple register/RAM port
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
// v2: AXI4 bursts (the caches refill and write back whole 16-byte lines).
//   * ARLEN/AWLEN = beats − 1, ARBURST/AWBURST = INCR (01) or WRAP (10).
//     WRAP is used for critical-word-first I-cache refills: the burst starts
//     at the missing word and wraps inside the (LEN+1)·4-byte aligned block.
//     Next beat address (LEN+1 a power of two for WRAP, as AXI requires):
//         INCR : a + 4
//         WRAP : (a & ~M) | ((a + 4) & M),   M = LEN·4  (the in-block bits)
//   * Reads stream one beat per cycle: the strobe for beat k+1 is issued in
//     the cycle beat k is accepted (RVALID & RREADY), so the sync RAM's data
//     for k+1 is on RDATA the next cycle; if the master stalls, nothing is
//     strobed and RDATA (= reg_rdata) stays put, as AXI requires.
//   * Writes: AW and the first W are accepted together (as in v1); later W
//     beats are written one per cycle; B after the beat with WLAST.
//   * LEN = 0 is exactly the v1 AXI4-Lite timing (AR in cycle 0, R in 1), so
//     single uncached accesses to peripherals are unchanged.
// Peripherals are only ever accessed with LEN = 0 (uncached), so a burst
// never repeats a read with side effects (e.g. the UART RX FIFO pop).
// =============================================================================
module axil_reg_bridge (
  input  logic        clk,
  input  logic        rst,
  input  logic        s_awvalid,
  output logic        s_awready,
  input  logic [31:0] s_awaddr,
  input  logic [7:0]  s_awlen,
  input  logic [1:0]  s_awburst,
  input  logic        s_wvalid,
  output logic        s_wready,
  input  logic [31:0] s_wdata,
  input  logic [3:0]  s_wstrb,
  input  logic        s_wlast,
  output logic        s_bvalid,
  input  logic        s_bready,
  output logic [1:0]  s_bresp,
  input  logic        s_arvalid,
  output logic        s_arready,
  input  logic [31:0] s_araddr,
  input  logic [7:0]  s_arlen,
  input  logic [1:0]  s_arburst,
  output logic        s_rvalid,
  input  logic        s_rready,
  output logic [31:0] s_rdata,
  output logic [1:0]  s_rresp,
  output logic        s_rlast,
  // register side
  output logic        reg_req,
  output logic        reg_we,
  output logic [31:0] reg_addr,
  output logic [31:0] reg_wdata,
  output logic [3:0]  reg_wstrb,
  input  logic [31:0] reg_rdata
);
  typedef enum logic [1:0] { S_IDLE, S_R, S_W, S_B } state_e;
  state_e      state;
  logic [31:0] addr_q, addr_nx;
  logic [7:0]  len_q, cnt_q;
  logic        wrap_q;
  logic        rd_acc, wr_acc, r_next, w_next;

  // next beat address (see header)
  // v2.1: the wrap mask only spans bits 9:0 (len_q is 8 bits, beats are 4 bytes), so it is
  // 10 bits wide; above bit 9 a WRAP burst never changes the address.
  logic [9:0]  wmask, lo_inc;
  assign wmask   = {len_q, 2'b00};
  assign lo_inc  = addr_q[9:0] + 10'd4;
  assign addr_nx = wrap_q ? {addr_q[31:10], (addr_q[9:0] & ~wmask) | (lo_inc & wmask)} : (addr_q + 32'd4);

  assign rd_acc = (state == S_IDLE) && s_arvalid;
  assign wr_acc = (state == S_IDLE) && !s_arvalid && s_awvalid && s_wvalid;
  assign r_next = (state == S_R) && s_rready && (cnt_q != len_q);   // accept beat, strobe the next
  assign w_next = (state == S_W) && s_wvalid;

  assign s_arready = (state == S_IDLE);
  assign s_awready = wr_acc;
  assign s_wready  = wr_acc || (state == S_W);

  assign reg_req   = rd_acc || wr_acc || r_next || w_next;
  assign reg_we    = wr_acc || w_next;
  always_comb begin
    if (rd_acc)                 reg_addr = s_araddr;
    else if (wr_acc)            reg_addr = s_awaddr;
    else if (r_next || w_next)  reg_addr = addr_nx;
    else                        reg_addr = addr_q;
  end
  assign reg_wdata = s_wdata;
  assign reg_wstrb = s_wstrb;

  assign s_rvalid = (state == S_R);
  assign s_rlast  = (state == S_R) && (cnt_q == len_q);
  assign s_rdata  = reg_rdata;
  assign s_rresp  = 2'b00;
  assign s_bvalid = (state == S_B);
  assign s_bresp  = 2'b00;

  always_ff @(posedge clk) begin
    if (rst) begin
      state  <= S_IDLE;
      addr_q <= 32'd0;
      len_q  <= 8'd0;
      cnt_q  <= 8'd0;
      wrap_q <= 1'b0;
    end else begin
      unique case (state)
        S_IDLE: begin
          cnt_q <= 8'd0;
          if (rd_acc) begin
            state <= S_R; addr_q <= s_araddr; len_q <= s_arlen; wrap_q <= (s_arburst == 2'b10);
          end else if (wr_acc) begin
            state <= (s_wlast || s_awlen == 8'd0) ? S_B : S_W;
            addr_q <= s_awaddr; len_q <= s_awlen; wrap_q <= (s_awburst == 2'b10);
          end
        end
        S_R: if (s_rready) begin
          if (cnt_q == len_q) state <= S_IDLE;
          else begin addr_q <= addr_nx; cnt_q <= cnt_q + 8'd1; end
        end
        S_W: if (s_wvalid) begin
          addr_q <= addr_nx;
          if (s_wlast) state <= S_B;
        end
        S_B:     if (s_bready) state <= S_IDLE;
        default: state <= S_IDLE;
      endcase
    end
  end
endmodule
