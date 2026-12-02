"""Render a routed core GDS to two JPEG views (full die and a cell-level zoom) with KLayout.

usage: python3 render_layout.py <core.gds> <out_prefix>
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

# (gds layer, datatype, colour); Sky130 drawing layers, bottom of the stack first.
# A restrained palette: blue/violet for the dense lower metals, one warm colour for
# met2, teal for met3, and a pale straw colour kept for the met4/met5 power grid.
LAYERS = [
    (65, 20, 0x2e2440),   # diff
    (66, 20, 0x6a2838),   # poly
    (67, 20, 0x463a70),   # li1
    (68, 20, 0x3a58b8),   # met1
    (69, 20, 0x8a4a92),   # met2
    (70, 20, 0x2f8f9c),   # met3
    (71, 20, 0x7a74b4),   # met4
    (72, 20, 0xd8cc8a),   # met5 (power straps)
]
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
h = 10.0
set_layers(ZOOM_DITHER, True)
view.zoom_box(db.DBox(c.x - h, c.y - h, c.x + h, c.y + h))
view.save_image(f"{OUT}_zoom.png", 1200, 1200)

# KLayout writes PNG; the repo keeps JPEG (a third of the size for this kind of image).
from PIL import Image  # noqa: E402
for v in ("full", "zoom"):
    Image.open(f"{OUT}_{v}.png").convert("RGB").save(f"{OUT}_{v}.jpg", quality=88)
