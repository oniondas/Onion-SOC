#!/usr/bin/env python3
"""Generate the OnionSoC state-machine diagrams with Graphviz (dot → SVG).

    python3 docs/figures/fsms.py        (needs the `dot` binary)

State names and transition conditions are taken from the RTL (file:line comments below).
Each FSM gets its own figure; fsm_all.svg shows every FSM together with the handshakes that
connect them.
"""
import os
import subprocess

OUT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(OUT, "dot")
os.makedirs(SRC, exist_ok=True)

HEAD = """  graph [fontname="Helvetica", fontsize=13, labelloc=t, nodesep=0.45, ranksep=0.55, pad=0.3, bgcolor=white];
  node  [fontname="Helvetica", fontsize=11, shape=ellipse, style=filled, fillcolor="{fill}", color="{stroke}", penwidth=1.5];
  edge  [fontname="Helvetica", fontsize=9, color="#334155", fontcolor="#1e293b", arrowsize=0.8];
  __reset [shape=point, width=0.12, fillcolor="#1e293b", color="#1e293b"];
"""

COLORS = {"mem": ("#dcfce7", "#15803d"), "core": ("#dbeafe", "#1d4ed8"), "bus": ("#ffedd5", "#c2410c"),
          "per": ("#f3e8ff", "#7e22ce"), "acc": ("#fee2e2", "#b91c1c"), "ctl": ("#fef9c3", "#a16207")}


def fsm(name, title, kind, reset, states, edges, rankdir="LR", extra=""):
    """states: list of (id, label); edges: list of (src, dst, label[, attrs])."""
    fill, stroke = COLORS[kind]
    lines = [f'digraph {name} {{', f'  graph [label="{title}", rankdir={rankdir}];', HEAD.format(fill=fill, stroke=stroke)]
    for sid, lbl in states:
        lines.append(f'  {sid} [label="{lbl}"];')
    if reset:
        lines.append(f'  __reset -> {reset} [label="rst"];')
    else:
        lines.append('  __reset [style=invis];')
    for e in edges:
        src, dst, lbl = e[:3]
        attrs = e[3] if len(e) > 3 else ""
        lines.append(f'  {src} -> {dst} [label="{lbl}"{", " + attrs if attrs else ""}];')
    lines.append(extra)
    lines.append("}")
    path = os.path.join(SRC, name + ".dot")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    subprocess.run(["dot", "-Tsvg", path, "-o", os.path.join(OUT, name + ".svg")], check=True)


# rtl/cache/icache.sv:98-116
fsm("fsm_icache", "icache refill FSM (rtl/cache/icache.sv)", "mem", "IDLE",
    [("IDLE", "IDLE\\nhit → instr valid"), ("AR", "AR\\nARVALID, addr = line + 4·word"),
     ("R", "R\\nRREADY, write data RAM"), ("REREAD", "REREAD\\nRAM output now\\nshows the new line")],
    [("IDLE", "AR", "cacheable ∧ rd_match ∧ ¬hit ∧ ¬invalidate\\n/ line ← addr_cur, word ← 0"),
     ("AR", "AR", "¬ARREADY"), ("AR", "R", "ARREADY"),
     ("R", "R", "¬RVALID"),
     ("R", "AR", "RVALID ∧ word < 3\\n/ word++"),
     ("R", "REREAD", "RVALID ∧ word = 3\\n/ valid[line] ← ¬kill_fill"),
     ("REREAD", "IDLE", "always")],
    extra='  note [shape=note, style=filled, fillcolor="#f8fafc", color="#94a3b8", fontsize=9, label="invalidate (FENCE.I) in any state:\\nvalid[*] ← 0; if not IDLE, kill_fill ← 1\\nso the line in flight is not marked valid"];')

