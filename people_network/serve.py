"""本地静态服务：把 render 产物（``web/``）挂到 127.0.0.1 上预览。

契约：``support/docs/contracts/cli.md`` §3 ``serve_site``。

- 只监听回环地址（默认 127.0.0.1:8765），不对外暴露；
- 先打印 ``Serving at http://127.0.0.1:8765/``，然后阻塞直到 Ctrl+C；
- 请求日志写 stderr，stdout 只保留一行 Serving at（供 CLI 输出/脚本抓取）；
- 可选 ``open_browser=True`` 自动打开浏览器。

只使用 Python 标准库。
"""

from __future__ import annotations

import sys
import threading
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class _QuietHandler(SimpleHTTPRequestHandler):
    """把访问日志转到 stderr，避免污染 CLI 的标准输出；文本响应补 charset。"""

    def log_message(self, format, *args):  # noqa: A002 - 与基类签名保持一致
        sys.stderr.write("[serve] " + (format % args) + "\n")

    def log_error(self, format, *args):  # noqa: A002 - 与基类签名保持一致
        sys.stderr.write("[serve] " + (format % args) + "\n")

    def guess_type(self, path):  # noqa: A003 - 与基类签名保持一致
        """给文本类响应补上 charset=utf-8。

        页面本身有 ``<meta charset="utf-8">``，浏览器没问题；但命令行工具
        （Invoke-WebRequest / curl 等）在 Content-Type 缺 charset 时会按本地
        locale 解码，中文校验会失败。补上后各端都按 UTF-8 解码。
        """
        mimetype = super().guess_type(path)
        if mimetype.startswith("text/") or mimetype in (
            "application/json",
            "application/javascript",
        ):
            return mimetype + "; charset=utf-8"
        return mimetype


def _resolve_directory(project_root: Path, out_dir: Path) -> Path:
    directory = Path(out_dir)
    if not directory.is_absolute():
        directory = Path(project_root) / directory
    directory = directory.resolve()
    if not directory.is_dir():
        raise FileNotFoundError(
            f"可视化目录不存在：{directory}（先运行 python -m people_network render）"
        )
    return directory


def _display_url(host: str, port: int) -> str:
    if ":" in host:  # IPv6，例如 ::1
        return f"http://[{host}]:{port}/"
    return f"http://{host}:{port}/"


def serve_site(
    project_root: Path,
    out_dir: Path,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
) -> None:
    """用 ThreadingHTTPServer 提供 ``out_dir`` 并阻塞至 Ctrl+C。"""
    project_root = Path(project_root).resolve()
    directory = _resolve_directory(project_root, out_dir)

    host = (host or DEFAULT_HOST).strip()
    if host not in _LOOPBACK_HOSTS:
        # 契约要求只监听本机：非回环地址直接纠正，避免误暴露到局域网
        sys.stderr.write(f"[serve] host={host!r} 不是回环地址，已改为 {DEFAULT_HOST}\n")
        host = DEFAULT_HOST

    try:
        port = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"无效端口：{port!r}") from exc
    if not 0 < port < 65536:
        raise ValueError(f"端口超出范围：{port}")

    handler = partial(_QuietHandler, directory=str(directory))
    try:
        httpd = ThreadingHTTPServer((host, port), handler)
    except OSError as exc:
        raise RuntimeError(f"无法监听 {host}:{port}（端口可能被占用）：{exc}") from exc

    url = _display_url(host, port)
    index_path = directory / "index.html"
    if not index_path.is_file():
        sys.stderr.write(f"[serve] 提示：{directory} 里没有 index.html，先运行 render。\n")

    print(f"Serving at {url}", flush=True)
    sys.stderr.write(f"[serve] 根目录：{directory}\n[serve] 按 Ctrl+C 停止。\n")

    if open_browser:
        opener = threading.Timer(0.4, webbrowser.open, args=(url,))
        opener.daemon = True
        opener.start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("\n[serve] 收到 Ctrl+C，已停止。\n")
    finally:
        httpd.server_close()
