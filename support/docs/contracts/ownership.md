# 写作用域（并行开发不重叠）

所有路径相对项目根目录。任何成员**只写自己作用域内的文件**；需要改别人的文件时，先发消息给 Lead。

| 角色 | 可写作用域 | 禁止写 |
| --- | --- | --- |
| Lead | `.gitignore`、`README.md`、`AGENTS.md`、`support/schema.sql`、`support/docs/**`、`support/examples/**`、`web-databases/**`、`artifacts/**`、`requirements.txt`、最终集成修复 | 队友实现文件（除非收尾集成时明确接管） |
| python-core | `people_network/{__init__,__main__,db,ingest,export,cli}.py`、`support/tests/**` | `people_network/viz/**`、`people_network/{render,serve}.py`、`.agents/skills/**`、`support/docs/**`、`support/examples/**` |
| viz-engineer | `people_network/viz/**`、`people_network/{render,serve}.py` | 其他 `people_network/*.py`、`support/tests/**`、`.agents/skills/**`、`support/docs/**`、`support/examples/**` |
| skill-author | `.agents/skills/people-network-*/**` | 其他所有目录 |
| verifier | `artifacts/**`（只读其余全部） | 所有实现文件 |

## 契约文件（冻结，改动需 Lead 同意）

- `support/docs/contracts/data-model.md`：实体、组织类型、关系语义、抽取 JSON v2、导出格式、迁移
- `support/docs/contracts/cli.md`：命令、输出、错误码、模块接口签名
- `support/docs/contracts/viz.md`：viz 源码/产物、节点分型、CONFIG v2

## v0.2 并行依赖

1. python-core 与 viz-engineer 通过 `people_network/export.py::build_chart_data(conn) -> dict` 对接（v2 格式见 data-model.md §9）。
2. `cli.py` 对 `render`/`serve` 用函数内延迟 import。
3. skill-author 只依赖契约写 SKILL.md；命令细节以 `support/docs/contracts/cli.md` v2 为准。
4. 集成顺序：schema/契约冻结 → db/ingest/export/cli + 测试 → viz → skill → verifier 端到端。
5. 迁移测试必须覆盖：v1 库 → v2 库（行数与抽样一致）、v1 JSON 可 ingest。
