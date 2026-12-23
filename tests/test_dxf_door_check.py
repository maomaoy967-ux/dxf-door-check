from __future__ import annotations

from pathlib import Path

import ezdxf
import pytest
from PIL import Image

from dxf_door_check import DoorCheckError, generate_demo_dxf, run_check
from dxf_door_check.cli import main
from dxf_door_check.demo import render_preview


def count_layer_circles(path: Path) -> int:
    doc = ezdxf.readfile(path)
    return sum(1 for e in doc.modelspace() if e.dxftype() == "CIRCLE" and e.dxf.layer == "AI-CHECK")


def test_default_demo_one_conflict_150mm(tmp_path: Path) -> None:
    src = generate_demo_dxf(tmp_path / "demo.dxf")
    dst = tmp_path / "out.dxf"
    rep = run_check(src, dst)
    assert rep["conflict_count"] == 1
    c = rep["conflicts"][0]
    assert c["x"] == 6450 and c["y"] == 6900
    assert c["penetration_depth_mm"] == 150
    assert c["offset_from_old_right_mm"] == 150
    assert c["offset_from_new_right_mm"] == -150
    assert count_layer_circles(dst) == 1
    assert rep["verification"]["passed"] is True
    assert rep["verification"]["counts"]["dimensions_before"] == 3
    assert rep["verification"]["input_sha256_before"] == rep["verification"]["input_sha256_after"]


def test_zero_conflicts_no_unpack_crash(tmp_path: Path) -> None:
    # Regression for `cc, = g.query('CIRCLE[layer=="AI-CHECK"]')` ValueError on 0 circles.
    src = generate_demo_dxf(tmp_path / "zero.dxf", switch_positions=[(6900.0, 6900.0), (7200.0, 6900.0)])
    rep = run_check(src, tmp_path / "zero-out.dxf")
    assert rep["conflict_count"] == 0
    assert count_layer_circles(tmp_path / "zero-out.dxf") == 0
    assert rep["verification"]["checks"]["circle_count_matches_conflict_count"] is True


def test_multiple_conflicts_no_unpack_crash(tmp_path: Path) -> None:
    # Regression for >1 circles ValueError and links[0] hardcoded center assertion.
    src = generate_demo_dxf(tmp_path / "multi.dxf", switch_positions=[(6450.0, 6900.0), (6520.0, 6900.0)])
    dst = tmp_path / "multi-out.dxf"
    rep = run_check(src, dst)
    assert rep["conflict_count"] == 2
    assert count_layer_circles(dst) == 2
    assert rep["verification"]["checks"]["all_conflict_centers_matched"] is True


def test_boundary_equality_behaviour(tmp_path: Path) -> None:
    src = generate_demo_dxf(tmp_path / "edge.dxf", switch_positions=[(6600.0, 6900.0)])
    strict_rep = run_check(src, tmp_path / "edge_strict.dxf")
    assert strict_rep["conflict_count"] == 0

    inc_rep = run_check(src, tmp_path / "edge_inc.dxf", include_boundary=True)
    assert inc_rep["conflict_count"] == 1
    assert inc_rep["conflicts"][0]["x"] == 6600


def test_left_expanding_door_detected(tmp_path: Path) -> None:
    # Old: [5400, 6300]; new: [5100, 6300] (expanded to the left by 300mm)
    src = generate_demo_dxf(tmp_path / "left.dxf", old_left=5400.0, old_width=900.0,
                            new_left=5100.0, new_width=1200.0, switch_positions=[(5300.0, 6900.0)])
    rep = run_check(src, tmp_path / "left-out.dxf")
    assert rep["doors"]["proposed"]["left"] == 5100
    assert rep["conflict_count"] == 1
    assert rep["conflicts"][0]["x"] == 5300
    assert rep["conflicts"][0]["penetration_depth_mm"] == min(5300 - 5100, 6300 - 5300)


def test_y_tolerance(tmp_path: Path) -> None:
    src = generate_demo_dxf(tmp_path / "y.dxf", switch_positions=[(6450.0, 6940.0)])  # 40mm off wall
    default_rep = run_check(src, tmp_path / "y0.dxf")
    assert default_rep["conflict_count"] == 0

    tol_rep = run_check(src, tmp_path / "y50.dxf", y_tolerance=50.0)
    assert tol_rep["conflict_count"] == 1


def test_missing_cn_style_works(tmp_path: Path) -> None:
    src = generate_demo_dxf(tmp_path / "nocn.dxf", include_cn_style=False)
    doc = ezdxf.readfile(src)
    assert "CN" not in doc.styles
    rep = run_check(src, tmp_path / "nocn-out.dxf")
    assert rep["conflict_count"] == 1
    assert rep["params"]["text_style_used"] in ("CJK", "Standard")
    assert rep["verification"]["passed"] is True


def test_rerun_is_idempotent_and_never_overwrites_input(tmp_path: Path) -> None:
    src = generate_demo_dxf(tmp_path / "idem.dxf")
    dst = tmp_path / "idem-out.dxf"
    run_check(src, dst)
    first_bytes = dst.read_bytes()

    # Running check with dst as INPUT (feeding back our own output) must not stack extra circles.
    rep2 = run_check(dst, tmp_path / "idem-out2.dxf")
    assert rep2["conflict_count"] == 1
    assert count_layer_circles(tmp_path / "idem-out2.dxf") == 1

    # Overwriting input directly must be refused.
    before = src.read_bytes()
    with pytest.raises(DoorCheckError, match="禁止覆盖输入文件"):
        run_check(src, src)
    assert src.read_bytes() == before
    assert dst.read_bytes() == first_bytes  # untouched


def test_missing_layer_and_missing_arc_raise_clear_error(tmp_path: Path) -> None:
    src = generate_demo_dxf(tmp_path / "nolayer.dxf")
    with pytest.raises(DoorCheckError, match="不存在"):
        run_check(src, tmp_path / "x.dxf", switch_layer="NO-SUCH-LAYER")
    rc = main(["check", "--input", str(src), "--output", str(tmp_path / "y.dxf"), "--switch-layer", "NOPE"])
    assert rc == 2


def test_preview_png_and_cli_demo(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli-demo"
    rc = main(["demo", "--out-dir", str(out_dir), "--switch-x", "6450", "6900"])
    assert rc == 0
    for name in ("demo.dxf", "demo-AI.dxf", "report.json", "preview.png"):
        assert (out_dir / name).is_file()
    with Image.open(out_dir / "preview.png") as im:
        assert im.format == "PNG"
        assert im.width == 1600 and im.height == 950

    # --fail-on-conflict returns 1 when conflict exists, 0 when clean.
    rc_conf = main(["check", "--input", str(out_dir / "demo.dxf"), "--output", str(tmp_path / "c1.dxf"),
                    "--fail-on-conflict"])
    assert rc_conf == 1

    clean_src = generate_demo_dxf(tmp_path / "clean.dxf", switch_positions=[(7000.0, 6900.0)])
    rc_clean = main(["check", "--input", str(clean_src), "--output", str(tmp_path / "c2.dxf"),
                     "--fail-on-conflict"])
    assert rc_clean == 0
