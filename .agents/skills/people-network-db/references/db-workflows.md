# 数据库工作流与排错（schema v2）

配合 `people-network-db` 的 SKILL.md 使用。命令一律在项目根目录执行（本 skill 目录的 `../../..`），解释器为 `.venv\Scripts\python.exe`。v2 新增组织与多态关系；v1 数据/JSON 向后兼容。

## 1. 完整参数表

| 命令 | 参数（默认值） | 输出要点 |
| --- | --- | --- |
| `init` | `--db`（`web-databases/people_network.db`）、`--force` | `ok/db/created/schema_version` |
| `ingest` | `--input FILE`（必填）、`--db`、`--dry-run`、`--fuzzy` | 人物/组织/关系计数 + warnings/errors |
| `validate` | `--input FILE`、`--db`、`--fuzzy` | `ok/errors/warnings/counts{persons,organizations,relations}` |
| `export` | `--out FILE`、`--db` | `out`、`nodes`、`links` |
| `render` | `--db`、`--out-dir`（默认 `web/people-network`）、`--title` | `out_dir/index/nodes/links/file_url` |
| `serve` | `--db`、`--out-dir`、`--host 127.0.0.1`、`--port 8765`、`--no-browser`、`--no-render` | 打印 `Serving at http://127.0.0.1:8765/`，阻塞 |
| `stats` | `--db` | `persons/organizations/relations/materials/categories/relation_types/top_connected` |
| `search` | `--query Q`、`--type person\|organization\|all`、`--db`、`--limit 20` | `type`、`results[].type` |
| `path` | `--from A`、`--to B`、`--db`、`--max-depth 6` | `found/length/path[]`（含 from_type/to_type） |
| `orgs` | `--type ORG_TYPE`、`--db` | `organizations[]`（member_count/child_count） |
| `members` | `--org NAME`、`--include-sub`、`--db` | `org`、`members[]`、`sub_orgs[]` |
| `org-tree` | `--root NAME`、`--max-depth 3`、`--db` | `root`、`tree`（children） |
| `person-orgs` | `--person NAME`、`--db` | `memberships[]`、`leads[]` |

`render`/`serve` 的修改与预览细节属于 `people-network-viz` skill；本 skill 只负责数据侧。

## 2. 输出示例与字段语义

`ingest` 成功（v2）：

```json
{
  "ok": true,
  "db": "web-databases/people_network.db",
  "dry_run": false,
  "schema_version": 2,
  "material_id": 1,
  "persons_created": 8,
  "persons_merged": 0,
  "organizations_created": 7,
  "organizations_merged": 0,
  "relations_created": 26,
  "relations_skipped": 0,
  "warnings": [],
  "errors": []
}
```

`validate` 失败（退出码 2，不写库）：

```json
{"ok": false, "errors": ["E033: relations[3] 实体类型无法判定: 李泽湘", "E035: relations[5] 自环"], "warnings": [], "counts": {"persons": 0, "organizations": 0, "relations": 0}}
```

`orgs`：

```json
{"ok": true, "organizations": [{"id": 1, "name": "香港科技大学", "org_type": "school", "tags": ["高校"], "notes": "", "member_count": 3, "child_count": 1}]}
```

`members`：

```json
{"ok": true, "org": {"id": 1, "name": "香港科技大学", "org_type": "school"}, "members": [{"person": "汪滔", "relation": "校友", "category": "成员", "confidence": 0.9}], "sub_orgs": []}
```

`org-tree`：

```json
{"ok": true, "root": "香港科技大学", "tree": {"name": "香港科技大学", "org_type": "school", "children": [{"name": "香港科技大学工学院", "org_type": "department", "children": []}]}}
```

`person-orgs`：

```json
{"ok": true, "person": "李泽湘", "memberships": [{"org": "电子及计算机工程学系", "relation": "隶属", "category": "成员", "confidence": 0.95}], "leads": [{"org": "大疆创新", "relation": "早期投资", "category": "资助", "confidence": 0.85}]}
```

`path`（跨实体）：

```json
{"ok": true, "found": true, "length": 2, "path": [{"from": "汪滔", "from_type": "person", "relation": "创始人", "to": "大疆创新", "to_type": "organization", "direction": "->"}]}
```

`stats`：

```json
{"ok": true, "persons": 8, "organizations": 7, "relations": 26, "materials": 1, "categories": {"包含": 3, "成员": 4, "领导": 6}, "relation_types": {"包含": 3}, "top_connected": [{"type": "person", "name": "李泽湘", "degree": 9}]}
```

解析时先看 `ok`，再看计数/结果；不要把 stderr 拼进 JSON 解析。

## 3. 幂等矩阵

| 操作 | 重复执行效果 |
| --- | --- |
| `init` | `created:false`，v1 库自动迁移到 v2，不破坏数据 |
| `ingest` 同一文件 | 人物/组织合并、关系跳过，计数给出 created/merged/skipped |
| `ingest --dry-run` | 只报告会发生的变更，不写库 |
| `export` | 覆盖输出文件，幂等 |
| `render` | 覆盖 `web/<主题>/`，幂等 |
| `validate` | 只读，恒定 |
| `orgs/members/org-tree/person-orgs/search/path/stats` | 只读，恒定 |

