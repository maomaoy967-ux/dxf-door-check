"""Synthetic DXF generator and Pillow schematic preview for dxf-door-check."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Sequence

import ezdxf
from ezdxf import units
from PIL import Image, ImageDraw, ImageFont


def generate_demo_dxf(
    out_path: str | Path,
    old_left: float = 5400.0,
    old_width: float = 900.0,
    new_left: float = 5400.0,
    new_width: float = 1200.0,
    wall_y: float = 6900.0,
    switch_positions: Sequence[tuple[float, float]] = ((6450.0, 6900.0),),
    include_cn_style: bool = False,
    room_label: str = "Synthetic Plan Demo",
) -> Path:
    """Build a completely synthetic architectural-style DXF for reproducible demos/tests.

    Hinge stays at (old_left or new_left, wall_y); door swing arcs open 0..90 degrees.
    Switches are INSERT references to block 'S1' on layer E-301.
    """
    p = Path(out_path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.new("R2013", setup=True, units=units.MM)
    msp = doc.modelspace()

    for name, color in (("A-WALL", 7), ("A-301-V1", 4), ("A-301-V2", 5),
                       ("E-301", 3), ("G-DIMS", 2), ("G-TEXT", 7)):
        if name not in doc.layers:
            doc.layers.add(name, color=color)
    if include_cn_style and "CN" not in doc.styles:
        doc.styles.add("CN", font="simhei.ttf")

    # Switch block definition (small rectangle + circle inside)
    if "S1" not in doc.blocks:
        blk = doc.blocks.new(name="S1")
        blk.add_lwpolyline([(-90, -90), (90, -90), (90, 90), (-90, 90)], close=True)
        blk.add_circle((0, 0), 35)
        blk.add_line((-90, 0), (90, 0))
        blk.add_line((0, -90), (0, 90))

    # Synthetic room outline with a wall along wall_y spanning x in [3000, 9000]
    room_l, room_r, room_b = 3000.0, 9000.0, 3000.0
    top_span_right = max(old_left + old_width, new_left + new_width)
    # Wall segments leaving gaps for new opening (topological separation drawn on A-WALL)
    msp.add_lwpolyline([(room_l, room_b), (room_l, wall_y), (new_left, wall_y)], dxfattribs={"layer": "A-WALL"})
    msp.add_lwpolyline([(top_span_right, wall_y), (room_r, wall_y)], dxfattribs={"layer": "A-WALL"})
    msp.add_lwpolyline([(room_l, room_b), (room_r, room_b)], dxfattribs={"layer": "A-WALL"})

    # Door layers: ARC swing + LWPOLYLINE closed leaf + TEXT tag
    for layer, left, width, tag in (("A-301-V1", old_left, old_width, f"M{int(old_width):03d}"),
                                    ("A-301-V2", new_left, new_width, f"M{int(new_width):03d}")):
        msp.add_arc(center=(left, wall_y), radius=width, start_angle=0, end_angle=90, dxfattribs={"layer": layer})
        msp.add_lwpolyline([(left, wall_y), (left + width, wall_y)], dxfattribs={"layer": layer})
        msp.add_lwpolyline([(left + width, wall_y), (left + width, wall_y + 60), (left, wall_y + 60)],
                           dxfattribs={"layer": layer})
        msp.add_text(tag, height=120, dxfattribs={"layer": layer}).set_placement((left + width / 2, wall_y + 220))

    # Switch block inserts on E-301
    for sx, sy in switch_positions:
        msp.add_blockref("S1", (sx, sy), dxfattribs={"layer": "E-301"})

    # Linear dimensions on G-DIMS (to prove AI markings never alter original dimensions)
    msp.add_linear_dim(base=(old_left, wall_y - 600), p1=(old_left, wall_y),
                       p2=(old_left + old_width, wall_y), dimstyle="EZDXF",
                       dxfattribs={"layer": "G-DIMS"}).render()
    msp.add_linear_dim(base=(new_left, wall_y - 1000), p1=(new_left, wall_y),
                       p2=(new_left + new_width, wall_y), dimstyle="EZDXF",
                       dxfattribs={"layer": "G-DIMS"}).render()
    msp.add_linear_dim(base=(room_l - 500, room_b), p1=(room_l, room_b),
                       p2=(room_l, wall_y), angle=90, dimstyle="EZDXF",
                       dxfattribs={"layer": "G-DIMS"}).render()

    msp.add_text(room_label, height=180, dxfattribs={"layer": "G-TEXT"}).set_placement((room_l + 200, wall_y + 900))
    doc.saveas(p)
    return p


def _font(size: int):
    candidates = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for c in candidates:
        if Path(c).is_file():
            try:
                return ImageFont.truetype(c, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def render_preview(report: dict[str, Any], out_png: str | Path, width: int = 1600, height: int = 950) -> Path:
    """Draw a clean 2D schematic (not a CAD renderer) for quick visual inspection."""
    p = Path(out_png).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (width, height), "#FFFFFF")
    draw = ImageDraw.Draw(im)
    f_title = _font(32)
    f_sub = _font(20)
    f_small = _font(18)

    od = report["doors"]["original"]
    nd = report["doors"]["proposed"]
    switches = report["switches"]

    xs = [od["left"], od["right"], nd["left"], nd["right"]] + [s["x"] for s in switches]
    ys = [od["y"], nd["y"], od["y"] + od["width"], nd["y"] + nd["width"]] + [s["y"] for s in switches]
    xmin, xmax = min(xs) - 700, max(xs) + 1600
    ymin, ymax = min(ys) - 800, max(ys) + 450
    avail_w, avail_h = width - 240, height - 320
    scale = min(avail_w / max(1.0, xmax - xmin), avail_h / max(1.0, ymax - ymin))
    ox = (width - (xmax - xmin) * scale) / 2 - xmin * scale
    top_y = height - 110

    def sx(x: float) -> float:
        return ox + x * scale

    def sy(y: float) -> float:
        return top_y - (y - ymin) * scale

    draw.text((60, 35), "Door Opening vs. Switch Conflict Check (Schematic)", fill="#0F172A", font=f_title)
    draw.text((60, 85),
              f"Original: [{od['left']}, {od['right']}] (W={od['width']}mm)   Proposed: [{nd['left']}, {nd['right']}] (W={nd['width']}mm)   New conflicts: {report['conflict_count']}",
              fill="#334155", font=f_sub)

    # New opening band and overlap region
    y0 = od["y"]
    draw.rectangle((sx(nd["left"]), sy(y0) - 38, sx(nd["right"]), sy(y0) + 38), fill="#DBEAFE", outline="#2563EB", width=2)
    # Newly added opening area
    if nd["right"] > od["right"]:
        draw.rectangle((sx(od["right"]), sy(y0) - 38, sx(nd["right"]), sy(y0) + 38), fill="#FEF3C7", outline="#D97706", width=1)
    # Old opening band
    draw.rectangle((sx(od["left"]), sy(y0) - 12, sx(od["right"]), sy(y0) + 12), fill="#1D4ED8")
    # Wall lines outside new opening
    draw.line([(sx(xmin), sy(y0)), (sx(nd["left"]), sy(y0))], fill="#475569", width=8)
    draw.line([(sx(nd["right"]), sy(y0)), (sx(xmax), sy(y0))], fill="#475569", width=8)

    # Draw swing arcs approximately (quarter circle polyline)
    for d, color in ((od, "#0EA5E9"), (nd, "#1E3A8A")):
        pts = []
        for deg in range(0, 91, 3):
            rad = math.radians(deg)
            pts.append((sx(d["left"] + d["width"] * math.cos(rad)), sy(d["y"] + d["width"] * math.sin(rad))))
        draw.line(pts, fill=color, width=2)

    # Boundary ticks with labels placed below the conflict circle radius so they never collide
    label_y = sy(y0) + max(48.0, 196 * scale + 28)
    for label, x in (("old L", od["left"]), ("old R", od["right"]), ("new R", nd["right"])):
        px = sx(x)
        draw.line([(px, sy(y0) - 30), (px, sy(y0) + 30)], fill="#1E293B", width=2)
        draw.text((px - 24, label_y), f"{label}\n{x:.0f}", fill="#1E293B", font=f_small)

    for s in switches:
        cx, cy = sx(s["x"]), sy(s["y"])
        r = 196 * scale
        if r < 14:
            r = 14
        col = "#DC2626" if s["new_conflict"] else ("#64748B" if s["status"] == "existing_overlap" else "#16A34A")
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=col, width=4)
        draw.rectangle((cx - 6, cy - 6, cx + 6, cy + 6), fill=col)
        tag = f"{s['block']} ({s['x']:.0f}) " + (f"+{s['penetration_depth_mm']:.0f}mm" if s["new_conflict"] else s["status"])
        draw.text((cx + r + 8, cy - 44), tag, fill=col, font=f_sub)

    draw.text((60, height - 50), "Note: schematic preview only (NOT a CAD export). Exact geometry & verification are in report.json.",
              fill="#64748B", font=f_small)
    im.save(p)
    return p
