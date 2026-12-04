"""Render a routed core GDS to two JPEG views (full die and a cell-level zoom) with KLayout.

usage: python3 render_layout.py <core.gds> <out_prefix> [sky130|ihp|asap7]
       writes <out_prefix>_full.jpg and <out_prefix>_zoom.jpg (1200 x 1200)

Layers are drawn from the bottom of the stack up, each with a fixed colour, on a dark
background: diffusion/poly (low contrast), local interconnect, met1-met4, and met5 power straps.
Full view: every layer hatched and opaque. Drawn transparent, the dense lower metals of a whole
die add up to near-white; opaque hatching keeps each layer's colour and lets lower layers show
between the hatch lines. Zoom: transparent, so the cell outlines under the metal stay visible.
The zoom is a 20 um square at the centre of the die, where cell outlines and the lower
metals are readable.
"""
import sys
import klayout.db as db
import klayout.lay as lay

GDS, OUT = sys.argv[1], sys.argv[2]

# (gds layer, datatype, colour), bottom of the stack first, per PDK. One palette for all
# three nodes: low-contrast device layers, blue/violet for the dense lower metals, one warm
# colour for metal 2, teal for metal 3, and a pale straw colour for the top power grid.
PDK = sys.argv[3] if len(sys.argv) > 3 else "sky130"
LAYERS = {
    "sky130": [
        (65, 20, 0x2e2440),   # diff
        (66, 20, 0x6a2838),   # poly
        (67, 20, 0x463a70),   # li1
        (68, 20, 0x3a58b8),   # met1
        (69, 20, 0x8a4a92),   # met2
        (70, 20, 0x2f8f9c),   # met3
        (71, 20, 0x7a74b4),   # met4
        (72, 20, 0xd8cc8a),   # met5 (power straps)
    ],
    "ihp": [                  # IHP SG13G2
        (1, 0, 0x2e2440),     # Activ
        (5, 0, 0x6a2838),     # GatPoly
        (8, 0, 0x3a58b8),     # Metal1
        (10, 0, 0x8a4a92),    # Metal2
        (30, 0, 0x2f8f9c),    # Metal3
        (50, 0, 0x7a74b4),    # Metal4
        (67, 0, 0x5f6fa8),    # Metal5
        (126, 0, 0xd8cc8a),   # TopMetal1 (power straps)
        (134, 0, 0xc9b46a),   # TopMetal2
    ],
    "asap7": [                # ASAP7 (predictive)
        (7, 0, 0x6a2838),     # gate
        (19, 0, 0x3a58b8),    # M1
        (20, 0, 0x8a4a92),    # M2
        (30, 0, 0x2f8f9c),    # M3
        (40, 0, 0x7a74b4),    # M4
        (50, 0, 0x4f5f98),    # M5
        (60, 0, 0x6f86b8),    # M6 (signal routing and power straps)
        (70, 0, 0xd8cc8a),    # M7
    ],
}[PDK]
# Zoom window: 20 um square on the 130 nm nodes, 4 um on ASAP7 (cells are ~20x smaller in area)
ZOOM_HALF = 2.0 if PDK == "asap7" else 10.0
# KLayout stipples: 0 solid, 1 hollow (outline only), 2+ dot/hatch patterns.
FULL_DITHER, ZOOM_DITHER = 5, 5   # hatched and opaque in the full view, so the stack does not wash out

view = lay.LayoutView()
view.set_config("background-color", "#0b0e14")
view.set_config("grid-visible", "false")
view.set_config("text-visible", "false")
view.load_layout(GDS, True)
view.max_hier()
def set_layers(dither, transparent):
    view.clear_layers()
    for ln, dt, col in LAYERS:
        p = lay.LayerPropertiesNode()
        p.source = f"{ln}/{dt}@1"
        p.fill_color = col
        p.frame_color = col
        p.dither_pattern = dither
        p.transparent = transparent
        view.insert_layer(view.end_layers(), p)

ly = view.cellview(0).layout()
box = view.cellview(0).cell.dbbox()
set_layers(FULL_DITHER, False)
view.zoom_box(box)
view.save_image(f"{OUT}_full.png", 1200, 1200)

c = box.center()
h = ZOOM_HALF
set_layers(ZOOM_DITHER, True)
view.zoom_box(db.DBox(c.x - h, c.y - h, c.x + h, c.y + h))
view.save_image(f"{OUT}_zoom.png", 1200, 1200)

# KLayout writes PNG; the repo keeps JPEG (a third of the size for this kind of image).
from PIL import Image  # noqa: E402
for v in ("full", "zoom"):
    Image.open(f"{OUT}_{v}.png").convert("RGB").save(f"{OUT}_{v}.jpg", quality=88)
