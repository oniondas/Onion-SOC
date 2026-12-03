#!/usr/bin/env python3
"""Generate the v2.2 block diagrams (SVG) into docs/figures/v2.2/.

    python3 docs/figures/blocks_v22.py            # all v2.2 figures
    python3 docs/figures/blocks_v22.py soc_top    # just one

Same drawing kit and rules as blocks.py (svgdraw.py; linted by check_figures.js). These
figures describe v2.2 alone: blocks that are new or changed in v2.2 carry a "v2.2" tag,
nothing else is tagged. Facts come from the RTL; the file is named in each docstring.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgdraw import Diagram, MUTED, VERM, GREEN  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "v2.2")
FIGS = {}


def fig(fn):
    FIGS[fn.__name__] = fn
    return fn


def save(d, name):
    os.makedirs(OUT, exist_ok=True)
    d.save(os.path.join(OUT, name + ".svg"))


# =============================================================================================
@fig
def soc_top():
    """rtl/top/soc_top.sv (v2.2): 4 AXI masters, 16 slaves, CLIC + PMU, three kinds of clock domain."""
    d = Diagram(1500, 1290, "OnionSoC v2.2 — top level",
                "rtl/top/soc_top.sv · one clock source, gated into domains: always-on (aclk), stop domain (sclk), "
                "per-block clocks (CLKEN)")
    d.chip(150, 70, 1150, 1170, "")
    d.text(1288, 1227, "soc_top", 12, anchor="end", weight=700, color=MUTED, halo=False, owner="grp")

    # ---- CPU subsystem (stop domain)
    d.group(165, 141, 470, 444, "CPU subsystem · stop domain (sclk)", pos="br")
    core = d.box(185, 160, 205, 390, "core", kind="key", size=15, sub_size=10.5, new="v2.2", sub=(
        "RV32IM + Zba/Zbb\n+ packed SIMD (37 instr.,\nP draft 020)\n5-stage, in order\n\n"
        "M + U mode, 8-entry PMP\nCLIC trap entry,\nhardware vectoring\n\n"
        "BHT · BTB · RAS\nsplit MUL, late branches\nWFI, sleep-on-exit\ndebug halt + register port"))
    ic = d.box(470, 170, 150, 120, "I-cache", "4 KB, direct-mapped\n16 B lines\nWRAP refill,\ncritical word first",
               kind="mem")
    dc = d.box(470, 365, 150, 130, "D-cache", "4 KB, direct-mapped\n16 B lines\nwrite-back,\nwrite-allocate,\nINCR bursts",
               kind="mem")
    d.wire([core.R(200), ic.L(200)], label="pc", bits=32, bpos=0.5)
    d.wire([ic.L(260), core.R(260)], label="instr", bits=32, bpos=0.5)
    d.wire([core.R(395), dc.L(395)], label="addr, wdata", lsize=9.5, bits=32, bpos=0.5)
    d.wire([dc.L(440), core.R(440)], label="rdata", bits=32, bpos=0.5)
    d.wire([dc.L(480), core.R(480)], kind="ctl", label="stall")
    fpm = d.flag(405, 530, "sleep · wake ⇄ PMU", side="r", color=VERM)
    d.wire([core.R(530), fpm.L(530)], kind="ctl", arrow="both")

    # ---- interconnect
    xb = d.box(700, 140, 110, 970, "axil_xbar", kind="bus", size=13.5, sub_size=10.5, sub=(
        "AXI4 subset\n4 M × 16 S\n\nINCR + WRAP\nbursts\n\nround-robin,\nregistered grant\nheld until\nRLAST / B\n\n"
        "DECERR\ndefault slave"))
    d.wire([ic.R(230), xb.L(230)], kind="bus", label="M1")
    d.label(660, 243, "AR, R", 9, anchor="middle", color=MUTED)
    d.wire([dc.R(430), xb.L(430)], kind="bus", label="M0")
    d.label(660, 443, "AW W B AR R", 9, anchor="middle", color=MUTED)

    # ---- slaves in three clock groups: (title, sub, kind, new)
    groups = [
        ("always-on · aclk", [
            ("Timer (CLINT)", "mtime / mtimecmp · 0x2000_2000", "blk", False),
            ("CLIC", "32 irqs, 8 levels, hw vectors · 0x2002_0000", "key", "v2.2"),
            ("INTC", "8 level sources → MEI · 0x2000_4000", "blk", False),
            ("PMU", "sleep / stop, CLKEN, counters · 0x2000_A000", "key", "v2.2"),
            ("Watchdog", "windowed, lockable · 0x2000_8000", "blk", False),
            ("SIMCTRL", "exit / putc, simulation only · 0x2000_F000", "ext", False)]),
        ("gated per block · CLKEN[i] ∧ ¬stop", [
            ("UART", "8N1, 16 B FIFOs · 0x2000_0000", "blk", False),
            ("GPIO", "32 pins, edge IRQ · 0x2000_1000", "blk", False),
            ("SPI master", "modes 0–3 · 0x2000_3000", "blk", False),
            ("I²C master", "open drain, clock stretching · 0x2000_6000", "blk", False),
            ("PWM timer", "4 ch, dead time · 0x2000_7000", "blk", False),
            ("MAC accelerator", "4 lanes, Q1.15 · 0x2000_5000", "blk", False),
            ("DMA registers", "2 channels · 0x2000_9000", "blk", False)]),
        ("stop domain · sclk", [
            ("Boot ROM", "4 KB · 0x0000_0000", "mem", False),
            ("SRAM", "64 KB · 0x1000_0000", "mem", False),
            ("Scratchpad", "8 KB, uncached · 0x2001_0000", "mem", False)]),
    ]
    pitch, bh = 56, 42
    y = 160
    sl = {}
    for gname, rows in groups:
        gy = y - 26
        for t, s, k, n in rows:
            cy = y + bh / 2
            br = d.box(840, cy - 12, 30, 24, "", kind="bus")
            d.wire([xb.R(cy), br.L(cy)], kind="bus_s")
            b = d.box(900, y, 230, bh, t, s, kind=k, new=n, size=12, sub_size=10)
            d.wire([br.R(cy), b.L(cy)], arrow="end")
            sl[t] = b
            y += pitch
        d.group(885, gy, 262, y - gy - 6, gname, pos="tr")
        y += 30
    d.text(855, 131, "bridge ×16", 10, color=MUTED, halo=False)
    timer, clic, intc, pmu, wdt, sim = (sl[k] for k in ("Timer (CLINT)", "CLIC", "INTC", "PMU", "Watchdog",
                                                        "SIMCTRL"))
    uart, gpio, spi, i2c, pwm, acc, dmar = (sl[k] for k in ("UART", "GPIO", "SPI master", "I²C master", "PWM timer",
                                                            "MAC accelerator", "DMA registers"))

    # interrupt sources: one collector into the INTC (MEI) and the CLIC (ids 16–23)
    XC = 1162
    d.wire([dmar.R(dmar.y + 12), (XC, dmar.y + 12), (XC, clic.y + 30), clic.R(clic.y + 30)], kind="ctl",
           label="irq[23:16]", lpos=(XC + 7, wdt.b + 18, "start"))
    d.wire([(XC, intc.y + 30), intc.R(intc.y + 30)], kind="ctl")
    for s_ in (uart, gpio, spi, i2c, pwm, acc, wdt):
        d.wire([s_.R(s_.y + 12), (XC, s_.y + 12)], kind="ctl", arrow=None)

    # pins
    PX = 1300
    for b, name, arr in [(uart, "uart_rx_i · uart_tx_o", "both"), (gpio, "gpio_i/o/oe[31:0]", "both"),
                         (spi, "spi_sck · mosi · miso · cs_n", "both"), (i2c, "i2c_scl · i2c_sda", "both"),
                         (pwm, "pwm_o[3:0] · pwm_n_o[3:0]", "end"), (sim, "sim_exit_* (testbench)", "end")]:
        yy = b.y + 30
        p = d.pin(PX, yy, name)
        d.wire([b.R(yy), p.L(yy)], kind="pin", arrow=arr)
    f = d.flag(1180, wdt.y + 30, "wdt_rst", side="r", color=VERM)
    d.wire([wdt.R(wdt.y + 30), f.L(wdt.y + 30)], kind="ctl")
    # PMU: requests in, stop and clock enables out
    fpi = d.flag(1180, pmu.y + 12, "sleep · wake · dma_busy · dbg", side="r", color=VERM)
    d.wire([fpi.L(pmu.y + 12), pmu.R(pmu.y + 12)], kind="ctl")
    fpo = d.flag(1180, pmu.y + 30, "stop · clken[6:0]", side="r", color=VERM)
    d.wire([pmu.R(pmu.y + 30), fpo.L(pmu.y + 30)], kind="ctl")

    # interrupts and time to the core, along the top
    d.wire([clic.R(clic.y + 12), (1250, clic.y + 12), (1250, 84), (215, 84), core.T(215)], kind="ctl",
           arrow="both", label="CLIC: irq id · level · shv  /  ack", lpos=(545, 92, "middle"))
    d.wire([intc.R(intc.y + 12), (1232, intc.y + 12), (1232, 100), (285, 100), core.T(285)], kind="ctl",
           label="meip (INTC; also CLIC id 11)", lpos=(545, 111, "middle"))
    d.wire([timer.R(timer.cy), (1205, timer.cy), (1205, 122), (355, 122), core.T(355)], kind="ctl",
           label="mtip · msip · mtime (timer; also CLIC 7, 3)", lpos=(545, 130, "middle"))

    # ---- debug
    dm = d.box(185, 620, 205, 72, "Debug Module", "RISC-V debug 0.13.2\nabstract regs + bus access")
    dtm = d.box(185, 732, 205, 72, "JTAG TAP + DTM", "IDCODE · DTMCS · DMI\nTCK → aclk handshake")
    d.wire([dm.T(285), core.B(285)], kind="ctl", arrow="both", label="halt · resume\nregister port",
           lpos=(293, 600, "start"), lsize=9.5)
    d.wire([dtm.T(285), dm.B(285)], arrow="both", label="DMI", lpos=(293, 712, "start"), bits=41, bpos=0.3)
    jp = d.pin(150, 768, "jtag_tck/tms/tdi/tdo", side="l")
    d.wire([jp.R(768), dtm.L(768)], kind="pin", arrow="both")
    d.wire([dm.R(670), xb.L(670)], kind="bus", label="M3  system bus access")
    fn = d.flag(405, 638, "ndmreset", side="r", color=VERM)
    d.wire([dm.R(638), fn.L(638)], kind="ctl")

    # ---- DMA engine (its registers are a slave on the right)
    dma = d.box(450, 725, 170, 100, "DMA engine", "2 channels, round-robin\nper block (≤ 16 beats)\n"
                "byte/half/word, sign-ext\nbusy holds off stop")
    d.wire([dma.R(770), xb.L(770)], kind="bus", label="M2  bursts")
    fdb = d.flag(490, 860, "dma_busy → PMU", side="r", color=VERM)
    d.wire([dma.B(470), (470, 860), fdb.L(860)], kind="ctl")

    # ---- reset
    rs = d.box(185, 850, 205, 90, "reset", "2-flop sync of rst_ni (aclk)\nrst = sync | wdt_rst | ndmreset\n"
               "DM, DTM, WDT: power-on only", size=12.5, sub_size=10)
    rp = d.pin(150, 895, "rst_ni", side="l")
    d.wire([rp.R(895), rs.L(895)], kind="pin")
    f1 = d.flag(405, 880, "wdt_rst", side="r", color=VERM)
    d.wire([f1.L(880), rs.R(880)], kind="ctl")
    f2 = d.flag(405, 910, "ndmreset", side="r", color=VERM)
    d.wire([f2.L(910), rs.R(910)], kind="ctl")

    # ---- clocks
    ck = d.box(185, 990, 205, 150, "clock gates", "one gate per domain, all fed\nby the same root:\n"
               "aclk: always enabled\nsclk: ¬stop ∨ rst\n7 block clocks:\nCLKEN[i] ∧ ¬stop (DMA: ∨ busy)",
               kind="ctl", new="v2.2", size=12.5, sub_size=10)
    pc1 = d.pin(150, 1035, "clk", side="l")
    d.wire([pc1.R(1035), ck.L(1035)], kind="pin")
    pc2 = d.pin(150, 1095, "clk_root (FPGA: PLL)", side="l")
    d.wire([pc2.R(1095), ck.L(1095)], kind="pin")
    fs = d.flag(405, 1010, "stop · clken[6:0]", side="r", color=VERM)
    d.wire([fs.L(1010), ck.R(1010)], kind="ctl")
    for yy, nm in [(1050, "aclk → always-on"), (1080, "sclk → stop domain"), (1110, "7 block clocks")]:
        fo = d.flag(405, yy, nm, side="r")
        d.wire([ck.R(yy), fo.L(yy)])
    d.note(170, 1170, "FPGA: each gate is a BUFGCE on the PLL output (10 global buffers in all); ASIC: Sky130 ICG cells.", 10.5)
    d.note(170, 1195, "Register strobes from a frozen bridge into an always-on block are masked with ¬stop, "
           "so a UART read cannot repeat during stop. PMU pins awake_o / stop_o drive board LEDs.", 10.5)

    d.legend(160, 1262, [("bus", "AXI4 bus (M0–M3)"), ("bus_s", "to slave bridges"), ("data", "data / clocks"),
                         ("ctl", "interrupt, stall, reset, power"), ("pin", "chip pins"), ("v2.2", "new or changed in v2.2")])
    save(d, "soc_top")


# =============================================================================================
@fig
def pmp():
    """rtl/core/pmp.sv, csr.sv, core.sv (v2.2): U-mode, 8-entry PMP; fetch checked in IF,
    loads/stores checked in EX and trapped in MEM (m_q.pmp_bad / m_q.ls_mis)."""
    d = Diagram(1300, 700, "PMP + U-mode — protection checks at fetch (IF) and load/store (EX, trapped in MEM)")
    d.group(20, 75, 280, 430, "csr.sv")
    d.group(330, 75, 950, 150, "IF")
    d.group(330, 250, 480, 255, "EX")
    d.group(840, 250, 440, 255, "MEM")
    pv = d.box(40, 105, 240, 150, "privilege", "priv_q ∈ {M, U}\nmstatus: MPP, MPRV, TW\nmcounteren: CY TM IR\n"
               "trap → M · MRET → MPP\ndpriv = MPRV ? MPP : priv", kind="ctl", new="v2.2", size=12.5, sub_size=10)
    pr = d.box(40, 290, 240, 170, "pmpcfg0–1 · pmpaddr0–7", "per entry: L · A · X W R\nA: OFF, TOR, NA4, NAPOT\n"
               "locked: writes ignored,\nlocked TOR also locks\npmpaddr[i−1]\nG = 0 (4-byte granules)",
               kind="mem", new="v2.2", size=12, sub_size=10)
    # IF
    fpc = d.flag(375, 140, "pc_f", side="l")
    pif = d.box(395, 110, 220, 90, "u_pmp_if", "X permission at priv\n8 entries, same matcher", kind="key",
                size=12.5, sub_size=10)
    d.wire([fpc.R(140), pif.L(140)])
    d.wire([pv.R(175), pif.L(175)], kind="ctl", label="priv · cfg", lpos=(337, 167, "start"), lsize=9.5)
    ft = d.box(680, 110, 230, 90, "fault tag", "denied fetch → NOP\nmarked fault (as uncacheable\nfetch)",
               size=12.5, sub_size=10)
    d.wire([pif.R(155), ft.L(155)], kind="ctl", label="deny", lpos=(648, 146, "middle"))
    fex = d.flag(950, 155, "EX: cause 1, mtval = pc", side="r", color=VERM)
    d.wire([ft.R(155), fex.L(155)], kind="ctl")
    # EX
    fa = d.flag(375, 290, "fwd_a", side="l")
    fi = d.flag(375, 320, "imm", side="l")
    ad = d.box(395, 275, 70, 60, "+", size=15)
    d.wire([fa.R(290), ad.L(290)])
    d.wire([fi.R(320), ad.L(320)])
    pd = d.box(590, 270, 200, 135, "u_pmp_d", "8 entries in parallel\nTOR · NA4 · NAPOT\nlowest match wins\n"
               "R / W at dpriv\nno match: M ok, U denied", kind="key", new="v2.2", size=12.5, sub_size=10)
    d.wire([ad.R(305), pd.L(305)], label="ls_addr", lpos=(520, 296, "middle"), bits=32, bpos=0.75)
    d.wire([pr.R(375), pd.L(375)], kind="ctl", label="cfg · dpriv", lpos=(470, 367, "start"), lsize=9.5)
    mi = d.box(590, 425, 200, 60, "misaligned?", "size vs ls_addr[1:0]", size=12.5, sub_size=10)
    d.wire([(545, 305), (545, 455), mi.L(455)])
    mq = d.regbar(815, 265, 230, "m_q")
    d.wire([pd.R(337), mq.L(337)], kind="ctl")
    d.wire([mi.R(455), mq.L(455)], kind="ctl")
    # MEM
    mt = d.box(880, 290, 220, 190, "trap from MEM", "pmp_bad | ls_mis:\n· D-cache request blocked\n"
               "· redirect to tvec_exc\n· WB killed, minstret − 1\n· mcause: misaligned (4/6)\n  beats access (5/7)\n"
               "· mtval = address", kind="ctl", new="v2.2", size=12.5, sub_size=10)
    d.wire([mq.R(337), mt.L(337)], kind="ctl", label="pmp_bad", lpos=(855, 328, "middle"), lsize=9.5)
    d.wire([mq.R(455), mt.L(455)], kind="ctl", label="ls_mis", lpos=(855, 446, "middle"), lsize=9.5)
    for yy, nm in [(320, "dc_req = 0"), (370, "redirect"), (420, "trap CSRs")]:
        fo = d.flag(1130, yy, nm, side="r", color=VERM)
        d.wire([mt.R(yy), fo.L(yy)], kind="ctl")

    d.note(30, 540, "Matching, word address w = addr[31:2], y = pmpaddr[i]:  TOR  pmpaddr[i−1] ≤ w < y   ·   "
           "NA4  w = y   ·   NAPOT  ((w ⊕ y) ∧ ¬m) = 0, m = prefix-AND of y (k trailing ones + 1)", 11)
    d.note(30, 565, "m depends only on pmpaddr flops, so it is ready before the address. Every checked access is "
           "aligned and ≤ 4 bytes, so it lies in one granule: no partial matches.", 11)
    d.note(30, 600, "Why the trap waits for MEM: the first build raised it in EX, behind the address adder, and "
           "the decision fanned out to the redirect, the CSR updates and the flushes.", 11)
    d.note(30, 625, "Artix-7: 55.5 MHz that way. Registered (PMP and misalignment): 71.4 MHz. Cost: a denied or "
           "misaligned access traps one cycle later; nothing else changes.", 11)
    d.legend(30, 672, [("data", "address / data"), ("ctl", "privilege, permission, trap"), ("v2.2", "new in v2.2")])
    save(d, "pmp")

# =============================================================================================
@fig
def clic():
    """rtl/periph/clic.sv, csr.sv, core.sv (v2.2): 32 interrupts, registered max tree, level
    compare in the core, hardware vectoring through mtvt, mnxti tail chaining."""
    d = Diagram(1400, 820, "CLIC — per-interrupt level and priority, registered arbitration, hardware vectoring")
    d.group(20, 75, 1360, 320, "clic.sv · always-on domain (aclk)")
    d.group(20, 425, 1360, 255, "csr.sv · core.sv")
    # per interrupt
    fs = d.flag(112, 150, "src[i]", side="l")
    pe = d.box(130, 110, 200, 105, "pending  ip[i]", "level: ip = src ⊕ neg\nedge: set on src edge (src_q)\n"
               "clear: ack with id = i\nor a software write", size=12.5, sub_size=10)
    d.wire([fs.R(150), pe.L(150)])
    rg = d.box(130, 255, 200, 115, "clicint[i]", "ie · shv · edge · neg\nctl[2:0]: 8 level/prio steps\n"
               "(other 5 bits read 1)", kind="mem", new="v2.2", size=12.5, sub_size=10)
    fr = d.flag(112, 340, "reg bus", side="l")
    d.wire([fr.R(340), rg.L(340)], kind="bus")
    d.wire([(230, 255), (230, 215)], kind="ctl", label="edge · neg", lpos=(238, 238, "start"), lsize=9.5)
    ky = d.box(395, 165, 150, 90, "key[i]", "{ip ∧ ie, ctl, i}\n9 bits", size=12.5, sub_size=10)
    d.wire([pe.R(165), (360, 165), (360, 190), ky.L(190)], label="ip", lpos=(335, 158, "start"), lsize=9.5)
    d.wire([rg.R(300), (375, 300), (375, 230), ky.L(230)], kind="ctl", label="ie · ctl",
           lpos=(383, 275, "start"), lsize=9.5)
    d.note(135, 386, "× 32 (ids 3/7/11 classic, 16–23 peripherals, the rest software)", 10)
    tr = d.box(595, 140, 215, 140, "max tree", "32 leaves, 5 levels of\n9-bit compare + mux\n"
               "level, then priority, then id\n(mnlbits does not enter)", kind="key", new="v2.2",
               size=12.5, sub_size=10)
    d.wire([ky.R(210), tr.L(210)], bits="32×9", bpos=0.5)
    wq = d.regbar(835, 125, 245, "win_q")
    d.wire([tr.R(210), wq.L(210)])
    lv = d.box(890, 175, 250, 95, "level", "ctl8 = {ctl, 11111}\nlmask = ~(FF >> mnlbits)\n"
               "level = (ctl8 ∧ lmask) ∨ ¬lmask", size=12.5, sub_size=10, mono_sub=True)
    d.wire([wq.R(222), lv.L(222)], label="ctl", lpos=(862, 214, "middle"), lsize=9.5)
    am = d.box(890, 290, 250, 75, "ack mask", "ack_q: the cycle after an ack\nirq_valid = win_v ∧ ¬ack_q",
               size=12.5, sub_size=10)
    d.wire([wq.R(320), am.L(320)], label="win_v", lpos=(865, 312, "middle"), lsize=9.5)
    for yy, nm, src in [(140, "irq_id · irq_shv", wq), (222, "irq_level", lv), (315, "irq_valid", am)]:
        f = d.flag(1215, yy, nm, side="r", color=VERM)
        d.wire([src.R(yy), f.L(yy)], kind="ctl")
    fa = d.flag(1330, 350, "ack · ack_id", side="l", color=VERM)
    d.wire([fa.L(350), am.R(350)], kind="ctl")
    # core side
    fi = d.flag(112, 520, "irq_*", side="l", color=VERM)
    tk = d.box(130, 465, 270, 115, "take?", "level > max(mil, mintthresh)\n∧ (MIE ∨ priv = U)\n"
               "→ mpil ← mil, mil ← level", kind="ctl", new="v2.2", size=12.5, sub_size=10)
    d.wire([fi.R(520), tk.L(520)], kind="ctl")
    ce = d.box(480, 455, 260, 70, "common entry · shv = 0", "pc ← mtvec & ~0x3F\nhandler start: 10 cycles",
               size=12.5, sub_size=10)
    hv = d.box(480, 545, 260, 110, "hardware vectored · shv = 1", "pc ← mtvt + 4·id (table word)\n"
               "word → vf_tgt_q (registered)\npc ← handler: 12 cycles\nfault: mcause.minhv = 1",
               kind="key", new="v2.2", size=12.5, sub_size=10)
    d.wire([tk.R(490), ce.L(490)], kind="ctl")
    d.wire([tk.R(560), (440, 560), (440, 600), hv.L(600)], kind="ctl")
    mx = d.box(810, 455, 330, 130, "mnxti · tail chaining", "csrrsi a0, mnxti, 8 inside a handler:\n"
               "winner not vectored ∧ level > max(mpil, thresh)\n→ a0 = mtvt + 4·id, mil ← level, ack\n"
               "nothing to claim → a0 = 0", kind="ctl", new="v2.2", size=12.5, sub_size=10)
    mr = d.box(810, 600, 330, 55, "MRET", "mil ← mpil · minhv = 1: refetch the table entry", size=12.5,
               sub_size=10)
    fh = d.flag(755, 600, "ack", side="r", color=VERM)
    d.wire([hv.R(600), fh.L(600)], kind="ctl")
    fo = d.flag(1215, 520, "ack (claim)", side="r", color=VERM)
    d.wire([mx.R(520), fo.L(520)], kind="ctl")

    d.note(30, 712, "Arbitration key {ip ∧ ie, ctl[2:0], id}: ctl compared as one number orders by level first "
           "(its top mnlbits bits), priority second, id last.", 11)
    d.note(30, 737, "The winner is registered (win_q), so the 5-level tree never shares a path with the core. "
           "The cost is a one-cycle-old winner, hence the ack mask.", 11)
    d.note(30, 762, "Preemption: only a strictly higher level interrupts a handler; an equal level waits, "
           "whatever its priority (the NVIC rule).", 11)
    d.legend(30, 795, [("data", "data / pending"), ("bus", "register bus"), ("ctl", "level, take, acknowledge"),
                       ("v2.2", "new in v2.2")])
    save(d, "clic")

# =============================================================================================
@fig
def pmu():
    """rtl/top/soc_top.sv, rtl/periph/pmu.sv, rtl/core/clk_gate.sv (v2.2): every domain one gate
    deep from the clock root; the stop flop; strobe masking; sleep-on-exit."""
    d = Diagram(1400, 900, "PMU — sleep, stop and per-block clocks from one clock root")
    d.group(20, 75, 690, 500, "soc_top.sv · clock gates (Sky130 ICG / FPGA BUFGCE, all fed by clk_root)")
    d.group(740, 75, 640, 500, "pmu.sv · always-on domain")
    d.group(20, 605, 1360, 160, "soc_top.sv · core.sv")
    pc = d.pin(108, 310, "clk_root", side="l")
    gates = [(105, "always-on", "en = 1", "aclk", "timer · CLIC · INTC · PMU · WDT"),
             (175, "stop domain", "en = ¬stop", "sclk", "core · caches · xbar · ROM · SRAM"),
             (245, "UART, GPIO", "en = CLKEN[i]", "uart/gpio_clk", "wake sources: stay on in stop"),
             (315, "SPI, ACC, I²C, PWM", "en = CLKEN[i] ∧ ¬stop", "blk_clk[i]", ""),
             (385, "DMA", "en = (CLKEN[6] ∨ dma_busy) ∧ ¬stop", "dma_clk", "never frozen mid-transfer")]
    for i, (y, t, en, o, what) in enumerate(gates):
        b = d.box(170, y, 280, 55, t, en + " ∨ rst", kind="ctl" if i else "blk", new="v2.2", size=12,
                  sub_size=10, mono_sub=True)
        d.wire([pc.R(310), (140, 310), (140, y + 27), b.L(y + 27)], kind="pin")
        f = d.flag(475, y + 27, o, side="r")
        d.wire([b.R(y + 27), f.L(y + 27)], kind="pin")
        if what:
            d.note(478, y + 50, what, 9.5)
    d.note(40, 480, "Every domain is exactly one gate deep from clk_root, so there is no skew between them and", 10.5)
    d.note(40, 500, "STA sees one clock. A BUFG can feed only one cascaded BUFG, so on the FPGA the nine", 10.5)
    d.note(40, 520, "BUFGCEs hang off the PLL output, not off clk's BUFG (Vivado Place 30-120).", 10.5)
    d.note(40, 545, "rst in every enable: a reset always reaches a stopped domain (watchdog from stop).", 10.5)
    # pmu.sv
    ins = [(150, "core_sleep"), (185, "wake"), (220, "debug"), (255, "dma_busy")]
    st = d.box(880, 120, 330, 165, "stop_q", "enter: DEEP ∧ core_sleep ∧ ¬wake\n∧ ¬debug ∧ ¬dma_busy\n"
               "leave: wake ∨ debug\n\nwake: enabled interrupt pending\ndebug: halt request or SBA access",
               kind="key", new="v2.2", size=13, sub_size=10, mono_sub=True)
    for y, n in ins:
        f = d.flag(860, y, n, side="l", color=VERM)
        d.wire([f.R(y), st.L(y)], kind="ctl")
    rg = d.box(880, 330, 330, 175, "registers · 0x2000_A000", "CTRL: DEEP, SLEEPONEXIT\nCLKEN[6:0] (reset 7F)\n"
               "STATUS: LASTSTOP, HELDOFF\nSLEEPCYC (+1 while core sleeps)\nSTOPCYC (+1 while stop_q)\n"
               "WAKES (+1 per wake-up)", kind="mem", new="v2.2", size=12.5, sub_size=10)
    d.wire([rg.T(1045), st.B(1045)], kind="ctl", label="DEEP", lpos=(1052, 310, "start"), lsize=9.5)
    fb = d.flag(860, 470, "reg bus", side="l")
    d.wire([fb.R(470), rg.L(470)], kind="bus")
    for y, n, src in [(200, "stop", st), (380, "CLKEN", rg), (430, "SLEEPONEXIT", rg)]:
        f = d.flag(1240, y, n, side="r", color=VERM)
        d.wire([src.R(y), f.L(y)], kind="ctl")
    # system side
    for x, w, t, sub, fin in [
            (130, 360, "register strobes", "r_req_m = r_req ∧ ¬stop: a frozen bridge's\n"
             "strobe is seen once, on the first edge after wake", "stop"),
            (620, 330, "sleep-on-exit", "MRET to base level sets sleep_q\nin the redirect cycle (= MRET; WFI)",
             "SLEEPONEXIT"),
            (1080, 280, "awake_o · stop_o", "top-level outputs for\nthe board LEDs", "stop")]:
        b = d.box(x, 640, w, 95, t, sub, kind="ctl", new="v2.2", size=12.5, sub_size=10)
        f = d.flag(x - 20, 688, fin, side="l", color=VERM)
        d.wire([f.R(688), b.L(688)], kind="ctl")
    d.note(30, 800, "Wake-up, measured by sw/pmutest from mtime = mtimecmp to the core reading mtime again: "
           "stop 4–5 cycles, sleep 6. The gate opens on the edge that sees the wake.", 11)
    d.note(30, 825, "Stop requested while a DMA transfer runs is held off (core sleeps, bus keeps going) until "
           "the DMA is idle; STATUS.HELDOFF records it.", 11)
    d.legend(30, 865, [("pin", "clock"), ("bus", "register bus"),
                       ("ctl", "power state, enables"), ("v2.2", "new in v2.2")])
    save(d, "pmu")

# =============================================================================================
@fig
def simd():
    """rtl/core/simd.sv, regfile.sv, core.sv (v2.2): lane ALU in EX; dot products reduced to
    carry-save S, C in EX and finished by the MUL adder in MEM; third register read port."""
    d = Diagram(1400, 680, "Packed SIMD — 37 instructions of P draft 020, dot products through the MUL path")
    d.group(20, 75, 260, 420, "ID · regfile.sv")
    d.group(310, 75, 700, 420, "EX · simd.sv")
    d.group(1040, 75, 340, 420, "MEM")
    rf = d.box(40, 110, 220, 130, "register file", "read ports: rs1, rs2, rd (ra3)\nwrite-through bypass on all 3\n"
               "FPGA: RAM32M has 3 read\nports, 2 were used: +0 RAM", kind="mem", new="v2.2", size=12.5, sub_size=10)
    fw = d.box(40, 290, 220, 130, "forwarding · hazards", "fwd_a · fwd_b · fwd_c\nfwd_c: rd from MEM or WB\n"
               "lu_c: load-use stall when\na load writes the accumulator", kind="ctl", new="v2.2", size=12.5,
               sub_size=10)
    d.wire([rf.B(150), fw.T(150)], label="rs1 · rs2 · rd", lpos=(158, 268, "start"), lsize=9.5)
    d.note(45, 445, "an accumulating dot product", 10)
    d.note(45, 463, "reads three registers", 10)
    # EX
    for y in (155, 270):
        f = d.flag(395, y, "a · b", side="l")
        d.wire([f.R(y), (410, y)])
    la = d.box(410, 100, 280, 110, "lane ALU · 1 cycle", "4 × 8-bit and 2 × 16-bit lanes, both always\n"
               "add / sub: wrap, or saturate (n+1-bit sum)\nmin / max · shifts by imm · PSEXT.H.B",
               kind="key", new="v2.2", size=12.5, sub_size=10)
    fy = d.flag(740, 155, "ex_result", side="r")
    d.wire([la.R(155), fy.L(155)])
    d.note(745, 185, "forwards like the ALU", 10)
    mu = d.box(410, 225, 220, 100, "lane products", "4 × 9×9, 2 × 17×17, signed\noperand: sign- or zero-extend\n"
               "→ exact for SS, SU, UU\np0..p3, 32 bits (mod 2³²)", kind="key", new="v2.2", size=12.5, sub_size=10)
    fc = d.flag(395, 395, "fwd_c", side="l")
    ac = d.box(410, 365, 220, 60, "accumulator", "use_rs3 ? fwd_c : 0", size=12.5, sub_size=10, mono_sub=True)
    d.wire([fc.R(395), ac.L(395)])
    cs = d.box(690, 235, 230, 190, "3 CSA levels", "l1 = csa(p0, p1, p2)\nl2 = csa(p3, acc, l1.s)\n"
               "l3 = csa(l1.c, l2.s, l2.c)\n\ns = x ⊕ y ⊕ z\nc = maj(x, y, z) << 1\nno carry chain in EX",
               kind="key", new="v2.2", size=12.5, sub_size=10, mono_sub=True)
    d.wire([mu.R(275), cs.L(275)], label="p0..p3", lpos=(660, 267, "middle"), lsize=9.5)
    d.wire([ac.R(395), cs.L(395)], label="acc", lpos=(660, 387, "middle"), lsize=9.5)
    mq = d.regbar(1020, 230, 200, "m_q")
    d.wire([cs.R(290), mq.L(290)], label="S → result", lpos=(970, 282, "middle"), lsize=9.5, bits=32, bpos=0.85)
    d.wire([cs.R(370), mq.L(370)], label="C → mul_c", lpos=(970, 362, "middle"), lsize=9.5, bits=32, bpos=0.85)
    # MEM
    ad = d.box(1080, 260, 140, 140, "S + C", "the adder MUL\nalready uses\n(no new adder)", size=13, sub_size=10)
    d.wire([mq.R(290), ad.L(290)])
    d.wire([mq.R(370), ad.L(370)])
    fr = d.flag(1255, 330, "result → WB", side="r")
    d.wire([ad.R(330), fr.L(330)])
    ff = d.flag(1180, 455, "MEM forward", side="r", color=GREEN)
    d.wire([ad.B(1150), (1150, 455), ff.L(455)], kind="fwd")
    d.note(1060, 120, "MUL and the dot products share", 10)
    d.note(1060, 138, "m_q.result / m_q.mul_c and the", 10)
    d.note(1060, 156, "MEM adder: is_pmac selects", 10)
    d.note(1060, 174, "simd S, C or Booth S, C", 10)

    d.note(30, 530, "Back-to-back PM4ADDA.B into one register runs at one per cycle: the accumulator comes from "
           "the MEM forward, exactly like a MUL result.", 11)
    d.note(30, 555, "Encodings: OP-32 / OP-IMM-32 with bit 31 = 1 (RV64-only opcodes, unused on RV32). Every other "
           "encoding there stays illegal: 1,033 of 65,536 are legal, swept exhaustively.", 11)
    d.note(30, 580, "Measured (sw/simdbench, vs RV32IM): int8 dot 64 / 256 elements 3.4× / 6.3×, Q15 FIR 16 taps "
           "4.0×, int8 FC 64→16 5.5×. The loop is load-bound: one load port.", 11)
    d.note(30, 605, "Artix-7: lane ALU + CSA 214 LUTs + 2 DSP48; the four 9×9 lane multipliers are in LUTs "
           "(counted under mul, 1,177 LUTs).", 11)
    d.legend(30, 650, [("data", "operands / results"), ("ctl", "hazard control"), ("fwd", "forwarding"),
                       ("v2.2", "new in v2.2")])
    save(d, "simd")


# =============================================================================================
def main():
    names = sys.argv[1:] or list(FIGS)
    for n in names:
        FIGS[n]()
        print("wrote", os.path.join(OUT, n + ".svg"))


if __name__ == "__main__":
    main()
