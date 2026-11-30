#!/usr/bin/env python3
"""Generate the OnionSoC block diagrams (SVG) into docs/figures/.

    python3 docs/figures/blocks.py

Every figure is drawn from explicit coordinates so buses are straight and nothing overlaps.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgdraw import Diagram  # noqa: E402

OUT = os.path.dirname(os.path.abspath(__file__))
PUR, ORA, BLU, GRN, RED, GRY = "#7e22ce", "#c2410c", "#1d4ed8", "#15803d", "#b91c1c", "#475569"


def soc_top():
    d = Diagram(1340, 760, "OnionSoC v1 — top-level block diagram")
    # CPU subsystem
    d.group(30, 80, 460, 460, "CPU subsystem", "core")
    d.box(50, 100, 230, 420, "core", "core", 15, sub="RV32IM, 5-stage\nIF · ID · EX · MEM · WB\n\nBHT 256 × 2 bit\nBTB 32 entries\nforwarding + hazards\nMDU (MUL 2 / DIV 34)\nCSR, precise traps\nretirement trace (sim)")
    d.box(330, 130, 140, 100, "I-cache", "mem", 13, sub="4 KB, DM\n16 B lines\nread-only")
    d.box(330, 360, 140, 100, "D-cache", "mem", 13, sub="4 KB, DM\nwrite-back\nwrite-allocate")
    d.wire([(280, 165), (330, 165)], "PC", both=True, size=9)
    d.wire([(280, 195), (330, 195)], "instr", arrow=False, size=9, lside="below")
    d.wire([(280, 395), (330, 395)], "ld/st", both=True, size=9)
    # interconnect
    d.box(560, 80, 120, 630, "axil_xbar", "bus", 15, sub="AXI4-Lite\n2 M × 9 S\n\nround-robin\narbiter\n\naddress\ndecoder\n\nDECERR\ndefault slave")
    d.wire([(470, 180), (560, 180)], "M1 (AR/R)", color=ORA, width=2.4, size=10)
    d.wire([(470, 410), (560, 410)], "M0 (AW/W/B/AR/R)", color=ORA, width=2.4, size=10)
    # slaves
    slaves = [("Boot ROM", "4 KB · 0x0000_0000", "mem"), ("SRAM", "64 KB · 0x1000_0000", "mem"),
              ("UART", "8N1, 16 B FIFOs · 0x2000_0000", "per"), ("GPIO", "32 bit, edge IRQ · 0x2000_1000", "per"),
              ("Timer", "CLINT mtime/mtimecmp · 0x2000_2000", "per"), ("SPI master", "modes 0–3 · 0x2000_3000", "per"),
              ("INTC", "PLIC-lite, 4 sources · 0x2000_4000", "per"), ("MAC accelerator", "4 lanes, Q1.15 · 0x2000_5000", "acc"),
              ("SIMCTRL", "EXIT / PUTC (sim) · 0x2000_F000", "neu")]
    ys = {}
    for i, (n, s, k) in enumerate(slaves):
        y = 84 + i * 70
        ys[n] = y
        d.wire([(680, y + 27), (716, y + 27)], color=ORA, width=2, arrow=False)
        d.items.append(f'<rect x="716" y="{y + 14}" width="14" height="26" fill="#fdba74" stroke="#c2410c"/>')
        d.wire([(730, y + 27), (750, y + 27)], color=ORA, width=2)
        d.box(750, y, 230, 54, n, k, 12, sub=s)
    d.note(723, 72, "axil_reg_bridge (one per slave)", 9, anchor="middle")
    # interrupt routing: per-source lanes to INTC
    lanes = {"UART": 1000, "GPIO": 1014, "SPI master": 1028, "MAC accelerator": 1042}
    yi = ys["INTC"]
    for i, (src, x) in enumerate(lanes.items()):
        ysrc = ys[src] + 14
        d.wire([(980, ysrc), (x, ysrc), (x, yi + 10 + i * 9), (980, yi + 10 + i * 9)], color=PUR, width=1.3)
    d.text(1050, yi + 66, "irq sources 1–4", 9, anchor="start", color=PUR)
    # INTC -> core meip, Timer -> core
    d.wire([(980, yi + 46), (1070, yi + 46), (1070, 50), (200, 50), (200, 100)], "meip", color=PUR, width=2.2, lpos=0.12)
    yt = ys["Timer"]
    d.wire([(980, yt + 27), (1090, yt + 27), (1090, 38), (130, 38), (130, 100)], "mtip · msip · mtime[63:0]", color=PUR, width=2.2, lpos=0.22)
    # external pins
    pins = [("UART", "uart_rx_i ▸ sync2   ·   uart_tx_o", 40), ("GPIO", "gpio_i ▸ sync2   ·   gpio_o, gpio_oe", 40),
            ("SPI master", "spi_miso_i ▸ sync2 · sck, mosi, cs_n", 40)]
    for n, lbl, _ in pins:
        y = ys[n] + 40
        d.wire([(980, y), (1120, y)], color=GRY, both=True, width=1.4)
        d.text(1125, y, lbl, 9, anchor="start", color=GRY)
    d.wire([(980, ys["SIMCTRL"] + 27), (1120, ys["SIMCTRL"] + 27)], color=GRY, width=1.4)
    d.text(1125, ys["SIMCTRL"] + 27, "sim_exit_* (testbench)", 9, anchor="start", color=GRY)
    # reset
    d.text(60, 620, "rst_ni\n(async, low)", 11, anchor="start")
    d.wire([(140, 620), (190, 620)])
    d.box(190, 595, 140, 50, "reset sync", "neu", 12, sub="2 FF")
    d.wire([(330, 620), (380, 620)])
    d.text(386, 620, "rst (sync, active high) to every flop", 10, anchor="start")
    d.note(60, 690, "Single clock domain (clk → every flop). Purple = interrupts, orange = AXI4-Lite, grey = pins.", 11)
    d.note(60, 712, "Cacheable ⇔ addr[31:29] = 000 (ROM, SRAM); everything at 0x2xxx_xxxx is uncached.", 11)
    d.save(os.path.join(OUT, "soc_top.svg"))


def core_pipeline():
    d = Diagram(1420, 760, "core — 5-stage pipeline datapath (rtl/core/core.sv)")
    top, bot = 110, 590
    # stage headers + pipeline registers
    stages = [("IF", 30, 250), ("ID", 290, 500), ("EX", 540, 840), ("MEM", 880, 1090), ("WB", 1130, 1300)]
    for n, x0, x1 in stages:
        d.text((x0 + x1) / 2, 46, n, 16, weight="bold", color="#334155")
    for x, lbl in [(262, "d_q\nIF/ID"), (514, "e_q\nID/EX"), (852, "m_q\nEX/MEM"), (1102, "w_q\nMEM/WB")]:
        d.reg(x, top, bot - top)
        d.text(x + 6, bot + 22, lbl, 10, color="#334155")
    # ---- IF
    d.mux(40, 150, 110, "next-PC")
    d.box(80, 170, 70, 60, "PC", "reg", 13)
    d.wire([(58, 200), (80, 200)])
    d.box(30, 290, 130, 80, "BHT + BTB", "ctl", 12, sub="256×2b / 32 entries\npred_taken\npred_target")
    d.box(110, 400, 130, 120, "I-cache", "mem", 13, sub="tag compare on\nregistered RAM\noutput (addr_next\nread one edge early)")
    d.wire([(115, 230), (115, 290)])
    d.wire([(150, 200), (200, 200), (200, 400)], "pc / addr_next", size=9)
    d.wire([(240, 460), (262, 460)], "instr", size=9)
    d.wire([(30, 330), (20, 330), (20, 185), (40, 185)], "", color=BLU)
    # ---- ID
    d.box(300, 140, 190, 90, "decoder", "core", 13, sub="ctrl_t bundle\nimmediates, illegal")
    d.box(300, 270, 190, 130, "register file", "core", 13, sub="32 × 32, 2R1W\nLUT-RAM, async read\nwrite-through\n(WB → ID bypass)")
    d.box(300, 450, 190, 90, "hazard unit", "ctl", 12, sub="load-use detect:\nEX.is_load ∧\nEX.rd ∈ {rs1, rs2}")
    d.wire([(274, 185), (300, 185)])
    d.wire([(274, 335), (300, 335)], "rs1, rs2", size=9)
    d.wire([(490, 185), (514, 185)])
    d.wire([(490, 335), (514, 335)], "rd1, rd2", size=9)
    # ---- EX
    d.mux(560, 150, 80, "fwd A")
    d.mux(560, 260, 80, "fwd B")
    d.box(610, 140, 110, 80, "ALU", "core", 13, sub="shared adder\nshifter")
    d.box(610, 250, 110, 80, "MDU", "core", 13, sub="MUL 2 cyc\nDIV 34 cyc")
    d.box(740, 140, 100, 80, "branch unit", "ctl", 11, sub="taken?\ntarget\nmispredict")
    d.box(740, 250, 100, 80, "CSR + trap", "ctl", 11, sub="commit point\nmepc/mcause")
    d.box(610, 370, 230, 50, "LSU address", "core", 11, sub="rs1 + imm, misalign check")
    d.wire([(526, 185), (560, 185)]); d.wire([(526, 300), (560, 300)])
    d.wire([(578, 190), (610, 190)]); d.wire([(578, 290), (610, 290)])
    d.wire([(720, 180), (740, 180)]); d.wire([(720, 290), (740, 290)])
    d.wire([(840, 180), (852, 180)]); d.wire([(840, 290), (852, 290)])
    d.wire([(840, 395), (852, 395)])
    # ---- MEM
    d.box(900, 330, 180, 130, "D-cache", "mem", 13, sub="hit / store in 1 cycle\nstore-bypass register\nmiss → stall (g_stall)\nuncached → 1 AXI txn")
    d.box(900, 160, 180, 70, "result select", "core", 12, sub="ALU / PC+4 / CSR / MDU")
    d.box(900, 490, 180, 60, "load align", "core", 12, sub="LB/LH/LW, sign/zero ext")
    d.wire([(864, 395), (900, 395)], "addr", size=9)
    d.wire([(864, 195), (900, 195)])
    d.wire([(990, 460), (990, 490)])
    d.wire([(1080, 195), (1102, 195)]); d.wire([(1080, 520), (1102, 520)])
    # ---- WB
    d.mux(1140, 170, 380, "wb")
    d.wire([(1114, 195), (1140, 195)]); d.wire([(1114, 520), (1140, 520)])
    d.box(1190, 300, 110, 90, "retire", "neu", 12, sub="rf write\n+trace (sim)\nminstret++")
    d.wire([(1158, 345), (1190, 345)])
    # write-back to RF
    d.wire([(1245, 390), (1245, 640), (395, 640), (395, 400)], "rd, wdata (write port)", color=GRN, width=2, lpos=0.5)
    # forwarding paths
    d.wire([(1092, 245), (1092, 245)], arrow=False)
    d.wire([(1080, 205), (1092, 205), (1092, 106), (548, 106), (548, 165), (560, 165)], "forward from MEM (non-load result)", color=RED, width=1.8, lpos=0.55)
    d.wire([(1170, 300), (1170, 90), (536, 90), (536, 285), (560, 285)], "forward from WB (any result, incl. loads)", color=ORA, width=1.8, lpos=0.3)
    # redirects into next-PC mux
    d.wire([(1060, 330), (1060, 72), (48, 72), (48, 150)], "", color=BLU, width=1.8)
    d.wire([(790, 140), (790, 72)], arrow=False, color=BLU, width=1.8)
    d.dot(790, 72, BLU)
    d.text(420, 62, "redirect → next-PC:  EX (mispredict, trap → mtvec, MRET → mepc)  ·  MEM (FENCE.I done → pc+4)", 10, color=BLU)
    # control
    d.box(300, 670, 1000, 50, "stall / flush control", "ctl", 12,
          sub="priority: g_stall (D$ miss) > FENCE.I redirect > EX redirect > MDU busy > load-use > I$ miss")
    d.wire([(395, 540), (395, 560), (250, 560), (250, 670)], "", color="#a16207", dash=True, arrow=False)
    d.note(30, 740, "Blue = control-flow redirect, red/orange = forwarding into EX (MEM has priority: younger producer), green = register write.", 11)
    d.save(os.path.join(OUT, "core_pipeline.svg"))


def bpred():
    d = Diagram(1000, 470, "bpred — BHT + BTB lookup in IF, update from EX")
    d.text(40, 70, "pc[31:0] (IF)", 12, anchor="start", weight="bold")
    d.wire([(140, 70), (170, 70), (170, 120)], arrow=False)
    d.wire([(170, 120), (240, 120)], "pc[9:2]", size=10)
    d.wire([(170, 120), (170, 250), (240, 250)], "pc[6:2]", size=10)
    d.wire([(170, 250), (170, 330), (560, 330), (560, 300)], "pc[31:7]  (tag, 25 bit)", size=10, lpos=0.6)
    d.box(240, 90, 220, 70, "BHT", "ctl", 13, sub="256 × 2-bit saturating counters")
    d.box(240, 210, 220, 80, "BTB", "ctl", 13, sub="32 entries: valid · tag[24:0]\ntarget[31:2] · uncond")
    d.box(520, 240, 80, 60, "=", "neu", 18)
    d.wire([(460, 255), (520, 255)], "tag", size=9)
    d.wire([(460, 275), (490, 275), (490, 288), (520, 288)], "", size=9)
    d.text(500, 300, "valid", 9, color=GRY)
    d.box(660, 150, 120, 120, "predict", "core", 13, sub="hit ∧\n(uncond ∨\nctr[1])")
    d.wire([(460, 125), (630, 125), (630, 180), (660, 180)], "ctr[1]", size=10, lpos=0.3)
    d.wire([(600, 270), (660, 270)], "hit", size=10)
    d.wire([(460, 225), (640, 225), (640, 205), (660, 205)], "uncond", size=9, lpos=0.4)
    d.wire([(780, 190), (900, 190)], "pred_taken", size=11)
    d.wire([(460, 240), (500, 240), (500, 380), (900, 380)], "pred_target = {target, 00}", size=11, lpos=0.6)
    d.box(240, 400, 440, 50, "update from EX (committed control instr.)", "neu", 11,
          sub="branch → train ctr · taken → write BTB entry · non-ctrl hit → invalidate")
    d.wire([(240, 425), (215, 425), (215, 145), (240, 145)], color=GRY, dash=True)
    d.wire([(420, 400), (420, 290)], color=GRY, dash=True)
    d.save(os.path.join(OUT, "bpred.svg"))


def icache():
    d = Diagram(1060, 520, "icache — 4 KB direct-mapped, read-only")
    d.text(40, 80, "addr_next\n(from core,\nstall-independent)", 11, anchor="start")
    d.wire([(150, 80), (230, 80)], arrow=False)
    d.wire([(230, 80), (230, 140), (270, 140)])
    d.text(224, 140, "idx [11:4]", 10, anchor="end")
    d.wire([(230, 80), (230, 290), (270, 290)])
    d.text(224, 290, "word [11:2]", 10, anchor="end")
    d.box(270, 100, 170, 80, "tag RAM", "mem", 13, sub="256 × 20 bit (RAMB18)")
    d.box(270, 250, 170, 80, "data RAM", "mem", 13, sub="1024 × 32 (RAMB36)")
    d.box(270, 380, 170, 60, "valid bits", "reg", 12, sub="256 FF (1-cycle clear)")
    d.box(520, 110, 90, 60, "=", "neu", 18)
    d.wire([(440, 140), (520, 140)], "tag_rd", size=10)
    d.text(40, 200, "addr_cur (IF)", 11, anchor="start")
    d.wire([(130, 200), (500, 200), (500, 160), (520, 160)], "tag [31:12]", size=10, lpos=0.7)
    d.box(660, 110, 130, 120, "hit / valid", "core", 12, sub="hit = tag eq ∧ valid\nrd_match =\nraddr_q = addr_cur\nvalid = hit ∧ rd_match")
    d.wire([(610, 140), (660, 140)])
    d.wire([(440, 410), (630, 410), (630, 200), (660, 200)], "valid[idx]", size=10, lpos=0.3)
    d.wire([(440, 290), (900, 290)], "instr", size=11)
    d.wire([(790, 170), (900, 170)], "valid / fault", size=11)
    d.box(660, 360, 200, 110, "refill FSM", "ctl", 13, sub="IDLE → AR → R (×4) → REREAD\nkill_fill on FENCE.I\nduring a refill")
    d.wire([(725, 230), (725, 360)], "miss", size=10)
    d.wire([(860, 415), (960, 415)], "AXI M1 (AR/R)", color=ORA, width=2.2, both=True, size=10)
    d.wire([(760, 470), (760, 495), (355, 495), (355, 440)], "write tag/data/valid", color=GRN, size=10, lpos=0.5)
    d.text(40, 460, "invalidate (FENCE.I)", 11, anchor="start", color=BLU)
    d.wire([(170, 460), (270, 425)], color=BLU)
    d.save(os.path.join(OUT, "icache.svg"))


def dcache():
    d = Diagram(1120, 560, "dcache — 4 KB direct-mapped, write-back / write-allocate")
    d.text(40, 90, "ls_addr (EX)", 11, anchor="start")
    d.wire([(120, 90), (230, 90)], arrow=False)
    d.wire([(230, 90), (230, 140), (270, 140)])
    d.text(224, 140, "idx [11:4]", 10, anchor="end")
    d.wire([(230, 90), (230, 290), (270, 290)])
    d.text(224, 290, "word [11:2]", 10, anchor="end")
    d.box(270, 100, 170, 80, "tag RAM", "mem", 13, sub="256 × 20 bit")
    d.box(270, 250, 170, 80, "data RAM", "mem", 13, sub="1024 × 32, byte WE\nread-first")
    d.box(270, 380, 170, 60, "valid + dirty", "reg", 12, sub="2 × 256 FF")
    d.box(520, 110, 90, 60, "=", "neu", 18)
    d.wire([(440, 140), (520, 140)], "tag_rd", size=10)
    d.text(40, 205, "addr (MEM)", 11, anchor="start")
    d.wire([(110, 205), (500, 205), (500, 160), (520, 160)], "tag", size=10, lpos=0.7)
    d.box(660, 100, 150, 110, "hit logic", "core", 12, sub="hit = eq ∧ valid\ncacheable =\naddr[31:29] = 000")
    d.wire([(610, 140), (660, 140)])
    d.box(480, 320, 150, 56, "store bypass", "reg", 11, sub="last store hit (word, data, be)")
    d.mux(720, 250, 80, "merge")
    d.wire([(440, 270), (720, 270)], "data_rd", size=10, lpos=0.15)
    d.wire([(630, 348), (690, 348), (690, 310), (720, 310)])
    d.mux(860, 250, 80, "")
    d.wire([(738, 290), (860, 290)])
    d.text(900, 340, "uncached\nrdata", 9, color=GRY)
    d.wire([(878, 290), (1000, 290)], "rdata", size=11)
    d.wire([(810, 155), (1000, 155)], "stall (g_stall)", size=11)
    d.box(640, 380, 300, 140, "D-cache FSM", "ctl", 13, sub="IDLE\nWB_RD → WB_SEND → WB_RESP (×4, dirty victim)\nFILL_AR → FILL_R (×4) → REREAD\nUNC_SEND → UNC_R / UNC_B (uncached)\nFL_RD → FL_CHK (FENCE.I scan, 256 lines)")
    d.wire([(790, 210), (790, 380)], "miss", size=10)
    d.wire([(940, 450), (1060, 450)], "AXI M0", color=ORA, width=2.2, both=True, size=10)
    d.wire([(640, 470), (600, 470), (600, 500), (355, 500), (355, 440)], "line fill / dirty clr", color=GRN, size=10, lpos=0.5)
    d.text(40, 470, "store data + be (MEM)", 11, anchor="start")
    d.wire([(200, 470), (240, 470), (240, 320), (270, 320)])
    d.text(40, 520, "flush (FENCE.I)", 11, anchor="start", color=BLU)
    d.wire([(140, 520), (640, 505)], color=BLU)
    d.save(os.path.join(OUT, "dcache.svg"))


def interconnect():
    d = Diagram(1100, 560, "axil_xbar + axil_reg_bridge — shared-path AXI4-Lite interconnect")
    d.box(40, 120, 150, 70, "M0: D-cache", "mem", 12, sub="AW W B AR R")
    d.box(40, 330, 150, 70, "M1: I-cache", "mem", 12, sub="AR R")
    d.box(270, 210, 150, 110, "arbiter", "bus", 13, sub="req = ARVALID ∨ AWVALID\nround-robin after\nlast winner (rr_q)")
    d.wire([(190, 150), (230, 150), (230, 240), (270, 240)], "req0", size=10, lpos=0.3)
    d.wire([(190, 365), (230, 365), (230, 290), (270, 290)], "req1", size=10, lpos=0.3)
    d.box(270, 380, 150, 90, "grant lock", "reg", 12, sub="busy_q, own_q, wr_q,\nslv_q (until R / B\nhandshake)")
    d.wire([(345, 320), (345, 380)])
    d.mux(480, 150, 260, "master mux")
    d.wire([(190, 170), (480, 170)], "", color=ORA, width=2)
    d.wire([(190, 385), (250, 385), (250, 500), (470, 500), (470, 390), (480, 390)], "", color=ORA, width=2)
    d.wire([(420, 265), (480, 265)], "grant", size=10)
    d.box(560, 210, 140, 110, "decoder", "bus", 13, sub="(addr & MASK[s])\n== BASE[s]\nelse → DECERR")
    d.wire([(498, 265), (560, 265)])
    d.box(760, 60, 110, 50, "DECERR slave", "neu", 11, sub="resp = 11, rdata = 0")
    d.wire([(630, 210), (630, 85), (760, 85)], "no match", size=10, lpos=0.7)
    names = ["ROM", "SRAM", "UART", "GPIO", "TIMER", "SPI", "INTC", "ACCEL", "SIMCTRL"]
    for i, n in enumerate(names):
        y = 135 + i * 44
        d.wire([(700, 265), (730, 265), (730, y + 15), (790, y + 15)], color=ORA, width=1.4, arrow=False) if i == 0 else None
        d.wire([(730, y + 15), (790, y + 15)], color=ORA, width=1.4)
        d.box(790, y, 110, 30, "reg bridge", "bus", 10)
        d.wire([(900, y + 15), (940, y + 15)], "", size=9)
        d.box(940, y, 120, 30, n, "per" if i > 1 else "mem", 11)
    d.wire([(730, 150), (730, 502)], color=ORA, width=1.4, arrow=False)
    d.wire([(700, 265), (730, 265)], color=ORA, width=1.4, arrow=False)
    d.note(40, 535, "Responses (R/B, READY) return through the same muxes. Bridge: AR or AW+W accepted → 1-cycle reg_req strobe → R/B next cycle.", 10)
    d.save(os.path.join(OUT, "interconnect.svg"))


def accel():
    d = Diagram(1180, 600, "mac_accel — 4-lane MAC / 1-D convolution datapath")
    d.text(40, 60, "P0 issue", 13, anchor="start", weight="bold", color=GRY)
    d.text(500, 60, "P1 read + multiply", 13, anchor="start", weight="bold", color=GRY)
    d.text(830, 60, "P2 accumulate / write-out", 13, anchor="start", weight="bold", color=GRY)
    d.box(40, 90, 170, 120, "sequencer", "ctl", 13, sub="n (output), k (tap)\nk += 4 per step\nlast step → n += 1\nmask for tail lanes")
    d.wire([(210, 150), (232, 150)], arrow=False, color="#a16207")
    d.wire([(232, 100), (232, 470)], arrow=False, color="#a16207")
    for i in range(4):
        d.box(250, 80 + i * 50, 120, 40, f"X bank {i}", "mem", 11, sub="64 × 16")
        d.box(250, 300 + i * 50, 120, 40, f"W bank {i}", "mem", 11, sub="64 × 16")
        d.wire([(232, 100 + i * 50), (250, 100 + i * 50)], color="#a16207")
        d.wire([(232, 320 + i * 50), (250, 320 + i * 50)], color="#a16207")
    d.text(40, 260, "per-bank X address:\ne_b = s + ((b − s) mod 4)\naddr_b = e_b >> 2,  s = n + k\nW: aligned, lane l = bank l", 10, anchor="start", color=GRY)
    d.box(420, 90, 100, 180, "rotate", "core", 12, sub="by s mod 4\n(unaligned\nX window)")
    for i in range(4):
        d.wire([(370, 100 + i * 50), (420, 100 + i * 50 + (0 if i < 3 else -10))])
    for l in range(4):
        y = 120 + l * 85
        d.box(600, y, 120, 58, f"× lane {l}", "acc", 12, sub="16×16 → 32 (DSP48)")
        xx, xw = 532 + 8 * l, 592 - 8 * l
        d.wire([(520, 120 + l * 40), (xx, 120 + l * 40), (xx, y + 18), (600, y + 18)])
        d.wire([(370, 320 + l * 50), (xw, 320 + l * 50), (xw, y + 44), (600, y + 44)], color=GRN)
    d.box(780, 170, 130, 200, "Σ  adder tree", "acc", 13, sub="p0 + p1 + p2 + p3\n\n40-bit\naccumulator\n(overflow-free\nfor ≤ 256 terms)")
    for l in range(4):
        d.wire([(720, 149 + l * 85), (780, 195 + l * 50)])
    d.box(960, 170, 180, 200, "round · saturate · ReLU", "core", 11,
          sub="+ 2^(s−1), >>> s\nsat16 (FIR) / sat32 (DOT)\nmax(y, 0) if ReLU\n\nFIR → Y buffer[n]\nDOT → RESULT")
    d.wire([(910, 270), (960, 270)], "acc", size=10)
    d.box(960, 410, 180, 50, "Y buffer", "mem", 12, sub="256 × 16")
    d.wire([(1050, 370), (1050, 410)])
    d.box(40, 520, 1100, 50, "register interface (axil_reg_bridge)", "bus", 11,
          sub="CTRL · STATUS (busy, done W1C) · LEN · TAPS · SHIFT · RESULT · CYCLES · WBUF 0x400 · XBUF 0x800 · YBUF 0xC00 · irq = done ∧ irq_en")
    d.note(40, 590, "Bus writes to the buffers are ignored while busy. Cycles = LEN·⌈T/4⌉ + 2 (FIR), ⌈LEN/4⌉ + 2 (DOT).", 10)
    d.save(os.path.join(OUT, "accel.svg"))


def alu_mdu():
    d = Diagram(1150, 400, "alu (combinational) and mdu (multi-cycle) datapaths")
    d.group(20, 50, 520, 330, "alu", "core")
    d.text(50, 100, "a", 12, weight="bold"); d.text(50, 200, "b", 12, weight="bold")
    d.box(100, 170, 80, 50, "~b if sub", "neu", 10)
    d.wire([(60, 200), (100, 195)])
    d.box(220, 80, 120, 70, "33-bit adder", "core", 11, sub="a + b' + sub")
    d.wire([(60, 100), (220, 100)]); d.wire([(180, 195), (200, 195), (200, 130), (220, 130)])
    d.box(220, 170, 120, 60, "SLT / SLTU", "core", 11, sub="sum[32], sign mux")
    d.wire([(280, 150), (280, 170)])
    d.box(220, 250, 120, 70, "right shifter", "core", 11, sub="SLL = rev(SRL(rev a))")
    d.box(220, 335, 120, 30, "AND / OR / XOR", "core", 10)
    d.mux(400, 80, 290, "op")
    d.wire([(340, 115), (400, 115)]); d.wire([(340, 200), (400, 200)]); d.wire([(340, 285), (400, 285)]); d.wire([(340, 350), (400, 350)])
    d.wire([(418, 225), (500, 225)], "y", size=11)
    d.group(580, 50, 550, 330, "mdu", "core")
    d.box(600, 80, 150, 60, "sign-extend to 33 b", "neu", 10, sub="per op: signed or 0")
    d.box(800, 70, 140, 80, "33 × 33 multiply", "acc", 11, sub="66-bit product\n(4 DSP48)")
    d.wire([(750, 110), (800, 110)])
    d.box(990, 80, 120, 60, "prod_q", "reg", 11, sub="lo / hi select")
    d.wire([(940, 110), (990, 110)])
    d.box(600, 200, 150, 60, "|a|, |b|", "neu", 11, sub="magnitudes")
    d.box(800, 190, 140, 120, "restoring step", "core", 11, sub="R ← R<<1 | Q[31]\ntrial = R − D\ntrial ≥ 0 →\nR ← trial, Q[0] ← 1\n(32 iterations)")
    d.wire([(750, 230), (800, 230)])
    d.box(990, 210, 120, 70, "sign fix", "neu", 11, sub="−q if sa⊕sb\n−r if sa")
    d.wire([(940, 245), (990, 245)])
    d.wire([(900, 310), (900, 340), (780, 340), (780, 280), (800, 280)], "R, Q regs", size=9, lpos=0.5)
    d.save(os.path.join(OUT, "alu_mdu.svg"))


def peripherals():
    d = Diagram(1200, 760, "Peripheral block diagrams")
    # UART
    d.group(20, 50, 570, 220, "uart", "per")
    d.box(40, 80, 120, 50, "TX FIFO", "mem", 11, sub="16 × 8")
    d.box(200, 80, 150, 50, "TX shifter", "core", 11, sub="{1, data, 0}, LSB first")
    d.box(390, 80, 120, 50, "baud counter", "ctl", 11, sub="BAUDDIV + 1 clk/bit")
    d.wire([(160, 105), (200, 105)]); d.wire([(350, 105), (390, 105)], arrow=False)
    d.wire([(275, 130), (275, 150), (560, 150)], "tx_o", size=10, lpos=0.8)
    d.box(390, 180, 120, 60, "RX FSM", "ctl", 11, sub="mid-bit sampling")
    d.box(200, 180, 150, 60, "RX shifter", "core", 11, sub="8 bits")
    d.box(40, 180, 120, 60, "RX FIFO", "mem", 11, sub="16 × 8, overrun")
    d.wire([(570, 210), (510, 210)], "sync2(rx_i)", size=9)
    d.wire([(390, 210), (350, 210)]); d.wire([(200, 210), (160, 210)])
    # GPIO
    d.group(620, 50, 560, 220, "gpio", "per")
    d.box(640, 80, 110, 50, "OUT / OE", "reg", 11, sub="SET / CLR atomic")
    d.wire([(750, 105), (1150, 105)], "gpio_o, gpio_oe", size=10, lpos=0.8)
    d.box(1010, 170, 120, 50, "sync2 × 32", "neu", 11)
    d.wire([(1170, 195), (1130, 195)], "gpio_i", size=9)
    d.box(860, 170, 110, 50, "edge detect", "core", 11, sub="in_s ∧ ¬in_d")
    d.wire([(1010, 195), (970, 195)])
    d.box(700, 170, 120, 50, "IP (W1C)", "reg", 11, sub="|= rise ∧ IE")
    d.wire([(860, 195), (820, 195)])
    d.wire([(700, 195), (660, 195), (660, 250), (720, 250)], "irq = |IP", size=10, color=PUR, lpos=0.7)
    # Timer
    d.group(20, 310, 570, 190, "timer", "per")
    d.box(40, 340, 130, 50, "prescaler", "ctl", 11, sub="PRESCALE + 1")
    d.box(210, 340, 150, 50, "mtime (64 b)", "reg", 11, sub="+1 per tick")
    d.box(210, 420, 150, 50, "mtimecmp (64 b)", "reg", 11, sub="reset all ones")
    d.box(400, 370, 80, 70, "≥", "neu", 18)
    d.wire([(170, 365), (210, 365)]); d.wire([(360, 365), (400, 390)]); d.wire([(360, 445), (400, 420)])
    d.wire([(480, 405), (570, 405)], "mtip", color=PUR, size=10)
    d.box(400, 455, 80, 30, "MSIP", "reg", 10)
    d.wire([(480, 470), (570, 470)], "msip", color=PUR, size=10)
    # SPI
    d.group(620, 310, 560, 190, "spi", "per")
    d.box(640, 340, 130, 50, "SCK divider", "ctl", 11, sub="half period CLKDIV+1")
    d.box(810, 340, 150, 50, "edge counter", "ctl", 11, sub="16 edges / byte")
    d.box(810, 420, 150, 50, "TX / RX shift", "core", 11, sub="CPOL, CPHA, LSB-first")
    d.wire([(770, 365), (810, 365)]); d.wire([(885, 390), (885, 420)])
    d.wire([(960, 365), (1150, 365)], "sck_o", size=10, lpos=0.7)
    d.wire([(960, 435), (1150, 435)], "mosi_o", size=10, lpos=0.7)
    d.wire([(1150, 460), (960, 460)], "sync2(miso)", size=9, lpos=0.3)
    d.box(640, 420, 130, 50, "CS, done (W1C)", "reg", 10, sub="irq = done ∧ en")
    # INTC
    d.group(20, 540, 1160, 200, "intc", "per")
    srcs = ["1 UART", "2 GPIO", "3 SPI", "4 ACCEL"]
    for i, n in enumerate(srcs):
        d.text(60, 580 + i * 40, n, 11, anchor="start")
        d.wire([(130, 580 + i * 40), (200, 580 + i * 40)])
    d.box(200, 565, 130, 140, "pending", "reg", 12, sub="registered once\n(cuts the path into\nthe trap logic)")
    d.box(390, 565, 130, 60, "AND enable", "neu", 11, sub="ENABLE reg")
    d.wire([(330, 595), (390, 595)])
    d.box(580, 565, 140, 60, "OR reduce", "core", 11)
    d.wire([(520, 595), (580, 595)])
    d.wire([(720, 595), (900, 595)], "meip → mip.MEIP", color=PUR, size=11)
    d.box(580, 650, 140, 60, "priority encoder", "core", 11, sub="lowest id wins")
    d.wire([(455, 625), (455, 680), (580, 680)])
    d.wire([(720, 680), (900, 680)], "CLAIM register", size=11)
    d.save(os.path.join(OUT, "peripherals.svg"))


def verification_flow():
    d = Diagram(1180, 420, "Verification flow — model first, RTL checked against it")
    d.group(20, 60, 330, 330, "golden models (Python)", "mem")
    ms = [("iss.py", "RV32IM + Zicsr ISS, traps"), ("rv32.py", "ALU / MDU / iterative div"), ("cache_model.py", "I$, D$ + AXI log"),
          ("bpred_model.py", "BHT + BTB"), ("accel_model.py", "bit-exact MAC, cycles"), ("uart_model.py", "8N1 line model")]
    for i, (n, s_) in enumerate(ms):
        d.box(40, 85 + i * 50, 290, 40, n, "mem", 11, sub=s_)
    d.group(420, 60, 330, 330, "unit level (cocotb 1.9 + Verilator)", "core")
    d.box(440, 90, 290, 120, "15 test files / 24 tests", "core", 12,
          sub="random + directed corners\nRTL output == model\ncycle- or transaction-exact")
    d.box(440, 240, 290, 120, "coverage", "neu", 12, sub="--coverage-line\n--coverage-toggle\nper-file .dat")
    d.group(820, 60, 340, 330, "system level (Verilator SoC)", "acc")
    d.box(840, 90, 300, 80, "riscv-tests + csr_all", "acc", 12, sub="WB trace == ISS trace,\nline by line")
    d.box(840, 190, 300, 70, "CoreMark · Dhrystone", "acc", 12, sub="CRCs, CPI, perf counters")
    d.box(840, 280, 300, 80, "demo · UART boot", "acc", 12, sub="self-checking firmware\n(accel, IRQs, SPI, GPIO)")
    d.wire([(330, 150), (440, 150)], "reference values", size=10)
    d.wire([(185, 85), (185, 40), (990, 40), (990, 90)], "ISS trace", size=10, lpos=0.12)
    d.wire([(585, 210), (585, 240)])
    d.wire([(840, 320), (760, 320), (760, 300), (730, 300)], "", size=9)
    d.text(585, 405, "scripts/coverage_report.py merges all .dat → build/coverage.md", 10, color=GRY)
    d.save(os.path.join(OUT, "verification_flow.svg"))


if __name__ == "__main__":
    soc_top()
    core_pipeline()
    bpred()
    icache()
    dcache()
    interconnect()
    accel()
    alu_mdu()
    peripherals()
    verification_flow()
