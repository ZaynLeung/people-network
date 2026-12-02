---
name: people-network-db
description: 人际网 SQLite 数据库命令手册（schema v2）：init 建库与 v1→v2 迁移、ingest 入库去重、validate 校验、export 导出、stats/search（人物+组织，--type）、path 跨实体，以及 orgs/members/org-tree/person-orgs 组织查询。用户说"建库/把资料入库/查组织成员/组织架构树/某人属于哪些组织/这两人怎么认识/数据库报错"时使用。
whenToUse: 用于数据库读写、跨人物与组织的查询和排错。从自然语言资料生成 JSON 用 people-network-extract；改图形与本地预览用 people-network-viz；需要先计划分工时先走 people-network-lead。
---

# 人际网数据库操作（schema v2）

CLI 契约以 `support/docs/contracts/cli.md` 为准；本 skill 给可直接复制的命令、输出解读与排错。v2 支持人物 + 组织与多态关系，v1 库/JSON 向后兼容。

## 前置

- 项目根目录 = 本 skill 目录的 `../../..`。**所有命令先在项目根执行**，否则 `No module named people_network`。
- 解释器：Windows `.venv\Scripts\python.exe`；POSIX `.venv/bin/python`。以 `-m people_network` 运行，无需安装。
- 数据库默认 `web-databases/people_network.db`（每张图一个库，如 `web-databases/<主题>.db`），相对路径按项目根解析；`--db` 可指定。
- schema 版本在 `meta.schema_version`；`init` 会把 v1 库自动迁移到 v2，**不要手工删库或改二进制**。
- stdout 是**单个 UTF-8 JSON 对象**（`ensure_ascii=False`、`indent=2`），调试信息走 stderr；退出码 `0` 成功、`2` 校验错误（不写库）、`1` 运行时异常。

## 命令速查（在项目根执行）

```powershell
# 建库/建表/自动迁移（输出含 schema_version:2）
.venv\Scripts\python.exe -m people_network init --db web-databases/people_network.db

# 只校验 / 入库（--input 支持 v1 与 v2 JSON）
.venv\Scripts\python.exe -m people_network validate --db web-databases/people_network.db --input support/examples/hkust_li_network.json
.venv\Scripts\python.exe -m people_network ingest --db web-databases/people_network.db --input support/examples/hkust_li_network.json

# 预演：看会新建/合并/跳过多少，不写库
.venv\Scripts\python.exe -m people_network ingest --db web-databases/people_network.db --input artifacts/out/xxx.json --dry-run

# 统计 / 搜索（--type person|organization|all）/ 跨实体路径
.venv\Scripts\python.exe -m people_network stats --db web-databases/people_network.db
.venv\Scripts\python.exe -m people_network search --query 李泽湘 --type all --limit 20
.venv\Scripts\python.exe -m people_network path --from 汪滔 --to 电子及计算机工程学系 --db web-databases/people_network.db

# 组织查询：列表 / 成员 / 层级树 / 某人所属组织
.venv\Scripts\python.exe -m people_network orgs --db web-databases/people_network.db
.venv\Scripts\python.exe -m people_network members --org 香港科技大学 --include-sub
.venv\Scripts\python.exe -m people_network org-tree --root 香港科技大学 --max-depth 3
.venv\Scripts\python.exe -m people_network person-orgs --person 李泽湘
```

## 解读输出

- `init`：`created` 与 `schema_version:2`；对已有 v1 库执行即自动迁移，行数与抽样数据应不变。
- `ingest`：`persons_created/merged`、`organizations_created/merged`、`relations_created/skipped`、`warnings/errors`；`dry_run:true` 不写库。
- `validate`：`ok`、`errors`、`warnings`、`counts`（persons/organizations/relations）。
- `stats`：`persons`、`organizations`、`relations`、`materials`、`categories`、`relation_types`、`top_connected`（含 `type/name/degree`）。
- `search`：`type` 回显筛选；`results[]` 每项含 `type`（person/organization）。
- `path`：跨实体最短路径；每步含 `from/from_type/relation/to/to_type/direction`。
- `orgs`：`organizations[]` 含 `id/name/org_type/tags/notes/member_count/child_count`。
- `members`：`org`、`members[]`（person/relation/category/confidence）、`sub_orgs[]`（`--include-sub` 时含子组织成员）。
- `org-tree`：`root` 与 `tree`（name/org_type/children），层级来自 `包含`。
- `person-orgs`：`memberships[]`（隶属/校友/入驻）与 `leads[]`（领导/创始人等）。

## 幂等、去重与迁移

- 重复 `ingest` 安全：人物/组织按归一化 `name`/`alias` 复用（`persons_merged`/`organizations_merged`），关系按五元组 `(source_type, source_id, target_type, target_id, relation)` 跳过（`relations_skipped`）。
- 重复关系取较大 `confidence`、追加 `evidence`；对称 category（合作）反向重复记 `W011` 并跳过。
- 别名冲突不覆盖（`W002`）；人物与组织别名分表存储，互不冲突。
- v1 库第一次 `init` 自动迁移到 v2（旧关系记为 person→person）；v1 JSON 可直接 ingest（缺省按 person 处理）。
- 修好资料后重跑同一文件即可，不要手工删库；要重建先备份（见 `references/db-workflows.md`）。

## 错误码处理

E 码（命中即不写库，退出码 2）：E001 version、E010 persons/实体为空、E011/E012 人物字段、E020–E024 关系字段、E030/E031/E032 组织字段、E033 实体类型无法判定或冲突、E034 包含成环、E035 关系自环、E000 输入文件不可读、E900 运行时/服务错误。按码改 JSON 后重跑 `validate`。
W 码（警告，继续但不忽略）：W001 缺原文、W002 别名冲突、W003 关系重复、W004 未知 category、W005 gender 非法、W006 疑似同一人物、W010 未知 org_type、W011 对称关系反向重复、W012 方向与 category 约定不符。

## 失败处理

- `No module named people_network`：当前目录不是项目根；`cd` 回项目根重试。
- 输出不是 JSON：看退出码；`1` 是运行时异常，把 stderr 原文贴进汇报。
- 写库被占用（database is locked）：先停掉正在跑的 `serve`/其他 ingest，串行重试。
- `E033`：同名人物/组织并存时补 `source_type`/`target_type`；名称不在库时确认是否需要先抽取入库。
- `E034`：`包含` 层级成环，用 `org-tree` 找环并删掉反向边。
- 迁移后数字不对：对比迁移前后 `stats` 与 `members`，保留备份库，报告 Lead，不要反复重建。
- 端口占用（serve）：换 `--port 8766`，不要杀未知进程。

## 验证

- `init` 后 `schema_version=2`；`stats` 的 persons/organizations/relations 与累计 ingest 一致。
- `search --query <某人或组织> --type all` 返回正确 `type`；`path` 跨实体能连通。
- `orgs`/`members`/`org-tree`/`person-orgs` 的结果与 demo 数据（`support/examples/hkust_li_network.json`）结构一致。
- `export --out artifacts/tmp/export.json` 后 `nodes`/`links` 与 stats 一致，且含 `type=organization` 节点。
- 需要完整参数表、输出示例、迁移检查清单、只读 SQL 排查、备份/重建流程时读 `references/db-workflows.md`。
