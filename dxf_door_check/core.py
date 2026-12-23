"""Core geometric conflict detection and non-destructive DXF annotation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf.enums import TextEntityAlignment as TA


class DoorCheckError(RuntimeError):
    """Input DXF missing expected layers/entities or failed post-save verification."""


def sha256_file(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _round(v: float) -> float:
    r = round(float(v), 3)
    return int(r) if r == int(r) else r


def find_door(msp, layer: str, role_cn: str) -> dict[str, Any]:
    """Extract a door swing ARC + optional Mxxxx label on a given layer."""
    if layer not in msp.doc.layers:
        raise DoorCheckError(f"{role_cn}图层 {layer!r} 在 DXF 中不存在（请检查 --old-layer / --new-layer）")
    group = [e for e in msp if e.dxf.layer == layer]
    if not group:
        raise DoorCheckError(f"{role_cn}图层 {layer!r} 中没有任何实体")
    arcs = [e for e in group if e.dxftype() == "ARC"]
    if len(arcs) != 1:
        raise DoorCheckError(
            f"{role_cn}图层 {layer!r} 中找到 {len(arcs)} 个 ARC 弧线，期望恰好 1 个门扇开启弧；"
            "若图纸结构不同请先把门弧单独放到一个图层。"
        )
    arc = arcs[0]
    cx, cy = float(arc.dxf.center.x), float(arc.dxf.center.y)
    r = float(arc.dxf.radius)
    # Closed door leaf endpoint = whichever of start_point / end_point is further from hinge center x.
    closed_x = max((float(arc.start_point.x), float(arc.end_point.x)), key=lambda x: abs(x - cx))
    left, right = _round(min(cx, closed_x)), _round(max(cx, closed_x))
    y = _round(cy)

    tags = [e for e in group if e.dxftype() == "TEXT" and e.dxf.text.strip().startswith("M")]
    tag_text = tags[0].dxf.text.strip() if tags else layer
    return {
        "layer": layer,
        "ref": tag_text,
        "left": left,
        "right": right,
        "y": y,
        "width": _round(right - left),
        "arc_radius": _round(r),
        "handle": arc.dxf.handle,
    }


def _inside_door(x: float, y: float, door: dict[str, Any], y_tol: float, include_boundary: bool) -> bool:
    if abs(y - door["y"]) > y_tol:
        return False
    if include_boundary:
        return door["left"] <= x <= door["right"]
    return door["left"] < x < door["right"]


def analyze_switches(msp, old_door: dict[str, Any], new_door: dict[str, Any],
                     switch_layer: str, y_tolerance: float = 0.0,
                     include_boundary: bool = False) -> list[dict[str, Any]]:
    if switch_layer not in msp.doc.layers:
        raise DoorCheckError(f"开关图层 {switch_layer!r} 在 DXF 中不存在（请检查 --switch-layer）")

    links = []
    for ref in msp:
        if ref.dxftype() != "INSERT" or ref.dxf.layer != switch_layer:
            continue
        x = _round(ref.dxf.insert.x)
        y = _round(ref.dxf.insert.y)
        io = _inside_door(x, y, old_door, y_tolerance, include_boundary)
        inw = _inside_door(x, y, new_door, y_tolerance, include_boundary)
        if inw and not io:
            status = "new_conflict"
        elif inw and io:
            status = "existing_overlap"
        elif not inw and not io:
            status = "outside_both"
        else:
            status = "no_longer_inside"
        depth = min(x - new_door["left"], new_door["right"] - x) if status == "new_conflict" else 0
        links.append({
            "block": ref.dxf.name,
            "layer": switch_layer,
            "handle": ref.dxf.handle,
            "x": x,
            "y": y,
            "inside_old": io,
            "inside_new": inw,
            "new_conflict": (status == "new_conflict"),
            "status": status,
            "penetration_depth_mm": _round(max(0.0, float(depth))),
            "offset_from_old_right_mm": _round(x - old_door["right"]),
            "offset_from_new_right_mm": _round(x - new_door["right"]),
        })
    return links


def _pick_text_style(doc) -> str:
    for candidate in ("CN", "CJK", "Standard"):
        if candidate in doc.styles:
            return candidate
    doc.styles.add("CJK", font="simhei.ttf")
    return "CJK"


def verify_saved(output_path: Path, input_path: Path, input_sha_before: str,
                 expected_conflicts: list[dict[str, Any]], dim_before: int) -> dict[str, Any]:
    """Re-read saved DXF from disk and verify non-destruction + exact marker geometry."""
    v = ezdxf.readfile(output_path)
    audit = v.audit()
    vm = v.modelspace()
    circles = [e for e in vm if e.dxftype() == "CIRCLE" and e.dxf.layer == "AI-CHECK"]
    dims_after = sum(1 for e in vm if e.dxftype() == "DIMENSION")
    input_sha_after = sha256_file(input_path)

    centers = [(float(c.dxf.center.x), float(c.dxf.center.y)) for c in circles]
    coords_matched = all(
        any(abs(cx - cf["x"]) < 1e-6 and abs(cy - cf["y"]) < 1e-6 for cx, cy in centers)
        for cf in expected_conflicts
    )
    checks = {
        "audit_errors_zero": len(audit.errors) == 0,
        "audit_fixes_zero": len(audit.fixes) == 0,
        "circle_count_matches_conflict_count": len(circles) == len(expected_conflicts),
        "all_conflict_centers_matched": coords_matched,
        "dimension_count_unchanged": dims_after == dim_before,
        "input_file_unmodified": input_sha_before == input_sha_after,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "counts": {
            "ai_check_circles": len(circles),
            "conflicts": len(expected_conflicts),
            "dimensions_before": dim_before,
            "dimensions_after": dims_after,
            "audit_errors": len(audit.errors),
            "audit_fixes": len(audit.fixes),
        },
        "input_sha256_before": input_sha_before,
        "input_sha256_after": input_sha_after,
        "output_sha256": sha256_file(output_path),
    }


def run_check(
    input_path: str | Path,
    output_path: str | Path,
    old_layer: str = "A-301-V1",
    new_layer: str = "A-301-V2",
    switch_layer: str = "E-301",
    y_tolerance: float = 0.0,
    include_boundary: bool = False,
    clear_existing_marks: bool = True,
    circle_radius: float = 196.0,
    text_height: float = 160.0,
) -> dict[str, Any]:
    """Analyze a DXF, write conflict annotations to output_path (never overwrites input)."""
    src = Path(input_path).expanduser().resolve()
    dst = Path(output_path).expanduser().resolve()
    if not src.is_file():
        raise DoorCheckError(f"输入文件不存在：{src}")
    if src == dst:
        raise DoorCheckError("输出路径与输入文件相同——为保护原始图纸，禁止覆盖输入文件，请换一个 --output 路径。")
    if circle_radius <= 0 or text_height <= 0:
        raise DoorCheckError("circle_radius 和 text_height 必须为正数")

    sha_before = sha256_file(src)
    doc = ezdxf.readfile(src)
    src_audit = doc.audit()
    if src_audit.errors:
        raise DoorCheckError(f"输入 DXF 自身存在 {len(src_audit.errors)} 个审计错误，请先修复原图再运行。")
    msp = doc.modelspace()
    dim_before = sum(1 for e in msp if e.dxftype() == "DIMENSION")

    old_door = find_door(msp, old_layer, "原门洞")
    new_door = find_door(msp, new_layer, "新门洞")
    links = analyze_switches(msp, old_door, new_door, switch_layer, y_tolerance, include_boundary)
    conflicts = [l for l in links if l["new_conflict"]]

    # Clear our previous marks on AI-CHECK so reruns never stack duplicate circles.
    if clear_existing_marks and "AI-CHECK" in doc.layers:
        for e in [e for e in msp if e.dxf.layer == "AI-CHECK"]:
            msp.delete_entity(e)

    if "AI-CHECK" not in doc.layers:
        layer = doc.layers.add("AI-CHECK", color=1, lineweight=53)
        layer.rgb = (210, 48, 26)
    attr = {"layer": "AI-CHECK"}
    style_name = _pick_text_style(doc)
    k = circle_radius / 196.0

    for c in conflicts:
        x, y = float(c["x"]), float(c["y"])
        msp.add_circle((x, y), circle_radius, dxfattribs=attr)
        msp.add_lwpolyline(
            [(x + circle_radius * 0.7071, y - circle_radius * 0.7071),
             (x + 774 * k, y - 774 * k),
             (x + 3350 * k, y - 774 * k)],
            dxfattribs=attr,
        )
        label = f"{c['block']} 进入新门洞 {c['penetration_depth_mm']:.0f}mm"
        msp.add_text(label, height=text_height, dxfattribs={**attr, "style": style_name}).set_placement(
            (x + 2000 * k, y - 560 * k), align=TA.MIDDLE_CENTER
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(dst)

    verification = verify_saved(dst, src, sha_before, conflicts, dim_before)
    report = {
        "input": str(src),
        "output": str(dst),
        "doors": {"original": old_door, "proposed": new_door},
        "params": {
            "old_layer": old_layer, "new_layer": new_layer, "switch_layer": switch_layer,
            "y_tolerance": y_tolerance, "include_boundary": include_boundary,
            "circle_radius": circle_radius, "text_style_used": style_name,
        },
        "switch_count": len(links),
        "conflict_count": len(conflicts),
        "switches": links,
        "conflicts": conflicts,
        "verification": verification,
    }
    if not verification["passed"]:
        raise DoorCheckError(f"输出文件回读自检未通过：{verification['checks']}")
    return report


def save_report(report: dict[str, Any], report_path: str | Path) -> None:
    rp = Path(report_path).expanduser().resolve()
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
