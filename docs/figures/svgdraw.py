"""Tiny SVG drawing helper for the OnionSoC block diagrams.

Block diagrams are placed by hand (explicit coordinates) so that buses run straight and the
layout reads like a datasheet figure; an automatic layouter (Graphviz) is only used for the state
machines, where it does a good job. No third-party dependencies.
"""
from xml.sax.saxutils import escape

PALETTE = {
    "core":  ("#dbeafe", "#1d4ed8"),   # fill, stroke
    "mem":   ("#dcfce7", "#15803d"),
    "bus":   ("#ffedd5", "#c2410c"),
    "per":   ("#f3e8ff", "#7e22ce"),
    "acc":   ("#fee2e2", "#b91c1c"),
    "ctl":   ("#fef9c3", "#a16207"),
    "neu":   ("#f1f5f9", "#475569"),
    "reg":   ("#e2e8f0", "#334155"),
}
INK = "#1e293b"
FONT = "Helvetica, Arial, sans-serif"


class Diagram:
    def __init__(self, w, h, title=None):
        self.w, self.h = w, h
        self.items = []
        self.title = title

    # ---------------------------------------------------------------- primitives
    def text(self, x, y, s, size=12, anchor="middle", weight="normal", color=INK, italic=False):
        lines = s.split("\n")
        y0 = y - (len(lines) - 1) * size * 0.6
        for i, ln in enumerate(lines):
            st = ' font-style="italic"' if italic else ""
            self.items.append(
                f'<text x="{x:.1f}" y="{y0 + i * size * 1.2:.1f}" font-family="{FONT}" font-size="{size}" '
                f'text-anchor="{anchor}" dominant-baseline="middle" font-weight="{weight}" fill="{color}"{st}>'
                f"{escape(ln)}</text>")

    def box(self, x, y, w, h, label="", kind="neu", size=12, weight="normal", rx=8, dash=False, sub=None):
        fill, stroke = PALETTE[kind]
        d = ' stroke-dasharray="5,4"' if dash else ""
        self.items.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
                          f'stroke="{stroke}" stroke-width="1.6"{d}/>')
        if label:
            if sub:
                sl = sub.split("\n")
                ss = size - 2
                total = size * 1.3 + len(sl) * ss * 1.2
                top = y + h / 2 - total / 2
                self.text(x + w / 2, top + size * 0.6, label, size, weight="bold")
                for i, ln in enumerate(sl):
                    self.text(x + w / 2, top + size * 1.3 + ss * 0.6 + i * ss * 1.2, ln, ss, color="#334155")
            else:
                self.text(x + w / 2, y + h / 2, label, size, weight=weight)
        return (x, y, w, h)

    def group(self, x, y, w, h, label, kind="neu"):
        fill, stroke = PALETTE[kind]
        self.items.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" '
                          f'fill-opacity="0.35" stroke="{stroke}" stroke-width="1.2" stroke-dasharray="6,4"/>')
        self.text(x + 10, y - 9, label, 12, anchor="start", weight="bold", color=stroke)

    def reg(self, x, y, h, label=""):
        """Pipeline register: a tall thin bar."""
        self.items.append(f'<rect x="{x}" y="{y}" width="12" height="{h}" fill="#94a3b8" stroke="#334155" stroke-width="1.2"/>')
        if label:
            self.text(x + 6, y - 10, label, 10, color="#334155")

    def mux(self, x, y, h, label="", w=18):
        """Trapezoid multiplexer, inputs on the left."""
        p = f"{x},{y} {x + w},{y + h * 0.2} {x + w},{y + h * 0.8} {x},{y + h}"
        self.items.append(f'<polygon points="{p}" fill="#e2e8f0" stroke="#334155" stroke-width="1.4"/>')
        if label:
            self.text(x + w / 2, y + h + 10, label, 9, color="#334155")

    def wire(self, pts, label=None, lpos=0.5, color=INK, width=1.5, arrow=True, dash=False, both=False,
             lside="above", size=10):
        path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(pts))
        m = f' marker-end="url(#ah_{color[1:]})"' if arrow else ""
        if both:
            m += f' marker-start="url(#ahs_{color[1:]})"'
        d = ' stroke-dasharray="6,4"' if dash else ""
        self.items.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}"{d}{m}/>')
        self._markers.add(color)
        if label:
            # place on the longest segment
            segs = list(zip(pts, pts[1:]))
            (x1, y1), (x2, y2) = max(segs, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
            lx, ly = x1 + (x2 - x1) * lpos, y1 + (y2 - y1) * lpos
            if y1 == y2:
                ly += -8 if lside == "above" else 10
                self.text(lx, ly, label, size, color=color)
            else:
                self.text(lx + (6 if lside != "left" else -6), ly, label, size,
                          anchor="start" if lside != "left" else "end", color=color)

    _markers = set()

    def dot(self, x, y, color=INK):
        self.items.append(f'<circle cx="{x}" cy="{y}" r="3.5" fill="{color}"/>')

    def note(self, x, y, s, size=10, anchor="start", color="#475569"):
        self.text(x, y, s, size, anchor=anchor, color=color, italic=True)

    # ---------------------------------------------------------------- output
    def svg(self):
        defs = []
        for c in sorted(self._markers):
            defs.append(f'<marker id="ah_{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" '
                        f'markerHeight="10" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
            defs.append(f'<marker id="ahs_{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" '
                        f'markerHeight="10" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}">\n<defs>{"".join(defs)}</defs>\n'
                f'<rect width="{self.w}" height="{self.h}" fill="white"/>\n')
        body = []
        if self.title:
            body.append(f'<text x="{self.w / 2}" y="24" font-family="{FONT}" font-size="17" font-weight="bold" '
                        f'text-anchor="middle" fill="{INK}">{escape(self.title)}</text>')
        return head + "\n".join(body + self.items) + "\n</svg>\n"

    def save(self, path):
        with open(path, "w") as f:
            f.write(self.svg())
        Diagram._markers = set()
