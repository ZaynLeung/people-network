"""命令行入口：``python -m people_network <command>``。

契约：support/docs/contracts/cli.md
- stdout 打印单个 UTF-8 JSON 对象（ensure_ascii=False, indent=2），调试信息走 stderr；
- 退出码 0 成功 / 2 输入或校验错误 / 1 运行时异常；
- render/serve 命令在函数内延迟 import，避免并行开发时相互阻塞。
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback

from . import db, export
from . import ingest as ingest_mod


class UsageError(Exception):
    """命令行参数错误（按输入错误处理，退出码 2）。"""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: D401 - argparse hook
        raise UsageError(message)


def _configure_stdio() -> None:
    """Windows 控制台默认 GBK，统一改成 UTF-8 输出，避免中文乱码/EncodeError。"""

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):  # pragma: no cover - 非标准流
            pass


def _emit(payload: dict) -> None:
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    sys.stdout.flush()


def _print_error(message: str) -> None:
    print(message, file=sys.stderr)


# ---------------------------------------------------------------------------
# 子命令实现
# ---------------------------------------------------------------------------


def _cmd_init(args: argparse.Namespace) -> int:
    db_path = db.resolve_db_path(args.db)
    conn = db.connect(db_path)
    try:
        created = db.init_db(conn, force=bool(args.force))
    finally:
        conn.close()
    _emit({"ok": True, "db": str(db_path), "created": bool(created)})
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    data = ingest_mod.load_extraction(args.input)
    db_path = db.resolve_db_path(args.db)
    conn = db.connect(db_path)
    try:
        result = ingest_mod.ingest(
            conn, data, dry_run=bool(args.dry_run), fuzzy=bool(args.fuzzy)
        )
    finally:
        conn.close()
    payload = {
        "ok": bool(result["ok"]),
        "db": str(db_path),
        "dry_run": bool(result["dry_run"]),
        "material_id": result["material_id"],
        "persons_created": result["persons_created"],
        "persons_merged": result["persons_merged"],
        "relations_created": result["relations_created"],
        "relations_skipped": result["relations_skipped"],
        "warnings": result["warnings"],
        "errors": result["errors"],
    }
    _emit(payload)
    return 0 if payload["ok"] else 2


def _cmd_validate(args: argparse.Namespace) -> int:
    data = ingest_mod.load_extraction(args.input)
    db_path = db.resolve_db_path(args.db)
    conn = db.connect(db_path)
    try:
        errors, warnings = ingest_mod.validate_extraction(
            conn, data, fuzzy=bool(args.fuzzy)
        )
    finally:
        conn.close()
    persons = data.get("persons")
    relations = data.get("relations")
    payload = {
        "ok": not errors,
        "db": str(db_path),
        "errors": errors,
        "warnings": warnings,
        "counts": {
            "persons": len(persons) if isinstance(persons, list) else 0,
            "relations": len(relations) if isinstance(relations, list) else 0,
        },
    }
    _emit(payload)
    return 0 if not errors else 2


def _cmd_export(args: argparse.Namespace) -> int:
    db_path = db.resolve_db_path(args.db)
    out_path = db.resolve_project_path(args.out)
    conn = db.connect(db_path)
    try:
        written, chart = export.write_chart_data(conn, out_path)
    finally:
        conn.close()
    _emit(
        {
            "ok": True,
            "out": str(written),
            "nodes": len(chart["nodes"]),
            "links": len(chart["links"]),
        }
    )
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    db_path = db.resolve_db_path(args.db)
    conn = db.connect(db_path)
    try:
        stats = db.get_stats(conn)
    finally:
        conn.close()
    payload = {"ok": True, "db": str(db_path)}
    payload.update(stats)
    _emit(payload)
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    db_path = db.resolve_db_path(args.db)
    conn = db.connect(db_path)
    try:
        results = db.search_persons(conn, args.query, limit=args.limit)
    finally:
        conn.close()
    _emit({"ok": True, "query": args.query, "results": results})
    return 0


def _cmd_path(args: argparse.Namespace) -> int:
    db_path = db.resolve_db_path(args.db)
    start_name = args.from_
    end_name = args.to
    conn = db.connect(db_path)
    try:
        missing = [
            name
            for name in (start_name, end_name)
            if db.find_person(conn, name) is None
        ]
        if missing:
            _emit(
                {
                    "ok": False,
                    "from": start_name,
                    "to": end_name,
                    "errors": [f"E022: 找不到人物 {'、'.join(missing)}"],
                    "warnings": [],
                }
            )
            return 2
        result = db.shortest_path(conn, start_name, end_name, args.max_depth)
    finally:
        conn.close()
    if result is None:
        _emit(
            {
                "ok": True,
                "from": start_name,
                "to": end_name,
                "found": False,
                "length": 0,
                "path": [],
            }
        )
        return 0
    _emit(
        {
            "ok": True,
            "from": start_name,
            "to": end_name,
            "found": True,
            "length": result["length"],
            "path": result["path"],
        }
    )
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    # 延迟 import：render.py 由 viz-engineer 并行开发。
    from .render import render_site

    db_path = db.resolve_db_path(args.db)
    out_dir = db.resolve_project_path(args.out_dir)
    conn = db.connect(db_path)
    try:
        result = render_site(conn, db.PROJECT_ROOT, out_dir, title=args.title)
    finally:
        conn.close()
    _emit({"ok": True, **result})
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    # 延迟 import：render.py / serve.py 由 viz-engineer 并行开发。
    out_dir = db.resolve_project_path(args.out_dir)
    if not args.no_render:
        from .render import render_site

        db_path = db.resolve_db_path(args.db)
        conn = db.connect(db_path)
        try:
            render_site(conn, db.PROJECT_ROOT, out_dir, title=args.title)
        finally:
            conn.close()
    from .serve import serve_site

    # serve_site 内部已处理 KeyboardInterrupt（打印停服信息后返回），
    # 因此这里没有不可达的中断分支，直接输出契约要求的 JSON。
    serve_site(
        db.PROJECT_ROOT,
        out_dir,
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
    )
    _emit({"ok": True, "out_dir": str(out_dir)})
    return 0


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------


def _add_db(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--db",
        default=None,
        help="SQLite 数据库路径（默认 web-databases/people_network.db，相对路径按项目根目录解析）",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="python -m people_network", description="人际网数据与可视化工具")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    p_init = sub.add_parser("init", help="建库并建表")
    p_init.add_argument("--force", action="store_true", help="删除已有表并重建")
    _add_db(p_init)
    p_init.set_defaults(func=_cmd_init)

    p_ingest = sub.add_parser("ingest", help="把抽取 JSON 校验并入库")
    p_ingest.add_argument("--input", required=True, help="抽取 JSON 文件")
    p_ingest.add_argument("--dry-run", action="store_true", help="只演练，不写库")
    p_ingest.add_argument("--fuzzy", action="store_true", help="输出疑似同一人物的警告")
    _add_db(p_ingest)
    p_ingest.set_defaults(func=_cmd_ingest)

    p_validate = sub.add_parser("validate", help="只校验输入 JSON，不写库")
    p_validate.add_argument("--input", required=True, help="抽取 JSON 文件")
    p_validate.add_argument("--fuzzy", action="store_true", help="输出疑似同一人物的警告")
    _add_db(p_validate)
    p_validate.set_defaults(func=_cmd_validate)

    p_export = sub.add_parser("export", help="导出可视化 JSON")
    p_export.add_argument("--out", required=True, help="导出文件路径")
    _add_db(p_export)
    p_export.set_defaults(func=_cmd_export)

    p_render = sub.add_parser("render", help="从库生成静态可视化站点")
    p_render.add_argument("--out-dir", default="web/people-network", help="输出目录（默认 web/people-network）")
    p_render.add_argument("--title", default="人际网", help="页面标题")
    _add_db(p_render)
    p_render.set_defaults(func=_cmd_render)

    p_serve = sub.add_parser("serve", help="渲染并起本地 HTTP 服务（阻塞）")
    p_serve.add_argument("--out-dir", default="web/people-network", help="输出目录（默认 web/people-network）")
    p_serve.add_argument("--title", default="人际网", help="页面标题")
    p_serve.add_argument("--host", default="127.0.0.1", help="监听地址")
    p_serve.add_argument("--port", type=int, default=8765, help="监听端口")
    p_serve.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    p_serve.add_argument("--no-render", action="store_true", help="跳过渲染，直接服务已有目录")
    _add_db(p_serve)
    p_serve.set_defaults(func=_cmd_serve)

    p_stats = sub.add_parser("stats", help="网络统计")
    _add_db(p_stats)
    p_stats.set_defaults(func=_cmd_stats)

    p_search = sub.add_parser("search", help="按姓名/别名/备注搜索")
    p_search.add_argument("--query", required=True, help="搜索词")
    p_search.add_argument("--limit", type=int, default=20, help="最多返回条数（默认 20）")
    _add_db(p_search)
    p_search.set_defaults(func=_cmd_search)

    p_path = sub.add_parser("path", help="两人最短关系路径")
    p_path.add_argument("--from", dest="from_", required=True, help="起点人物（姓名或别名）")
    p_path.add_argument("--to", required=True, help="终点人物（姓名或别名）")
    p_path.add_argument("--max-depth", type=int, default=6, help="最大路径长度（默认 6）")
    _add_db(p_path)
    p_path.set_defaults(func=_cmd_path)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 主函数；返回进程退出码。"""

    _configure_stdio()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except UsageError as exc:
        _emit({"ok": False, "errors": [f"E000: 参数错误: {exc}"], "warnings": []})
        return 2

    try:
        return int(args.func(args))
    except ingest_mod.ExtractionError as exc:
        _print_error(str(exc))
        _emit({"ok": False, "errors": [str(exc)], "warnings": []})
        return 2
    except KeyboardInterrupt:
        _print_error("已中断")
        _emit({"ok": False, "errors": ["E000: 操作已中断"], "warnings": []})
        return 1
    except Exception as exc:  # pragma: no cover - 兜底运行时异常
        traceback.print_exc()
        _emit(
            {
                "ok": False,
                "errors": [f"E900: 运行时异常: {type(exc).__name__}: {exc}"],
                "warnings": [],
            }
        )
        return 1


__all__ = ["main", "build_parser", "UsageError"]