# rtl/cache/dcache.sv:204-295
fsm("fsm_dcache", "dcache FSM — write-back, write-allocate, uncached, FENCE.I flush (rtl/cache/dcache.sv)", "mem", "IDLE",
    [("IDLE", "IDLE\\nhits served\\nstore hit: 1 cycle, dirty ← 1"),
     ("WB_RD", "WB_RD\\nread victim word"), ("WB_SEND", "WB_SEND\\nAWVALID + WVALID"), ("WB_RESP", "WB_RESP\\nwait B"),
     ("FILL_AR", "FILL_AR\\nARVALID"), ("FILL_R", "FILL_R\\nwrite word"), ("REREAD", "REREAD"),
     ("UNC_SEND", "UNC_SEND\\nAR or AW+W"), ("UNC_R", "UNC_R\\nwait R"), ("UNC_B", "UNC_B\\nwait B"),
     ("FL_RD", "FL_RD\\nread tag[line]"), ("FL_CHK", "FL_CHK\\nvalid ∧ dirty?")],
    [("IDLE", "WB_RD", "miss ∧ victim valid ∧ dirty"),
     ("IDLE", "FILL_AR", "miss ∧ victim clean"),
     ("IDLE", "UNC_SEND", "req ∧ ¬cacheable ∧ ¬unc_done"),
     ("IDLE", "FL_RD", "flush ∧ ¬flush_done\\n/ line ← 0"),
     ("WB_RD", "WB_SEND", "always"),
     ("WB_SEND", "WB_SEND", "AW or W pending"),
     ("WB_SEND", "WB_RESP", "AW ∧ W accepted"),
     ("WB_RESP", "WB_RD", "BVALID ∧ word < 3\\n/ word++"),
     ("WB_RESP", "FILL_AR", "BVALID ∧ word = 3 ∧ ¬flushing\\n/ dirty ← 0"),
     ("WB_RESP", "FL_CHK", "BVALID ∧ word = 3 ∧ flushing\\n/ dirty ← 0"),
     ("FILL_AR", "FILL_R", "ARREADY"),
     ("FILL_R", "FILL_AR", "RVALID ∧ word < 3"),
     ("FILL_R", "REREAD", "RVALID ∧ word = 3\\n/ valid ← 1, dirty ← 0"),
     ("REREAD", "IDLE", "always"),
     ("UNC_SEND", "UNC_R", "¬we ∧ ARREADY"),
     ("UNC_SEND", "UNC_B", "we ∧ AW ∧ W accepted"),
     ("UNC_R", "IDLE", "RVALID / unc_done ← 1"),
     ("UNC_B", "IDLE", "BVALID / unc_done ← 1"),
     ("FL_RD", "FL_CHK", "always"),
     ("FL_CHK", "WB_RD", "valid ∧ dirty"),
     ("FL_CHK", "FL_RD", "clean ∧ line < 255 / line++"),
     ("FL_CHK", "IDLE", "clean ∧ line = 255\\n/ flush_done ← 1")],
    rankdir="TB")

# rtl/core/mdu.sv:58-113
fsm("fsm_mdu", "mdu FSM — MUL 2 cycles, DIV 34 cycles (rtl/core/mdu.sv)", "core", "IDLE",
    [("IDLE", "IDLE"), ("MUL", "MUL\\ndone = 1\\nresult = prod_q (lo/hi)"),
     ("DIV", "DIV\\none restoring step\\nper cycle"), ("DONE", "DONE\\ndone = 1, result = res_q")],
    [("IDLE", "MUL", "req ∧ MUL* / prod_q ← a·b"),
     ("IDLE", "DIV", "req ∧ DIV*/REM*\\n/ R ← 0, Q ← |a|, D ← |b|, count ← 32"),
     ("MUL", "IDLE", "ack"), ("MUL", "DONE", "¬ack / res_q ← result"),
     ("DIV", "DIV", "count ≠ 0 / step, count−−"),
     ("DIV", "DONE", "count = 0 / sign fix → res_q"),
     ("DONE", "IDLE", "ack")],
    extra='  note [shape=note, style=filled, fillcolor="#f8fafc", color="#94a3b8", fontsize=9, label="kill (trap / flush) in any state → IDLE"];')

# rtl/bus/axil_reg_bridge.sv:46-86
fsm("fsm_bridge", "axil_reg_bridge FSM (rtl/bus/axil_reg_bridge.sv)", "bus", "IDLE",
    [("IDLE", "IDLE\\nARREADY = 1"), ("R", "R\\nRVALID = 1\\nrdata = reg_rdata"), ("B", "B\\nBVALID = 1")],
    [("IDLE", "R", "ARVALID\\n/ reg_req, reg_we = 0"),
     ("IDLE", "B", "¬ARVALID ∧ AWVALID ∧ WVALID\\n/ reg_req, reg_we = 1"),
     ("R", "R", "¬RREADY"), ("R", "IDLE", "RREADY"),
     ("B", "B", "¬BREADY"), ("B", "IDLE", "BREADY")])

