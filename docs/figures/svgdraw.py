"""Small SVG drawing kit for the OnionSoC block diagrams.

Why hand placement: block diagrams read best when buses run straight and the layout follows
the data flow, the way a datasheet figure does. Graphviz is used only for the state machines.

Rules this kit enforces (and `check_figures.js` verifies on the rendered SVG):
  * every wire starts and ends on a block edge, a pin, a net flag or another wire
    (a T-junction gets a dot automatically), so nothing dangles;
  * wires run orthogonally; where two wires cross without connecting, the horizontal one
    jumps over the vertical one (a "hop"), so a crossing is never mistaken for a joint;
  * labels sit on a white halo and must not overlap blocks, wires or other labels.

Style: one neutral grey family for blocks plus three Okabe-Ito accents, which stay
distinguishable for the common colour-vision deficiencies:
  blue        #0072B2  system bus (AXI)
  vermillion  #D55E00  control: interrupts, redirects, stalls, resets
  green       #009E73  forwarding / write-back paths (core figures only)
Blocks added in v2 carry a small "v2" tag, blocks added or changed in v2.1 a "v2.1" tag.
"""
from xml.sax.saxutils import escape

INK = "#1f2328"
MUTED = "#57606a"
LINE = "#3d444d"
BLUE = "#0072b2"
VERM = "#d55e00"
GREEN = "#009e73"
FONT = "Inter, 'Helvetica Neue', Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', 'DejaVu Sans Mono', Menlo, Consolas, monospace"

# fill, stroke, stroke-width
KIND = {
    "blk": ("#f6f8fa", LINE, 1.3),     # logic block
    "mem": ("#e7ebef", LINE, 1.3),     # RAM / ROM / FIFO / register array
    "key": ("#e8f1f8", BLUE, 1.6),     # the block a figure is about
    "bus": ("#ffffff", BLUE, 1.6),     # interconnect blocks
    "ctl": ("#fdf1e8", VERM, 1.3),     # control blocks (FSMs, hazard/stall logic)
    "ext": ("#ffffff", MUTED, 1.2),    # outside the SoC / testbench only
}
# wire kinds: colour, width, dash
WIRE = {
    "data": (INK, 1.3, None),
    "bus": (BLUE, 3.2, None),
    "bus_s": (BLUE, 1.8, None),
    "ctl": (VERM, 1.3, None),
    "fwd": (GREEN, 1.5, None),
    "wb": (GREEN, 1.5, "6 3"),
    "pin": (LINE, 1.3, None),
    "aux": (MUTED, 1.1, "4 3"),
}


# version tags on blocks: v2 in vermillion, v2.1 in the dark blue-grey of the lines,
# v2.2 in the green accent (the v2.2 figures carry only this tag, so it never meets the others).
TAG = {"v2": VERM, "v2.1": "#3d4f66", "v2.2": GREEN}


def _tag_w(tag):
    return 21 if len(tag) <= 2 else 29


def _tw(s, size, mono=False):
    """Approximate text width (only used for auto label placement; the checker measures)."""
    return len(s) * size * (0.61 if mono else 0.56)


class Box:
    def __init__(self, x, y, w, h, bid):
        self.x, self.y, self.w, self.h, self.id = x, y, w, h, bid

    @property
    def r(self):
        return self.x + self.w

    @property
    def b(self):
        return self.y + self.h

    @property
    def cx(self):
        return self.x + self.w / 2

    @property
    def cy(self):
        return self.y + self.h / 2

    # points on the edges (absolute coordinate along the edge, or a fraction 0..1)
    def L(self, y=None, f=None):
        return (self.x, self._v(y, f))

    def R(self, y=None, f=None):
        return (self.r, self._v(y, f))

    def T(self, x=None, f=None):
        return (self._u(x, f), self.y)

    def B(self, x=None, f=None):
        return (self._u(x, f), self.b)

    def _v(self, y, f):
        if y is None:
            y = self.y + self.h * (0.5 if f is None else f)
        assert self.y <= y <= self.b, (self.id, "port y outside edge", y)
        return y

    def _u(self, x, f):
        if x is None:
            x = self.x + self.w * (0.5 if f is None else f)
        assert self.x <= x <= self.r, (self.id, "port x outside edge", x)
        return x


