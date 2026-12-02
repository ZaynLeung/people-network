# 决策记录（ADR-lite）

> 重要取舍写在这里，不要只留在对话里。每条决策只追加，不覆盖；被推翻时把原条目标为「已废弃」并新增一条。

格式：

```markdown
## YYYY-MM-DD 标题

- 状态：提议 / 已决定 / 已废弃
- 背景：为什么需要决策
- 决定：选了什么
- 影响：要改哪些文件或流程
```

## 2026-12-02 数据目录与大文件不入库

- 状态：已决定
- 背景：`web-databases/` 是运行时数据库、`data/` 是测试库、`support/docs/assets/` 是约 1 MB 的预览截图；这些内容随仓库同步会快速膨胀。
- 决定：
  - `web-databases/`、`data/` 整个目录加入 `.gitignore`，不提交、不同步；
  - 预览截图移到 `artifacts/screenshots/`（已 gitignore），README 只保留本地可用的相对链接；
  - 压缩包、媒体、模型等大文件类型统一忽略；
  - 例外：`people_network/viz/vendor/d3.v7.min.js` 保留入库，保证离线渲染；
  - 数据库索引从小型元数据移到 `support/docs/project/data-index.md`，随仓库同步。
- 影响：`.gitignore`、`README.md`、`AGENTS.md`、`support/docs/project/data-index.md`；已被跟踪的旧预览图用 `git rm --cached` 取消跟踪（历史提交中的副本需改写历史才能清除）。

## 2026-12-02 v0.2 关系表采用单表多态

- 状态：已决定
- 背景：v0.2 要支持 person-person / person-org / org-org 关系，有两种落法：改造 `relations` 为多态，或新建 `entity_relations`。
- 决定：`relations` 增加 `source_type`/`target_type`，`UNIQUE(source_type, source_id, target_type, target_id, relation)`；旧库由 `init_db` 事务内重建迁移，旧行全部标记为 person；选单表是为了让 export/stats/path/search 只查一张表。
- 影响：`support/schema.sql`、`people_network/db.py`（迁移）、`ingest.py`、`export.py`、`cli.py`、`support/tests/`；v1 JSON 与 v1 库保持兼容。

## 2026-12-02 v0.2 关系语义约定

- 状态：已决定
- 背景：`contains` 若同时表达子组织和成员，会与 `member_of` 产生重复事实。
- 决定：`包含` 只用于 organization → organization（层级）；`隶属` 用于 person → organization（成员）；`领导` 用于 person → organization；`合作` 为对称组织关系，只录一条；`资助` 为 person/org → organization。禁止自环，`包含` 图必须无环。
- 影响：`ingest`/`validate` 的校验规则、导出 `symmetric` 标记、可视化箭头策略。

## 2026-12-02 v0.2 演示数据采用港科大 + 李泽湘生态

- 状态：已决定
- 背景：需要一个同时覆盖组织层级、成员、领导、组织合作、资助、人物关系的演示数据。
- 决定：`support/examples/hkust_li_network.json`（v2）：7 个组织 + 8 个人物 + 26 条关系，覆盖 4 级组织层级与全部关系类型；只使用公开可查关系，概括性关系给 0.7 左右置信度。
- 影响：`support/examples/`、README 快速开始、viz 验收截图。

## 2026-12-02 根目录分类重组

- 状态：已决定
- 背景：根目录有 10 个可见文件夹，数据库、文档、测试、验收产物混在一起，难以分辨哪些是可提交源码、哪些是可删中间产物。
- 决定：根目录收敛为 5 个可见目录：
  - `people_network/`：Python 包 + 前端源码 `people_network/viz/`
  - `support/`：`docs/`（contracts / project / assets）、`examples/`、`tests/`、`schema.sql`
  - `web-databases/`：网络主体数据库（`*.db`）
  - `web/`：站点产物（`web/<主题>/`）
  - `artifacts/`：AI/验收中间产物（`reports/`、`screenshots/`、`tmp/`，gitignore）
  - `.agents/skills/` 与 `.venv/` 保持原位（skill 发现机制与解释器路径约束）。
- 影响：`db.DEFAULT_DB` → `web-databases/people_network.db`；`db.SCHEMA_PATH` → `support/schema.sql`；`render.py` 改读包内 `people_network/viz/`；`cli.py` 默认 `--out-dir` → `web/people-network`；`AGENTS.md`、`README.md`、4 个契约、4 个项目 skill 与测试路径全部同步。

## 2026-12-02 动态内容与 AGENTS.md 分离

- 状态：已决定
- 背景：`AGENTS.md` 混入了版本记录、进度总结、待决策等频繁变动内容，导致每次改动都要改常驻指南。
- 决定：`AGENTS.md` 只保留稳定约定与路径；版本、进度、路线图、决策分别放 `support/docs/project/status.md`、`roadmap.md`、`decisions.md`。
- 影响：后续改动只更新 `support/docs/project/*`；`AGENTS.md` 仅在目录结构或硬性约定变化时修改。

## 2026-12-02 relations 扩展方式

- 状态：提议（待实现前决定）
- 背景：`v0.2` 要支持 person-person / person-org / org-org 多态关系。
- 候选：
  - A. `relations` 增加 `source_type` / `target_type` 多态字段（单表，迁移小）；
  - B. 新建 `entity_relations` 表，保留现有 `relations`（约束更清晰，查询需 union）。
- 倾向：实现前评估迁移成本、查询复杂度与导出/可视化改动量。
- 影响：`support/schema.sql`、`support/docs/contracts/data-model.md`、`people_network/ingest.py`、`people_network/export.py`、`support/tests/`。

## 2026-12-02 多图数据隔离

- 状态：已决定
- 背景：需要同时维护多张关系图（三体、明日方舟），互不干扰。
- 决定：一张图一个数据库文件（`web-databases/<主题>.db`）+ 一个站点目录（`web/<主题>/`），渲染与预览显式传 `--db` 与 `--out-dir`。
- 影响：`AGENTS.md` 的「多图 / 多库隔离」；新增图时同步 `.gitignore`。
