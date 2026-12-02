# 人际网（people-network）

把掌握的人物、组织与关系资料，变成可查询、可可视化的混合关系数据库（v0.2 起支持组织实体）。

参考 [relation-chart](https://github.com/ZaynLeung/relation-chart) 的人物关系图数据格式与交互（头像节点、关系标签、hover 高亮、拖拽缩放），用 **Python + SQLite + D3 v7** 重写为无构建链的本地工具。

## 可视化预览

![组织+人物混合关系图（港科大 · 李泽湘生态）](artifacts/screenshots/hkust-preview.png)

v0.2 组织 + 人物混合图：7 个组织（方框）+ 8 个人物（圆形）+ 26 条关系（港科大 · 李泽湘生态演示数据）。支持搜索、类型过滤、图例过滤、hover 高亮、拖拽缩放、点击查看组织成员/子组织。

![人际网可视化预览（三体）](artifacts/screenshots/viz-preview.png)

v0.1 纯人物图：三体 15 人 / 24 关系。

> 预览截图保存在本地 `artifacts/screenshots/`，属于大文件，不随仓库同步；克隆后运行 `render` 可重新生成。

## 快速开始

```powershell
cd <项目根目录>

# 1) 建库
.venv\Scripts\python.exe -m people_network init --db web-databases/people_network.db

# 2) 把结构化资料入库（演示数据：三体 15 人 / 24 条关系）
.venv\Scripts\python.exe -m people_network ingest --db web-databases/people_network.db --input support/examples/three_body_network.json

# 3) 生成可视化并本地查看
.venv\Scripts\python.exe -m people_network render --db web-databases/people_network.db --out-dir web/people-network
start web\people-network\index.html

# 或者一键渲染 + 本地 HTTP 服务
.venv\Scripts\python.exe -m people_network serve --db web-databases/people_network.db --out-dir web/people-network
```

## 组织 + 人物混合图（v0.2）

```powershell
.venv\Scripts\python.exe -m people_network init   --db web-databases/hkust.db
.venv\Scripts\python.exe -m people_network ingest --db web-databases/hkust.db --input support/examples/hkust_li_network.json
.venv\Scripts\python.exe -m people_network render --db web-databases/hkust.db --out-dir web/hkust --title "港科大 · 李泽湘生态"
start web\hkust\index.html
```

组织查询：

```powershell
.venv\Scripts\python.exe -m people_network orgs --db web-databases/hkust.db
.venv\Scripts\python.exe -m people_network org-tree --root 香港科技大学 --db web-databases/hkust.db
.venv\Scripts\python.exe -m people_network members --org 香港科技大学 --include-sub --db web-databases/hkust.db
.venv\Scripts\python.exe -m people_network person-orgs --person 李泽湘 --db web-databases/hkust.db
```

- 关系语义：`包含`（组织→组织层级）、`隶属`（人物→组织）、`领导`（人物→组织）、`合作`（组织间对称）、`资助`（人物/组织→组织）。
- v1 库无需手动迁移：`init` 会自动把 `relations` 升级为多态表（旧数据全部视为 person→person），人物/关系计数不变。

## 多个关系图（数据隔离）

- 三体：`web-databases/people_network.db` → `web/people-network/`
- 明日方舟：`web-databases/arknights.db` → `web/arknights/`
- 港科大 · 李泽湘生态：`web-databases/hkust.db` → `web/hkust/`

```powershell
# 明日方舟图
.venv\Scripts\python.exe -m people_network render --db web-databases/arknights.db --out-dir web/arknights --title "明日方舟关系图"
.venv\Scripts\python.exe -m people_network serve  --db web-databases/arknights.db --out-dir web/arknights --port 8766
```

## 四个 skill（`.agents/skills/`）

| skill | 职责 |
| --- | --- |
| `people-network-lead` | 项目负责人：出计划 → **用户确认** → 编排单/多智能体与多 skill → 验收 |
| `people-network-extract` | 自然语言资料 → 严格 JSON（人物/组织 / 多态关系 / 原文出处） |
| `people-network-db` | 人际网数据库：建库迁移、入库去重、校验、查询（含组织成员/层级树）、统计、路径 |
| `people-network-viz` | 网页可视化：修改 `people_network/viz/` 代码、渲染、本地预览 |

典型链路：`lead 编排 → extract 抽取 → db 入库 → viz 渲染 → 用户确认效果`。

## 目录

```text
people_network/          Python 包 + 前端源码 people_network/viz/
web-databases/           网络主体数据库（people_network.db / arknights.db / hkust.db，整个目录 gitignore）
support/schema.sql       SQLite DDL（唯一来源）
support/docs/contracts/  数据模型、CLI、可视化、写作用域契约
support/docs/project/    status / roadmap / decisions / data-index（动态记录与数据库索引）
support/examples/        示例数据（v1 纯人物 + v2 组织/人物）
support/tests/           单元与端到端测试（150 个用例）
web/                     站点产物（web/people-network/、web/arknights/、web/hkust/，gitignore）
artifacts/               AI/验收中间产物与预览截图（gitignore，可清空）
.agents/skills/          项目 skill
.venv/                   隔离的 Python 3.12 环境（gitignore）
```

## 环境

`.venv` 由 Python 3.12 创建，仅使用标准库，无第三方运行时依赖。命令一律在项目根目录执行。
重建环境：

```powershell
python -m venv .venv
```

## 测试

```powershell
.venv\Scripts\python.exe -m unittest discover -s support/tests -v
```

## 数据流

```text
自然语言资料
   │  people-network-extract（模型抽取 + pn validate 校验）
   ▼
抽取 JSON（persons / organizations / relations / material）
   │  people-network-db（pn ingest：归一化、去重、写库）
   ▼
SQLite（persons / organizations / aliases / relations / materials）
   │  pn export / pn render
   ▼
web/<主题>/index.html + data.json（D3 v7 力导向图；人物圆形 + 组织方框）
```

契约细节见 [support/docs/contracts/data-model.md](support/docs/contracts/data-model.md)、[support/docs/contracts/cli.md](support/docs/contracts/cli.md)、[support/docs/contracts/viz.md](support/docs/contracts/viz.md)。
