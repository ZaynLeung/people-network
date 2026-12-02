# 网络主体数据库索引

| 主题 | 数据库文件 | 人物 / 组织 / 关系 | 站点目录 | 备注 |
| --- | --- | --- | --- | --- |
| 三体 | `people_network.db` | 15 / 0 / 24 | `web/people-network/` | 默认图，v1 库已自动迁移到 schema v2 |
| 明日方舟 | `arknights.db` | 10 / 0 / 13 | `web/arknights/` | v1 库已自动迁移到 schema v2 |
| 港科大 · 李泽湘生态 | `hkust.db` | 8 / 7 / 26 | `web/hkust/` | v0.2 组织+人物演示，`hkust_li_network.json` 入库 |

> 数据库文件放在 `web-databases/`（整个目录已 gitignore，**不随仓库同步**）；本索引随仓库同步，用于说明本地应有哪些库。
> 所有库都是 `schema_version=2`（多态关系）；v1 旧库执行 `init` 会自动迁移。
