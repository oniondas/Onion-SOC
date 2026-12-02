#!/usr/bin/env python3
"""Charts for the v2.1 report, written as plain SVG (no plotting library).

Every value is copied from docs/GENERATIONS.md or docs/v2.1/RESULTS.md; the
source row is named next to each number. Generations are an ordered series, so
they use one hue from light (v1) to dark (v2.1), and every bar carries its
value and generation as text, so nothing depends on colour alone.

    python3 docs/report/v2.1/charts.py      -> docs/report/v2.1/build/*.svg
"""
import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'build')
GEN = ['v1', 'v2', 'v2.1']
COL = {'v1': '#9AA9BC', 'v2': '#5F80A6', 'v2.1': '#1F3A5F'}
INK, INK2, GRID = '#1b1f24', '#5b6573', '#e3e7ec'
FONT = "font-family='Inter, Arial, sans-serif'"


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def panel(x0, y0, w, h, title, unit, vals, fmt, better):
    """One small-multiple: 3 vertical bars, baseline at 0, value on top."""
    s = []
    s.append(f"<text x='{x0}' y='{y0 + 14}' {FONT} font-size='12.5' font-weight='600' fill='{INK}'>{esc(title)}</text>")
    s.append(f"<text x='{x0}' y='{y0 + 30}' {FONT} font-size='10' fill='{INK2}'>{esc(unit)} · {better}</text>")
    top, base = y0 + 52, y0 + h - 22
    vmax = max(v for v in vals if v is not None) * 1.12
    s.append(f"<line x1='{x0}' y1='{base}' x2='{x0 + w}' y2='{base}' stroke='#9aa3ad' stroke-width='1'/>")
    for frac in (0.5, 1.0):
        gy = base - (base - top) * frac
        s.append(f"<line x1='{x0}' y1='{gy:.1f}' x2='{x0 + w}' y2='{gy:.1f}' stroke='{GRID}' stroke-width='1'/>")
    bw, gap = w / 3 * 0.56, w / 3
    for i, (g, v) in enumerate(zip(GEN, vals)):
        cx = x0 + gap * i + gap / 2
        if v is None:
            s.append(f"<rect x='{cx - bw / 2:.1f}' y='{base - 24}' width='{bw:.1f}' height='24' fill='none' "
                     f"stroke='{COL[g]}' stroke-width='1' stroke-dasharray='3 3'/>")
            s.append(f"<text x='{cx:.1f}' y='{base - 30}' {FONT} font-size='10' fill='{INK2}' text-anchor='middle'>not routed</text>")
        else:
            hgt = (base - top) * v / vmax
            r = 3
            y = base - hgt
            # rounded data-end, square at the baseline
            s.append(f"<path d='M{cx - bw / 2:.1f},{base} V{y + r:.1f} Q{cx - bw / 2:.1f},{y:.1f} {cx - bw / 2 + r:.1f},{y:.1f} "
                     f"H{cx + bw / 2 - r:.1f} Q{cx + bw / 2:.1f},{y:.1f} {cx + bw / 2:.1f},{y + r:.1f} V{base} Z' fill='{COL[g]}'/>")
            s.append(f"<text x='{cx:.1f}' y='{y - 5:.1f}' {FONT} font-size='11' font-weight='600' fill='{INK}' text-anchor='middle'>{fmt(v)}</text>")
        s.append(f"<text x='{cx:.1f}' y='{base + 15}' {FONT} font-size='10.5' fill='{INK2}' text-anchor='middle'>{g}</text>")
    return s


