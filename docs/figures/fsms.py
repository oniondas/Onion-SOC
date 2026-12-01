#!/usr/bin/env python3
"""Generate the OnionSoC state-machine diagrams with Graphviz (dot → SVG).

    python3 docs/figures/fsms.py        (needs the `dot` binary)

State names and transition conditions are taken from the RTL (file:line comments below).
Each FSM gets its own figure. fsm_all.svg (every FSM and the handshakes between them) is drawn
by blocks.py, because an orthogonal hand layout reads far better than Graphviz for that one.
"""
import os
import re
import subprocess

OUT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(OUT, "dot")
os.makedirs(SRC, exist_ok=True)
# Graphviz binary; DOT="node /path/to/dot.mjs" works too (same command-line form)
DOT = os.environ.get("DOT", "dot").split()

# Same palette as the block diagrams (svgdraw.py): neutral states, ink edges,
# vermillion for the reset arrow and the initial state's outline.
FONT = "Inter, Helvetica, Arial, sans-serif"
HEAD = f"""  graph [fontname="{FONT}", fontsize=15, labelloc=t, nodesep=0.5, ranksep=0.6, pad=0.35,
         bgcolor=white, fontcolor="#1f2328"];
  node  [fontname="{FONT}", fontsize=11, shape=box, style="rounded,filled", fillcolor="#f6f8fa", color="#3d444d",
         penwidth=1.3, margin="0.18,0.08", fontcolor="#1f2328"];
  edge  [fontname="JetBrains Mono, DejaVu Sans Mono, monospace", fontsize=9, color="#3d444d", fontcolor="#1f2328",
         arrowsize=0.7, penwidth=1.1];
  __reset [shape=point, width=0.11, fillcolor="#d55e00", color="#d55e00", label=""];
"""
NOTE = 'shape=note, style=filled, fillcolor="#ffffff", color="#8c959f", fontsize=9.5, fontcolor="#57606a"'


def run_dot(path, out):
    subprocess.run(DOT + ["-Tsvg", path, "-o", out], check=True)
    # Graphviz writes width/height in pt (1 pt = 1.33 px); use the viewBox size in px instead so
    # the FSMs come out at the same scale as the block diagrams wherever they are embedded.
    with open(out) as f:
        svg = f.read()
    m = re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', svg)
    svg = re.sub(r'<svg width="[\d.]+pt" height="[\d.]+pt"', f'<svg width="{m.group(1)}" height="{m.group(2)}"', svg, count=1)
    # white halo behind edge labels so a label never reads as crossed out by an edge
    svg = svg.replace('<g id="graph0"', '<style>.edge text { paint-order: stroke; stroke: #ffffff; '
                      'stroke-width: 3px; stroke-linejoin: round; }</style>\n<g id="graph0"', 1)
    with open(out, "w") as f:
        f.write(svg)


def fsm(name, title, kind, reset, states, edges, rankdir="LR", extra=""):
    """states: list of (id, label); edges: list of (src, dst, label[, attrs]). kind is kept for the
    call sites but no longer colours the figure: every FSM uses the same neutral style."""
    lines = [f'digraph {name} {{', HEAD, f'  graph [label="{title}\\n ", rankdir={rankdir}];']
    for sid, lbl in states:
        extra_attr = ', color="#d55e00", penwidth=1.8' if sid == reset else ""
        lines.append(f'  {sid} [label="{lbl}"{extra_attr}];')
    if reset:
        lines.append(f'  __reset -> {reset} [label=" rst", color="#d55e00", fontcolor="#d55e00"];')
    else:
        lines.append('  __reset [style=invis];')
    for e in edges:
        src, dst, lbl = e[:3]
        attrs = e[3] if len(e) > 3 else ""
        lbl = f" {lbl} " if lbl else ""
        lines.append(f'  {src} -> {dst} [label="{lbl}"{", " + attrs if attrs else ""}];')
    lines.append(extra.replace("NOTE", NOTE))
    lines.append("}")
    path = os.path.join(SRC, name + ".dot")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    run_dot(path, os.path.join(OUT, name + ".svg"))


