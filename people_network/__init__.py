"""人际网（People-Network）核心包。

只依赖 Python 标准库。公开接口见 support/docs/contracts/cli.md §3：

- people_network.db      SQLite 连接、初始化、姓名归一化、去重写入、统计/搜索/路径
- people_network.ingest  抽取 JSON 读取、校验、入库
- people_network.export  配色与可视化导出数据
- people_network.cli     命令行入口（``python -m people_network``）
"""

from __future__ import annotations

__version__ = "1.0.0"

__all__ = ["__version__"]
