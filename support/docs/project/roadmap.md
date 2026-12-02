# 版本路线图（动态）

> 版本规划变化时更新本文件；当前版本与最近记录见 `status.md`。

| 版本 | 目标 | 状态 |
| --- | --- | --- |
| `v0.1` | 纯人物网络：SQLite + Python CLI + D3 力导向 | 已交付（基线） |
| `v0.2` | 组织实体 + 多态关系（person / org / org-org） | 规划中 |
| `v0.3` | 层级可视化与查询增强 | 未开始 |
| `v1.0` | 稳定的组织+人物混合关系图 | 未开始 |

## v0.2 计划要点（尚未实现）

- 实体：`persons` + 新增 `organizations`。
- 关系：有向，支持 person-person / person-org / org-org。
- 关系语义建议：
  - `contains`：组织 → 子组织 / 成员
  - `member_of`：人物 → 组织
  - `leads`：人物 → 组织
- 可视化：区分人物（圆）与组织（方）节点。
- 待决策：`relations` 表多态字段 vs 新建 `entity_relations` 表（见 `decisions.md`）。

## 版本号同步位置

较大改动后需要同时更新：

1. `support/schema.sql` 头部注释中的版本号；
2. `support/docs/contracts/data-model.md` 顶部的版本标注；
3. `status.md` 的「版本记录」与「进度总结」。