# rtl/cache/icache.sv (v2: one WRAP burst, critical word first, fill buffer)
fsm("fsm_icache", "icache refill FSM (rtl/cache/icache.sv)", "mem", "IDLE",
    [("IDLE", "IDLE\\nhit → instr valid"), ("AR", "AR\\nARVALID, ARLEN = 3, WRAP\\naddr = missing word"),
     ("R", "R\\none beat per cycle\\n→ data RAM + fill buffer"), ("REREAD", "REREAD\\nRAM output shows the\\nnew line (fill buffer\\nstill serves IF)")],
    [("IDLE", "AR", "cacheable ∧ rd_match ∧ ¬hit ∧ ¬invalidate\\n/ line ← addr, word ← addr[3:2]"),
     ("AR", "AR", "¬ARREADY"), ("AR", "R", "ARREADY"),
     ("R", "R", "RVALID ∧ ¬RLAST / word++ (wraps)\\n(IF restarts as soon as\\nits word has landed)"),
     ("R", "REREAD", "RVALID ∧ RLAST\\n/ valid[line] ← ¬kill_fill"),
     ("REREAD", "IDLE", "always")],
    extra='  note [NOTE, label="invalidate (FENCE.I) in any state:\\nvalid[*] ← 0; if not IDLE, kill_fill ← 1\\nso the line in flight is not marked valid"];')

# rtl/cache/dcache.sv (v2: AXI4 bursts, dirty-line priority encoder for the flush)
fsm("fsm_dcache", "dcache FSM — write-back, write-allocate, uncached, FENCE.I flush (rtl/cache/dcache.sv)", "mem", "IDLE",
    [("IDLE", "IDLE\\nhits served\\nstore hit: 1 cycle, dirty ← 1"),
     ("WB_RD", "WB_RD\\nread first victim word"), ("WB_SEND", "WB_SEND\\nAW (LEN 3) + 4 W beats\\nRAM read one word ahead"),
     ("WB_RESP", "WB_RESP\\nwait B"),
     ("FILL_AR", "FILL_AR\\nAR (LEN 3, INCR)"), ("FILL_R", "FILL_R\\none beat per cycle"), ("REREAD", "REREAD"),
     ("UNC_SEND", "UNC_SEND\\nAR or AW+W (LEN 0)"), ("UNC_R", "UNC_R\\nwait R"), ("UNC_B", "UNC_B\\nwait B"),
     ("FL_RD", "FL_RD\\nread tag[line]"), ("FL_CHK", "FL_CHK\\nvalid ∧ dirty?")],
    [("IDLE", "WB_RD", "miss ∧ victim valid ∧ dirty"),
     ("IDLE", "FILL_AR", "miss ∧ victim clean"),
     ("IDLE", "UNC_SEND", "req ∧ ¬cacheable ∧ ¬unc_done"),
     ("IDLE", "FL_RD", "flush ∧ ¬flush_done\\n/ line ← first dirty"),
     ("WB_RD", "WB_SEND", "always"),
     ("WB_SEND", "WB_SEND", "AW or a W beat pending"),
     ("WB_SEND", "WB_RESP", "AW done ∧ 4th W beat"),
     ("WB_RESP", "FILL_AR", "BVALID ∧ ¬flushing\\n/ dirty ← 0"),
     ("WB_RESP", "FL_CHK", "BVALID ∧ flushing\\n/ dirty ← 0"),
     ("FILL_AR", "FILL_R", "ARREADY"),
     ("FILL_R", "REREAD", "RVALID ∧ RLAST\\n/ valid ← 1, dirty ← 0"),
     ("REREAD", "IDLE", "always"),
     ("UNC_SEND", "UNC_R", "¬we ∧ ARREADY"),
     ("UNC_SEND", "UNC_B", "we ∧ AW ∧ W accepted"),
     ("UNC_R", "IDLE", "RVALID / unc_done ← 1"),
     ("UNC_B", "IDLE", "BVALID / unc_done ← 1"),
     ("FL_RD", "FL_CHK", "always"),
     ("FL_CHK", "WB_RD", "valid ∧ dirty"),
     ("FL_CHK", "FL_RD", "another dirty line\\n/ line ← next dirty"),
     ("FL_CHK", "IDLE", "none left / valid[*] ← 0,\\nflush_done ← 1")],
    rankdir="TB")

