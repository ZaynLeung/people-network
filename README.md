# 人际网（people-network）

把掌握的人物与关系资料，变成可查询、可可视化的一个人际关系数据库。

参考 [relation-chart](https://github.com/ZaynLeung/relation-chart) 的人物关系图数据格式与交互（头像节点、关系标签、hover 高亮、拖拽缩放），用 **Python + SQLite + D3 v7** 重写为无构建链的本地工具。

## 可视化预览

![人际网可视化预览](support/docs/assets/viz-preview.png)

15 位人物、24 条关系（三体演示数据）。支持搜索、图例过滤、hover 高亮邻居、拖拽、缩放/平移、点击查看详情，力导向稳定后自动适配视口。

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

## 多个关系图（数据隔离）

- 三体：`web-databases/people_network.db` → `web/people-network/`
- 明日方舟：`web-databases/arknights.db` → `web/arknights/`

```powershell
# 明日方舟图
.venv\Scripts\python.exe -m people_network render --db web-databases/arknights.db --out-dir web/arknights --title "明日方舟关系图"
.venv\Scripts\python.exe -m people_network serve  --db web-databases/arknights.db --out-dir web/arknights --port 8766
```

## 四个 skill（`.agents/skills/`）

| skill | 职责 |
| --- | --- |
| `people-network-lead` | 项目负责人：出计划 → **用户确认** → 编排单/多智能体与多 skill → 验收 |
| `people-network-extract` | 自然语言资料 → 严格 JSON（人物 / 有向关系 / 原文出处） |
| `people-network-db` | 人际网数据库：建库、入库去重、校验、查询、统计、路径 |
| `people-network-viz` | 网页可视化：修改 `people_network/viz/` 代码、渲染、本地预览 |

典型链路：`lead 编排 → extract 抽取 → db 入库 → viz 渲染 → 用户确认效果`。

## 目录

```text
people_network/          Python 包 + 前端源码 people_network/viz/
web-databases/           网络主体数据库（people_network.db / arknights.db，gitignore；含 README 索引）
support/schema.sql       SQLite DDL（唯一来源）
support/docs/contracts/  数据模型、CLI、可视化、写作用域契约
support/docs/project/    status / roadmap / decisions（动态记录）
support/docs/assets/     预览截图
support/examples/        示例数据（结构化 JSON + 自然语言材料）
support/tests/           单元与端到端测试
web/                     站点产物（web/people-network/、web/arknights/，gitignore）
artifacts/               AI/验收中间产物（gitignore，可清空）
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
抽取 JSON（persons / relations / material）
   │  people-network-db（pn ingest：归一化、去重、写库）
   ▼
SQLite（persons / person_aliases / relations / materials）
   │  pn export / pn render
   ▼
web/<主题>/index.html + data.json（D3 v7 力导向关系图）
```

契约细节见 [support/docs/contracts/data-model.md](support/docs/contracts/data-model.md)、[support/docs/contracts/cli.md](support/docs/contracts/cli.md)、[support/docs/contracts/viz.md](support/docs/contracts/viz.md)。