class Diagram:
    def __init__(self, w, h, title, subtitle=None):
        self.w, self.h = w, h
        self.title, self.subtitle = title, subtitle
        self.under, self.items, self.over = [], [], []
        self.wires = []
        self.markers = set()
        self.n = 0

    def _id(self, p):
        self.n += 1
        return f"{p}{self.n}"

    # ------------------------------------------------------------------ text
    def text(self, x, y, s, size=11, anchor="middle", weight=400, color=INK, mono=False,
             italic=False, owner=None, halo=True, dest=None):
        lines = s.split("\n")
        lh = size * 1.25
        y0 = y - (len(lines) - 1) * lh / 2
        fam = MONO if mono else FONT
        attrs = f' data-owner="{owner}"' if owner else ""
        h = ' paint-order="stroke" stroke="#ffffff" stroke-width="3.2" stroke-linejoin="round"' if halo else ""
        st = ' font-style="italic"' if italic else ""
        out = dest if dest is not None else self.over
        for i, ln in enumerate(lines):
            out.append(f'<text x="{x:.1f}" y="{y0 + i * lh:.1f}" font-family="{fam}" font-size="{size}" '
                       f'font-weight="{weight}" text-anchor="{anchor}" dominant-baseline="central" '
                       f'fill="{color}"{st}{h}{attrs}>{escape(ln)}</text>')

    def label(self, x, y, s, size=10.5, anchor="start", color=INK, mono=True, **kw):
        self.text(x, y, s, size, anchor=anchor, color=color, mono=mono, **kw)

    def note(self, x, y, s, size=11, anchor="start"):
        self.text(x, y, s, size, anchor=anchor, color=MUTED, halo=False)

    # ------------------------------------------------------------------ shapes
    def box(self, x, y, w, h, title="", sub=None, kind="blk", new=False, size=13, sub_size=10.5,
            mono_sub=False, rx=5, title_mono=False, valign="middle"):
        bid = self._id("b")
        fill, stroke, sw = KIND[kind]
        dash = ' stroke-dasharray="5 3"' if kind == "ext" else ""
        self.items.append(f'<rect data-box="{bid}" x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
                          f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{dash}/>')
        if new:
            tag = "v2" if new is True else new
            tw = _tag_w(tag)
            self.items.append(f'<rect x="{x + w - tw - 4}" y="{y + 4}" width="{tw}" height="13" rx="3" '
                              f'fill="{TAG[tag]}"/>')
            self.text(x + w - 4 - tw / 2, y + 10.5, tag, 9, weight=700, color="#ffffff", owner=bid, halo=False,
                      dest=self.items)
        if title or sub:
            subl = sub.split("\n") if sub else []
            th = size * 1.25 if title else 0
            sh = len(subl) * sub_size * 1.3
            tot = th + sh + (3 if title and subl else 0)
            top = y + (h - tot) / 2 if valign == "middle" else y + 10
            if title:
                self.text(x + w / 2, top + th / 2, title, size, weight=600, owner=bid, halo=False,
                          mono=title_mono, dest=self.items)
            for i, ln in enumerate(subl):
                self.text(x + w / 2, top + th + (3 if title else 0) + sub_size * 1.3 * (i + 0.5), ln, sub_size,
                          color=MUTED, owner=bid, halo=False, mono=mono_sub, dest=self.items)
        return Box(x, y, w, h, bid)

    def group(self, x, y, w, h, label, pos="tl"):
        self.under.append(f'<rect data-group="1" x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="#fbfcfd" '
                          f'stroke="#aab3bd" stroke-width="1" stroke-dasharray="6 4"/>')
        lx = x + 10 if pos[1] == "l" else x + w - 10
        ly = y + 13 if pos[0] == "t" else y + h - 12
        self.text(lx, ly, label, 11, anchor="start" if pos[1] == "l" else "end", weight=600, color=MUTED,
                  halo=False, owner="grp")

    def chip(self, x, y, w, h, label):
        self.under.append(f'<rect data-group="1" x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="none" '
                          f'stroke="{LINE}" stroke-width="2"/>')
        self.text(x + 12, y + 14, label, 12, anchor="start", weight=700, color=LINE, halo=False, owner="grp")

    def mux(self, x, y, h, w=16, label=None):
        bid = self._id("m")
        c = min(10, h * .2)
        p = f"{x},{y} {x + w},{y + c} {x + w},{y + h - c} {x},{y + h}"
        self.items.append(f'<polygon data-box="{bid}" data-bbox="{x},{y},{w},{h}" points="{p}" fill="#eef1f4" '
                          f'stroke="{LINE}" stroke-width="1.3"/>')
        if label:
            self.text(x + w / 2, y + h + 9, label, 9.5, color=MUTED, mono=True, owner=bid + "lbl")
        return Box(x, y, w, h, bid)

    def regbar(self, x, y, h, label=None, w=10):
        bid = self._id("r")
        self.items.append(f'<rect data-box="{bid}" x="{x}" y="{y}" width="{w}" height="{h}" fill="#c9d1d9" '
                          f'stroke="{LINE}" stroke-width="1.2"/>')
        self.items.append(f'<path d="M{x + 1},{y + h - 2} L{x + w / 2},{y + h - 8} L{x + w - 1},{y + h - 2}" fill="none" '
                          f'stroke="{LINE}" stroke-width="1"/>')
        if label:
            self.text(x + w + 4, y + h - 8, label, 10, anchor="start", color=MUTED, mono=True, owner=bid + "lbl")
        return Box(x, y, w, h, bid)

    def op(self, x, y, r, sym):
        """Round operator (+, =, ≥ ...). Edge points via the returned Box (square bounding box)."""
        bid = self._id("o")
        self.items.append(f'<rect data-box="{bid}" x="{x - r}" y="{y - r}" width="{2 * r}" height="{2 * r}" '
                          f'rx="{r}" fill="#ffffff" stroke="{LINE}" stroke-width="1.3"/>')
        self.text(x, y + 0.5, sym, 14, weight=600, owner=bid, halo=False, dest=self.items)
        return Box(x - r, y - r, 2 * r, 2 * r, bid)

    def pin(self, x, y, name, side="r"):
        """Chip pin on the boundary: a small square, name outside. Wires end on its edge."""
        bid = self._id("p")
        s = 8
        self.items.append(f'<rect data-box="{bid}" data-term="1" x="{x - s / 2}" y="{y - s / 2}" width="{s}" '
                          f'height="{s}" fill="#ffffff" stroke="{LINE}" stroke-width="1.3"/>')
        if side == "r":
            self.text(x + 9, y, name, 10.5, anchor="start", mono=True, owner=bid + "lbl")
        else:
            self.text(x - 9, y, name, 10.5, anchor="end", mono=True, owner=bid + "lbl")
        return Box(x - s / 2, y - s / 2, s, s, bid)

    def flag(self, x, y, name, side="r", color=INK):
        """Net flag (off-sheet connector): the net continues wherever the same name appears."""
        bid = self._id("f")
        w = _tw(name, 10, True) + 16
        h = 16
        if side == "r":     # wire comes from the left, flag points right
            p = f"{x},{y - h / 2} {x + w - 6},{y - h / 2} {x + w},{y} {x + w - 6},{y + h / 2} {x},{y + h / 2}"
            tx = x + 5
            bb = (x, y - h / 2)
        else:               # wire comes from the right, flag points left
            p = f"{x},{y - h / 2} {x - w + 6},{y - h / 2} {x - w},{y} {x - w + 6},{y + h / 2} {x},{y + h / 2}"
            tx = x - w + 10
            bb = (x - w, y - h / 2)
        self.items.append(f'<polygon data-box="{bid}" data-term="1" data-bbox="{bb[0]},{bb[1]},{w},{h}" points="{p}" '
                          f'fill="#ffffff" stroke="{color}" stroke-width="1.2"/>')
        self.text(tx, y, name, 10, anchor="start", mono=True, color=color, owner=bid, halo=False, dest=self.items)
        return Box(bb[0], bb[1], w, h, bid)

    # ------------------------------------------------------------------ wires
    def wire(self, pts, kind="data", arrow="end", label=None, lpos=None, lside="above", lsize=10.5,
             bits=None, bpos=None, hop=True, lmono=True, color=None):
        """pts: orthogonal polyline. label goes on the longest horizontal segment unless
        lpos=(x, y[, anchor]) is given. bits: bus width, drawn as a slash plus the number."""
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            assert x1 == x2 or y1 == y2, ("wire not orthogonal", pts)
        wid = self._id("w")
        col, sw, dash = WIRE[kind]
        if color:
            col = color
        self.wires.append(dict(id=wid, pts=[tuple(map(float, p)) for p in pts], col=col, sw=sw, dash=dash,
                               arrow=arrow, hop=hop, kind=kind))
        lcol = col if kind not in ("data", "pin") else INK
        if label:
            if lpos:
                lx, ly = lpos[0], lpos[1]
                anchor = lpos[2] if len(lpos) > 2 else "start"
            else:
                segs = list(zip(pts, pts[1:]))
                hs = [s for s in segs if s[0][1] == s[1][1]] or segs
                (x1, y1), (x2, y2) = max(hs, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
                if y1 == y2:
                    lx, ly, anchor = (x1 + x2) / 2, y1 + (-9 if lside == "above" else 10), "middle"
                else:
                    lx, ly = x1 + (7 if lside != "left" else -7), (y1 + y2) / 2
                    anchor = "start" if lside != "left" else "end"
            self.text(lx, ly, label, lsize, anchor=anchor, color=lcol, mono=lmono, owner=wid)
        if bits:
            segs = list(zip(pts, pts[1:]))
            si, f = bpos if isinstance(bpos, tuple) else (0, 0.5 if bpos is None else bpos)
            (x1, y1), (x2, y2) = segs[si]
            bx, by = x1 + (x2 - x1) * f, y1 + (y2 - y1) * f
            self.over.append(f'<path d="M{bx - 4},{by + 5} L{bx + 4},{by - 5}" stroke="{col}" stroke-width="1.2"/>')
            bc = MUTED if kind in ("data", "pin") else col
            if y1 == y2:
                self.text(bx + 2, by + 11, str(bits), 9, anchor="start", color=bc, mono=True, owner=wid)
            else:
                self.text(bx + 7, by + 7, str(bits), 9, anchor="start", color=bc, mono=True, owner=wid)
        return wid

    # ------------------------------------------------------------------ output
    def _marker(self, col, big):
        mid = f"a{'B' if big else ''}_{col[1:]}"
        self.markers.add((mid, col, big))
        return mid

    @staticmethod
    def _on_interior(p, a, b):
        (x, y), (x1, y1), (x2, y2) = p, a, b
        if x1 == x2 == x and min(y1, y2) < y < max(y1, y2):
            return True
        if y1 == y2 == y and min(x1, x2) < x < max(x1, x2):
            return True
        return False

    def _render_wires(self):
        out, dots = [], []
        for w in self.wires:
            for end in (w["pts"][0], w["pts"][-1]):
                for o in self.wires:
                    if o is w:
                        continue
                    segs = list(zip(o["pts"], o["pts"][1:]))
                    if any(self._on_interior(end, a, b) for a, b in segs) or end in o["pts"][1:-1]:
                        dots.append((end, o["col"]))
                        break
        vsegs = []
        for w in self.wires:
            for a, b in zip(w["pts"], w["pts"][1:]):
                if a[0] == b[0]:
                    vsegs.append((w["id"], a[0], min(a[1], b[1]), max(a[1], b[1])))
        for w in self.wires:
            pts = w["pts"]
            d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
            for a, b in zip(pts, pts[1:]):
                if a[1] == b[1] and w["hop"]:
                    y = a[1]
                    lo, hi = min(a[0], b[0]), max(a[0], b[0])
                    xs = sorted({vx for (vid, vx, y1, y2) in vsegs
                                 if vid != w["id"] and lo + 6 < vx < hi - 6 and y1 + 0.5 < y < y2 - 0.5})
                    if b[0] < a[0]:
                        xs = xs[::-1]
                    s = 1 if b[0] > a[0] else -1
                    r = 4.5
                    for vx in xs:
                        d += f" L{vx - s * r:.1f},{y:.1f} A{r},{r} 0 0 {1 if s > 0 else 0} {vx + s * r:.1f},{y:.1f}"
                d += f" L{b[0]:.1f},{b[1]:.1f}"
            big = w["sw"] > 2
            m = ""
            if w["arrow"] in ("end", "both"):
                m += f' marker-end="url(#{self._marker(w["col"], big)})"'
            if w["arrow"] in ("start", "both"):
                m += f' marker-start="url(#{self._marker(w["col"], big)})"'
            dash = f' stroke-dasharray="{w["dash"]}"' if w["dash"] else ""
            ptsattr = " ".join(f"{x:g},{y:g}" for x, y in pts)
            out.append(f'<path data-wire="{w["id"]}" data-pts="{ptsattr}" d="{d}" fill="none" stroke="{w["col"]}" '
                       f'stroke-width="{w["sw"]}" stroke-linejoin="round"{dash}{m}/>')
        for (x, y), col in dots:
            out.append(f'<circle cx="{x}" cy="{y}" r="3.2" fill="{col}"/>')
        return out

    def legend(self, x, y, entries, size=10.5):
        """entries: list of (wire kind or 'v2', text), drawn left to right."""
        cx = x
        for kind, txt in entries:
            if kind in TAG:
                tw = _tag_w(kind)
                self.over.append(f'<rect x="{cx}" y="{y - 6.5}" width="{tw}" height="13" rx="3" fill="{TAG[kind]}"/>')
                self.text(cx + tw / 2, y, kind, 9, weight=700, color="#ffffff", halo=False, owner="legend")
                cx += tw + 6
            else:
                col, sw, dash = WIRE[kind]
                dd = f' stroke-dasharray="{dash}"' if dash else ""
                self.over.append(f'<path d="M{cx},{y} L{cx + 26},{y}" stroke="{col}" stroke-width="{sw}"{dd}/>')
                cx += 32
            self.text(cx, y, txt, size, anchor="start", color=MUTED, halo=False, owner="legend")
            cx += _tw(txt, size) + 22

    def svg(self):
        wires = self._render_wires()
        defs = []
        for mid, col, big in sorted(self.markers):
            s = 11 if big else 8
            defs.append(f'<marker id="{mid}" viewBox="0 0 10 10" refX="10" refY="5" markerUnits="userSpaceOnUse" '
                        f'markerWidth="{s}" markerHeight="{s}" orient="auto-start-reverse">'
                        f'<path d="M0,0 L10,5 L0,10 z" fill="{col}"/></marker>')
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">\n<defs>{"".join(defs)}</defs>\n'
                f'<rect width="{self.w}" height="{self.h}" fill="#ffffff"/>\n')
        t = [f'<text data-owner="title" x="24" y="32" font-family="{FONT}" font-size="18" font-weight="700" '
             f'fill="{INK}">{escape(self.title)}</text>']
        if self.subtitle:
            t.append(f'<text data-owner="title" x="24" y="52" font-family="{FONT}" font-size="12" '
                     f'fill="{MUTED}">{escape(self.subtitle)}</text>')
        return head + "\n".join(t + self.under + self.items + wires + self.over) + "\n</svg>\n"

    def save(self, path):
        with open(path, "w") as f:
            f.write(self.svg())
