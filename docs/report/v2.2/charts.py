#!/usr/bin/env python3
"""Charts for the v2.2 report, plain SVG (no plotting library).

Every value is copied from docs/v2.2/RESULTS.md and docs/v2.2/simd.md; nothing is
computed here except bar lengths. Each bar carries its value as text.

    python3 docs/report/v2.2/charts.py      -> docs/report/v2.2/build/*.svg
"""
import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'build')
NAVY, MID, LIGHT = '#1F3A5F', '#5F80A6', '#9AA9BC'
INK, INK2, GRID, AXIS = '#1b1f24', '#5b6573', '#e3e7ec', '#9aa3ad'
FONT = "font-family='Inter, Arial, sans-serif'"


def svg(w, h, body):
    return "\n".join([f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {w} {h}' width='{w}' height='{h}'>",
                      f"<rect width='{w}' height='{h}' fill='#ffffff'/>", *body, "</svg>"])


def text(x, y, s, size=10.5, fill=INK2, anchor='start', weight=400):
    s = s.replace('&', '&amp;').replace('<', '&lt;')
    return (f"<text x='{x:.1f}' y='{y:.1f}' {FONT} font-size='{size}' font-weight='{weight}' fill='{fill}' "
            f"text-anchor='{anchor}'>{s}</text>")


def hbars(rows, vmax, ticks, unit, x0=250, w=560, row=30, ref=None):
    """rows: (label, value, colour, value text). Horizontal bars from 0."""
    h = 40 + row * len(rows) + 30
    b = []
    base = 30
    for t in ticks:
        x = x0 + w * t / vmax
        b.append(f"<line x1='{x:.1f}' y1='{base - 6}' x2='{x:.1f}' y2='{base + row * len(rows)}' "
                 f"stroke='{AXIS if t == 0 else GRID}' stroke-width='1'/>")
        b.append(text(x, base + row * len(rows) + 16, f"{t:g}{unit}", 10, anchor='middle'))
    if ref is not None:
        x = x0 + w * ref[0] / vmax
        b.append(f"<line x1='{x:.1f}' y1='{base - 12}' x2='{x:.1f}' y2='{base + row * len(rows)}' "
                 f"stroke='{INK}' stroke-width='1.2' stroke-dasharray='4 3'/>")
        b.append(text(x + 4, base - 14, ref[1], 10, fill=INK))
    for i, (lab, v, col, vt) in enumerate(rows):
        y = base + row * i + 5
        bh = row - 10
        b.append(f"<rect x='{x0}' y='{y}' width='{w * v / vmax:.1f}' height='{bh}' fill='{col}' rx='2'/>")
        b.append(text(x0 - 10, y + bh / 2 + 4, lab, 10.5, fill=INK, anchor='end'))
        b.append(text(x0 + w * v / vmax + 6, y + bh / 2 + 4, vt, 10.5, fill=INK, weight=600))
    return h, b


def speedup():
    # docs/v2.2/simd.md, Results table: speed-up over RV32IM (cycles RV32IM / cycles kernel)
    rows = [('int8 dot product, 64 — SIMD', 469 / 136, NAVY, '3.4×'),
            ('— MAC accelerator, CPU-fed', 469 / 1286, LIGHT, '0.36×'),
            ('int8 dot product, 256 — SIMD', 1808 / 286, NAVY, '6.3×'),
            ('— MAC accelerator, CPU-fed', 1808 / 4734, LIGHT, '0.38×'),
            ('Q15 FIR, 16 taps — SIMD', 30439 / 7574, NAVY, '4.0×'),
            ('— MAC accelerator, CPU-fed', 30439 / 5877, LIGHT, '5.2×'),
            ('int8 FC 64→16 — SIMD', 7444 / 1345, NAVY, '5.5×')]
    h, b = hbars(rows, 7, [0, 1, 2, 3, 4, 5, 6, 7], '×', ref=(1, 'RV32IM = 1×'))
    return svg(880, h, b)


def fmax():
    # docs/v2.2/RESULTS.md, "How the Fmax got there" and the FPGA cost table
    rows = [('v2.1 tree, before PMP', 63.5, LIGHT, '63.5 MHz'),
            ('M1: PMP checked and trapped in EX', 55.5, MID, '55.5 MHz'),
            ('M2: trap target off the EX path', 57.6, MID, '57.6 MHz'),
            ('FPGA baseline (v2.2-fpga), no features', 80.0, LIGHT, '80.0 MHz'),
            ('v2.2 final: traps in MEM, BUFGCEs off PLL', 71.4, NAVY, '71.4 MHz (meets)')]
    h, b = hbars(rows, 90, [0, 20, 40, 60, 80], '')
    b.append(text(250, 14, 'Artix-7 35T, Vivado perf strategy · MHz (M1, M2 are estimates from WNS; '
                  'final is the highest clock that met timing)', 10))
    return svg(880, h, b)


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    for name, fn in (('simd_speedup.svg', speedup), ('fmax_history.svg', fmax)):
        with open(os.path.join(OUT, name), 'w') as f:
            f.write(fn())
        print('wrote', os.path.join(OUT, name))