# rtl/bus/axil_xbar.sv:185-216
fsm("fsm_xbar", "axil_xbar arbitration FSM (rtl/bus/axil_xbar.sv)", "bus", "IDLE",
    [("IDLE", "IDLE\\ncombinational grant:\\nwinner = round-robin\\nafter rr_q"),
     ("BUSY_R", "BUSY (read)\\nroute owner ↔ slv_q"), ("BUSY_W", "BUSY (write)\\nroute owner ↔ slv_q")],
    [("IDLE", "BUSY_R", "any req ∧ ¬AWVALID[win]\\n/ own, rr ← win; slv ← decode(araddr)"),
     ("IDLE", "BUSY_W", "any req ∧ AWVALID[win]\\n/ own, rr ← win; slv ← decode(awaddr)"),
     ("BUSY_R", "BUSY_R", "¬(RVALID ∧ RREADY)"), ("BUSY_R", "IDLE", "R handshake"),
     ("BUSY_W", "BUSY_W", "¬(BVALID ∧ BREADY)"), ("BUSY_W", "IDLE", "B handshake")],
    extra='  note [shape=note, style=filled, fillcolor="#f8fafc", color="#94a3b8", fontsize=9, label="slv = DEF (no match):\\ninternal slave answers\\nRRESP/BRESP = DECERR\\none cycle after AR / AW+W"];')

# rtl/periph/uart.sv:56-117
fsm("fsm_uart_rx", "uart receiver FSM (rtl/periph/uart.sv), D = BAUDDIV + 1", "per", "IDLE",
    [("IDLE", "IDLE"), ("START", "START\\ncount to\\nmid start bit"), ("DATA", "DATA\\nsample 8 bits\\nat bit centres"), ("STOP", "STOP\\nwait one bit")],
    [("IDLE", "START", "rx_en ∧ falling edge\\n/ cnt ← D/2"),
     ("START", "START", "cnt ≠ 0 / cnt−−"),
     ("START", "IDLE", "cnt = 0 ∧ rx = 1\\n(glitch rejected)"),
     ("START", "DATA", "cnt = 0 ∧ rx = 0\\n/ cnt ← D, idx ← 0"),
     ("DATA", "DATA", "cnt = 0 ∧ idx < 7\\n/ shift in rx, idx++"),
     ("DATA", "STOP", "cnt = 0 ∧ idx = 7\\n/ shift in rx"),
     ("STOP", "IDLE", "cnt = 0 / push byte if rx = 1 ∧ ¬full;\\noverrun ← 1 if full")])

fsm("fsm_uart_tx", "uart transmitter (rtl/periph/uart.sv): state = tx_bits", "per", "IDLE",
    [("IDLE", "IDLE\\ntx_bits = 0\\ntx_o = 1"), ("SHIFT", "SHIFT\\ntx_bits ∈ 1..10\\ntx_o = tx_sh[0]")],
    [("IDLE", "SHIFT", "tx_en ∧ TX FIFO not empty\\n/ pop; tx_sh ← {1, data, 0}; bits ← 10; cnt ← D"),
     ("SHIFT", "SHIFT", "cnt = 0 ∧ bits > 1 / shift, bits−−\\ncnt ≠ 0 / cnt−−"),
     ("SHIFT", "IDLE", "cnt = 0 ∧ bits = 1 (stop bit sent)")])

# rtl/periph/spi.sv:85-117
fsm("fsm_spi", "spi master FSM (rtl/periph/spi.sv), half period H = CLKDIV + 1 clocks", "per", "IDLE",
    [("IDLE", "IDLE\\nbusy = 0\\nSCK = CPOL"), ("ACT", "ACTIVE\\nbusy = 1\\nedge = 0..16")],
    [("IDLE", "ACT", "write DATA\\n/ busy ← 1, done ← 0, edge ← 0, cnt ← CLKDIV\\nCPHA = 0: MOSI ← first bit"),
     ("ACT", "ACT", "cnt ≠ 0 / cnt−−"),
     ("ACT", "ACT", "cnt = 0 ∧ edge < 16\\n/ toggle SCK, edge++, cnt ← CLKDIV;\\nedge[0] = CPHA: sample MISO, else shift MOSI"),
     ("ACT", "IDLE", "cnt = 0 ∧ edge = 16\\n/ busy ← 0, done ← 1, rx ← shift reg")])