# rtl/core/mdu.sv (v2: divide only; multiplies are pipelined in EX/MEM, see mul.sv)
fsm("fsm_mdu", "divider FSM — DIV / REM, 34 cycles (rtl/core/mdu.sv)", "core", "IDLE",
    [("IDLE", "IDLE"), ("DIV", "DIV\\none restoring step\\nper cycle"), ("DONE", "DONE\\ndone = 1, result = res_q")],
    [("IDLE", "DIV", "req (DIV*/REM*)\\n/ R ← 0, Q ← |a|, D ← |b|, count ← 32"),
     ("DIV", "DIV", "count ≠ 0 / step, count−−"),
     ("DIV", "DONE", "count = 0 / sign fix → res_q"),
     ("DONE", "IDLE", "ack")],
    extra='  note [NOTE, label="kill (trap / flush / debug halt) in any state → IDLE\\nMUL/MULH* no longer use this unit (v2)"];')

# rtl/bus/axil_reg_bridge.sv (v2: bursts, one beat per cycle)
fsm("fsm_bridge", "axil_reg_bridge FSM (rtl/bus/axil_reg_bridge.sv)", "bus", "IDLE",
    [("IDLE", "IDLE\\nARREADY = 1"), ("R", "R\\nRVALID = 1, one beat per cycle\\nRLAST on beat LEN"),
     ("W", "W\\nWREADY = 1\\none reg write per beat"), ("B", "B\\nBVALID = 1")],
    [("IDLE", "R", "AR accepted\\n/ addr, LEN, WRAP latched; reg_req"),
     ("IDLE", "W", "AW+W accepted ∧ ¬WLAST"),
     ("IDLE", "B", "AW+W accepted ∧ (WLAST ∨ LEN = 0)"),
     ("R", "R", "RREADY ∧ beat < LEN / addr ← next"), ("R", "IDLE", "RREADY ∧ beat = LEN"),
     ("W", "W", "WVALID ∧ ¬WLAST / addr ← next"), ("W", "B", "WVALID ∧ WLAST"),
     ("B", "B", "¬BREADY"), ("B", "IDLE", "BREADY")],
    extra='  note [NOTE, label="next = INCR: a + 4\\nWRAP: (a & ~M) | ((a + 4) & M), M = LEN·4"];')

# rtl/bus/axil_xbar.sv (v2: 4 masters, grant held to RLAST)
fsm("fsm_xbar", "axil_xbar arbitration FSM (rtl/bus/axil_xbar.sv)", "bus", "IDLE",
    [("IDLE", "IDLE\\ncombinational grant:\\nround-robin over 4 masters\\nafter rr_q"),
     ("BUSY_R", "BUSY (read)\\nroute owner ↔ slv_q"), ("BUSY_W", "BUSY (write)\\nroute owner ↔ slv_q")],
    [("IDLE", "BUSY_R", "any req ∧ ¬AWVALID[win]\\n/ own, rr ← win; slv ← decode(araddr)"),
     ("IDLE", "BUSY_W", "any req ∧ AWVALID[win]\\n/ own, rr ← win; slv ← decode(awaddr)"),
     ("BUSY_R", "BUSY_R", "not the RLAST beat"), ("BUSY_R", "IDLE", "R handshake with RLAST"),
     ("BUSY_W", "BUSY_W", "¬(BVALID ∧ BREADY)"), ("BUSY_W", "IDLE", "B handshake")],
    extra='  note [NOTE, label="slv = DEF (no match):\\ninternal slave answers\\nevery beat with DECERR"];')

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
    extra='  note [NOTE, label="predict taken ⇔ counter[1] = 1\\n(counters are not reset:\\nprediction-only state)"];')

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


# rtl/periph/i2c.sv (v2)
fsm("fsm_i2c", "i2c master FSM (rtl/periph/i2c.sv): every state is 4 phases of PRESCALE + 1 clocks", "per", "IDLE",
    [("IDLE", "IDLE\\nBUSY = 0"), ("START", "START\\nSDA falls while SCL high"),
     ("BIT", "BIT\\n9 bits: 8 data + ACK\\nSCL stretch holds ph1"), ("STOP", "STOP\\nSDA rises while SCL high")],
    [("IDLE", "START", "CMD.STA"), ("IDLE", "BIT", "CMD.WR ∨ CMD.RD"), ("IDLE", "STOP", "CMD.STO only"),
     ("START", "BIT", "WR ∨ RD"), ("START", "STOP", "STO only"), ("START", "IDLE", "nothing else"),
     ("BIT", "BIT", "bit < 8 / bit++"), ("BIT", "STOP", "bit = 8 ∧ STO"), ("BIT", "IDLE", "bit = 8 ∧ ¬STO\\n/ DONE, irq"),
     ("STOP", "IDLE", "end of phase 3 / DONE")],
    extra='  note [NOTE, label="arbitration lost (SDA low while we\\nreleased it) in any state → IDLE, AL = 1"];')

