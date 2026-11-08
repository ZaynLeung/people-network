# people-network（人际网）

把自己掌握的人物与关系资料，变成可查询、可可视化的一个人际关系数据库。

参考 [relation-chart](https://github.com/ZaynLeung/relation-chart) 的人物关系图数据格式与交互（头像节点、关系标签、hover 高亮、拖拽缩放），用 **Python + SQLite + D3 v7** 重写为无构建链的本地工具。

## 可视化预览

![人际网可视化预览](docs/viz-preview.png)

15 位人物、24 条关系（三体演示数据）。支持搜索、图例过滤、hover 高亮邻居、拖拽、缩放/平移、点击查看详情，力导向稳定后自动适配视口。

## 快速开始

```powershell
cd E:\code\people-network

# 1) 建库
.venv\Scripts\python.exe -m people_network init

# 2) 把结构化资料入库（演示数据：三体 15 人 / 24 条关系）
.venv\Scripts\python.exe -m people_network ingest --input examples\three_body_network.json

# 3) 生成可视化并本地查看
.venv\Scripts\python.exe -m people_network render
start web\index.html

# 或者一键渲染 + 本地 HTTP 服务
.venv\Scripts\python.exe -m people_network serve
```

## 四个 skill（`.agents/skills/`）

| skill | 职责 |
| --- | --- |
| `people-network-lead` | 项目负责人：出计划 → **用户确认** → 编排单/多智能体与多 skill → 验收 |
| `people-network-extract` | 自然语言资料 → 严格 JSON（人物 / 有向关系 / 原文出处） |
| `people-network-db` | 人际网数据库：建库、入库去重、校验、查询、统计、路径 |
| `people-network-viz` | 网页可视化：修改 `viz/` 代码、渲染、本地预览 |

典型链路：`lead 编排 → extract 抽取 → db 入库 → viz 渲染 → 用户确认效果`。

## 目录

```text
people_network/      Python 包（CLI + 数据库 + 入库 + 导出 + 渲染 + 服务）
data/schema.sql      SQLite DDL（唯一来源）
data/people_network.db  运行时数据库（gitignore）
docs/contracts/      数据模型、CLI、可视化、写作用域契约
examples/            三体演示数据（结构化 JSON + 自然语言材料）
viz/                 可视化源码（index.html / app.js / style.css / vendor/d3.v7.min.js）
web/                 渲染产物（gitignore，file:// 可直接打开）
tests/               单元与端到端测试
.venv/               隔离的 Python 3.12 环境（gitignore）
```

## 环境

`.venv` 由 Python 3.12 创建，仅使用标准库，无第三方运行时依赖。命令一律在项目根目录执行。
重建环境：

```powershell
python -m venv .venv
```

## 测试

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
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
web/index.html + data.json（D3 v7 力导向关系图）
```

契约细节见 [docs/contracts/data-model.md](docs/contracts/data-model.md)、[docs/contracts/cli.md](docs/contracts/cli.md)、[docs/contracts/viz.md](docs/contracts/viz.md)。
