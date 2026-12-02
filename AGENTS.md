# AGENTS.md

本文件是给 AI 协作者与人类贡献者的**常驻指南**，只放相对稳定的约定。
所有路径均**相对项目根目录**（仓库根），不写绝对路径。
会频繁变动的版本记录、进度、路线图、决策**不写在本文件**，统一写在 `support/docs/project/`（见文末）。

## 核心原则

- 改动前先读 `support/docs/contracts/` 对应契约与现有 schema，不凭记忆改格式。
- 优先保证已有关系图（数据库 + 站点）不被破坏；新图用新库、新产物目录。
- 结论以可重跑的命令输出为准，不以口头描述为准。

## 项目定位

人际网（人物关系）知识库 + 可视化工具：

- SQLite 存人物/组织与多态有向关系（schema v2）；Python CLI 负责校验、入库、查询、导出；
- D3 v7 力导向静态页渲染关系图，`file://` 可离线打开；
- 每张图 = 一个独立数据库 + 一个独立站点目录，互不干扰。

数据流向：自然语言资料 → 抽取 JSON → `validate` → `ingest` → SQLite → `export` / `render` → `web/<主题>/index.html`。

## 目录结构

| 路径 | 作用 | 是否提交 |
| --- | --- | --- |
| `people_network/` | Python 包（CLI、db、ingest、export、render、serve）+ 前端源码 `people_network/viz/` | 是 |
| `web-databases/` | 网络主体数据库：`people_network.db`、`arknights.db`、`hkust.db` | 否（整个文件夹 gitignore） |
| `support/schema.sql` | SQLite DDL（schema v2），唯一来源 | 是 |
| `support/docs/` | `contracts/` 冻结契约、`project/` 动态记录（含 `data-index.md`） | 是 |
| `support/examples/` | 示例数据：`<主题>_network.json` + `<主题>_material.md` | 是 |
| `support/tests/` | unittest 测试 | 是 |
| `web/` | 站点产物：`web/people-network/`、`web/arknights/`、`web/hkust/` | 否（gitignore） |
| `artifacts/` | AI/验收中间产物：`reports/`、`screenshots/`、`tmp/`，可随时清空 | 否（gitignore） |
| `.agents/skills/` | 项目 skill：`people-network-lead` / `extract` / `db` / `viz` | 是 |
| `.venv/` | 隔离 Python 环境 | 否（gitignore） |

## 环境与常用命令

- Python：`.venv\Scripts\python.exe`（Windows）/ `.venv/bin/python`（POSIX），所有命令在**项目根目录**执行；仅用标准库。
- Node 仅用于 JS 语法检查：`node --check people_network/viz/app.js`。
- `--db` 与 `--out-dir` 的相对路径均按项目根解析。

```powershell
.venv\Scripts\python.exe -m people_network init     --db web-databases/people_network.db
.venv\Scripts\python.exe -m people_network validate --db web-databases/people_network.db --input support/examples/three_body_network.json
.venv\Scripts\python.exe -m people_network ingest   --db web-databases/people_network.db --input support/examples/three_body_network.json
.venv\Scripts\python.exe -m people_network stats    --db web-databases/people_network.db
.venv\Scripts\python.exe -m people_network export   --db web-databases/people_network.db --out artifacts/exports/export.json
.venv\Scripts\python.exe -m people_network render   --db web-databases/people_network.db --out-dir web/people-network --title "人际网"
.venv\Scripts\python.exe -m people_network serve    --db web-databases/people_network.db --out-dir web/people-network --port 8765
.venv\Scripts\python.exe -m people_network orgs      --db web-databases/hkust.db
.venv\Scripts\python.exe -m people_network org-tree  --root 香港科技大学 --db web-databases/hkust.db
.venv\Scripts\python.exe -m people_network members   --org 香港科技大学 --include-sub --db web-databases/hkust.db
.venv\Scripts\python.exe -m unittest discover -s support/tests -v
```

## 多图 / 多库隔离

- 一张图一个库：`web-databases/<主题>.db`；一个站点目录：`web/<主题>/`（默认图用 `web-databases/people_network.db` + `web/people-network/`）。
- 现有图：三体（`people_network.db`）、明日方舟（`arknights.db`）、港科大 · 李泽湘生态（`hkust.db`，含组织）。
- v1 库执行 `init` 会自动迁移到 schema v2（`relations` 变多态，旧行按 person→person），迁移幂等、计数不变。
- 渲染与预览一律显式传 `--db` 与 `--out-dir`，不复用其他图的库或产物目录。
- 新增图不要改动默认库（三体）数据；站点产物在 `web/` 下，已被 gitignore 覆盖。

### 新增一张图的步骤

1. 准备资料（可选）：`support/examples/<主题>_material.md`。
2. 写抽取 JSON：`support/examples/<主题>_network.json`（v2 格式见 `support/docs/contracts/data-model.md` §7）。
3. 建库与入库：`init` → `validate` → `ingest`，库路径 `web-databases/<主题>.db`。
4. 渲染：`render --db web-databases/<主题>.db --out-dir web/<主题> --title "<标题>"`。
5. 本地预览：`serve --db web-databases/<主题>.db --out-dir web/<主题> --port <端口>`。

## 契约与改动流程

1. 改 schema、JSON 格式、CLI 行为、可视化契约：**先改** `support/docs/contracts/` 对应文件，再改实现与测试。
2. `support/schema.sql` 是 DDL 唯一来源；改表结构时同步更新文件头版本注释。
3. 大改动或阶段结束后：在 `support/docs/project/status.md` 追加版本记录与进度；重要取舍写 `support/docs/project/decisions.md`。
4. 交付前至少跑：`validate` + 相关单测（`unittest discover -s support/tests`）+ `render`，并确认 `web/*/index.html` 数据内联、节点/连线数与 `stats` 一致。

## 硬性约束

- 不引入第三方 Python 运行时依赖（标准库足够）；不联网下载依赖。
- 可视化不引入构建链（无 npm/webpack/babel）；只用本地 `people_network/viz/vendor/d3.v7.min.js`。
- 不改 `people_network/viz/vendor/`；不改 `web-databases/*.db` 二进制（一律通过 CLI 操作）。
- 数据目录（`web-databases/`、`data/`）整体不提交、不同步；预览截图、压缩包、媒体、模型等大文件放 `artifacts/`（已 gitignore）。例外：`people_network/viz/vendor/d3.v7.min.js` 是离线渲染必需，保留入库。
- 临时文件放 `artifacts/tmp/`（已 gitignore），不要污染项目根目录。
- 不覆盖或污染其他图的数据库与站点目录。

## 相关 skill

- `people-network-lead`：任务入口，先出计划并经用户确认，再编排单/多智能体。
- `people-network-extract`：自然语言资料 → 可入库 JSON。
- `people-network-db`：建库、入库、校验、查询、统计、关系路径。
- `people-network-viz`：修改 `people_network/viz/` 可视化源码、渲染与本地预览。

## 动态内容在哪

| 内容 | 文件 | 更新时机 |
| --- | --- | --- |
| 当前版本、版本记录、进度总结 | `support/docs/project/status.md` | 每次较大改动 / 阶段结束 |
| 数据库索引（本地有哪些库） | `support/docs/project/data-index.md` | 新增 / 删除图时 |
| 版本路线图、v0.2 组织扩展计划 | `support/docs/project/roadmap.md` | 版本规划变化时 |
| 决策记录、待决策 | `support/docs/project/decisions.md` | 做出、修订或推翻决策时 |
