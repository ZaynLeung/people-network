"""把数据库导出结果渲染成静态可视化站点（web/<主题>/）。

契约：``support/docs/contracts/viz.md`` v2、``support/docs/contracts/cli.md`` §3。

``render_site`` 做四件事：
1. 用 ``export.build_chart_data(conn)`` 取可视化数据（data-model.md §9：人物 + 组织节点、
   多态关系、``symmetric`` 标记）；
2. 把项目内的本地头像/组织 logo 复制到 ``<out_dir>/img/`` 并把 ``node["avatar"]`` 重写为
   ``img/<basename>``（http(s)/data URL 原样保留，找不到文件则留空由前端首字兜底）；
3. 用包内 ``viz/``（``people_network/viz/``）的模板/样式/脚本生成站点，数据**内联**进 index.html（``<`` 转义为
   ``\\u003c``），因此 ``file://`` 直接打开即可，不依赖 fetch；
4. 返回契约要求的字段，供 CLI 输出 JSON。

只使用 Python 标准库。
"""

from __future__ import annotations

import html
import json
import shutil
from pathlib import Path
from urllib.parse import quote

from . import export

#: 模板占位符（people_network/viz/index.html）
TITLE_PLACEHOLDER = "__TITLE__"
DATA_PLACEHOLDER = "__DATA_JSON__"
#: render --title 的默认值
DEFAULT_TITLE = "人际网"

#: 内联进 <script> 时必须转义的字符：``<`` 防止提前闭合 ``</script>``，
#: U+2028/U+2029 避免旧环境按行终止符解析 JSON 字符串。
_JS_INLINE_ESCAPES = (
    ("<", "\\u003c"),
    ("\u2028", "\\u2028"),
    ("\u2029", "\\u2029"),
)


def _inline_json(data: dict) -> str:
    """序列化为可安全内联在 <script type="application/json"> 里的 JSON 文本。"""
    text = json.dumps(data, ensure_ascii=False, indent=2)
    for char, escaped in _JS_INLINE_ESCAPES:
        text = text.replace(char, escaped)
    return text


def _url_filename(name: str) -> str:
    """把头像文件名转成可用作 URL 的名字（空格等特殊字符做百分号编码）。"""
    if any(ch in name for ch in ' "#%<>?\\^`{|}'):
        return quote(name)
    return name


def _copy_avatars(nodes: list[dict], project_root: Path, out_dir: Path) -> dict[str, str]:
    """复制本地头像到 ``out_dir/img/`` 并就地重写 ``node["avatar"]``。

    返回 ``原始 avatar -> 重写后的相对 URL`` 映射（便于调试）。
    """
    img_dir = out_dir / "img"
    copied: dict[str, str] = {}
    used_names: dict[str, Path] = {}

    for node in nodes:
        avatar = node.get("avatar")
        if not isinstance(avatar, str) or not avatar.strip():
            node["avatar"] = ""
            continue
        avatar = avatar.strip()

        if avatar.startswith(("http://", "https://", "data:")):
            node["avatar"] = avatar
            continue

        if avatar in copied:
            node["avatar"] = copied[avatar]
            continue

        source = Path(avatar)
        if not source.is_absolute():
            source = project_root / avatar
        try:
            source = source.resolve()
        except OSError:  # pragma: no cover - Windows 上极少见
            pass

        if not source.is_file():
            # 本地头像缺失：不中断渲染，交给前端首字兜底
            node["avatar"] = ""
            continue

        dest_name = _url_filename(source.name)
        previous = used_names.get(dest_name)
        if previous is not None and previous != source:
            role_id = node.get("role_id", node.get("id", "node"))
            dest_name = _url_filename(f"{role_id}_{source.name}")

        img_dir.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copyfile(source, img_dir / dest_name)
        except OSError:
            node["avatar"] = ""
            continue

        used_names[dest_name] = source
        copied[avatar] = f"img/{dest_name}"
        node["avatar"] = copied[avatar]

    return copied


def _copy_static(viz_dir: Path, out_dir: Path) -> None:
    """复制 style.css / app.js / vendor/d3.v7.min.js。"""
    style_src = viz_dir / "style.css"
    app_src = viz_dir / "app.js"
    d3_src = viz_dir / "vendor" / "d3.v7.min.js"
    for path in (style_src, app_src, d3_src):
        if not path.is_file():
            raise FileNotFoundError(f"缺少可视化静态资源：{path}")

    shutil.copyfile(style_src, out_dir / "style.css")
    shutil.copyfile(app_src, out_dir / "app.js")

    vendor_dir = out_dir / "vendor"
    vendor_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(d3_src, vendor_dir / d3_src.name)


def render_site(conn, project_root: Path, out_dir: Path, title: str = DEFAULT_TITLE) -> dict:
    """渲染静态站点并返回 ``{"out_dir", "index", "nodes", "links", "file_url"}``。"""
    project_root = Path(project_root).resolve()
    out = Path(out_dir)
    if not out.is_absolute():
        out = project_root / out
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    viz_dir = Path(__file__).resolve().parent / "viz"
    template_path = viz_dir / "index.html"
    if not template_path.is_file():
        raise FileNotFoundError(f"缺少可视化模板：{template_path}")
    template = template_path.read_text(encoding="utf-8")
    if TITLE_PLACEHOLDER not in template or DATA_PLACEHOLDER not in template:
        raise ValueError(
            f"people_network/viz/index.html 必须同时包含 {TITLE_PLACEHOLDER} 与 {DATA_PLACEHOLDER} 占位符"
        )

    # 1) 取数（data-model.md §6 格式）
    chart = export.build_chart_data(conn) or {}
    raw_nodes = chart.get("nodes") if isinstance(chart, dict) else None
    raw_links = chart.get("links") if isinstance(chart, dict) else None
    nodes = [dict(node) for node in (raw_nodes or []) if isinstance(node, dict)]
    links = [dict(link) for link in (raw_links or []) if isinstance(link, dict)]

    # 2) 本地头像复制 + 路径重写
    stale_img = out / "img"
    if stale_img.exists():
        shutil.rmtree(stale_img)
    _copy_avatars(nodes, project_root, out)

    # 3) 生成 index.html（数据内联）/ data.json / 静态资源
    page_title = html.escape(str(title or DEFAULT_TITLE))
    data = {"nodes": nodes, "links": links}
    page = template.replace(DATA_PLACEHOLDER, _inline_json(data))
    page = page.replace(TITLE_PLACEHOLDER, page_title)
    index_path = out / "index.html"
    index_path.write_text(page, encoding="utf-8")

    (out / "data.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    _copy_static(viz_dir, out)

    return {
        "out_dir": str(out),
        "index": str(index_path),
        "nodes": len(nodes),
        "links": len(links),
        "file_url": index_path.as_uri(),
    }
