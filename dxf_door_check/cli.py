"""CLI for dxf-door-check (demo + check subcommands)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .core import DoorCheckError, run_check, save_report
from .demo import generate_demo_dxf, render_preview


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="dxf-door-check",
        description="检测门洞扩宽/移位后新增侵入门洞的开关点位，并在独立副本上画红色冲突标注（绝不覆盖原图）。",
    )
    sub = p.add_subparsers(dest="command", required=True)

    d = sub.add_parser("demo", help="生成纯合成演示 DXF 并直接跑出冲突标注与预览图")
    d.add_argument("--out-dir", default="output/demo", help="演示产物输出目录")
    d.add_argument("--switch-x", type=float, nargs="*", default=None,
                   help="可选：自定义开关 x 坐标列表（y 默认在墙线上），例如 --switch-x 6450 6600 6900")
    d.add_argument("--new-left", type=float, default=5400.0, help="新门左边界（默认 5400）")
    d.add_argument("--new-width", type=float, default=1200.0, help="新门宽度（默认 1200，原门默认左 5400 宽 900）")
    d.add_argument("--include-boundary", action="store_true", help="把正好压在新门边界线上的开关也算作冲突")

    c = sub.add_parser("check", help="检查你自己的 DXF 文件")
    c.add_argument("--input", required=True, help="输入 DXF 路径（只读，绝不修改）")
    c.add_argument("--output", required=True, help="输出标注 DXF 路径（必须不同于 --input）")
    c.add_argument("--old-layer", default="A-301-V1", help="原门洞图层（含唯一 ARC 开启弧，默认 A-301-V1）")
    c.add_argument("--new-layer", default="A-301-V2", help="新门洞图层（含唯一 ARC 开启弧，默认 A-301-V2）")
    c.add_argument("--switch-layer", default="E-301", help="开关 INSERT 块所在图层（默认 E-301）")
    c.add_argument("--y-tolerance", type=float, default=0.0, help="允许开关偏离墙面 y 的容差 mm（默认 0，必须落在墙线上）")
    c.add_argument("--include-boundary", action="store_true", help="把压在新门洞边界 x=left 或 x=right 上的开关也算作侵入（默认不算）")
    c.add_argument("--report", default=None, help="可选：分析报告 JSON 输出路径")
    c.add_argument("--preview", default=None, help="可选：平面示意图 PNG 输出路径（非 CAD 出图）")
    c.add_argument("--fail-on-conflict", action="store_true", help="CI/批量场景用：只要存在新增冲突，分析正常完成后退出码返回 1")

    c.add_argument("--no-clear-existing", action="store_true", help="不清除输入里已有的 AI-CHECK 图层标注（默认会先清掉避免重跑叠圆）")
    return p


def _print_summary(report: dict, report_path: str | None, preview_path: str | None) -> None:
    print(f"输出 DXF：{report['output']}")
    od, nd = report["doors"]["original"], report["doors"]["proposed"]
    print(f"原门洞：x=[{od['left']}, {od['right']}] 宽 {od['width']}mm (y={od['y']})")
    print(f"新门洞：x=[{nd['left']}, {nd['right']}] 宽 {nd['width']}mm (y={nd['y']})")
    print(f"开关总数：{report['switch_count']}，新增门洞侵入冲突：{report['conflict_count']}")
    for s in report["switches"]:
        mark = "★新增冲突" if s["new_conflict"] else f"  {s['status']}"
        extra = f"（深入新门洞 {s['penetration_depth_mm']}mm）" if s["new_conflict"] else ""
        print(f"  - {s['block']} @ ({s['x']}, {s['y']})：{mark}{extra}")
    v = report["verification"]
    print(f"自检：{'全部通过' if v['passed'] else '失败'} "
          f"(AI-CHECK 圆={v['counts']['ai_check_circles']}, 冲突={v['counts']['conflicts']}, "
          f"尺寸标注 {v['counts']['dimensions_before']}→{v['counts']['dimensions_after']}, 原图未改动)")
    if report_path:
        print(f"分析报告 JSON：{report_path}")
    if preview_path:
        print(f"平面示意图 PNG：{preview_path}")


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        if args.command == "demo":
            out_dir = Path(args.out_dir).expanduser()
            out_dir.mkdir(parents=True, exist_ok=True)
            if args.switch_x is None:
                positions = [(6450.0, 6900.0)]
            else:
                positions = [(x, 6900.0) for x in args.switch_x]
            dxf_in = generate_demo_dxf(
                out_dir / "demo.dxf",
                new_left=args.new_left,
                new_width=args.new_width,
                switch_positions=positions,
            )
            report_path = out_dir / "report.json"
            preview_path = out_dir / "preview.png"
            report = run_check(
                dxf_in, out_dir / "demo-AI.dxf",
                include_boundary=args.include_boundary,
            )
            save_report(report, report_path)
            render_preview(report, preview_path)
            _print_summary(report, str(report_path), str(preview_path))
            return 0

        report = run_check(
            args.input, args.output,
            old_layer=args.old_layer, new_layer=args.new_layer, switch_layer=args.switch_layer,
            y_tolerance=args.y_tolerance, include_boundary=args.include_boundary,
            clear_existing_marks=not args.no_clear_existing,
        )
        if args.report:
            save_report(report, args.report)
        if args.preview:
            render_preview(report, args.preview)
        _print_summary(report, args.report, args.preview)
        if args.fail_on_conflict and report["conflict_count"] > 0:
            return 1
        return 0
    except DoorCheckError as exc:
        print(f"检查失败：{exc}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"文件或参数错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