# rtl/core/bpred.sv — one BHT entry
fsm("fsm_bht", "BHT 2-bit saturating counter, one per entry (rtl/core/bpred.sv)", "ctl", None,
    [("SN", "00\\nstrong not-taken"), ("WN", "01\\nweak not-taken"), ("WT", "10\\nweak taken"), ("ST", "11\\nstrong taken")],
    [("SN", "WN", "taken"), ("WN", "WT", "taken"), ("WT", "ST", "taken"), ("ST", "ST", "taken"),
     ("ST", "WT", "not taken"), ("WT", "WN", "not taken"), ("WN", "SN", "not taken"), ("SN", "SN", "not taken")],
    extra='  note [shape=note, style=filled, fillcolor="#f8fafc", color="#94a3b8", fontsize=9, label="predict taken ⇔ counter[1] = 1\\n(counters are not reset:\\nprediction-only state)"];')

# rtl/accel/mac_accel.sv:157-230
fsm("fsm_accel", "mac_accel job FSM (rtl/accel/mac_accel.sv)", "acc", "IDLE",
    [("IDLE", "IDLE\\nbusy = 0\\nbuffers bus-writable"), ("ISSUE", "ISSUE\\none 4-element step\\nper clock (P0)"),
     ("DRAIN", "DRAIN\\nP1 multiply, P2 accumulate\\nof the last step"), ("DONE", "DONE (idle, done = 1)\\nbusy = 0, irq if irq_en")],
    [("IDLE", "ISSUE", "write CTRL.start\\n/ busy ← 1, n, k, acc ← 0, CYCLES ← 0"),
     ("ISSUE", "ISSUE", "¬last step / k += 4\\nlast step ∧ more outputs / k ← 0, n++"),
     ("ISSUE", "DRAIN", "last step of last output"),
     ("DRAIN", "DRAIN", "pipeline not empty (2 cycles)"),
     ("DRAIN", "DONE", "P2 last of last output\\n/ write Y[n] or RESULT, busy ← 0"),
     ("DONE", "IDLE", "STATUS.done W1C"),
     ("DONE", "ISSUE", "start")])

# sw/bootrom/boot.S
fsm("fsm_bootrom", "Boot ROM flow (sw/bootrom/boot.S)", "ctl", "RESET",
    [("RESET", "RESET\\nsp, mtvec ← rom_trap"), ("SRAM", "JUMP 0x1000_0000"),
     ("BANNER", "UART: send \\\"OSOC\\\\n\\\""), ("MAGIC", "WAIT MAGIC\\nsliding match\\nof last 4 bytes"),
     ("LEN", "RECEIVE LEN\\n4 bytes, LE"), ("PAY", "RECEIVE PAYLOAD\\nstore to SRAM\\nsum += byte"),
     ("SUM", "SEND CHECKSUM\\n4 bytes, LE"), ("FENCE", "FENCE.I\\nflush D$, invalidate I$")],
    [("RESET", "SRAM", "GPIO_IN[0] = 0"), ("RESET", "BANNER", "GPIO_IN[0] = 1"),
     ("BANNER", "MAGIC", ""), ("MAGIC", "MAGIC", "≠ \\\"OSOC\\\""), ("MAGIC", "LEN", "= \\\"OSOC\\\""),
     ("LEN", "PAY", "4 bytes"), ("PAY", "PAY", "dst ≠ end"), ("PAY", "SUM", "dst = end"),
     ("SUM", "FENCE", ""), ("FENCE", "SRAM", "")])

