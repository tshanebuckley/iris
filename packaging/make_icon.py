"""Draw IRIS's icon (src/iris/assets/iris.png): an eye's iris, in the colours the app draws with
(nuclei blue, outlines yellow, ICP8 green). The .ico and .icns are made from this picture when the
desktop icon and the installers are built.

    pip install cairocffi
    python packaging/make_icon.py                 # writes src/iris/assets/iris.png (256 px)
    python packaging/make_icon.py OUT.png 1024    # another file or size
"""

import math
import sys
from pathlib import Path

import cairocffi as cairo

ASSET = Path(__file__).resolve().parents[1] / "src" / "iris" / "assets" / "iris.png"


def draw(size):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    c = cairo.Context(s)
    c.scale(size / 256, size / 256)
    # the tile
    x0, y0, w, r = 12, 12, 232, 44
    c.new_sub_path()
    far = x0 + w - r
    for cx, cy, a in ((far, y0 + r, -90), (far, far, 0), (x0 + r, far, 90), (x0 + r, y0 + r, 180)):
        c.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
    c.close_path()
    c.set_source_rgb(0x12 / 255, 0x1A / 255, 0x2B / 255)
    c.fill()
    cx = cy = 128
    R, rp = 86, 34  # the iris and the pupil
    # the iris: blue, lighter towards the pupil
    g = cairo.RadialGradient(cx, cy, rp, cx, cy, R)
    g.add_color_stop_rgb(0.0, 0x7C / 255, 0xA4 / 255, 1.0)
    g.add_color_stop_rgb(0.55, 0x4A / 255, 0x78 / 255, 1.0)
    g.add_color_stop_rgb(1.0, 0x2F / 255, 0x55 / 255, 0xD8 / 255)
    c.arc(cx, cy, R, 0, 2 * math.pi)
    c.set_source(g)
    c.fill()
    # its fibres: fine lines from the pupil outwards, alternately long and short
    c.save()
    c.arc(cx, cy, R - 4, 0, 2 * math.pi)
    c.clip()
    n = 48
    for i in range(n):
        a = 2 * math.pi * i / n
        r1 = rp + 7
        r2 = R - (10 if i % 2 else 22)
        c.move_to(cx + r1 * math.cos(a), cy + r1 * math.sin(a))
        c.line_to(cx + r2 * math.cos(a), cy + r2 * math.sin(a))
        c.set_line_width(2.4 if i % 2 == 0 else 1.6)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        c.set_source_rgba(0.82, 0.89, 1.0, 0.42 if i % 2 == 0 else 0.26)
        c.stroke()
    c.restore()
    # the outline, as the app draws a nucleus's
    c.arc(cx, cy, R, 0, 2 * math.pi)
    c.set_line_width(7)
    c.set_source_rgb(0xFF / 255, 0xD2 / 255, 0x4A / 255)
    c.stroke()
    # the pupil: dark, with a nucleus in it (green, as an ICP8+ one)
    c.arc(cx, cy, rp, 0, 2 * math.pi)
    c.set_source_rgb(0x0C / 255, 0x12 / 255, 0x20 / 255)
    c.fill()
    c.arc(cx, cy, rp - 9, 0, 2 * math.pi)
    c.set_source_rgb(0x3D / 255, 0xE0 / 255, 0x78 / 255)
    c.fill()
    # a highlight
    c.arc(cx - 30, cy - 34, 9, 0, 2 * math.pi)
    c.set_source_rgba(1, 1, 1, 0.9)
    c.fill()
    return s


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else str(ASSET)
    draw(int(sys.argv[2]) if len(sys.argv) > 2 else 256).write_to_png(out)
    print(out)
