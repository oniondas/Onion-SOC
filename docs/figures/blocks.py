#!/usr/bin/env python3
"""Generate the OnionSoC block diagrams (SVG) into docs/figures/.

    python3 docs/figures/blocks.py            # all figures
    python3 docs/figures/blocks.py soc_top    # just one

Every figure is placed on explicit coordinates (svgdraw.py) and then linted by
check_figures.js: no dangling wire ends, no wire through a block, no overlapping labels.
Facts in the figures come from the RTL; the file:line references are in each function.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgdraw import Diagram, MUTED  # noqa: E402

OUT = os.path.dirname(os.path.abspath(__file__))
FIGS = {}


def fig(fn):
    FIGS[fn.__name__] = fn
    return fn


# =============================================================================================
@fig
def soc_top():
    """rtl/top/soc_top.sv: 4 AXI masters, 14 slaves behind one bridge each, 8 interrupt sources."""
    d = Diagram(1500, 1015, "OnionSoC v2 — top level",
                "rtl/top/soc_top.sv · one clock domain (clk); the JTAG TAP runs on TCK and hands over to clk inside the DTM")
    d.chip(150, 70, 1150, 905, "")
    d.text(1288, 962, "soc_top", 12, anchor="end", weight=700, color=MUTED, halo=False, owner="grp")

    # ---- CPU subsystem
    d.group(165, 125, 470, 440, "CPU subsystem", pos="bl")
    core = d.box(185, 150, 205, 380, "core", kind="key", size=15, sub_size=11, sub=(
        "RV32IM + Zba/Zbb\n5-stage, in order\nIF · ID · EX · MEM · WB\n\n"
        "BHT 256 × 2 b · BTB 32\nreturn-address stack (4)\npipelined MUL, DIV 34 cyc\n"
        "CSR, precise traps, WFI\n86 clock gates (ICG)\ndebug halt + register port"))
    ic = d.box(470, 160, 150, 120, "I-cache", "4 KB, direct-mapped\n16 B lines\nWRAP refill,\ncritical word first",
               kind="mem")
    dc = d.box(470, 355, 150, 130, "D-cache", "4 KB, direct-mapped\n16 B lines\nwrite-back,\nwrite-allocate,\nINCR bursts",
               kind="mem")
    d.wire([core.R(190), ic.L(190)], label="pc", bits=32, bpos=0.5)
    d.wire([ic.L(250), core.R(250)], label="instr", bits=32, bpos=0.5)
    d.wire([core.R(385), dc.L(385)], label="addr, wdata", lsize=9.5, bits=32, bpos=0.5)
    d.wire([dc.L(430), core.R(430)], label="rdata", bits=32, bpos=0.5)
    d.wire([dc.L(470), core.R(470)], kind="ctl", label="stall")

    # ---- interconnect
    xb = d.box(700, 130, 110, 770, "axil_xbar", kind="bus", size=13.5, sub_size=10.5, sub=(
        "AXI4 subset\n4 M × 14 S\n\nINCR + WRAP\nbursts\n\nround-robin\ngrant held\nuntil RLAST / B\n\n"
        "DECERR\ndefault slave"))
    d.wire([ic.R(220), xb.L(220)], kind="bus", label="M1")
    d.label(660, 233, "AR, R", 9, anchor="middle", color=MUTED)
    d.wire([dc.R(420), xb.L(420)], kind="bus", label="M0")
    d.label(660, 433, "AW W B AR R", 9, anchor="middle", color=MUTED)

    # ---- slaves: (title, sub, kind, new)
    rows = [
        ("Timer (CLINT)", "mtime / mtimecmp · 0x2000_2000", "blk", False),
        ("INTC", "8 level sources · 0x2000_4000", "blk", False),
        ("UART", "8N1, 16 B FIFOs · 0x2000_0000", "blk", False),
        ("GPIO", "32 pins, edge IRQ · 0x2000_1000", "blk", False),
        ("SPI master", "modes 0–3 · 0x2000_3000", "blk", False),
        ("I²C master", "open drain, clock stretching · 0x2000_6000", "blk", True),
        ("PWM timer", "4 ch, dead time · 0x2000_7000", "blk", True),
        ("Watchdog", "windowed, lockable · 0x2000_8000", "blk", True),
        ("MAC accelerator", "4 lanes, Q1.15 · 0x2000_5000", "blk", False),
        ("Boot ROM", "4 KB · 0x0000_0000", "mem", False),
        ("SRAM", "64 KB · 0x1000_0000", "mem", False),
        ("Scratchpad", "8 KB, uncached · 0x2001_0000", "mem", True),
        ("SIMCTRL", "exit / putc, simulation only · 0x2000_F000", "ext", False),
        ("DMA registers", "2 channels · 0x2000_9000", "blk", True),
    ]
    y0, pitch, bh = 130, 56, 42
    sl = []
    for i, (t, s, k, n) in enumerate(rows):
        y = y0 + i * pitch
        cy = y + bh / 2
        br = d.box(840, cy - 12, 30, 24, "", kind="bus")
        d.wire([xb.R(cy), br.L(cy)], kind="bus_s")
        b = d.box(900, y, 230, bh, t, s, kind=k, new=n, size=12, sub_size=10)
        d.wire([br.R(cy), b.L(cy)], arrow="end")
        sl.append(b)
    d.text(855, 117, "bridge ×14", 10, color=MUTED, halo=False)
    timer, intc, uart, gpio, spi, i2c, pwm, wdt, acc, rom, sram, spm, sim, dmar = sl

    # interrupts: every source taps into one collector that enters the INTC
    XC = 1165
    srcs = [uart, gpio, spi, i2c, pwm, wdt, acc]
    d.wire([dmar.R(dmar.y + 12), (XC, dmar.y + 12), (XC, intc.y + 30), intc.R(intc.y + 30)], kind="ctl",
           label="irq[8:1]", lpos=(XC + 7, intc.b + 16, "start"))
    for s_ in srcs:
        d.wire([s_.R(s_.y + 12), (XC, s_.y + 12)], kind="ctl", arrow=None)
    # pins
    PX = 1300
    pins = [(uart, "uart_rx_i · uart_tx_o", "both"), (gpio, "gpio_i/o/oe[31:0]", "both"),
            (spi, "spi_sck · mosi · miso · cs_n", "both"), (i2c, "i2c_scl · i2c_sda", "both"),
            (pwm, "pwm_o[3:0] · pwm_n_o[3:0]", "end"), (sim, "sim_exit_* (testbench)", "end")]
    for b, name, arr in pins:
        y = b.y + 30
        p = d.pin(PX, y, name)
        d.wire([b.R(y), p.L(y)], kind="pin", arrow=arr)
    f = d.flag(1190, wdt.y + 30, "wdt_rst", side="r", color="#d55e00")
    d.wire([wdt.R(wdt.y + 30), f.L(wdt.y + 30)], kind="ctl")

    # interrupts and time to the core, along the top
    d.wire([intc.R(intc.y + 12), (1235, intc.y + 12), (1235, 88), (225, 88), core.T(225)], kind="ctl",
           label="meip (INTC)", lpos=(560, 80, "middle"))
    d.wire([timer.R(timer.cy), (1205, timer.cy), (1205, 104), (305, 104), core.T(305)], kind="ctl",
           label="mtip · msip · mtime[63:0] (timer)", lpos=(560, 112, "middle"))

    # ---- debug
    dm = d.box(185, 600, 205, 72, "Debug Module", "RISC-V debug 0.13.2\nabstract regs + bus access", new=True)
    dtm = d.box(185, 712, 205, 72, "JTAG TAP + DTM", "IDCODE · DTMCS · DMI\nTCK → clk handshake", new=True)
    d.wire([dm.T(285), core.B(285)], kind="ctl", arrow="both", label="halt · resume\nregister port",
           lpos=(293, 578, "start"), lsize=9.5)
    d.wire([dtm.T(285), dm.B(285)], arrow="both", label="DMI", lpos=(293, 692, "start"), bits=41, bpos=0.3)
    jp = d.pin(150, 748, "jtag_tck/tms/tdi/tdo", side="l")
    d.wire([jp.R(748), dtm.L(748)], kind="pin", arrow="both")
    d.wire([dm.R(650), xb.L(650)], kind="bus", label="M3  system bus access")
    fn = d.flag(405, 618, "ndmreset", side="r", color="#d55e00")
    d.wire([dm.R(618), fn.L(618)], kind="ctl")

    # ---- DMA engine (its registers are slave 12 on the right)
    dma = d.box(450, 705, 170, 90, "DMA engine", "2 channels, round-robin\nper block (≤ 16 beats)\nbyte/half/word, sign-ext",
                new=True)
    d.wire([dma.R(750), xb.L(750)], kind="bus", label="M2  bursts")
    d.wire([dmar.B(1015), (1015, 940), (535, 940), dma.B(535)], label="SRC · DST · COUNT · CTRL",
           lpos=(770, 931, "middle"))

    # ---- reset
    rs = d.box(185, 830, 205, 90, "reset", "2-flop sync of rst_ni\nrst = sync | wdt_rst | ndmreset\n"
               "DM, DTM, WDT: power-on only", size=12.5, sub_size=10)
    rp = d.pin(150, 875, "rst_ni", side="l")
    d.wire([rp.R(875), rs.L(875)], kind="pin")
    f1 = d.flag(405, 845, "wdt_rst", side="r", color="#d55e00")
    d.wire([f1.L(845), rs.R(845)], kind="ctl")
    f2 = d.flag(405, 875, "ndmreset", side="r", color="#d55e00")
    d.wire([f2.L(875), rs.R(875)], kind="ctl")
    f3 = d.flag(405, 905, "rst → all blocks", side="r", color="#d55e00")
    d.wire([rs.R(905), f3.L(905)], kind="ctl")

    d.legend(160, 998, [("bus", "AXI4 bus (M0–M3)"), ("bus_s", "to slave bridges"), ("data", "data / register port"),
                        ("ctl", "interrupt, stall, reset"), ("pin", "chip pins"), ("v2", "new in v2")])
    d.save(os.path.join(OUT, "soc_top.svg"))


# =============================================================================================
@fig
def core_pipeline():
    """rtl/core/core.sv (v2): next-PC priority, ID redirect, registered EX redirect, MUL in EX/MEM."""
    d = Diagram(1560, 850, "core — 5-stage pipeline (v2)")
    # ---- control channels along the top (outermost = highest)
    Y_IDR, Y_MEMR, Y_EXR, Y_FM, Y_FW = 70, 90, 110, 130, 150
    top, h = 170, 490
    dq, eq, mq, wq = (d.regbar(x, top, h, n) for x, n in [(310, "d_q"), (575, "e_q"), (945, "m_q"), (1215, "w_q")])

    # ---- IF
    nm = d.mux(70, 180, 160, w=18)
    pc = d.box(105, 235, 60, 50, "PC", kind="mem", size=12.5)
    d.wire([nm.R(260), pc.L(260)])
    d.wire([pc.R(260), dq.L(260)], label="pc", lpos=(285, 251, "middle"))
    bp = d.box(110, 400, 170, 95, "BHT + BTB + RAS", "256 × 2 b · 32 entries · 4\nlookup in IF, update in EX",
               size=12, sub_size=10)
    d.wire([(200, 260), bp.T(200)])
    p4 = d.op(240, 330, 12, "+4")
    d.wire([(240, 260), p4.T(240)])
    d.wire([p4.B(240), (240, 365), (36, 365), (36, 320), nm.L(320)], label="pc + 4", lpos=(150, 374, "middle"),
           lsize=9.5)
    d.wire([bp.L(455), (26, 455), (26, 270), nm.L(270)], label="pred.\ntarget", lpos=(62, 476, "middle"), lsize=9.5)
    ic = d.box(95, 535, 175, 105, "I-cache", "tag compare on the\nregistered RAM output;\nread starts from addr_next",
               kind="mem", size=12, sub_size=10)
    d.wire([(96, 260), ic.T(96)], label="addr_next", lpos=(101, 505, "start"), lsize=9.5)
    d.wire([ic.R(587), dq.L(587)], label="instr", lpos=(290, 578, "middle"), lsize=9.5)

    # ---- ID
    idr = d.box(345, 180, 195, 48, "ID redirect", "JAL: pc + imm · return: RAS top", new=True, size=12, sub_size=10)
    dec = d.box(345, 250, 195, 70, "decoder", "RV32IM + Zba/Zbb\ncontrol bundle, immediates", size=12, sub_size=10)
    rf = d.box(345, 440, 195, 140, "register file", "32 × 32, 2 read, 1 write\n31 clock-gated words\nWB → ID bypass\n"
               "debug register port", kind="mem", size=12, sub_size=10)
    d.wire([dq.R(204), idr.L(204)])
    d.wire([dq.R(285), dec.L(285)])
    d.wire([dec.B(440), rf.T(440)], label="rs1, rs2", lpos=(447, 380, "start"), lsize=9.5, bits=10, bpos=0.8)
    d.wire([dec.R(285), eq.L(285)], label="ctrl", lpos=(557, 276, "middle"), lsize=9.5)
    d.wire([rf.R(489), eq.L(489)], label="rs1v", lpos=(557, 480, "middle"), lsize=9.5)
    d.wire([rf.R(556), eq.L(556)], label="rs2v", lpos=(557, 547, "middle"), lsize=9.5)

    # ---- EX
    ma = d.mux(618, 462, 54, w=16)
    mb = d.mux(618, 529, 54, w=16)
    d.wire([eq.R(489), ma.L(489)])
    d.wire([eq.R(556), mb.L(556)])
    units = [("branch unit", "compare · mispredict", False), ("CSR + trap", "mepc · mcause · MRET · WFI", False),
             ("ALU", "shared adder, shifter", False), ("BMU (Zba/Zbb)", "sh*add · clz · cpop · rot", True),
             ("multiplier", "33 × 33, product → MEM", True), ("divider", "iterative, 34 cycles", False),
             ("LSU address", "rs1 + imm, misalign check", False)]
    ub = []
    for i, (t, s_, n) in enumerate(units):
        ub.append(d.box(658, 180 + i * 69, 146, 50, t, s_, new=n, size=11.5, sub_size=9.5,
                        kind="ctl" if i < 2 else "blk"))
    br, csr, alu, bmu, mul, div, lsu = ub
    BX = 646
    d.wire([(BX, br.cy), (BX, lsu.cy)], arrow=None, label="a, b", lpos=(BX, 168, "middle"), lsize=9.5)
    d.wire([ma.R(489), (BX, 489)], arrow=None)
    d.wire([mb.R(556), (BX, 556)], arrow=None)
    for u in ub:
        d.wire([(BX, u.cy), u.L(u.cy)])
    rq = d.box(835, 180, 90, 50, "redir_q", "registered", kind="ctl", size=11.5, sub_size=9.5, new=True, title_mono=True)
    d.wire([br.R(br.cy), rq.L(br.cy)])
    d.wire([csr.R(csr.cy), (880, csr.cy), rq.B(880)], kind="ctl")
    rm = d.mux(845, 305, 270, w=18)
    d.wire([(818, csr.cy), (818, 320), rm.L(320)])
    for u in (alu, bmu, mul, div):
        d.wire([u.R(u.cy), rm.L(u.cy)])
    d.wire([rm.R(440), mq.L(440)], label="result", lpos=(904, 431, "middle"), lsize=9.5)
    d.wire([lsu.R(lsu.cy), mq.L(lsu.cy)], label="addr, wdata", lpos=(874, 610, "middle"), lsize=9.5)

    # ---- MEM
    mr = d.box(980, 180, 205, 48, "MEM redirect", "FENCE.I done → pc + 4", kind="ctl", size=12, sub_size=10)
    rs = d.box(980, 405, 205, 70, "result select", "ALU · BMU · CSR · pc+4\nMUL low / high word", size=12, sub_size=10)
    la = d.box(980, 495, 205, 50, "load align", "LB/LH/LW, sign / zero extend", size=12, sub_size=10)
    dc = d.box(980, 575, 205, 80, "D-cache", "hit in 1 cycle, miss stalls\nRAM read issued in EX",
               kind="mem", size=12, sub_size=10)
    d.wire([mq.R(204), mr.L(204)])
    d.wire([mq.R(440), rs.L(440)])
    d.wire([mq.R(lsu.cy), dc.L(lsu.cy)])
    d.wire([dc.T(1082), la.B(1082)], label="rdata", lpos=(1089, 560, "start"), lsize=9.5)

    # ---- WB
    wm = d.mux(1250, 420, 120, w=18)
    d.wire([rs.R(440), wq.L(440)])
    d.wire([la.R(520), wq.L(520)])
    d.wire([wq.R(440), wm.L(440)])
    d.wire([wq.R(520), wm.L(520)])
    rt = d.box(1300, 435, 165, 90, "write-back", "rd, wdata → register file\nminstret, retire trace (sim)",
               size=12, sub_size=10)
    d.wire([wm.R(480), rt.L(480)])

    # ---- redirects into the next-PC mux (priority MEM > EX > ID > predicted > pc+4)
    d.wire([idr.T(440), (440, Y_IDR), (42, Y_IDR), (42, 245), nm.L(245)], kind="ctl",
           label="ID redirect (JAL, return the BTB missed): 1 bubble", lpos=(75, Y_IDR - 10, "start"), lsize=9.5)
    d.wire([mr.T(1082), (1082, Y_MEMR), (52, Y_MEMR), (52, 220), nm.L(220)], kind="ctl",
           label="MEM redirect: FENCE.I complete", lpos=(470, Y_MEMR - 10, "start"), lsize=9.5)
    d.wire([rq.T(880), (880, Y_EXR), (62, Y_EXR), (62, 195), nm.L(195)], kind="ctl",
           label="EX redirect via redir_q: mispredict · trap · MRET (2 bubbles)", lpos=(75, Y_EXR - 10, "start"),
           lsize=9.5)
    # ---- forwarding
    d.wire([(1200, 440), (1200, Y_FM), (592, Y_FM), (592, 539), mb.L(539)], kind="fwd",
           label="forward from MEM (not loads, not MUL)", lpos=(620, Y_FM - 10, "start"), lsize=9.5)
    d.wire([(592, 472), ma.L(472)], kind="fwd")
    d.wire([(1284, 480), (1284, Y_FW), (606, Y_FW), (606, 573), mb.L(573)], kind="fwd",
           label="forward from WB (any result)", lpos=(620, Y_FW - 10, "start"), lsize=9.5)
    d.wire([(606, 506), ma.L(506)], kind="fwd")
    # ---- register write-back
    d.wire([rt.B(1382), (1382, 690), (440, 690), rf.B(440)], kind="wb",
           label="register write: rd, wdata", lpos=(760, 700, "middle"), lsize=9.5)

    # ---- hazard / stall control
    st = d.box(95, 715, 1430, 58, "hazard · stall · flush control",
               "load-use (loads and MUL results) · priority: D-cache miss > FENCE.I > EX redirect > divider busy "
               "> load-use > I-cache miss · halts on debug request", kind="ctl", size=12, sub_size=10)
    d.wire([ic.B(190), st.T(190)], kind="ctl", label="I$ miss", lpos=(197, 690, "start"), lsize=9.5)
    d.wire([dc.B(1050), st.T(1050)], kind="ctl", label="D$ miss", lpos=(1043, 678, "end"), lsize=9.5)
    for r in (dq, eq, mq, wq):
        d.wire([st.T(r.cx), r.B(r.cx)], kind="ctl")
    for n, x in [("IF", 190), ("ID", 442), ("EX", 760), ("MEM", 1082), ("WB", 1380)]:
        d.text(x, 795, n, 14, weight=700, color=MUTED, halo=False)
    d.legend(95, 828, [("data", "data"), ("ctl", "control: redirect, stall"), ("fwd", "forwarding into EX"),
                       ("wb", "register write"), ("v2", "new in v2")])
    d.note(1525, 828, "Clock gates, retire trace and debug run control are in core.sv; see clock_gating.md, debug.md.",
           10, anchor="end")
    d.save(os.path.join(OUT, "core_pipeline.svg"))


# =============================================================================================
@fig
def bpred():
    """rtl/core/bpred.sv: BHT index pc[9:2], BTB index pc[6:2] tag pc[31:7], RAS 4 entries."""
    d = Diagram(1100, 640, "bpred — branch prediction in IF, training from EX")
    pc = d.flag(150, 110, "pc (IF)", side="l")
    bht = d.box(230, 80, 220, 70, "BHT", "256 × 2-bit counters, index pc[9:2]", kind="mem")
    btb = d.box(230, 200, 220, 90, "BTB", "32 entries, index pc[6:2]\nvalid · tag[24:0] · target[31:2] · uncond",
                kind="mem")
    ras = d.box(230, 420, 220, 80, "RAS", "4 entries, circular\npush / pop when a call / return commits\n"
                "1-deep bypass of the EX instruction", kind="mem", new=True, sub_size=10)
    d.wire([pc.R(110), (180, 110), (180, 380), (520, 380), (520, 336)], arrow="end", label="pc[31:7]",
           lpos=(400, 371, "middle"), bits=25, bpos=(2, 0.25))
    d.wire([(180, 115), bht.L(115)])
    d.wire([(180, 225), btb.L(225)])
    eq = d.op(520, 320, 16, "=")
    d.wire([btb.R(262), (480, 262), (480, 320), eq.L(320)], label="tag, valid", lpos=(487, 291, "start"), lsize=9.5)
    pr = d.box(620, 90, 150, 115, "predict", "taken = hit ∧\n(uncond ∨ ctr[1])", kind="ctl")
    d.wire([bht.R(115), pr.L(115)], label="ctr[1]", lpos=(535, 106, "middle"))
    d.wire([btb.R(242), (560, 242), (560, 165), pr.L(165)], label="uncond", lpos=(553, 200, "end"), lsize=9.5)
    d.wire([eq.R(320), (590, 320), (590, 190), pr.L(190)], label="hit", lpos=(597, 300, "start"), lsize=9.5)
    tm = d.mux(830, 200, 85, w=18)
    d.wire([btb.R(215), tm.L(215)], label="target", lpos=(700, 226, "middle"))
    d.wire([ras.R(460), (800, 460), (800, 270), tm.L(270)], label="RAS top (for a return)", lpos=(625, 451, "middle"))
    f1 = d.flag(960, 147, "pred_taken", side="r")
    d.wire([pr.R(147), f1.L(147)], kind="ctl")
    f2 = d.flag(960, 242, "pred_target", side="r")
    d.wire([tm.R(242), f2.L(242)], bits=32)
    up = d.box(230, 550, 560, 60, "update from EX (committed control instructions)",
               "branch → counter ± 1 · taken → BTB entry written · stale hit on a non-branch → entry invalidated",
               kind="ctl", size=12, sub_size=10)
    d.wire([up.L(580), (205, 580), (205, 135), bht.L(135)], kind="aux")
    d.wire([(205, 270), btb.L(270)], kind="aux")
    d.wire([up.T(340), ras.B(340)], kind="aux")
    d.legend(230, 628, [("data", "lookup"), ("ctl", "prediction out"), ("aux", "training"), ("v2", "new in v2")])
    d.save(os.path.join(OUT, "bpred.svg"))


@fig
def icache():
    """rtl/cache/icache.sv: 4 KB DM, WRAP burst refill, fill buffer with early restart."""
    d = Diagram(1150, 560, "icache — 4 KB direct-mapped, read-only, critical word first")
    an = d.flag(150, 120, "addr_next", side="l")
    ac = d.flag(150, 205, "addr_cur (IF)", side="l")
    tag = d.box(240, 100, 180, 70, "tag RAM", "256 × 20 b", kind="mem")
    dat = d.box(240, 230, 180, 70, "data RAM", "1024 × 32 b", kind="mem")
    vb = d.box(240, 340, 180, 55, "valid bits", "256 flops, 1-cycle clear", kind="mem", size=12)
    d.wire([an.R(120), (190, 120), (190, 265), dat.L(265)], label="[11:2]", lpos=(197, 248, "start"), lsize=9.5)
    d.wire([(190, 135), tag.L(135)], label="[11:4]", lpos=(215, 124, "middle"), lsize=9.5)
    eq = d.op(500, 150, 16, "=")
    d.wire([tag.R(150), eq.L(150)])
    d.wire([ac.R(205), (500, 205), eq.B(500)], label="tag [31:12]", lpos=(330, 196, "middle"), bits=20, bpos=(0, 0.85))
    hit = d.box(580, 105, 150, 110, "hit logic", "hit = tag eq ∧ valid\nread address matches\naddr_cur", kind="blk")
    d.wire([eq.R(150), hit.L(150)])
    d.wire([vb.R(367), (550, 367), (550, 195), hit.L(195)], label="valid[idx]", lpos=(557, 340, "start"), lsize=9.5)
    fb = d.box(580, 275, 150, 60, "fill buffer", "4 words; serves IF\nas each beat lands", new=True, kind="mem", size=12)
    im = d.mux(800, 240, 80, w=18)
    d.wire([dat.R(255), im.L(255)], label="RAM word", lpos=(650, 236, "middle"), lsize=9.5)
    d.wire([fb.R(305), im.L(305)])
    fi = d.flag(930, 280, "instr", side="r")
    d.wire([im.R(280), fi.L(280)], bits=32)
    fv = d.flag(930, 150, "valid · fault", side="r", color="#d55e00")
    d.wire([hit.R(150), fv.L(150)], kind="ctl")
    fsm = d.box(800, 390, 160, 90, "refill FSM", "IDLE → AR → R ×4 → REREAD\nWRAP burst from the\nmissing word",
                kind="ctl", size=12, sub_size=10)
    d.wire([hit.R(195), (765, 195), (765, 420), fsm.L(420)], kind="ctl", label="miss", lpos=(772, 345, "start"))
    d.wire([fsm.L(455), (655, 455), fb.B(655)], label="R beats", lpos=(662, 410, "start"), lsize=9.5)
    fa = d.flag(1000, 435, "AXI M1  AR · R", side="r", color="#0072b2")
    d.wire([fsm.R(435), fa.L(435)], kind="bus", arrow="both")
    d.wire([fsm.B(880), (880, 515), (330, 515), vb.B(330)], kind="wb",
           label="line fill: tag, data, valid (not set if FENCE.I hit the refill)", lpos=(600, 526, "middle"), lsize=9.5)
    fl = d.flag(150, 367, "invalidate (FENCE.I)", side="l", color="#d55e00")
    d.wire([fl.R(367), vb.L(367)], kind="ctl")
    d.save(os.path.join(OUT, "icache.svg"))


@fig
def dcache():
    """rtl/cache/dcache.sv: write-back/allocate, store bypass, INCR bursts, dirty-line flush."""
    d = Diagram(1200, 610, "dcache — 4 KB direct-mapped, write-back, write-allocate")
    an = d.flag(150, 120, "addr_next (EX)", side="l")
    am = d.flag(150, 205, "addr (MEM)", side="l")
    wd = d.flag(150, 290, "wdata, be (MEM)", side="l")
    fl = d.flag(150, 372, "flush (FENCE.I)", side="l", color="#d55e00")
    tag = d.box(240, 100, 180, 70, "tag RAM", "256 × 20 b", kind="mem")
    dat = d.box(240, 230, 180, 80, "data RAM", "1024 × 32 b, byte write\nread-first", kind="mem")
    vd = d.box(240, 345, 180, 55, "valid + dirty", "2 × 256 flops", kind="mem", size=12)
    d.wire([an.R(120), (190, 120), (190, 255), dat.L(255)], label="[11:2]", lpos=(197, 238, "start"), lsize=9.5)
    d.wire([(190, 135), tag.L(135)], label="[11:4]", lpos=(215, 124, "middle"), lsize=9.5)
    d.wire([wd.R(290), dat.L(290)])
    d.wire([fl.R(372), vd.L(372)], kind="ctl")
    eq = d.op(500, 150, 16, "=")
    d.wire([tag.R(150), eq.L(150)])
    d.wire([am.R(205), (500, 205), eq.B(500)], label="tag [31:12]", lpos=(330, 196, "middle"), bits=20, bpos=(0, 0.85))
    hit = d.box(580, 105, 160, 110, "hit logic", "hit = tag eq ∧ valid\ncacheable =\naddr[31:29] = 000")
    d.wire([eq.R(150), hit.L(150)])
    d.wire([vd.R(385), (550, 385), (550, 195), hit.L(195)], label="valid, dirty", lpos=(485, 376, "middle"),
           lsize=9.5)
    sb = d.box(580, 300, 160, 60, "store bypass", "last store hit:\nword, data, byte enables", kind="mem", size=12,
               sub_size=10)
    mm = d.mux(800, 240, 80, w=18)
    d.wire([dat.R(260), mm.L(260)], label="data_rd", lpos=(500, 251, "middle"), lsize=9.5)
    d.wire([sb.R(330), (770, 330), (770, 300), mm.L(300)])
    m2 = d.mux(880, 250, 70, w=18)
    d.wire([mm.R(280), (840, 280), (840, 265), m2.L(265)])
    fs = d.box(820, 400, 250, 140, "D-cache FSM", "IDLE\nWB_RD → WB_SEND (AW + 4 W) → WB_RESP\n"
               "FILL_AR → FILL_R ×4 → REREAD\nUNC_SEND → UNC_R / UNC_B (uncached)\nFL_RD → FL_CHK (FENCE.I, dirty only)",
               kind="ctl", size=12, sub_size=10)
    d.wire([fs.T(860), (860, 305), m2.L(305)], label="uncached\nrdata", lpos=(867, 360, "start"), lsize=9.5)
    fr = d.flag(1010, 285, "rdata", side="r")
    d.wire([m2.R(285), fr.L(285)], bits=32)
    fst = d.flag(1010, 150, "stall", side="r", color="#d55e00")
    d.wire([hit.R(150), fst.L(150)], kind="ctl")
    d.wire([hit.R(195), (790, 195), (790, 470), fs.L(470)], kind="ctl", label="miss /\nuncached",
           lpos=(783, 430, "end"), lsize=9.5)
    fa = d.flag(1095, 470, "AXI M0", side="r", color="#0072b2")
    d.wire([fs.R(470), fa.L(470)], kind="bus", arrow="both")
    d.wire([fs.B(945), (945, 570), (330, 570), vd.B(330)], kind="wb",
           label="refill / write-back: tag, data, valid, dirty", lpos=(600, 581, "middle"), lsize=9.5)
    d.save(os.path.join(OUT, "dcache.svg"))


# =============================================================================================
@fig
def interconnect():
    """rtl/bus/axil_xbar.sv + axil_reg_bridge.sv: shared path, RR arbiter, burst-aware grant."""
    d = Diagram(1250, 830, "axil_xbar + axil_reg_bridge — shared-path AXI4 interconnect",
                "one transaction in flight; responses (R, B, READY) return through the same multiplexers")
    ms = [("M0  D-cache", "AW W B AR R · INCR ×4", False), ("M1  I-cache", "AR R · WRAP ×4", False),
          ("M2  DMA", "AW W B AR R · INCR ≤ 16", True), ("M3  Debug SBA", "AW W B AR R · single", True)]
    mm = d.mux(560, 110, 420, w=20)
    XC = 235
    mb = []
    for i, (t, s_, n) in enumerate(ms):
        y = 110 + i * 105
        b = d.box(40, y, 165, 70, t, s_, kind="blk", new=n, size=12, sub_size=10)
        mb.append(b)
        d.wire([b.R(y + 47), mm.L(y + 47)], kind="bus")
    arb = d.box(150, 590, 210, 120, "arbiter", "round-robin after the\nlast winner (rr_q)\n"
                "grant is combinational when\nidle, then held until\nRLAST (read) or B (write)", kind="ctl",
                size=12.5, sub_size=10)
    d.wire([mb[0].R(130), (XC, 130), (XC, 590)], kind="ctl", label="req[3:0] = ARVALID ∨ AWVALID",
           lpos=(XC + 7, 568, "start"), lsize=9.5)
    for b in mb[1:]:
        d.wire([b.R(b.y + 20), (XC, b.y + 20)], kind="ctl", arrow=None)
    d.wire([arb.R(650), (570, 650), mm.B(570)], kind="ctl", label="grant", lpos=(470, 641, "middle"))
    dec = d.box(620, 270, 150, 100, "address decoder", "(addr & MASK[s])\n== BASE[s]\nno match → DECERR",
                kind="bus", size=12, sub_size=10)
    d.wire([mm.R(320), dec.L(320)], kind="bus")
    slaves = ["Boot ROM", "SRAM", "UART", "GPIO", "Timer", "SPI", "INTC", "MAC accelerator", "SIMCTRL",
              "I²C", "PWM", "Watchdog", "DMA registers", "Scratchpad"]
    XS = 800
    ys = [92 + i * 46 for i in range(15)]
    d.wire([dec.R(320), (XS, 320)], kind="bus_s", arrow=None)
    d.wire([(XS, ys[0] + 15), (XS, ys[-1] + 15)], kind="bus_s", arrow=None)
    for i, n in enumerate(slaves):
        y = ys[i]
        br = d.box(830, y, 110, 30, "reg bridge", kind="bus", size=10.5)
        d.wire([(XS, y + 15), br.L(y + 15)], kind="bus_s")
        sb = d.box(980, y, 190, 30, f"S{i}  {n}", kind="mem" if n in ("Boot ROM", "SRAM", "Scratchpad") else "blk",
                   size=11, new=i >= 9)
        d.wire([br.R(y + 15), sb.L(y + 15)])
    de = d.box(830, ys[14], 340, 30, "default slave: every beat answers DECERR, RDATA = 0", kind="ext", size=10.5)
    d.wire([(XS, ys[14] + 15), de.L(ys[14] + 15)], kind="bus_s")
    d.note(40, 778, "Bridge: AR or AW+W accepted → one reg_req strobe per beat (beat k+1 is strobed in the cycle beat k is "
           "accepted); WRAP: next = (a & ~M) | ((a + 4) & M), M = LEN·4.", 10.5)
    d.legend(40, 808, [("bus", "AXI4 master port"), ("bus_s", "slave side"), ("data", "register port"),
                       ("ctl", "arbitration"), ("v2", "new in v2")])
    d.save(os.path.join(OUT, "interconnect.svg"))


@fig
def accel():
    """rtl/accel/mac_accel.sv: banked X/W buffers, rotate, 4 lanes, 40-bit accumulate, round/saturate."""
    d = Diagram(1250, 800, "mac_accel — 4-lane fixed-point MAC / FIR datapath")
    sq = d.box(40, 90, 160, 130, "sequencer", "n (output), k (tap)\nk += 4 per step\nlast step → n += 1\n"
               "lane mask for the tail", kind="ctl", size=12.5, sub_size=10)
    xb = [d.box(270, 90 + i * 55, 120, 42, f"X bank {i}", "64 × 16", kind="mem", size=11.5, sub_size=9.5)
          for i in range(4)]
    d.wire([sq.R(155), (240, 155)], kind="ctl", arrow=None)
    d.wire([(240, xb[0].cy), (240, xb[3].cy)], kind="ctl", arrow=None)
    for b in xb:
        d.wire([(240, b.cy), b.L(b.cy)], kind="ctl")
    d.label(240, 330, "bank b reads element\ne = s + ((b − s) mod 4)\nat address e >> 2,\ns = n + k", 9.5,
            anchor="middle", color=MUTED, mono=False)
    rot = d.box(440, 90, 110, 228, "rotate", "by s mod 4\n(any 4\nconsecutive\nX elements)")
    for b in xb:
        d.wire([b.R(b.cy), rot.L(b.cy)])
    ln = [d.box(680, 90 + l * 95, 130, 60, f"× lane {l}", "16 × 16 → 32", kind="blk", size=12) for l in range(4)]
    d.wire([rot.R(120), ln[0].L(120)])
    d.wire([rot.R(175), (640, 175), (640, ln[1].cy), ln[1].L(ln[1].cy)])
    d.wire([rot.R(235), (628, 235), (628, ln[2].cy), ln[2].L(ln[2].cy)])
    d.wire([rot.R(290), (616, 290), (616, ln[3].cy), ln[3].L(ln[3].cy)])
    wb = [d.box(860, ln[l].cy - 25, 120, 50, f"W bank {l}", "64 × 16", kind="mem", size=11.5, sub_size=9.5)
          for l in range(4)]
    for l in range(4):
        d.wire([wb[l].L(ln[l].cy), ln[l].R(ln[l].cy)])
    d.wire([sq.T(120), (120, 62), (1000, 62), (1000, wb[3].cy), wb[3].R(wb[3].cy)], kind="ctl",
           label="W address (aligned: all four banks share it)", lpos=(560, 53, "middle"), lsize=9.5)
    for b in wb[:3]:
        d.wire([(1000, b.cy), b.R(b.cy)], kind="ctl")
    ad = d.box(1040, 100, 130, 380, "Σ adder tree", "p0 + p1 + p2 + p3\n\n40-bit\naccumulator\n\n"
               "|x·w| ≤ 2³⁰,\n256 terms → 2³⁸:\nno overflow", kind="blk", size=12.5, sub_size=10)
    for l in range(4):
        yb = ln[l].b + 17
        d.wire([ln[l].B(745), (745, yb), ad.L(yb)], label=f"p{l}" if l == 0 else None,
               lpos=(890, yb - 9, "middle"), lsize=9.5)
    rs = d.box(1000, 530, 210, 80, "round · saturate · ReLU", "+ 2^(s−1), >>> s\nsat16 (FIR) / sat32 (DOT)\n"
               "max(y, 0) if ReLU", size=12, sub_size=10)
    d.wire([ad.B(1105), rs.T(1105)], label="acc", lpos=(1112, 505, "start"))
    yb_ = d.box(700, 535, 180, 60, "Y buffer", "256 × 16, even / odd banks", kind="mem", size=12, sub_size=10)
    d.wire([rs.L(565), yb_.R(565)], label="FIR: Y[n]", lpos=(940, 556, "middle"), lsize=9.5)
    rr = d.box(700, 620, 180, 45, "RESULT", "DOT product", kind="mem", size=12, sub_size=10)
    d.wire([rs.B(1105), (1105, 642), rr.R(642)], label="DOT", lpos=(990, 633, "middle"), lsize=9.5)
    rg = d.box(40, 700, 1170, 55, "register interface (axil_reg_bridge)",
               "CTRL (PACK: two int16 per word, v2.1) · STATUS (busy, done) · LEN · TAPS · SHIFT · RESULT · CYCLES · "
               "WBUF 0x400 · XBUF 0x800 · YBUF 0xC00 · irq = done ∧ irq_en", kind="bus", size=12, sub_size=10)
    d.wire([rg.T(120), sq.B(120)], kind="ctl", label="start, LEN, TAPS", lpos=(127, 460, "start"), lsize=9.5)
    d.wire([rr.B(790), rg.T(790)], label="read", lpos=(797, 683, "start"), lsize=9.5)
    d.note(40, 782, "Pipeline: P0 issue (sequencer) · P1 bank read, rotate, multiply · P2 accumulate, round, write.   "
           "Cycles = LEN·⌈T/4⌉ + 2 (FIR), ⌈LEN/4⌉ + 2 (DOT). Bus writes to the buffers are ignored while busy.", 10.5)
    d.save(os.path.join(OUT, "accel.svg"))


@fig
def alu_mdu():
    """rtl/core/alu.sv, bmu.sv, mul.sv, mdu.sv: the EX-stage execution units."""
    d = Diagram(1250, 590, "Execution units — ALU, bit-manipulation, multiplier, divider")
    # ALU
    d.group(20, 70, 560, 310, "alu.sv (combinational)")
    fa = d.flag(80, 130, "a", side="l")
    fb = d.flag(80, 220, "b", side="l")
    inv = d.box(110, 200, 80, 40, "~b if sub", size=10.5)
    add = d.box(230, 100, 130, 60, "33-bit adder", "a + b' + sub", size=11.5, sub_size=10)
    slt = d.box(230, 190, 130, 45, "SLT / SLTU", "sum[32], sign", size=11.5, sub_size=10)
    sh = d.box(230, 255, 130, 50, "right shifter", "SLL = rev(SRL(rev a))", size=11.5, sub_size=9.5)
    lg = d.box(230, 320, 130, 40, "AND · OR · XOR", size=11)
    d.wire([fa.R(130), add.L(130)])
    d.wire([fb.R(220), inv.L(220)])
    d.wire([inv.R(220), (210, 220), (210, 145), add.L(145)])
    d.wire([(100, 130), (100, 340), lg.L(340)])
    d.wire([(100, 280), sh.L(280)])
    d.wire([add.B(295), slt.T(295)])
    am = d.mux(420, 110, 245, w=18)
    for y_ in (130, 212, 280, 340):
        d.wire([(360, y_), am.L(y_)])
    fy = d.flag(470, 232, "y", side="r")
    d.wire([am.R(232), fy.L(232)], bits=32)
    # BMU
    d.group(20, 410, 560, 160, "bmu.sv (Zba / Zbb, combinational)")
    fab = d.flag(80, 490, "a, b", side="l")
    bmu = d.box(110, 445, 330, 90, "BMU", "sh1/2/3add (own adder) · clz / ctz / cpop\nrol / ror / rori (one 64-bit funnel)\n"
                "min / max (branch comparator) · sext · zext\norc.b · rev8 · andn / orn / xnor", new=True, size=12,
                sub_size=10)
    d.wire([fab.R(490), bmu.L(490)])
    fyb = d.flag(470, 490, "y", side="r")
    d.wire([bmu.R(490), fyb.L(490)], bits=32)
    # multiplier
    d.group(620, 70, 610, 180, "mul.sv (pipelined across EX → MEM)")
    fm = d.flag(670, 135, "a, b", side="l")
    se = d.box(690, 110, 120, 50, "sign-extend", "to 33 b per op", size=11.5, sub_size=10)
    mu = d.box(840, 100, 140, 70, "33 × 33 multiply", "66-bit product\n(EX)", new=True, size=11.5, sub_size=10)
    rb = d.regbar(1000, 95, 80, "m_q")
    hl = d.box(1030, 110, 120, 50, "hi / lo select", "(MEM)", size=11.5, sub_size=10)
    d.wire([fm.R(135), se.L(135)])
    d.wire([se.R(135), mu.L(135)])
    d.wire([mu.R(135), rb.L(135)], bits=64, bpos=0.3)
    d.wire([rb.R(135), hl.L(135)])
    fmy = d.flag(1165, 135, "y", side="r")
    d.wire([hl.R(135), fmy.L(135)])
    d.note(640, 215, "Like a load: one bubble only if the next instruction uses the result.", 10.5)
    # divider
    d.group(620, 280, 610, 290, "mdu.sv (divide only, iterative)")
    fd = d.flag(670, 345, "a, b", side="l")
    ab = d.box(690, 320, 120, 50, "|a|, |b|", "magnitudes", size=11.5, sub_size=10)
    st = d.box(840, 305, 160, 110, "restoring step", "R ← R<<1 | Q[31]\ntrial = R − D\ntrial ≥ 0 → R ← trial,\nQ[0] ← 1",
               size=11.5, sub_size=10)
    sf = d.box(1030, 320, 120, 60, "sign fix", "−q if sa ⊕ sb\n−r if sa", size=11.5, sub_size=10)
    d.wire([fd.R(345), ab.L(345)])
    d.wire([ab.R(345), st.L(345)])
    d.wire([st.R(350), sf.L(350)])
    d.wire([st.B(920), (920, 445), (825, 445), (825, 390), st.L(390)], label="R, Q: 32 iterations",
           lpos=(930, 455, "start"), lsize=9.5)
    fdy = d.flag(1165, 350, "q / r", side="r")
    d.wire([sf.R(350), fdy.L(350)])
    d.note(640, 505, "IDLE → DIV (32 steps) → DONE: 34 cycles, the core stalls (MDU busy).", 10.5)
    d.note(640, 530, "Divide by zero: q = −1, r = a; overflow (−2³¹ / −1): q = −2³¹, r = 0 (RISC-V rules).", 10.5)
    d.save(os.path.join(OUT, "alu_mdu.svg"))


# =============================================================================================
@fig
def peripherals():
    """rtl/periph/{uart,gpio,timer,spi,intc}.sv (the v1 peripheral set; v2 additions in periph_v2)."""
    d = Diagram(1250, 790, "Peripherals — UART, GPIO, timer, SPI, interrupt controller")
    # UART
    d.group(20, 70, 600, 230, "uart.sv")
    tf = d.box(110, 100, 120, 50, "TX FIFO", "16 × 8", kind="mem", size=12)
    ts = d.box(270, 100, 150, 50, "TX shifter", "{1, data, 0}, LSB first", size=12, sub_size=10)
    bd = d.box(450, 165, 120, 45, "baud counter", "BAUDDIV + 1 clk/bit", kind="ctl", size=11.5, sub_size=9.5)
    rf_ = d.box(110, 230, 120, 50, "RX FIFO", "16 × 8, overrun flag", kind="mem", size=12, sub_size=9.5)
    rs = d.box(270, 230, 150, 50, "RX shifter", "8 data bits", size=12, sub_size=10)
    rx = d.box(450, 230, 120, 50, "RX FSM", "mid-bit sampling", kind="ctl", size=12, sub_size=10)
    f = d.flag(100, 125, "TXDATA", side="l")
    d.wire([f.R(125), tf.L(125)])
    d.wire([tf.R(125), ts.L(125)])
    f = d.flag(540, 125, "tx_o", side="r")
    d.wire([ts.R(125), f.L(125)])
    d.wire([bd.L(187), (345, 187), ts.B(345)], kind="ctl", label="tick", lpos=(400, 178, "middle"), lsize=9.5)
    d.wire([bd.B(510), rx.T(510)], kind="ctl")
    f = d.flag(585, 255, "rx_i", side="r")
    d.wire([f.L(255), rx.R(255)], label=None)
    d.wire([rx.L(255), rs.R(255)])
    d.wire([rs.L(255), rf_.R(255)])
    f = d.flag(100, 255, "RXDATA", side="l")
    d.wire([rf_.L(255), f.R(255)])
    # GPIO
    d.group(640, 70, 590, 230, "gpio.sv")
    oo = d.box(680, 100, 130, 50, "OUT / OE", "SET / CLR atomic", kind="mem", size=12, sub_size=10)
    f = d.flag(1060, 125, "gpio_o, gpio_oe", side="r")
    d.wire([oo.R(125), f.L(125)], bits=32, bpos=0.1)
    sy = d.box(1040, 205, 110, 50, "sync2 × 32", size=11.5)
    ed = d.box(880, 205, 120, 50, "edge detect", "in_s ∧ ¬in_d", size=12, sub_size=10)
    ip = d.box(700, 205, 130, 50, "IP (W1C)", "|= rise ∧ IE", kind="mem", size=12, sub_size=10)
    f = d.flag(1170, 230, "gpio_i", side="r")
    d.wire([f.L(230), sy.R(230)])
    d.wire([sy.L(230), ed.R(230)], label="IN", lpos=(1020, 221, "middle"), lsize=9.5)
    d.wire([ed.L(230), ip.R(230)])
    f = d.flag(850, 280, "irq = |IP", side="r", color="#d55e00")
    d.wire([ip.B(765), (765, 280), f.L(280)], kind="ctl")
    # Timer
    d.group(20, 320, 600, 215, "timer.sv (CLINT layout)")
    pr = d.box(60, 360, 130, 50, "prescaler", "PRESCALE + 1", kind="ctl", size=12, sub_size=10)
    mt = d.box(230, 360, 150, 50, "mtime", "64 b, +1 per tick", kind="mem", size=12, sub_size=10)
    mc = d.box(230, 440, 150, 50, "mtimecmp", "64 b, reset all ones", kind="mem", size=12, sub_size=10)
    ge = d.op(450, 385, 17, "≥")
    d.wire([pr.R(385), mt.L(385)], kind="ctl")
    d.wire([mt.R(385), ge.L(385)])
    d.wire([mc.R(465), (450, 465), ge.B(450)])
    f = d.flag(520, 385, "mtip", side="r", color="#d55e00")
    d.wire([ge.R(385), f.L(385)], kind="ctl")
    ms = d.box(420, 480, 80, 36, "MSIP", kind="mem", size=11.5)
    f = d.flag(520, 498, "msip", side="r", color="#d55e00")
    d.wire([ms.R(498), f.L(498)], kind="ctl")
    # SPI
    d.group(640, 320, 590, 215, "spi.sv")
    sk = d.box(680, 355, 130, 50, "SCK divider", "half period CLKDIV + 1", kind="ctl", size=12, sub_size=9.5)
    ec = d.box(850, 355, 140, 50, "edge counter", "16 edges per byte", kind="ctl", size=12, sub_size=10)
    sh = d.box(850, 445, 140, 60, "TX / RX shift", "CPOL · CPHA\nLSB-first option", size=12, sub_size=10)
    cs = d.box(680, 445, 130, 60, "CS · DONE", "irq = done ∧ en", kind="mem", size=12, sub_size=10)
    d.wire([sk.R(380), ec.L(380)], kind="ctl")
    d.wire([ec.B(920), sh.T(920)], kind="ctl")
    f = d.flag(1080, 380, "sck_o", side="r")
    d.wire([ec.R(380), f.L(380)])
    f = d.flag(1080, 460, "mosi_o", side="r")
    d.wire([sh.R(460), f.L(460)])
    f = d.flag(1080, 490, "miso_i (sync2)", side="r")
    d.wire([f.L(490), sh.R(490)])
    d.wire([sh.L(475), cs.R(475)], kind="ctl", label="done", lpos=(830, 466, "middle"), lsize=9.5)
    # INTC
    d.group(20, 555, 1210, 210, "intc.sv (PLIC-lite)")
    f = d.flag(200, 620, "src[8:1]", side="l", color="#d55e00")
    pd = d.box(230, 590, 150, 70, "pending", "registered once: cuts\nthe path into the\ntrap logic", kind="mem",
               size=12, sub_size=10)
    an = d.box(430, 595, 130, 50, "AND ENABLE", size=11.5)
    orr = d.box(610, 595, 130, 50, "OR reduce", size=11.5)
    en = d.box(610, 680, 130, 50, "priority encoder", "lowest id wins", size=11.5, sub_size=10)
    d.wire([f.R(620), pd.L(620)], kind="ctl")
    d.wire([pd.R(620), an.L(620)], kind="ctl")
    d.wire([an.R(620), orr.L(620)], kind="ctl")
    d.wire([(585, 620), (585, 705), en.L(705)], kind="ctl")
    f = d.flag(800, 620, "meip → mip.MEIP", side="r", color="#d55e00")
    d.wire([orr.R(620), f.L(620)], kind="ctl")
    f = d.flag(800, 705, "CLAIM register", side="r")
    d.wire([en.R(705), f.L(705)])
    d.note(40, 705, "1 UART · 2 GPIO · 3 SPI · 4 MAC\n5 I²C · 6 PWM · 7 WDT · 8 DMA", 10.5)
    d.save(os.path.join(OUT, "peripherals.svg"))


@fig
def periph_v2():
    """rtl/periph/{i2c,pwm,wdt}.sv: the v2 peripherals."""
    d = Diagram(1250, 690, "v2 peripherals — I²C master, PWM timer, windowed watchdog")
    # I2C
    d.group(20, 70, 600, 300, "i2c.sv")
    rg = d.box(60, 110, 150, 60, "CMD · TXDATA", "STA WR RD STO NACK\nPRESCALE", kind="mem", size=12, sub_size=10,
               new=True)
    be = d.box(260, 100, 170, 90, "bit engine", "4 phases × (PRESCALE + 1)\nSTART · bit · STOP\narbitration lost → AL",
               kind="ctl", size=12, sub_size=10)
    sr = d.box(260, 220, 170, 50, "shift register", "8 bits + ACK", size=12, sub_size=10)
    sy = d.box(330, 300, 110, 45, "sync2", size=11.5)
    d.wire([rg.R(140), be.L(140)])
    d.wire([rg.B(135), (135, 245), sr.L(245)], label="TXDATA", lpos=(142, 205, "start"), lsize=9.5)
    f = d.flag(500, 130, "scl_oe", side="r")
    d.wire([be.R(130), f.L(130)])
    f = d.flag(500, 245, "sda_oe", side="r")
    d.wire([sr.R(245), f.L(245)])
    f = d.flag(480, 322, "scl_i, sda_i", side="r")
    d.wire([f.L(322), sy.R(322)])
    d.wire([sy.T(385), sr.B(385)], label="SDA", lpos=(392, 285, "start"), lsize=9.5)
    d.wire([sy.L(322), (230, 322), (230, 170), be.L(170)], kind="ctl", label="SCL: stretch",
           lpos=(223, 300, "end"), lsize=9.5)
    d.note(40, 355, "T_SCL = 4·(PRESCALE + 1) + 3 clocks: 99.7 kHz / 398 kHz at 100 MHz", 10)
    # PWM
    d.group(640, 70, 590, 300, "pwm.sv")
    ps = d.box(680, 110, 120, 45, "prescaler", "PRESC + 1", kind="ctl", size=12, sub_size=10)
    ct = d.box(840, 105, 150, 55, "16-bit counter", "edge: 0…TOP\ncenter: 0…TOP…1", kind="mem", size=12,
               sub_size=10)
    bf = d.box(680, 200, 120, 55, "TOP / CMP", "buffered, copied\nat PERIOD", kind="mem", size=12, sub_size=10)
    cp = d.box(840, 200, 150, 55, "compare × 4", "up: count < CMP\ndown: count ≤ CMP", size=12, sub_size=10)
    dt = d.box(1030, 200, 160, 55, "dead time", "both pins off for\nDEADTIME clocks", kind="ctl", size=12,
               sub_size=10)
    d.wire([ps.R(132), ct.L(132)], kind="ctl")
    d.wire([ct.B(915), cp.T(915)])
    d.wire([bf.R(227), cp.L(227)])
    d.wire([cp.R(227), dt.L(227)], label="ref", lpos=(1010, 218, "middle"), lsize=9.5)
    f = d.flag(1080, 300, "pwm_o[3:0]", side="r")
    d.wire([dt.B(1060), (1060, 300), f.L(300)])
    f = d.flag(1080, 335, "pwm_n_o[3:0]", side="r")
    d.wire([dt.B(1045), (1045, 335), f.L(335)])
    d.note(660, 300, "duty = CMP / (TOP + 1) edge,\nCMP / TOP center; no runt\npulses on a duty change", 10)
    # WDT
    d.group(20, 395, 1210, 270, "wdt.sv (power-on reset only)")
    kk = d.box(60, 450, 150, 60, "KICK write", "== 0xC0FFEE00 ?", kind="ctl", size=12, sub_size=10)
    cn = d.box(260, 445, 170, 70, "down counter", "COUNT, reloads from LOAD\nfrozen while debug-halted",
               kind="mem", size=12, sub_size=10)
    t1 = d.box(500, 430, 180, 40, "COUNT = 0 → TIMEOUT", size=11)
    t2 = d.box(500, 485, 180, 40, "kick early → EARLY", size=11)
    t3 = d.box(500, 540, 180, 40, "COUNT ≤ WARN → warn", size=11)
    d.wire([kk.R(480), cn.L(480)], label="key ok:\nreload", lpos=(235, 500, "middle"), lsize=9)
    d.wire([cn.R(480), (470, 480), (470, 450), t1.L(450)])
    d.wire([(470, 480), (470, 560), t3.L(560)])
    d.wire([(470, 505), t2.L(505)])
    ca = d.box(770, 450, 210, 90, "CAUSE (sticky)", "TIMEOUT · EARLY · BADKEY\nrst_o: 15-clock pulse\nLOCK freezes the config",
               kind="ctl", size=12, sub_size=10)
    d.wire([t1.R(450), (725, 450), (725, 490), ca.L(490)], kind="ctl")
    d.wire([t2.R(505), (725, 505), (725, 490)], kind="ctl", arrow=None)
    d.wire([kk.B(135), (135, 620), (745, 620), (745, 520), ca.L(520)], kind="ctl", label="bad key → BADKEY",
           lpos=(440, 611, "middle"), lsize=9.5)
    f = d.flag(700, 560, "irq", side="r", color="#d55e00")
    d.wire([t3.R(560), f.L(560)], kind="ctl")
    f = d.flag(1010, 495, "wdt_rst → SoC reset", side="r", color="#d55e00")
    d.wire([ca.R(495), f.L(495)], kind="ctl")
    f = d.flag(300, 425, "dbg_halted", side="r")
    d.wire([f.L(425), (300, 445)])
    d.note(40, 645, "Window: a correct kick while COUNT > WINDOW is EARLY (catches a runaway loop that still kicks). "
           "CAUSE survives the reset it causes, so rebooted firmware can tell why.", 10.5)
    d.save(os.path.join(OUT, "periph_v2.svg"))


@fig
def dma():
    """rtl/periph/dma.sv (v2.1): two channels, one engine, bursts, write beats built from the read buffer."""
    d = Diagram(1250, 470, "dma — 2-channel AXI4 DMA (v2.1)")
    c0 = d.box(40, 90, 200, 80, "channel 0", "SRC · DST · COUNT\nsize, inc / fixed, SEXT", kind="mem", size=12,
               sub_size=10)
    c1 = d.box(40, 195, 200, 80, "channel 1", "SRC · DST · COUNT\nsize, inc / fixed, SEXT", kind="mem", size=12,
               sub_size=10)
    sc = d.box(300, 140, 150, 75, "scheduler", "round-robin\nper block\nn = min(COUNT, 16)", kind="ctl", size=12,
               sub_size=10)
    d.wire([c0.R(130), (270, 130), (270, 165), sc.L(165)], kind="ctl")
    d.wire([c1.R(235), (270, 235), (270, 190), sc.L(190)], kind="ctl")
    fs = d.box(510, 120, 190, 115, "engine FSM", "IDLE → AR → R (INCR burst)\n→ AW → W (INCR burst) → B\n"
               "fixed side: n single beats\nRRESP / BRESP error → ERR", kind="ctl", size=12, sub_size=10)
    d.wire([sc.R(178), fs.L(178)], kind="ctl")
    fa = d.flag(1000, 178, "AXI M2  AR AW B", side="r", color="#0072b2")
    d.wire([fs.R(178), fa.L(178)], kind="bus", arrow="both")
    rb = d.box(510, 290, 190, 70, "read buffer", "16 words", kind="mem", size=12)
    wb = d.box(760, 290, 210, 70, "write-beat datapath", "byte select + zero / sign extend\nfrom the read buffer; WSTRB",
               size=12, sub_size=10)
    d.wire([fs.B(605), rb.T(605)], kind="ctl", label="beat k", lpos=(612, 262, "start"), lsize=9.5)
    fr = d.flag(470, 325, "RDATA", side="l", color="#0072b2")
    d.wire([fr.R(325), rb.L(325)], kind="bus_s")
    d.wire([rb.R(325), wb.L(325)])
    fw = d.flag(1000, 325, "WDATA · WSTRB", side="r", color="#0072b2")
    d.wire([wb.R(325), fw.L(325)], kind="bus_s")
    fi = d.flag(160, 330, "irq: DONE / ERR", side="r", color="#d55e00")
    d.wire([c1.B(140), (140, 330), fi.L(330)], kind="ctl")
    d.note(40, 400, "Destination byte p of a block belongs to element j = (p − DST % 4) / dsz, byte i; it is source byte "
           "ro_j + i if i < ssz, else the extension byte (v2.1: no second buffer, 55 047 µm², was 79 788).", 10.5)
    d.note(40, 425, "Measured: FIR through the 8 KB scratchpad + packed accelerator view 32.5× faster than software; "
           "against a cache-hot CPU memcpy the DMA is not faster, it frees the CPU (WFI: core clocked 251 of 1 354 cycles).",
           10.5)
    d.save(os.path.join(OUT, "dma.svg"))


@fig
def debug():
    """rtl/debug/jtag_dtm.sv + dm.sv: TAP/DTM in the TCK domain, toggle handshake, DM in clk domain."""
    d = Diagram(1250, 480, "Debug — JTAG TAP + DTM and RISC-V Debug Module (0.13.2)")
    d.group(140, 75, 400, 200, "TCK domain")
    d.group(740, 75, 490, 330, "clk domain")
    tap = d.box(170, 105, 150, 90, "TAP controller", "16 states\nIR 5 bit", kind="ctl", size=12, sub_size=10,
                new=True)
    ir = d.box(360, 105, 160, 90, "IR / DR", "IDCODE · DTMCS\nDMI (41 b) · BYPASS", kind="mem", size=12,
               sub_size=10)
    f = d.flag(130, 130, "tck · tms", side="l")
    d.wire([f.R(130), tap.L(130)], kind="pin")
    f = d.flag(130, 225, "tdi", side="l")
    d.wire([f.R(225), (340, 225), (340, 170), ir.L(170)], kind="pin")
    d.wire([tap.R(140), ir.L(140)], kind="ctl")
    f = d.flag(455, 245, "tdo", side="r")
    d.wire([ir.B(440), (440, 245), f.L(245)], kind="pin")
    hs = d.box(570, 110, 140, 80, "CDC handshake", "req_tgl → 2 flops\nack_tgl ← 2 flops", kind="ctl", size=12,
               sub_size=10)
    d.wire([ir.R(150), hs.L(150)], arrow="both", label="DMI", lpos=(545, 141, "middle"), lsize=9.5)
    dm = d.box(770, 105, 210, 150, "Debug Module", "dmcontrol · dmstatus · hartinfo\nabstract command:\naccess register "
               "(GPR, CSR)\nSBA: 8/16/32-bit, auto-increment\nprogbufsize = 0", size=12.5, sub_size=10)
    d.wire([hs.R(150), dm.L(150)], arrow="both")
    rc = d.box(1030, 105, 180, 55, "core run control", "halt · resume · step · ebreak", size=11.5, sub_size=9.5)
    rp = d.box(1030, 190, 180, 55, "core register port", "GPR / CSR read-write", size=11.5, sub_size=9.5)
    d.wire([dm.R(132), rc.L(132)], kind="ctl", arrow="both")
    d.wire([dm.R(217), rp.L(217)], arrow="both")
    f = d.flag(900, 300, "AXI M3 (system bus access)", side="r", color="#0072b2")
    d.wire([dm.B(880), (880, 300), f.L(300)], kind="bus", arrow="both")
    f = d.flag(900, 345, "ndmreset → SoC reset", side="r", color="#d55e00")
    d.wire([dm.B(820), (820, 345), f.L(345)], kind="ctl")
    hb = d.box(140, 320, 250, 60, "host: OpenOCD 0.12 + GDB", "riscv set_mem_access sysbus", kind="ext", size=12,
               sub_size=10)
    d.note(410, 345, "verified in simulation:\nhalt, step, breakpoints,\nregisters, memory, reset", 10)
    d.note(140, 440, "Only one bit crosses each way (toggle handshake); the request fields are stable long before the clk "
           "side samples them.\nThe D-cache is flushed on halt and the I-cache invalidated on resume, so software "
           "breakpoints written over SBA work.", 10)
    del hb
    d.save(os.path.join(OUT, "debug.svg"))


@fig
def clock_gating():
    """rtl/core/clk_gate.sv + core.sv: 86 ICGs (1 core + 31 RF + 32 BTB + 16 BHT + 4 RAS + 1 DIV + 1 CSR)."""
    d = Diagram(1250, 520, "Clock gating — 86 integrated clock gates in the core (v2)")
    d.group(20, 75, 430, 250, "one ICG (clk_gate.sv; Sky130: dlclkp_1)")
    la = d.box(120, 110, 120, 70, "latch", "transparent\nwhile clk low", kind="mem", size=12, sub_size=10)
    an = d.box(300, 125, 80, 60, "AND", size=12)
    fe = d.flag(100, 140, "en", side="l")
    d.wire([fe.R(140), la.L(140)])
    d.wire([la.R(155), an.L(155)], label="en_l", lpos=(270, 146, "middle"), lsize=9.5)
    fc = d.flag(100, 250, "clk", side="l")
    d.wire([fc.R(250), (270, 250), (270, 172), an.L(172)])
    d.wire([(180, 250), la.B(180)], label="clk low", lpos=(187, 215, "start"), lsize=9.5)
    fg = d.flag(405, 155, "gclk", side="r")
    d.wire([an.R(155), fg.L(155)])
    d.note(40, 290, "en may glitch while clk is high: the latch is closed\nthen, so gclk only ever rises with clk.", 10)
    # tree
    fk = d.flag(560, 113, "clk", side="l")
    cg = d.box(590, 83, 190, 60, "core ICG", "en = ¬sleep ∨ irq_wake ∨ rst", kind="ctl", size=12, sub_size=10)
    d.wire([fk.R(113), cg.L(113)])
    groups = [("pipeline, cache interface, counters", "no extra gate · 741 flops · 100 %"),
              ("register file x1–x31", "31 gates · 992 flops · 2.1 %"),
              ("BTB", "32 gates · 1 824 flops · 0.2 %"),
              ("BHT", "16 gates · 512 flops · 1.0 %"),
              ("RAS", "4 gates · 120 flops · 0.1 %"),
              ("divider datapath", "1 gate · 137 flops · ~0 %"),
              ("CSR config", "1 gate · 160 flops · 0 %")]
    XB = 830
    y0 = 90
    gb = []
    for i, (t, s_) in enumerate(groups):
        gb.append(d.box(870, y0 + i * 58, 330, 46, t, s_, kind="mem" if i else "blk", size=11.5, sub_size=10))
    d.wire([cg.R(113), (XB, 113), (XB, gb[-1].cy), gb[-1].L(gb[-1].cy)], label="cclk", lpos=(XB - 7, 160, "end"))
    for b in gb[:-1]:
        d.wire([(XB, b.cy), b.L(b.cy)])
    d.note(560, 190, "cclk stops in WFI sleep:\nmtime advanced 2 963 ticks\nwhile mcycle advanced 6.", 10)
    d.note(1200, 74, "gates · flops · clock duty on CoreMark", 10, anchor="end")
    d.note(20, 495, "Result: core clock-pin energy 39.0 µW/MHz vs 206.9 ungated (−81 %), leaf CLK pins only; "
           "area 210 368 µm² vs 239 176 ungated (−12 %, the enable muxes disappear). FPGA build: -DONION_NO_CG.", 10.5)
    d.save(os.path.join(OUT, "clock_gating.svg"))


@fig
def verification_flow():
    """How every block is checked: Python models first, then cocotb unit tests, then full-SoC tests."""
    d = Diagram(1250, 520, "Verification flow — model first, RTL checked against it")
    d.group(20, 75, 360, 400, "golden models (Python)")
    ms = [("iss.py · rv32.py", "RV32IM + Zicsr + Zba/Zbb ISS, traps"), ("cache_model.py · bpred_model.py", "I$, D$ + AXI log, BHT/BTB/RAS"),
          ("accel_model.py · dma_model.py", "bit-exact MAC, cycles; DMA beats"), ("uart · i2c · pwm · wdt models", "line-level and cycle-exact"),
          ("jtag_model.py", "TAP FSM, pin driver, debugger")]
    mb = [d.box(40, 105 + i * 70, 290, 54, n, s_, kind="mem", size=11.5, sub_size=10) for i, (n, s_) in enumerate(ms)]
    d.group(440, 75, 360, 400, "unit level (cocotb 1.9 + Verilator 5)")
    ut = d.box(460, 105, 320, 120, "22 test files · 44 tests", "random + directed corner cases\nRTL output == model output\n"
               "cycle- or transaction-exact", kind="key", size=12.5, sub_size=10.5)
    cv = d.box(460, 290, 320, 110, "coverage", "line + toggle per file\nexclusions documented\n(91.2 % raw / 99.3 % toggle)",
               size=12.5, sub_size=10.5)
    d.group(860, 75, 370, 400, "system level (Verilator, full SoC)")
    s1 = d.box(880, 105, 330, 75, "riscv-tests 71/71", "WB trace == ISS trace, line by line\n(50 RV32IM + 21 Zba/Zbb)",
               kind="key", size=12.5, sub_size=10.5)
    s2 = d.box(880, 205, 330, 60, "CoreMark · Dhrystone", "CRCs validated, CPI, perf counters", size=12.5, sub_size=10.5)
    s3 = d.box(880, 290, 330, 70, "firmware system tests", "demo, UART boot, v2 peripherals,\nDMA + accelerator, WFI",
               size=12.5, sub_size=10.5)
    s4 = d.box(880, 385, 330, 60, "debug: OpenOCD + GDB", "over the JTAG pins of the model", size=12.5, sub_size=10.5)
    d.wire([mb[4].R(mb[4].cy), (400, mb[4].cy), (400, 165), ut.L(165)], label="reference\nvalues",
           lpos=(393, 245, "end"), lsize=9.5)
    for b in mb[1:4]:
        d.wire([b.R(b.cy), (400, b.cy)], arrow=None)
    d.wire([mb[0].T(200), (200, 62), (1045, 62), s1.T(1045)], label="ISS trace", lpos=(620, 53, "middle"))
    d.wire([ut.B(620), cv.T(620)])
    d.wire([s3.L(325), cv.R(325)], label="SoC coverage", lpos=(830, 316, "middle"), lsize=9.5)
    d.note(20, 498, "scripts/coverage_report.py merges every .dat into build/coverage.md; "
           "scripts/run_isa_tests.py and run_system_tests.py run the system level.", 10.5)
    d.save(os.path.join(OUT, "verification_flow.svg"))


# =============================================================================================
@fig
def fsm_all():
    """Every state machine in the SoC, one box each, with the handshakes that connect them."""
    d = Diagram(1510, 730, "All state machines and how they interact (v2)",
                "each box is one FSM (its own figure has the full transition conditions); lines are the handshakes between them")
    d.group(30, 85, 320, 480, "core")
    tr = d.box(45, 115, 290, 70, "trap state (csr.sv)", "RUN ⇄ HANDLER\ntrap: pc ← mtvec · MRET: pc ← mepc",
               mono_sub=True, size=12, sub_size=9.5)
    pc = d.box(45, 250, 290, 170, "pipeline control (core.sv)", "stall / flush priority:\nD$ miss\n> FENCE.I redirect\n"
               "> EX redirect\n> divider busy\n> load-use\n> I$ miss", kind="ctl", mono_sub=True, size=12, sub_size=9.5)
    dv = d.box(45, 470, 290, 70, "divider (mdu.sv)", "IDLE → DIV ×32 → DONE", mono_sub=True, size=12, sub_size=9.5)
    ic = d.box(420, 100, 300, 70, "icache", "IDLE → AR (WRAP) → R ×4 → REREAD", mono_sub=True, size=12, sub_size=9.5)
    dc = d.box(420, 225, 300, 105, "dcache", "IDLE → WB_RD → WB_SEND → WB_RESP\n→ FILL_AR → FILL_R → REREAD\n"
               "UNC_SEND → UNC_R / UNC_B\nFL_RD ⇄ FL_CHK (dirty lines)", mono_sub=True, size=12, sub_size=9.5)
    dm = d.box(420, 400, 300, 70, "dma", "IDLE → AR → R → AW + W → B", mono_sub=True, size=12, sub_size=9.5, new=True)
    db = d.box(420, 540, 300, 70, "debug: TAP + DM", "TAP 16 states (TCK) → DMI → DM", mono_sub=True, size=12,
               sub_size=9.5, new=True)
    xb = d.box(790, 100, 170, 510, "axil_xbar", "IDLE (grant)\n→ BUSY rd\n→ IDLE on RLAST\n\nIDLE (grant)\n→ BUSY wr\n"
               "→ IDLE on B", kind="bus", mono_sub=True, size=12.5, sub_size=9.5)
    br = d.box(1010, 200, 170, 220, "axil_reg_bridge ×14", "IDLE\n→ R (beats)\n→ IDLE\n\nIDLE\n→ W (beats) → B\n→ IDLE",
               kind="bus", mono_sub=True, size=12, sub_size=9.5)
    ps = [("uart rx", "IDLE → START → DATA → STOP"), ("uart tx", "IDLE → SHIFT ×10"), ("spi", "IDLE → ACTIVE (16 edges)"),
          ("i2c", "IDLE → START → BIT ×9 → STOP"), ("mac_accel", "IDLE → ISSUE → DRAIN → DONE")]
    pb = [d.box(1240, 100 + i * 75, 230, 55, t, s_, mono_sub=True, size=11.5, sub_size=9, new=(t == "i2c"))
          for i, (t, s_) in enumerate(ps)]
    it = d.box(1240, 560, 230, 55, "intc", "pending → enable → OR / encoder", size=11.5, sub_size=9.5, mono_sub=True)
    # core-side handshakes
    d.wire([ic.L(135), (395, 135), (395, 265), pc.R(265)], kind="ctl", label="miss → bubble", lpos=(388, 205, "end"),
           lsize=9)
    d.wire([dc.L(290), pc.R(290)], kind="ctl", label="stall", lpos=(377, 281, "middle"), lsize=9)
    d.wire([pc.R(315), dc.L(315)], kind="ctl", label="FENCE.I", lpos=(377, 326, "middle"), lsize=9)
    d.wire([db.L(575), (380, 575), (380, 400), pc.R(400)], kind="ctl", label="haltreq", lpos=(373, 500, "end"),
           lsize=9)
    d.wire([dv.T(190), pc.B(190)], kind="ctl", label="busy", lpos=(197, 445, "start"), lsize=9)
    # masters to the xbar
    for b, lb in [(ic, "AR (M1)"), (dc, "M0"), (dm, "M2"), (db, "SBA (M3)")]:
        d.wire([b.R(b.cy), xb.L(b.cy)], kind="bus", label=lb, lsize=9.5)
    d.wire([xb.R(260), br.L(260)], kind="bus_s", label="AR → R", lsize=9.5)
    d.wire([xb.R(360), br.L(360)], kind="bus_s", label="AW+W → B", lsize=9.5)
    # bridge to the peripherals (one reg_req per access)
    XC = 1210
    d.wire([br.R(310), (XC, 310)], arrow=None)
    d.wire([(XC, pb[0].cy), (XC, pb[-1].cy)], arrow=None)
    for b in pb:
        d.wire([(XC, b.cy), b.L(b.cy)])
    d.text(1195, 445, "reg_req", 9, anchor="end", mono=True)
    # interrupts
    XI = 1488
    d.wire([pb[0].R(pb[0].cy), (XI, pb[0].cy), (XI, it.cy), it.R(it.cy)], kind="ctl", label="irq",
           lpos=(XI - 4, 545, "end"), lsize=9)
    for b in pb[2:]:
        d.wire([b.R(b.cy), (XI, b.cy)], kind="ctl", arrow=None)
    d.wire([it.B(1355), (1355, 690), (18, 690), (18, 150), tr.L(150)], kind="ctl", label="meip", lpos=(700, 681, "middle"))
    d.legend(420, 652, [("bus", "AXI master port"), ("bus_s", "slave side"), ("data", "register strobe"),
                        ("ctl", "stall / interrupt / control"), ("v2", "new in v2")])
    d.save(os.path.join(OUT, "fsm_all.svg"))


# =============================================================================================
def _soc_live(v):
    """The whole chip in one figure, for the board's live view: the core pipeline (core.sv) with its
    caches, the crossbar, the slave bridges and every slave, with each state machine's states written
    inside its block (mono text). Same facts as soc_top, core_pipeline and fsm_all; v=1 draws v1.0."""
    v2 = v == 2
    W, H = 1800, 1335
    d = Diagram(W, H, f"OnionSoC {'v2' if v2 else 'v1.0'} — the whole chip in one figure",
                "core pipeline, caches, crossbar and every slave; the state names written in a block are that block's "
                "state machine, named as in the RTL")
    d.chip(14, 66, 1772, 1215, "")
    d.text(1774, 1268, "soc_top", 12, anchor="end", weight=700, color=MUTED, halo=False, owner="grp")
    d.group(24, 84, 1466, 760, "core" + (" (RV32IM + Zba/Zbb)" if v2 else " (RV32IM)"), pos="tr")

    # ---- control lanes along the top (outermost = highest)
    Y_IDR, Y_MEMR, Y_EXR, Y_FM, Y_FW, Y_IRQ = 100, 118, 136, 154, 172, 190
    T, RH = 206, 484
    RB = T + RH
    dq, eq, mq, wq = (d.regbar(x, T, RH, n) for x, n in [(310, "d_q"), (575, "e_q"), (945, "m_q"), (1215, "w_q")])

    # ---- IF
    nm = d.mux(70, T + 10, 160, w=18)
    pc = d.box(105, T + 65, 60, 50, "PC", kind="mem", size=12.5)
    d.wire([nm.R(T + 90), pc.L(T + 90)])
    d.wire([pc.R(T + 90), dq.L(T + 90)], label="pc", lpos=(285, T + 81, "middle"))
    bp = d.box(110, T + 230, 170, 95, "BHT + BTB" + (" + RAS" if v2 else ""),
               "256 × 2 b · 32 entries" + (" · 4" if v2 else "") + "\nlookup in IF, update in EX", size=12, sub_size=10)
    d.wire([(200, T + 90), bp.T(200)])
    p4 = d.op(240, T + 160, 12, "+4")
    d.wire([(240, T + 90), p4.T(240)])
    d.wire([p4.B(240), (240, T + 195), (36, T + 195), (36, T + 150), nm.L(T + 150)], label="pc + 4",
           lpos=(150, T + 204, "middle"), lsize=9.5)
    d.wire([bp.L(T + 285), (26, T + 285), (26, T + 100), nm.L(T + 100)], label="pred.\ntarget",
           lpos=(62, T + 306, "middle"), lsize=9.5)
    ic = d.box(80, T + 360, 200, 114, "I-cache", "4 KB, direct-mapped, 16 B lines\n" + (
        "IDLE → AR (WRAP)\n→ R ×4 → REREAD" if v2 else "IDLE → AR → R\n(4 single beats) → REREAD"),
        kind="mem", size=12, sub_size=9.5, mono_sub=False)
    d.wire([(96, T + 90), ic.T(96)], label="addr_next", lpos=(101, T + 342, "start"), lsize=9.5)
    d.wire([ic.R(T + 412), dq.L(T + 412)], label="instr", lpos=(295, T + 403, "middle"), lsize=9.5)

    # ---- ID
    if v2:
        idr = d.box(345, T + 10, 195, 48, "ID redirect", "JAL: pc + imm · return: RAS top", new=True, size=12,
                    sub_size=10)
        d.wire([dq.R(T + 34), idr.L(T + 34)])
    dec = d.box(345, T + 80, 195, 70, "decoder", ("RV32IM + Zba/Zbb" if v2 else "RV32IM") + "\ncontrol bundle, immediates",
                size=12, sub_size=10)
    rf = d.box(345, T + 270, 195, 140, "register file", "32 × 32, 2 read, 1 write\nWB → ID bypass" +
               ("\n31 clock-gated words\ndebug register port" if v2 else ""), kind="mem", size=12, sub_size=10)
    d.wire([dq.R(T + 115), dec.L(T + 115)])
    d.wire([dec.B(440), rf.T(440)], label="rs1, rs2", lpos=(447, T + 210, "start"), lsize=9.5, bits=10, bpos=0.8)
    d.wire([dec.R(T + 115), eq.L(T + 115)], label="ctrl", lpos=(557, T + 106, "middle"), lsize=9.5)
    d.wire([rf.R(T + 319), eq.L(T + 319)], label="rs1v", lpos=(557, T + 310, "middle"), lsize=9.5)
    d.wire([rf.R(T + 386), eq.L(T + 386)], label="rs2v", lpos=(557, T + 377, "middle"), lsize=9.5)

    # ---- EX
    ma = d.mux(618, T + 290, 54, w=16)
    mb = d.mux(618, T + 357, 54, w=16)
    d.wire([eq.R(T + 319), ma.L(T + 319)])
    d.wire([eq.R(T + 386), mb.L(T + 386)])
    units = [("CSR + trap", "RUN ⇄ HANDLER", False, "ctl"), ("branch unit", "compare · mispredict", False, "ctl"),
             ("ALU", "shared adder, shifter", False, "blk")]
    if v2:
        units += [("BMU (Zba/Zbb)", "sh*add · clz · cpop · rot", True, "blk"),
                  ("multiplier", "33 × 33, product → MEM", True, "blk"), ("divider", "IDLE → DIV ×32 → DONE", False, "blk")]
    else:
        units += [("MDU", "MUL 2 cycles, DIV 34\nIDLE → MUL / DIV → DONE", False, "blk"), ("", None, False, None),
                  ("", None, False, None)]
    units += [("LSU address", "rs1 + imm, misalign check", False, "blk")]
    ub = []
    for i, (t, s_, n, k) in enumerate(units):
        if k is None:
            ub.append(None)
            continue
        hh = 50 if not (not v2 and t == "MDU") else 119
        ub.append(d.box(658, T + 10 + i * 69, 146, hh, t, s_, new=n, size=11.5, sub_size=9.5, kind=k,
                        mono_sub=s_ is not None and ("→" in s_ or "⇄" in s_)))
    csr, br, alu = ub[0], ub[1], ub[2]
    lsu = ub[-1]
    BX = 646
    d.wire([(BX, csr.cy), (BX, lsu.cy)], arrow=None, label="a, b", lpos=(633, T + 22, "middle"), lsize=9.5)
    d.wire([ma.R(T + 317), (BX, T + 317)], arrow=None)
    d.wire([mb.R(T + 384), (BX, T + 384)], arrow=None)
    for u in ub:
        if u is not None:
            d.wire([(BX, u.cy), u.L(u.cy)])
    rm = d.mux(845, T + 124, 270, w=18)
    if v2:
        rq = d.box(835, T + 56, 90, 50, "redir_q", "registered", kind="ctl", size=11.5, sub_size=9.5, new=True,
                   title_mono=True)
        d.wire([csr.R(csr.cy), (880, csr.cy), rq.T(880)], kind="ctl")
        d.wire([br.R(br.cy), rq.L(br.cy)])
        exr_src = [rq.R(T + 74), (935, T + 74)]
        exr_lab = "EX redirect via redir_q: mispredict · trap · MRET (2 bubbles)"
    else:
        d.wire([br.R(br.cy), (900, br.cy), (900, csr.cy), (918, csr.cy)], kind="ctl", arrow=None)
        d.wire([csr.R(csr.cy), (935, csr.cy)], kind="ctl", arrow=None)
        exr_src = [(918, csr.cy), (935, csr.cy)]
        exr_lab = "EX redirect: mispredict · trap · MRET"
    d.wire([(818, csr.cy), (818, T + 139), rm.L(T + 139)])
    srcs = [ub[2], ub[3], ub[4], ub[5]] if v2 else [ub[2], ub[3]]
    for u in srcs:
        d.wire([u.R(u.cy), rm.L(u.cy)])
    d.wire([rm.R(T + 254), mq.L(T + 254)], label="result", lpos=(904, T + 245, "middle"), lsize=9.5)
    d.wire([lsu.R(lsu.cy), mq.L(lsu.cy)], label="addr, wdata", lpos=(874, lsu.cy - 9, "middle"), lsize=9.5)

    # ---- MEM
    mr = d.box(980, T + 10, 205, 48, "MEM redirect", "FENCE.I done → pc + 4", kind="ctl", size=12, sub_size=10)
    rs = d.box(980, T + 219, 205, 70, "result select", "ALU · " + ("BMU · " if v2 else "") + "CSR · pc+4\n" +
               ("MUL low / high word" if v2 else "MDU result"), size=12, sub_size=10)
    la = d.box(980, T + 304, 205, 44, "load align", "LB/LH/LW, sign / zero extend", size=12, sub_size=10)
    dc = d.box(980, T + 364, 205, 118, "D-cache", "4 KB, write-back · hit in 1 cycle\nIDLE → WB_RD → WB_SEND → WB_RESP\n"
               "→ FILL_AR → FILL_R → REREAD\nUNC_SEND → UNC_R / UNC_B\nFL_RD ⇄ FL_CHK (FENCE.I)",
               kind="mem", size=12, sub_size=9, mono_sub=False)
    d.wire([mq.R(T + 34), mr.L(T + 34)])
    d.wire([mq.R(T + 254), rs.L(T + 254)])
    d.wire([mq.R(lsu.cy), dc.L(lsu.cy)])
    d.wire([dc.T(1082), la.B(1082)], label="rdata", lpos=(1089, T + 356, "start"), lsize=9.5)

    # ---- WB
    wm = d.mux(1250, T + 234, 112, w=18)
    d.wire([rs.R(T + 254), wq.L(T + 254)])
    d.wire([la.R(T + 326), wq.L(T + 326)])
    d.wire([wq.R(T + 254), wm.L(T + 254)])
    d.wire([wq.R(T + 326), wm.L(T + 326)])
    rt = d.box(1300, T + 245, 165, 90, "write-back", "rd, wdata → register file\nminstret, retire trace",
               size=12, sub_size=10)
    d.wire([wm.R(T + 290), rt.L(T + 290)])

    # ---- redirects into the next-PC mux (priority MEM > EX > ID > predicted > pc+4)
    if v2:
        d.wire([idr.T(440), (440, Y_IDR), (42, Y_IDR), (42, T + 75), nm.L(T + 75)], kind="ctl",
               label="ID redirect (JAL, return the BTB missed): 1 bubble", lpos=(75, Y_IDR - 9, "start"), lsize=9.5)
    d.wire([mr.T(1082), (1082, Y_MEMR), (52, Y_MEMR), (52, T + 50), nm.L(T + 50)], kind="ctl",
           label="MEM redirect: FENCE.I complete", lpos=(470, Y_MEMR - 9, "start"), lsize=9.5)
    d.wire(exr_src + [(935, Y_EXR), (62, Y_EXR), (62, T + 25), nm.L(T + 25)], kind="ctl",
           label=exr_lab, lpos=(75, Y_EXR - 9, "start"), lsize=9.5)
    # ---- forwarding
    d.wire([(1200, T + 254), (1200, Y_FM), (592, Y_FM), (592, T + 367), mb.L(T + 367)], kind="fwd",
           label="forward from MEM (not loads" + (", not MUL)" if v2 else ")"), lpos=(620, Y_FM - 9, "start"), lsize=9.5)
    d.wire([(592, T + 300), ma.L(T + 300)], kind="fwd")
    d.wire([(1284, T + 290), (1284, Y_FW), (606, Y_FW), (606, T + 401), mb.L(T + 401)], kind="fwd",
           label="forward from WB (any result)", lpos=(620, Y_FW - 9, "start"), lsize=9.5)
    d.wire([(606, T + 334), ma.L(T + 334)], kind="fwd")
    # ---- interrupts into the trap logic (from INTC and the timer, below)
    fi = d.flag(1320, Y_IRQ, "meip · mtip", side="r", color="#d55e00")
    d.wire([fi.L(Y_IRQ), (700, Y_IRQ), csr.T(700)], kind="ctl", label="meip · mtip", lpos=(1100, Y_IRQ - 9, "start"),
           lsize=9.5)
    # ---- register write-back
    Y_RW = RB + 14
    d.wire([rt.B(1382), (1382, Y_RW), (440, Y_RW), rf.B(440)], kind="wb",
           label="register write: rd, wdata", lpos=(760, Y_RW - 9, "middle"), lsize=9.5)

    # ---- hazard / stall control
    st = d.box(330, RB + 30, 570, 54, "hazard · stall · flush control",
               "priority: D$ miss > FENCE.I > EX redirect > divider busy > load-use > I$ miss",
               kind="ctl", size=12, sub_size=9.5, mono_sub=True)
    d.wire([st.L(RB + 44), (315, RB + 44), dq.B(315)], kind="ctl")
    d.wire([st.T(580), eq.B(580)], kind="ctl")
    d.wire([st.R(RB + 50), (1220, RB + 50), wq.B(1220)], kind="ctl")
    d.wire([(950, RB + 50), mq.B(950)], kind="ctl")
    d.wire([ic.B(250), (250, RB + 72), st.L(RB + 72)], kind="ctl", label="I$ miss", lpos=(257, RB + 22, "start"),
           lsize=9.5)
    d.wire([dc.B(1010), (1010, RB + 74), st.R(RB + 74)], kind="ctl", label="D$ miss", lpos=(1003, RB + 30, "end"),
           lsize=9.5)
    for n, x in [("IF", 190), ("ID", 442), ("EX", 731), ("MEM", 1082), ("WB", 1382)]:
        d.text(x, RB + 104, n, 13, weight=700, color=MUTED, halo=False)

    # ---- DMA and debug (v2), right of the core
    XB = 270
    if v2:
        dma = d.box(1522, T + 10, 250, 96, "DMA engine", "2 channels, round-robin per block\nbyte / half / word\n"
                    "IDLE → AR → R → AW + W → B", new=True, size=12, sub_size=9.5)
        dm = d.box(1522, T + 134, 250, 76, "Debug Module", "RISC-V debug 0.13.2\nhalt · resume · register port\n"
                   "system bus access", new=True, size=12, sub_size=9.5)
        dtm = d.box(1522, T + 250, 250, 96, "JTAG TAP + DTM", "IDCODE · DTMCS · DMI\nTAP: 16 states on TCK\n"
                    "TCK → clk handshake", new=True, size=12, sub_size=9.5, valign="top")
        d.wire([dtm.T(1647), dm.B(1647)], arrow="both", label="DMI", lpos=(1654, T + 230, "start"), lsize=9.5)
    # ---- crossbar and the slave bridges
    xb = d.box(XB, 884, 1500, 58, "axil_xbar", ("AXI4 subset · 4 masters × 14 slaves · INCR + WRAP bursts · "
               "round-robin, grant held until RLAST / B · DECERR default slave\n" if v2 else
               "AXI4-Lite · 2 masters × 9 slaves · round-robin · DECERR default slave\n") +
               "reads: IDLE (grant) → BUSY rd · writes: IDLE (grant) → BUSY wr", kind="bus", size=12.5, sub_size=9.5)
    d.wire([ic.B(100), (100, 913), xb.L(913)], kind="bus", label="M1", lpos=(185, 904, "middle"))
    d.wire([dc.B(1170), xb.T(1170)], kind="bus", label="M0", lpos=(1162, 866, "end"))
    if v2:
        d.wire([dma.L(T + 58), (1498, T + 58), xb.T(1498)], kind="bus", label="M2", lpos=(1490, 866, "end"))
        d.wire([dm.L(T + 172), (1510, T + 172), xb.T(1510)], kind="bus", label="M3", lpos=(1518, 866, "start"))
    nb = 14 if v2 else 9
    bg = d.box(XB, 972, 1500, 44, f"axil_reg_bridge ×{nb} (one per slave)",
               "IDLE → R (beats) → IDLE · IDLE → W (beats) → B → IDLE" if v2 else
               "IDLE → R → IDLE · IDLE → B → IDLE", kind="bus", size=11.5, sub_size=9.5, mono_sub=True)
    d.wire([xb.B(560), bg.T(560)], kind="bus_s", label="AR → R", lpos=(568, 957, "start"), lsize=9.5)
    d.wire([xb.B(760), bg.T(760)], kind="bus_s", label="AW+W → B", lpos=(768, 957, "start"), lsize=9.5)

    # ---- slaves: two rows; row 2 is fed through the gaps between row 1
    m = lambda s: s  # noqa: E731
    row1 = [("Timer (CLINT)", "mtime / mtimecmp\n0x2000_2000", "blk", False),
            ("INTC", "pending → enable → OR / encoder\n0x2000_4000", "blk", False)]
    if v2:
        row1 += [("DMA registers", "SRC · DST · COUNT · CTRL\n0x2000_9000", "blk", True)]
    row1 += [("Boot ROM", "4 KB · 0x0000_0000", "mem", False), ("SRAM", "64 KB · 0x1000_0000", "mem", False)]
    if v2:
        row1 += [("Scratchpad", "8 KB, uncached · 0x2001_0000", "mem", True)]
    row1 += [("SIMCTRL", "exit / putc (simulation)\n0x2000_F000", "ext", False)]
    row2 = [("UART", "rx: IDLE → START → DATA → STOP\ntx: IDLE → SHIFT ×10\n0x2000_0000", "blk", False),
            ("GPIO", "32 pins, edge IRQ\n0x2000_1000", "blk", False),
            ("SPI master", "IDLE → ACTIVE (16 edges)\n0x2000_3000", "blk", False)]
    if v2:
        row2 += [("I²C master", "IDLE → START → BIT ×9 → STOP\n0x2000_6000", "blk", True),
                 ("PWM timer", "4 ch, dead time\n0x2000_7000", "blk", True),
                 ("Watchdog", "windowed, lockable\n0x2000_8000", "blk", True)]
    row2 += [("MAC accelerator", "IDLE → ISSUE → DRAIN → DONE\n0x2000_5000", "blk", False)]
    P, BW, R1, R2, RHh = 214, 192, 1052, 1180, 74
    irq_src = {"UART", "GPIO", "SPI master", "I²C master", "PWM timer", "Watchdog", "MAC accelerator", "DMA registers"}
    boxes = {}
    for r, rows in enumerate((row1, row2)):
        for c, (t, s_, k, n) in enumerate(rows):
            x = XB + c * P
            y = R1 if r == 0 else R2
            b = d.box(x, y, BW, RHh, t, s_, kind=k, new=n, size=12, sub_size=9.5)
            boxes[t] = b
            if r == 0:
                d.wire([bg.B(x + 96), b.T(x + 96)])
            else:
                gx = x + BW + 11
                d.wire([bg.B(gx), (gx, 1162), (x + 150, 1162), b.T(x + 150)])
            if t in irq_src:
                yf = 1140 if r == 0 else 1272
                d.wire([b.B(x + 20), (x + 20, yf), (x + 30, yf)], kind="ctl")
                d.flag(x + 30, yf, "irq", side="r", color="#d55e00")
            if t == "Watchdog":
                d.wire([b.B(x + 100), (x + 100, 1272), (x + 110, 1272)], kind="ctl")
                d.flag(x + 110, 1272, "wdt_rst", side="r", color="#d55e00")
    tm, it = boxes["Timer (CLINT)"], boxes["INTC"]
    d.wire([tm.B(tm.x + 20), (tm.x + 20, 1140), (tm.x + 30, 1140)], kind="ctl")
    d.flag(tm.x + 30, 1140, "mtip", side="r", color="#d55e00")
    d.wire([it.B(it.x + 20), (it.x + 20, 1140), (it.x + 30, 1140)], kind="ctl")
    d.flag(it.x + 30, 1140, "meip", side="r", color="#d55e00")
    fq = d.flag(it.x + 160, 1140, "irq[8:1]" if v2 else "irq[4:1]", side="l", color="#d55e00")
    d.wire([fq.R(1140), (it.x + 172, 1140), it.B(it.x + 172)], kind="ctl")

    # ---- reset, bottom left
    d.box(30, 1052, 222, 104, "reset", "2-flop sync of rst_ni\n" + (
        "rst = sync | wdt_rst | ndmreset\nDM, DTM, WDT: power-on only" if v2 else "one reset for every block"),
        size=12, sub_size=9.5)
    d.legend(30, 1306, [("bus", "AXI bus"), ("bus_s", "to bridges"), ("data", "data"), ("ctl", "control, stall, IRQ"),
                        ("fwd", "forwarding"), ("wb", "register write")] + ([("v2", "new in v2")] if v2 else []))
    d.save(os.path.join(OUT, "soc_live.svg" if v2 else "soc_live_v1.svg"))


@fig
def soc_live():
    _soc_live(2)


@fig
def soc_live_v1():
    _soc_live(1)


if __name__ == "__main__":
    names = sys.argv[1:] or list(FIGS)
    for n in names:
        FIGS[n]()
