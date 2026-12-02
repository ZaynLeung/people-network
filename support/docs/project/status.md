# 项目状态（动态）

> 本文件集中放**频繁更新**的内容；`AGENTS.md` 只保留稳定指南。
> 更新规则：新记录写在对应小节**顶部**；日期格式 `YYYY-MM-DD`；只追加，不删历史。

## 当前版本

- 版本：`v0.2-plan`（规划中）
- 最后更新：2026-12-02
- 可运行基线：`v0.1` 人物网络（SQLite + Python CLI + D3 v7）
- 进行中：组织+人物混合关系图（schema v2，见 `roadmap.md`）

## 版本记录

- **目录重组** (2026-12-02)：根目录收敛为 5 个可见目录（`people_network/`、`support/`、`web-databases/`、`web/`、`artifacts/`）；数据、支撑件、AI 中间产物分类归档；代码默认路径与全部文档/skill 同步更新。
- **v0.2-plan** (2026-12-02)：确定扩展方向为组织+人物混合关系图；建立 `AGENTS.md` 与 `support/docs/project/` 动态记录。
- **v0.1** (基线)：纯人物网络；已落地三体（15 人 / 24 关系）与明日方舟（10 人 / 13 关系）两套独立库与站点。

## 进度总结

### 2026-12-02

- 已完成：项目现状分析；`AGENTS.md` 拆分为稳定指南 + `support/docs/project/` 动态记录；明日方舟独立库/站点落地（三体图未受影响）；根目录分类重组（`support/`、`web-databases/`、`artifacts/`、`web/<主题>/`）。
- 当前阻塞：无
- 下一步：落地 schema v2（`organizations`）并更新 `support/docs/contracts/data-model.md`
- 待决策：`relations` 表采用多态字段还是新建 `entity_relations` 表（见 `decisions.md`）
