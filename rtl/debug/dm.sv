// =============================================================================
// dm.sv — RISC-V Debug Module (External Debug Support 0.13.2), v2
// -----------------------------------------------------------------------------
// One hart. What a debugger (OpenOCD + GDB) needs, and nothing it can live
// without:
//   * run control: haltreq, resumereq, single step (dcsr.step), ebreak → debug
//     (dcsr.ebreakm), ndmreset (resets the SoC but not the debug logic),
//     havereset / ackhavereset
//   * abstract command "Access Register" (cmdtype 0), 32-bit: GPRs
//     (regno 0x1000-0x101F) and CSRs incl. dpc/dcsr (0x0000-0x0FFF), executed
//     directly through a register port of the halted core: no program buffer
//     (progbufsize = 0) and no debug ROM, so the core needs no "debug mode
//     instruction execution" at all
//   * System Bus Access (SBA): 8/16/32-bit reads and writes of any address
//     through an AXI master port, with auto-increment and read-on-addr /
//     read-on-data, so memory is accessible while the hart runs or is halted.
//     The core flushes its D-cache when it halts, and invalidates the I-cache
//     when it resumes, so software breakpoints written through SBA work.
//     SBA is NOT coherent with the write-back D-cache while the hart runs:
//     cacheable data read then may be stale, and an SBA write to a line the
//     core holds dirty is lost when that line is written back. Peripherals
//     (uncached) are always exact; for cacheable memory, halt first.
// Why this subset: with progbufsize = 0 OpenOCD uses abstract register access
// for registers and SBA for memory, which is all GDB needs (load, break,
// step, continue, inspect). A program buffer would need the core to execute
// instructions in debug mode, i.e. a second fetch path; not worth it here.
//
// DMI (from the DTM, already in this clock domain): one request at a time,
// answered the next cycle; every operation completes in one cycle except
// SBA (a few bus cycles) — during which sbbusy is reported.
// Reset: `rst` is power-on reset only; ndmreset_o resets the rest of the SoC.
// =============================================================================
module dm (
  input  logic        clk,
  input  logic        rst,             // power-on reset
  // DMI
  input  logic        dmi_req,
  input  logic [6:0]  dmi_addr,
  input  logic [31:0] dmi_wdata,
  input  logic [1:0]  dmi_op,          // 1 read, 2 write
  output logic        dmi_resp,
  output logic [31:0] dmi_rdata,
  output logic [1:0]  dmi_resp_op,     // 0 ok, 2 failed
  // hart
  input  logic        hart_rst,        // the hart is in reset (SoC reset)
  output logic        haltreq,
  output logic        resumereq,
  input  logic        halted,
  input  logic        resumeack,
  output logic        reg_req,
  output logic        reg_we,
  output logic [15:0] reg_addr,
  output logic [31:0] reg_wdata,
  input  logic [31:0] reg_rdata,
  input  logic        reg_err,
  output logic        ndmreset_o,
  // system bus master (AXI4, single beats)
  output logic        m_awvalid,
  input  logic        m_awready,
  output logic [31:0] m_awaddr,
  output logic        m_wvalid,
  input  logic        m_wready,
  output logic [31:0] m_wdata,
  output logic [3:0]  m_wstrb,
  input  logic        m_bvalid,
  output logic        m_bready,
  input  logic [1:0]  m_bresp,
  output logic        m_arvalid,
  input  logic        m_arready,
  output logic [31:0] m_araddr,
  input  logic        m_rvalid,
  output logic        m_rready,
  input  logic [31:0] m_rdata,
  input  logic [1:0]  m_rresp
);
  localparam logic [6:0] A_DATA0 = 7'h04, A_DMCONTROL = 7'h10, A_DMSTATUS = 7'h11,
                         A_HARTINFO = 7'h12, A_ABSTRACTCS = 7'h16, A_COMMAND = 7'h17,
                         A_ABSTRACTAUTO = 7'h18, A_SBCS = 7'h38, A_SBADDRESS0 = 7'h39,
                         A_SBDATA0 = 7'h3C, A_HALTSUM0 = 7'h40;

  logic        dmactive, ndmreset, haltreq_q, resumereq_q, resumeack_q, havereset_q;
  logic [9:0]  hartsel;
  logic [31:0] data0;
  logic [2:0]  cmderr;
  // SBA
  logic [2:0]  sbaccess, sberror;
  logic        sbbusy, sbbusyerror, sbreadonaddr, sbreadondata, sbautoinc;
  logic [31:0] sbaddr, sbdata;
  logic        sb_rd_pend, sb_wr_pend, ar_done, aw_done, w_done;

  logic rd, wr, sel;
  assign rd  = dmi_req && dmi_op == 2'd1;
  assign wr  = dmi_req && dmi_op == 2'd2;
  assign sel = hartsel == 10'd0;          // only hart 0 exists

  // ---------------- abstract command decode (write of COMMAND)
  logic        cmd_go;
  logic [7:0]  c_type;
  logic [2:0]  c_size;
  logic        c_postinc, c_postexec, c_transfer, c_write;
  logic [15:0] c_regno;
  assign {c_type, c_size, c_postinc, c_postexec, c_transfer, c_write, c_regno} =
         {dmi_wdata[31:24], dmi_wdata[22:20], dmi_wdata[19], dmi_wdata[18],
          dmi_wdata[17], dmi_wdata[16], dmi_wdata[15:0]};
  assign cmd_go = wr && dmi_addr == A_COMMAND && cmderr == 3'd0 && dmactive;

  logic [2:0] cmd_err_n;
  always_comb begin
    cmd_err_n = 3'd0;
    if (c_type != 8'd0 || c_postexec || c_postinc)        cmd_err_n = 3'd2;   // not supported
    else if (c_transfer && c_size != 3'd2)                cmd_err_n = 3'd2;
    else if (c_transfer && !halted)                       cmd_err_n = 3'd4;   // halt/resume
    else if (c_transfer && reg_err)                       cmd_err_n = 3'd3;   // exception
  end
  // the register port is driven combinationally from the command being written
  assign reg_req   = cmd_go && c_type == 8'd0 && c_transfer && c_size == 3'd2 && halted &&
                     !c_postexec && !c_postinc;
  assign reg_addr  = c_regno;
  assign reg_we    = c_write;          // the core ignores writes to unknown/read-only CSRs
  assign reg_wdata = data0;

  // ---------------- SBA access sizes and lanes
  logic [3:0]  sb_strb;
  logic [31:0] sb_wlane, sb_rext;
  logic        sb_size_ok, sb_align_ok;
  // alignment is checked on the address the access will use: a read-on-addr
  // access starts at the same edge that writes SBADDRESS0, so that write's
  // data is the address, not the (old) sbaddr register
  logic [1:0]  sb_chk_lo;
  assign sb_chk_lo = (wr && dmi_addr == A_SBADDRESS0) ? dmi_wdata[1:0] : sbaddr[1:0];
  always_comb begin
    sb_size_ok  = sbaccess <= 3'd2;
    sb_align_ok = (sbaccess == 3'd0) || (sbaccess == 3'd1 && !sb_chk_lo[0]) ||
                  (sbaccess == 3'd2 && sb_chk_lo == 2'b00);
    unique case (sbaccess)
      3'd0:    begin sb_strb = 4'b0001 << sbaddr[1:0]; sb_wlane = {4{sbdata[7:0]}}; end
      3'd1:    begin sb_strb = sbaddr[1] ? 4'b1100 : 4'b0011; sb_wlane = {2{sbdata[15:0]}}; end
      default: begin sb_strb = 4'b1111; sb_wlane = sbdata; end
    endcase
    sb_rext = m_rdata >> {sbaddr[1:0], 3'b000};
    unique case (sbaccess)
      3'd0:    sb_rext = {24'b0, sb_rext[7:0]};
      3'd1:    sb_rext = {16'b0, sb_rext[15:0]};
      default: ;
    endcase
  end
  logic [2:0]  sb_inc;     // access size in bytes: 1, 2 or 4
  assign sb_inc = (sbaccess == 3'd0) ? 3'd1 : (sbaccess == 3'd1) ? 3'd2 : 3'd4;

  // a new SBA access may start only when idle and no error is latched
  logic sb_ok;
  assign sb_ok = !sbbusy && sberror == 3'd0 && !sbbusyerror;
  logic sb_start_rd, sb_start_wr;
  assign sb_start_rd = sb_ok && sb_size_ok && sb_align_ok &&
                       ((wr && dmi_addr == A_SBADDRESS0 && sbreadonaddr) ||
                        (rd && dmi_addr == A_SBDATA0 && sbreadondata));
  assign sb_start_wr = sb_ok && sb_size_ok && sb_align_ok && wr && dmi_addr == A_SBDATA0;

  // ---------------- state
  always_ff @(posedge clk) begin
    if (rst) begin
      dmactive    <= 1'b0;
      ndmreset    <= 1'b0;
      haltreq_q   <= 1'b0;
      resumereq_q <= 1'b0;
      resumeack_q <= 1'b0;
      havereset_q <= 1'b1;
      hartsel     <= '0;
      data0       <= '0;
      cmderr      <= '0;
      sbaccess    <= 3'd2;
      sberror     <= '0;
      sbbusy      <= 1'b0;
      sbbusyerror <= 1'b0;
      sbreadonaddr <= 1'b0;
      sbreadondata <= 1'b0;
      sbautoinc   <= 1'b0;
      sbaddr      <= '0;
      sbdata      <= '0;
      sb_rd_pend  <= 1'b0;
      sb_wr_pend  <= 1'b0;
      ar_done     <= 1'b0;
      aw_done     <= 1'b0;
      w_done      <= 1'b0;
      dmi_resp    <= 1'b0;
      dmi_rdata   <= '0;
      dmi_resp_op <= '0;
    end else begin
      dmi_resp    <= dmi_req;
      dmi_resp_op <= 2'd0;
      if (hart_rst) havereset_q <= 1'b1;
      if (resumeack) begin
        resumereq_q <= 1'b0;
        resumeack_q <= 1'b1;
      end

      // ---- DMI writes
      if (wr) begin
        unique case (dmi_addr)
          A_DMCONTROL: begin
            dmactive <= dmi_wdata[0];
            if (!dmi_wdata[0]) begin            // dmactive = 0: reset the DM
              ndmreset <= 1'b0; haltreq_q <= 1'b0; resumereq_q <= 1'b0;
              cmderr <= '0; hartsel <= '0;
              // v2.1: debug spec 0.13.2, dmactive = 0 returns the DM's registers to their
              // reset values. v2 kept DATA0 and the SBA configuration/errors; an access
              // already on the bus finishes (sbbusy, sbaddr and sbdata are left alone).
              data0 <= '0;
              sberror <= '0; sbbusyerror <= 1'b0;
              sbaccess <= 3'd2; sbreadonaddr <= 1'b0; sbreadondata <= 1'b0; sbautoinc <= 1'b0;
            end else begin
              ndmreset  <= dmi_wdata[1];
              hartsel   <= dmi_wdata[25:16];
              haltreq_q <= dmi_wdata[31];
              if (dmi_wdata[30] && !dmi_wdata[31] && dmi_wdata[25:16] == 10'd0 && halted) begin
                resumereq_q <= 1'b1;            // held until the hart resumes
                resumeack_q <= 1'b0;
              end
              if (dmi_wdata[28]) havereset_q <= 1'b0;
            end
          end
          A_DATA0:       if (dmactive) data0 <= dmi_wdata;
          A_ABSTRACTCS:  cmderr <= cmderr & ~dmi_wdata[10:8];          // W1C
          A_COMMAND:     if (cmd_go) begin
            cmderr <= cmd_err_n;
            if (cmd_err_n == 3'd0 && c_transfer && !c_write) data0 <= reg_rdata;
          end
          A_SBCS: begin
            if (dmi_wdata[22]) sbbusyerror <= 1'b0;
            sberror      <= sberror & ~dmi_wdata[14:12];
            sbreadonaddr <= dmi_wdata[20];
            sbaccess     <= dmi_wdata[19:17];
            sbautoinc    <= dmi_wdata[16];
            sbreadondata <= dmi_wdata[15];
          end
          A_SBADDRESS0: begin
            if (sbbusy) sbbusyerror <= 1'b1;
            else        sbaddr <= dmi_wdata;
          end
          A_SBDATA0: begin
            if (sbbusy) sbbusyerror <= 1'b1;
            else        sbdata <= dmi_wdata;
          end
          default: ;
        endcase
      end
      if (rd && dmi_addr == A_SBDATA0 && sbbusy) sbbusyerror <= 1'b1;

      // ---- SBA start. SBADDRESS0/SBDATA0 are written at this same edge and
      //      the bus request is raised from the next cycle, so the access uses
      //      the new address (read-on-addr) or the new data (write).
      if (sb_start_rd || sb_start_wr) begin
        sbbusy     <= 1'b1;
        sb_rd_pend <= sb_start_rd;
        sb_wr_pend <= sb_start_wr;
        ar_done    <= 1'b0;
        aw_done    <= 1'b0;
        w_done     <= 1'b0;
      end else if ((wr && (dmi_addr == A_SBDATA0 || (dmi_addr == A_SBADDRESS0 && sbreadonaddr))) ||
                   (rd && dmi_addr == A_SBDATA0 && sbreadondata)) begin
        // v2.1: an unsupported size is reported as such (4) even though the alignment
        // check, which only knows sizes 0-2, also fails for it (v2 reported 3)
        if (sb_ok && !sb_size_ok)       sberror <= 3'd4;
        else if (sb_ok && !sb_align_ok) sberror <= 3'd3;
      end

      // ---- SBA bus side
      if (m_arvalid && m_arready) ar_done <= 1'b1;
      if (sb_rd_pend && m_rvalid) begin
        sb_rd_pend <= 1'b0;
        sbbusy     <= 1'b0;
        if (m_rresp != 2'b00) sberror <= 3'd2;
        else begin
          sbdata <= sb_rext;
          if (sbautoinc) sbaddr <= sbaddr + 32'(sb_inc);
        end
      end
      if (sb_wr_pend) begin
        if (m_awvalid && m_awready) aw_done <= 1'b1;
        if (m_wvalid && m_wready)   w_done  <= 1'b1;
        if (m_bvalid) begin
          sb_wr_pend <= 1'b0;
          sbbusy     <= 1'b0;
          if (m_bresp != 2'b00) sberror <= 3'd2;
          else if (sbautoinc)   sbaddr <= sbaddr + 32'(sb_inc);
        end
      end

      // ---- DMI read data (value before this cycle's updates)
      if (rd) begin
        unique case (dmi_addr)
          A_DATA0:        dmi_rdata <= data0;
          A_DMCONTROL:    dmi_rdata <= {haltreq_q, 1'b0, 1'b0, 1'b0, 2'b0, hartsel, 14'b0, ndmreset, dmactive};
          A_DMSTATUS:     dmi_rdata <= {9'b0, 1'b0, 2'b0,
                                        {2{sel && havereset_q}},
                                        {2{sel && resumeack_q}},
                                        {2{!sel}},                     // nonexistent
                                        {2{sel && hart_rst}},          // unavail (in reset)
                                        {2{sel && !halted && !hart_rst}},
                                        {2{sel && halted}},
                                        1'b1, 1'b0, 1'b0, 1'b0, 4'd2}; // authenticated, version 0.13
          A_HARTINFO:     dmi_rdata <= 32'd0;
          A_ABSTRACTCS:   dmi_rdata <= {3'b0, 5'd0, 11'b0, 1'b0, 1'b0, cmderr, 4'b0, 4'd1};
          A_HALTSUM0:     dmi_rdata <= {31'b0, halted};
          A_SBCS:         dmi_rdata <= {3'd1, 6'b0, sbbusyerror, sbbusy, sbreadonaddr, sbaccess,
                                        sbautoinc, sbreadondata, sberror, 7'd32, 5'b00111};
          A_SBADDRESS0:   dmi_rdata <= sbaddr;
          A_SBDATA0:      dmi_rdata <= sbdata;
          default:        dmi_rdata <= 32'd0;
        endcase
      end
    end
  end

  // ---------------- AXI master (one beat; address/data registered above)
  assign m_arvalid = sb_rd_pend && !ar_done;
  assign m_araddr  = {sbaddr[31:2], 2'b00};
  assign m_rready  = 1'b1;
  assign m_awvalid = sb_wr_pend && !aw_done;
  assign m_awaddr  = {sbaddr[31:2], 2'b00};
  assign m_wvalid  = sb_wr_pend && !w_done;
  assign m_wdata   = sb_wlane;
  assign m_wstrb   = sb_strb;
  assign m_bready  = 1'b1;

  assign haltreq    = dmactive && sel && haltreq_q;
  assign resumereq  = dmactive && sel && resumereq_q && !haltreq_q;
  assign ndmreset_o = dmactive && ndmreset;
endmodule