# rtl/periph/dma.sv (v2.1)
fsm("fsm_dma", "dma engine FSM (rtl/periph/dma.sv): one block of n = min(COUNT, 16) elements per pass", "per", "IDLE",
    [("IDLE", "IDLE\\npick channel\\n(round-robin)"), ("AR", "AR\\nINCR burst over the\\nblock's words (or 1 beat)"),
     ("R", "R\\nbeat → read buffer"), ("AW", "AW + W\\nINCR burst with strobes\\n(or 1 beat)"), ("B", "B\\nwait response")],
    [("IDLE", "AR", "a channel is BUSY"), ("AR", "R", "ARREADY"),
     ("R", "AR", "fixed source ∧ more elements"), ("R", "AW", "RLAST (or fixed: last element)"),
     ("AW", "B", "AW done ∧ last W beat"),
     ("B", "AW", "fixed destination ∧ more elements"), ("B", "IDLE", "block done\\n/ COUNT −= n; DONE + irq at 0")],
    extra='  note [NOTE, label="RRESP / BRESP ≠ OKAY → STATUS.ERR,\\nchannel stops"];')

# rtl/debug/jtag_dtm.sv (v2): the standard IEEE 1149.1 TAP controller, transitions on TMS
_tap = [("TLR", "Test-Logic-Reset"), ("RTI", "Run-Test/Idle"), ("SDS", "Select-DR-Scan"), ("CDR", "Capture-DR"),
        ("SHDR", "Shift-DR"), ("E1D", "Exit1-DR"), ("PDR", "Pause-DR"), ("E2D", "Exit2-DR"), ("UDR", "Update-DR"),
        ("SIS", "Select-IR-Scan"), ("CIR", "Capture-IR"), ("SHIR", "Shift-IR"), ("E1I", "Exit1-IR"), ("PIR", "Pause-IR"),
        ("E2I", "Exit2-IR"), ("UIR", "Update-IR")]
fsm("fsm_jtag_tap", "JTAG TAP controller (rtl/debug/jtag_dtm.sv), edges labelled with TMS", "per", "TLR",
    _tap,
    [("TLR", "TLR", "1"), ("TLR", "RTI", "0"), ("RTI", "RTI", "0"), ("RTI", "SDS", "1"),
     ("SDS", "CDR", "0"), ("SDS", "SIS", "1"), ("CDR", "SHDR", "0"), ("CDR", "E1D", "1"),
     ("SHDR", "SHDR", "0"), ("SHDR", "E1D", "1"), ("E1D", "PDR", "0"), ("E1D", "UDR", "1"),
     ("PDR", "PDR", "0"), ("PDR", "E2D", "1"), ("E2D", "SHDR", "0"), ("E2D", "UDR", "1"),
     ("UDR", "RTI", "0"), ("UDR", "SDS", "1"),
     ("SIS", "CIR", "0"), ("SIS", "TLR", "1"), ("CIR", "SHIR", "0"), ("CIR", "E1I", "1"),
     ("SHIR", "SHIR", "0"), ("SHIR", "E1I", "1"), ("E1I", "PIR", "0"), ("E1I", "UIR", "1"),
     ("PIR", "PIR", "0"), ("PIR", "E2I", "1"), ("E2I", "SHIR", "0"), ("E2I", "UIR", "1"),
     ("UIR", "RTI", "0"), ("UIR", "SDS", "1")],
    rankdir="TB",
    extra='  { rank=same; SDS; SIS; }\n  { rank=same; CDR; CIR; }\n  { rank=same; SHDR; SHIR; }\n'
          '  { rank=same; E1D; E1I; }\n  { rank=same; PDR; PIR; }\n  { rank=same; E2D; E2I; }\n  { rank=same; UDR; UIR; }\n'
          '  note [NOTE, label="Update-DR of DMI with op 1/2 starts a\\nDebug Module access (via the CDC handshake);\\n'
          'Capture-DR returns the last result + status"];')


