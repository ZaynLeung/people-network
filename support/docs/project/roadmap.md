# 版本路线图（动态）

> 版本规划变化时更新本文件；当前版本与最近记录见 `status.md`。

| 版本 | 目标 | 状态 |
| --- | --- | --- |
| `v0.1` | 纯人物网络：SQLite + Python CLI + D3 力导向 | 已交付（基线） |
| `v0.2` | 组织实体 + 多态关系（person / org / org-org） | 已交付（2026-12-02） |
| `v0.3` | 层级可视化与查询增强 | 未开始 |
| `v1.0` | 稳定的组织+人物混合关系图 | 未开始 |

## v0.2 计划要点（实施中）

- 实体：`persons` + 新增 `organizations`（`org_type`：company/school/government/lab/department/team/incubator/other）。
- 关系：单表多态 `relations`，支持 person-person / person-org / org-org；v1 库自动迁移。
- 关系语义（已决定）：
  - `包含`：organization → organization（唯一层级来源）
  - `隶属`：person → organization（成员）
  - `领导`：person → organization
  - `合作`：organization → organization（对称，只录一条）
  - `资助`：person/organization → organization
- 可视化：人物圆形 + 组织圆角矩形，类型图例/过滤，组织详情（成员/子组织）。
- 演示数据：香港科技大学 + 李泽湘生态（7 组织 / 8 人物 / 26 关系）。

## 版本号同步位置

较大改动后需要同时更新：

1. `support/schema.sql` 头部注释中的版本号；
2. `support/docs/contracts/data-model.md` 顶部的版本标注；
3. `status.md` 的「版本记录」与「进度总结」。
