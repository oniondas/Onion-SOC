// =============================================================================
// wdt.sv — windowed watchdog with early warning and lock, v2
// (golden model: model/wdt_model.py, cycle-exact)
// -----------------------------------------------------------------------------
// Resets the SoC when firmware stops proving it is alive:
//   TIMEOUT  counter reached 0 (hang, dead loop, IRQ storm)             cause 1
//   EARLY    good kick while COUNT > WINDOW (runaway loop kicking fast) cause 2
//   BADKEY   KICK written with anything but 0xC0FFEE00 (wild write)     cause 3
// A single magic key rather than "any write" means a corrupted pointer that
// happens to hit KICK resets the chip instead of feeding the dog.
// The window (WINDOW_EN) catches the case a plain watchdog cannot: code that
// is stuck in a small loop that contains the kick.
//
// The block is reset only by power-on reset (`rst`); its own reset request
// `rst_o` (RST_LEN clocks) resets everything else in soc_top. So CAUSE
// survives the watchdog reset and the rebooted firmware can report it.
// `halt` (debugger has stopped the core) freezes the counter, otherwise
// single-stepping in GDB would always end in a watchdog reset.
//
// Registers:
//   0x00 CTRL   [0] EN [1] IRQ_EN [2] LOCK [3] WINDOW_EN   (locked: read-only)
//   0x04 LOAD   reload value (reset 0xFFFF)                 (locked: read-only)
//   0x08 WINDOW kick allowed only when COUNT <= WINDOW      (locked: read-only)
//   0x0C WARN   STATUS.WARN set when COUNT passes WARN      (locked: read-only)
//   0x10 KICK   write 0xC0FFEE00 (ignored while disabled)
//   0x14 COUNT  read-only
//   0x18 STATUS [0] WARN [2:1] CAUSE; write bit0 = clear WARN, bit4 = clear CAUSE
// irq = IRQ_EN && WARN. A watchdog reset clears EN and LOCK.
// =============================================================================
module wdt #(
  parameter logic [31:0] KEY     = 32'hC0FF_EE00,
  parameter int          RST_LEN = 15
) (
  input  logic        clk,
  input  logic        rst,          // power-on reset only
  input  logic        halt,
  input  logic        reg_req,
  input  logic        reg_we,
  input  logic [31:0] reg_addr,
  input  logic [31:0] reg_wdata,
  input  logic [3:0]  reg_wstrb,
  output logic [31:0] reg_rdata,
  output logic        irq,
  output logic        rst_o
);
  logic [3:0]  ctrl_q;
  logic [31:0] load_q, window_q, warn_q, cnt_q;
  logic        warn_f;
  logic [1:0]  cause_q;
  logic [4:0]  rst_cnt;

  logic [4:0] off;
  logic wr, rd, en, lock;
  assign off  = reg_addr[4:0];
  assign wr   = reg_req && reg_we;
  assign rd   = reg_req && !reg_we;
  assign en   = ctrl_q[0];
  assign lock = ctrl_q[2];

  // ---------------- why (and whether) the dog bites this cycle
  logic       timeout, kick, kick_bad, kick_early;
  logic [1:0] bite;
  assign timeout    = en && !halt && cnt_q == 32'd0;
  assign kick       = wr && off == 5'h10 && en;
  assign kick_bad   = kick && reg_wdata != KEY;
  assign kick_early = kick && !kick_bad && ctrl_q[3] && cnt_q > window_q;
  assign bite       = timeout ? 2'd1 : kick_bad ? 2'd3 : kick_early ? 2'd2 : 2'd0;

  always_ff @(posedge clk) begin
    if (rst) begin
      ctrl_q   <= 4'd0;
      load_q   <= 32'hFFFF;
      window_q <= 32'd0;
      warn_q   <= 32'd0;
      cnt_q    <= 32'hFFFF;
      warn_f   <= 1'b0;
      cause_q  <= 2'd0;
      rst_cnt  <= 5'd0;
    end else begin
      if (rst_cnt != 5'd0) rst_cnt <= rst_cnt - 5'd1;
      if (en && !halt && cnt_q != 32'd0) begin
        cnt_q <= cnt_q - 32'd1;
        if (cnt_q == warn_q) warn_f <= 1'b1;
      end
      if (kick && bite == 2'd0) cnt_q <= load_q;
      if (wr && off == 5'h18) begin
        if (reg_wdata[0]) warn_f  <= 1'b0;
        if (reg_wdata[4]) cause_q <= 2'd0;
      end
      if (wr && !lock) begin
        unique case (off)
          5'h00: begin
            ctrl_q <= reg_wdata[3:0];
            if (reg_wdata[0] && !en) cnt_q <= load_q;
          end
          5'h04: load_q   <= reg_wdata;
          5'h08: window_q <= reg_wdata;
          5'h0C: warn_q   <= reg_wdata;
          default: ;
        endcase
      end
      if (bite != 2'd0) begin
        ctrl_q  <= 4'd0;
        cnt_q   <= load_q;
        cause_q <= bite;
        rst_cnt <= 5'(RST_LEN);
      end
    end
  end

  always_ff @(posedge clk) begin
    if (rd) begin
      unique case (off)
        5'h00:   reg_rdata <= {28'b0, ctrl_q};
        5'h04:   reg_rdata <= load_q;
        5'h08:   reg_rdata <= window_q;
        5'h0C:   reg_rdata <= warn_q;
        5'h14:   reg_rdata <= cnt_q;
        5'h18:   reg_rdata <= {29'b0, cause_q, warn_f};
        default: reg_rdata <= 32'd0;
      endcase
    end
  end

  assign rst_o = rst_cnt != 5'd0;
  assign irq   = ctrl_q[1] && warn_f;

  logic unused;
  assign unused = ^{reg_addr[31:5], reg_wstrb};
endmodule
