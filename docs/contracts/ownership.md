# 写作用域（并行开发不重叠）

所有路径相对项目根目录 `E:\code\people-network`。任何成员**只写自己作用域内的文件**；需要改别人的文件时，先发消息给 Lead。

| 角色 | 可写作用域 | 禁止写 |
| --- | --- | --- |
| Lead | `.gitignore`、`README.md`、`data/schema.sql`、`docs/contracts/**`、`examples/**`、`requirements.txt`、最终集成修复 | 队友实现文件（除非收尾集成时明确接管） |
| python-core | `people_network/{__init__,__main__,db,ingest,export,cli}.py`、`tests/**` | `viz/**`、`people_network/{render,serve}.py`、`.agents/skills/**`、`docs/**`、`examples/**` |
| viz-engineer | `viz/**`、`people_network/{render,serve}.py` | 其他 `people_network/*.py`、`tests/**`、`.agents/skills/**`、`docs/**`、`examples/**` |
| skill-author | `.agents/skills/people-network-*/**` | 其他所有目录 |
| verifier | `reports/**`（只读其余全部） | 所有实现文件 |

## 契约文件（冻结，改动需 Lead 同意）

- `docs/contracts/data-model.md`：表结构、归一化、抽取 JSON、导出格式、配色
- `docs/contracts/cli.md`：命令、输出、错误码、模块接口签名
- `docs/contracts/viz.md`：viz 源码/产物、占位符、CONFIG、局部查看

## 并行依赖

1. python-core 与 viz-engineer 通过 `people_network/export.py::build_chart_data(conn) -> dict` 对接（数据格式见 data-model.md §6）。
2. `cli.py` 对 `render`/`serve` 用函数内延迟 import，保证两者可同时开发。
3. skill-author 只依赖契约文件写 SKILL.md；命令细节以 `docs/contracts/cli.md` 为准。
4. 集成顺序：python-core 核心命令可用 → render/serve 接入 → skill 文档校对 → verifier 端到端验收。