## 4. v1 → v2 迁移检查

```powershell
# 1) 备份 v1 库（务必先做）
Copy-Item web-databases/people_network.db artifacts/tmp/people_network.v1.backup.db -Force

# 2) 对备份副本执行 init，触发迁移（不要在原库上反复试）
Copy-Item artifacts/tmp/people_network.v1.backup.db artifacts/tmp/migrate_test.db -Force
.venv\Scripts\python.exe -m people_network init --db artifacts/tmp/migrate_test.db

# 3) 对比迁移前后计数与抽样
.venv\Scripts\python.exe -m people_network stats --db web-databases/people_network.db
.venv\Scripts\python.exe -m people_network stats --db artifacts/tmp/migrate_test.db
.venv\Scripts\python.exe -m people_network search --query <旧库中的人物> --db artifacts/tmp/migrate_test.db
```

- 迁移后 `schema_version=2`，原 persons/relations/aliases/materials 行数应一致；旧关系全部为 `person→person`。
- v1 JSON（`version:1`）直接 `ingest` 即可，缺省实体类型按 `person`。
- 迁移异常：保留备份与原库，停止写入，报告 Lead；不要手工 UPDATE `relations`。

## 5. 只读 SQL 排查

库是标准 SQLite，CLI 没覆盖的查询可以只读 SQL 查（只 SELECT）：

```powershell
# 组织列表与类型
.venv\Scripts\python.exe -c "import sqlite3,json;c=sqlite3.connect('web-databases/people_network.db');print(json.dumps([dict(r) for r in c.execute('SELECT id,name,org_type,tags FROM organizations ORDER BY id')],ensure_ascii=False,indent=2))"

# 某组织的成员（多态关系要按 source_type/target_type 分表 join）
.venv\Scripts\python.exe -c "import sqlite3,json;c=sqlite3.connect('web-databases/people_network.db');print(json.dumps([dict(r) for r in c.execute('SELECT p.name AS person, r.relation, r.category FROM relations r JOIN persons p ON r.source_type=? AND r.source_id=p.id JOIN organizations o ON r.target_type=? AND r.target_id=o.id WHERE o.name=?',('person','organization','香港科技大学'))],ensure_ascii=False,indent=2))"

# 检查包含层级是否有环（应返回空）
.venv\Scripts\python.exe -c "import sqlite3;c=sqlite3.connect('web-databases/people_network.db');print(list(c.execute('SELECT source_id,target_id,relation,COUNT(*) FROM relations GROUP BY source_type,source_id,target_type,target_id,relation HAVING COUNT(*)>1')))"
```

- 写操作一律走 CLI，不要直接 `INSERT`/`UPDATE`，否则绕过归一化、去重与自环/成环校验。
- 查询前先确认没有进程在写（停掉 `serve` 后写库）。

## 6. 备份、重建、恢复

```powershell
# 备份（写库/迁移前建议做一次）
Copy-Item web-databases/people_network.db artifacts/tmp/people_network.backup.db -Force

# 重新初始化（--force 行为以实现为准；先备份，事后用 stats 确认数据仍在）
.venv\Scripts\python.exe -m people_network init --force --db web-databases/people_network.db
.venv\Scripts\python.exe -m people_network ingest --db web-databases/people_network.db --input support/examples/hkust_li_network.json

# 恢复：停掉所有写进程后用备份覆盖
Copy-Item artifacts/tmp/people_network.backup.db web-databases/people_network.db -Force
```

重建/重新初始化可能丢数据；先备份，并把影响写进汇报、得到用户确认（属 `people-network-lead` 门禁范围）。一图一库：不要覆盖其他主题的库（`web-databases/<主题>.db`）。

## 7. 常见错误对照

| 症状 | 判定 | 动作 |
| --- | --- | --- |
| `No module named people_network` | 不在项目根 | `cd` 到项目根重试 |
| 退出码 2 + `E0xx` | 输入 JSON 不合契约 | 按错误码改 JSON，重跑 validate |
| `E033` | 同名实体类型不明/冲突 | 补 `source_type`/`target_type` 或确认名称唯一 |
| `E034`/`E035` | 包含成环 / 自环 | 用 `org-tree` 定位，删反向边/自环后重跑 |
| 退出码 1 + traceback | 运行时异常 | 保留 stderr，报告 Lead；不要重试覆盖数据 |
| `database is locked` | 有并发写/serve 占用 | 停掉其他进程，串行重试 |
| `W002` 别名冲突 | 别名已属于其他实体 | 人工确认归属，必要时换名或先查 search |
| `W010` 未知 org_type | 组织类型非枚举 | 改成 §2 枚举或确认按 `other` 处理 |
| `W011` 对称关系反向重复 | 合作录了两条 | 删掉反向一条 |
| `W012` 方向与 category 不符 | 如「包含」用在人物 | 按 §5 方向表改正 |
| `stats` 为 0 | 库为空或 `--db` 指错 | 确认库路径；先 `ingest` 演示数据 |
| 中文乱码 | 终端代码页 | 文件一律 UTF-8；PowerShell 可 `[Console]::OutputEncoding=[Text.UTF8Encoding]::new()` |