# rtl/core/csr.sv:125-140 — interrupt-enable / trap state
fsm("fsm_trap", "core trap state (mstatus.MIE / MPIE, rtl/core/csr.sv)", "core", "RUN0",
    [("RUN", "RUN\\nMIE = 1\\ninterrupts enabled"), ("RUN0", "RUN, IRQs masked\\nMIE = 0"),
     ("HANDLER", "TRAP HANDLER\\nMIE = 0, MPIE = old MIE\\nmepc, mcause, mtval set")],
    [("RUN", "HANDLER", "exception ∨ (mip ∧ mie ≠ 0)\\n/ pc ← mtvec (+4·cause if vectored)"),
     ("RUN0", "HANDLER", "exception\\n(interrupts stay pending)"),
     ("HANDLER", "RUN", "MRET ∧ MPIE = 1\\n/ pc ← mepc"),
     ("HANDLER", "RUN0", "MRET ∧ MPIE = 0"),
     ("RUN", "RUN0", "csrc mstatus.MIE"), ("RUN0", "RUN", "csrs mstatus.MIE"),
     ("HANDLER", "HANDLER", "exception in handler\\n(nested trap, mepc overwritten)")])


def fsm_all():
    """Every FSM in one picture, with the handshakes that connect them."""
    g = r'''digraph fsm_all {
  graph [label="All OnionSoC state machines and how they interact (dashed = handshake / signal between blocks)",
         labelloc=t, fontname="Helvetica", fontsize=15, rankdir=LR, compound=true, nodesep=0.25, ranksep=0.5, pad=0.3, newrank=true];
  node  [fontname="Helvetica", fontsize=10, shape=ellipse, style=filled, penwidth=1.3];
  edge  [fontname="Helvetica", fontsize=8, color="#334155", arrowsize=0.7];

  subgraph cluster_core { label="core"; style="rounded,filled"; fillcolor="#eff6ff"; color="#1d4ed8"; fontcolor="#1d4ed8";
    node [fillcolor="#dbeafe", color="#1d4ed8"];
    subgraph cluster_trap { label="trap state (csr)"; style=rounded; color="#93c5fd";
      t_run [label="RUN"]; t_h [label="HANDLER"]; t_run -> t_h [label="trap"]; t_h -> t_run [label="MRET"]; }
    subgraph cluster_mdu { label="mdu"; style=rounded; color="#93c5fd";
      m_i [label="IDLE"]; m_m [label="MUL"]; m_d [label="DIV"]; m_done [label="DONE"];
      m_i -> m_m; m_i -> m_d; m_d -> m_d; m_m -> m_done; m_d -> m_done; m_done -> m_i; m_m -> m_i; }
    pipe [shape=box, style="rounded,filled", label="pipeline control\ng_stall > FENCE.I > EX redirect\n> MDU busy > load-use > I$ miss"];
  }
  subgraph cluster_ic { label="icache"; style="rounded,filled"; fillcolor="#f0fdf4"; color="#15803d"; fontcolor="#15803d";
    node [fillcolor="#dcfce7", color="#15803d"];
    i_i [label="IDLE"]; i_ar [label="AR"]; i_r [label="R"]; i_rr [label="REREAD"];
    i_i -> i_ar; i_ar -> i_r; i_r -> i_ar [label="×4"]; i_r -> i_rr; i_rr -> i_i; }
  subgraph cluster_dc { label="dcache"; style="rounded,filled"; fillcolor="#f0fdf4"; color="#15803d"; fontcolor="#15803d";
    node [fillcolor="#dcfce7", color="#15803d"];
    d_i [label="IDLE"]; d_wb [label="WB_RD/SEND/RESP\n(×4)"]; d_f [label="FILL_AR/R\n(×4)"]; d_rr [label="REREAD"];
    d_u [label="UNC_SEND\n→ UNC_R/B"]; d_fl [label="FL_RD/FL_CHK\n(256 lines)"];
    d_i -> d_wb [label="dirty miss"]; d_i -> d_f [label="clean miss"]; d_wb -> d_f; d_f -> d_rr; d_rr -> d_i;
    d_i -> d_u [label="uncached"]; d_u -> d_i; d_i -> d_fl [label="FENCE.I"]; d_fl -> d_wb [label="dirty"]; d_wb -> d_fl; d_fl -> d_i; }
  subgraph cluster_x { label="axil_xbar"; style="rounded,filled"; fillcolor="#fff7ed"; color="#c2410c"; fontcolor="#c2410c";
    node [fillcolor="#ffedd5", color="#c2410c"];
    x_i [label="IDLE\n(grant)"]; x_r [label="BUSY rd"]; x_w [label="BUSY wr"];
    x_i -> x_r; x_i -> x_w; x_r -> x_i [label="R hs"]; x_w -> x_i [label="B hs"]; }
  subgraph cluster_b { label="axil_reg_bridge (× 9)"; style="rounded,filled"; fillcolor="#fff7ed"; color="#c2410c"; fontcolor="#c2410c";
    node [fillcolor="#ffedd5", color="#c2410c"];
    b_i [label="IDLE"]; b_r [label="R"]; b_b [label="B"];
    b_i -> b_r; b_i -> b_b; b_r -> b_i; b_b -> b_i; }
  subgraph cluster_p { label="peripherals"; style="rounded,filled"; fillcolor="#faf5ff"; color="#7e22ce"; fontcolor="#7e22ce";
    node [fillcolor="#f3e8ff", color="#7e22ce"];
    subgraph cluster_urx { label="uart rx"; style=rounded; color="#d8b4fe";
      u_i [label="IDLE"]; u_s [label="START"]; u_d [label="DATA"]; u_p [label="STOP"];
      u_i -> u_s; u_s -> u_d; u_s -> u_i [label="glitch"]; u_d -> u_d; u_d -> u_p; u_p -> u_i; }
    subgraph cluster_utx { label="uart tx"; style=rounded; color="#d8b4fe";
      ut_i [label="IDLE"]; ut_s [label="SHIFT ×10"]; ut_i -> ut_s; ut_s -> ut_i; }
    subgraph cluster_spi { label="spi"; style=rounded; color="#d8b4fe";
      s_i [label="IDLE"]; s_f [label="ACTIVE\n16 SCK edges"];
      s_i -> s_f [label="write DATA"]; s_f -> s_f; s_f -> s_i [label="done"]; }
  }
  intc [shape=box, style="rounded,filled", fillcolor="#f3e8ff", color="#7e22ce", label="intc\n(combinational\n+ pending reg)"];
  subgraph cluster_a { label="mac_accel"; style="rounded,filled"; fillcolor="#fef2f2"; color="#b91c1c"; fontcolor="#b91c1c";
    node [fillcolor="#fee2e2", color="#b91c1c"];
    a_i [label="IDLE"]; a_is [label="ISSUE"]; a_dr [label="DRAIN"]; a_dn [label="DONE"];
    a_i -> a_is [label="start"]; a_is -> a_is; a_is -> a_dr; a_dr -> a_dn; a_dn -> a_i [label="W1C"]; }

  // column order (invisible): core -> caches -> xbar -> bridge -> accel / peripherals
  edge [style=invis, weight=5];
  m_done -> i_i; t_h -> i_i; pipe -> d_i; m_done -> d_i;
  i_rr -> x_i; d_rr -> x_i; d_fl -> x_i;
  x_r -> b_i; x_w -> b_i;
  b_r -> a_i; b_b -> a_i; b_r -> u_i; b_b -> s_i; b_b -> ut_i;
  a_dn -> intc; u_p -> intc; s_f -> intc; ut_s -> intc;
  edge [style=dashed, color="#64748b", fontcolor="#475569", constraint=false, weight=1];
  d_wb -> x_w [label="AW/W"]; d_f -> x_r [label="AR"]; d_u -> x_i [label="AR or AW/W"];
  i_ar -> x_r [label="AR (M1)"];
  x_r -> b_r [label="AR→R"]; x_w -> b_b [label="AW+W→B"];
  d_i -> pipe [label="g_stall while ≠ IDLE"]; i_i -> pipe [label="miss → bubble"];
  m_d -> pipe [label="mdu_stall"];
  b_i -> a_i [label="reg_req"]; b_i -> u_i [label="reg_req"];
  a_dn -> intc [label="irq src 4"]; u_p -> intc [label="irq src 1"]; s_f -> intc [label="done → src 3"];
  intc -> t_run [label="meip"];
  pipe -> d_fl [label="FENCE.I in MEM"];
}
'''
    path = os.path.join(SRC, "fsm_all.dot")
    with open(path, "w") as f:
        f.write(g)
    subprocess.run(["dot", "-Tsvg", path, "-o", os.path.join(OUT, "fsm_all.svg")], check=True)


if __name__ == "__main__":
    fsm_all()