def generations():
    W, H = 900, 520
    pw, ph = 250, 230
    panels = [
        # title, unit, values, format, better
        ('CoreMark/MHz, same binary', 'v2 flags, RV32IM', [2.965, 3.145, 3.294], lambda v: f'{v:.3f}', 'higher is better'),
        ('Dhrystone', 'DMIPS/MHz, -O2 -fno-inline', [0.855, 0.889, 0.940], lambda v: f'{v:.3f}', 'higher is better'),
        ('CPI, CoreMark', 'each version’s build', [1.176, 1.169, 1.110], lambda v: f'{v:.3f}', 'lower is better'),
        ('Core Fmax, tt, reg-to-reg', 'MHz after layout', [87.1, None, 89.9], lambda v: f'{v:.1f}', 'higher is better'),
        ('Core area, synthesis', 'kµm², Sky130 HD', [236.523, 213.920, 212.453], lambda v: f'{v:.1f}', 'lower is better'),
        ('Whole SoC, Artix-7', 'k logic LUTs', [6.982, 13.916, 11.344], lambda v: f'{v:.1f}', 'lower is better'),
    ]
    s = [f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}'>",
         f"<rect width='{W}' height='{H}' fill='#ffffff'/>"]
    for i, p in enumerate(panels):
        x0 = 20 + (i % 3) * (pw + 50)
        y0 = 10 + (i // 3) * (ph + 30)
        s += panel(x0, y0, pw, ph, *p)
    s.append('</svg>')
    return '\n'.join(s)


def waterfall():
    """CoreMark/MHz from v1's published build to v2.1's, one step per cause."""
    steps = [('v1 build', 2.713, 'total'),
             ('compiler flags', 2.965 - 2.713, 'step'),     # v1 HW: -O2 2.713 -> v2 flags 2.965
             ('v2 hardware', 3.145 - 2.965, 'step'),        # same binary on v1 and v2
             ('Zba/Zbb', 3.218 - 3.145, 'step'),            # v2 published build
             ('v2.1 hardware', 3.390 - 3.218, 'step'),      # v2.1 published build
             ('v2.1 build', 3.390, 'total')]
    W, H = 900, 330
    x0, base, top = 70, 270, 40
    lo, hi = 2.5, 3.5
    def y(v): return base - (v - lo) / (hi - lo) * (base - top)
    s = [f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}'>",
         f"<rect width='{W}' height='{H}' fill='#ffffff'/>"]
    for t in (2.5, 2.75, 3.0, 3.25, 3.5):
        s.append(f"<line x1='{x0}' y1='{y(t):.1f}' x2='{W - 20}' y2='{y(t):.1f}' stroke='{GRID if t > lo else '#9aa3ad'}' stroke-width='1'/>")
        s.append(f"<text x='{x0 - 8}' y='{y(t) + 4:.1f}' {FONT} font-size='10' fill='{INK2}' text-anchor='end'>{t:.2f}</text>")
    s.append(f"<text x='{x0}' y='20' {FONT} font-size='10' fill='{INK2}'>CoreMark/MHz (axis starts at 2.5; step heights are to scale)</text>")
    n = len(steps)
    slot = (W - 20 - x0) / n
    bw = slot * 0.56
    run = 0.0
    prev_top = None
    for i, (name, v, kind) in enumerate(steps):
        cx = x0 + slot * i + slot / 2
        if kind == 'total':
            y1, y2 = y(v), base
            col = COL['v1'] if i == 0 else COL['v2.1']
            run = v
            label = f'{v:.3f}'
        else:
            y1, y2 = y(run + v), y(run)
            col = '#5F80A6'
            label = f'+{v:.3f}'
            run += v
        s.append(f"<rect x='{cx - bw / 2:.1f}' y='{y1:.1f}' width='{bw:.1f}' height='{y2 - y1:.1f}' fill='{col}'/>")
        if prev_top is not None:
            s.append(f"<line x1='{cx - slot + bw / 2:.1f}' y1='{prev_top:.1f}' x2='{cx - bw / 2:.1f}' y2='{prev_top:.1f}' "
                     f"stroke='#9aa3ad' stroke-width='1' stroke-dasharray='2 2'/>")
        prev_top = y(run)
        s.append(f"<text x='{cx:.1f}' y='{y1 - 6:.1f}' {FONT} font-size='11' font-weight='600' fill='{INK}' text-anchor='middle'>{label}</text>")
        s.append(f"<text x='{cx:.1f}' y='{base + 17}' {FONT} font-size='10.5' fill='{INK2}' text-anchor='middle'>{name}</text>")
    s.append('</svg>')
    return '\n'.join(s)


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    for name, fn in (('generations.svg', generations), ('coremark_steps.svg', waterfall)):
        with open(os.path.join(OUT, name), 'w') as f:
            f.write(fn())
        print('wrote', os.path.join(OUT, name))
