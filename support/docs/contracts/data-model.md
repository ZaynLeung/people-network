# 人际网数据模型（契约 v2）

本文件是数据库、入库、抽取、可视化四个 skill 的共同契约。改它之前先改这里，再改代码。
v2 在 v1 的基础上引入**组织实体**与**多态关系**（person ↔ organization），并保持 v1 数据/JSON 向后兼容。

## 1. SQLite 表

DDL 唯一来源：`support/schema.sql`。

| 表 | 用途 | 关键约束 |
| --- | --- | --- |
| `meta` | schema 版本（`schema_version=2`）、创建时间 | `key` 主键 |
| `materials` | 每批原始资料留档 | — |
| `persons` | 人物 | `name` 保留原始写法；`tags` 为 JSON 数组字符串 |
| `person_aliases` | 归一化别名 → 人物 | `alias` 主键（全局唯一）；`display` 存首次原始写法 |
| `organizations` | 组织 | `org_type` 见 §2；`tags` 为 JSON 数组 |
| `organization_aliases` | 归一化别名 → 组织 | `alias` 主键（与人物别名分表，互不冲突） |
| `relations` | 有向多态关系 | `(source_type, source_id, target_type, target_id, relation)` 唯一 |

## 2. 组织类型（`org_type`）

`company`（公司）、`school`（学校）、`government`（政府机构）、`lab`（实验室）、`department`（院系/部门）、`team`（课题组/团队）、`incubator`（孵化器/产业基地）、`other`（其他）。
未知类型 → 归 `other` 并给 warning `W010`。

## 3. 归一化规则（`normalize_name`）

人物与组织共用同一函数：

1. `unicodedata.normalize("NFKC")`（全角转半角）；
2. 去掉首尾空白，连续空白合并为一个空格；
3. ASCII 字母转小写。

**不做**拼音/繁简/模糊匹配；模糊匹配只在 `ingest --fuzzy` 时给 warning，不自动合并。

## 4. 去重与合并

- 人物：按 `name`/`alias` 归一化值查 `person_aliases`，命中复用（`persons_merged`），否则新建。
- 组织：按 `name`/`alias` 归一化值查 `organization_aliases`，命中复用（`organizations_merged`），否则新建。
- 合并时只补充空字段（gender/org_type/avatar/notes），`tags` 取并集，别名追加写入；不覆盖已有非空值。
- 别名冲突：alias 已属于其他实体 → 不覆盖，记 `W002`。
- 别名展示保真：`alias` 列存归一化 key，`display` 列存首次原始写法；`export`/`search` 展示 `display`。
- 同一名称同时存在于人物与组织：**必须**在 JSON 中显式 `source_type`/`target_type`，否则 `E033`。

## 5. 关系语义与方向约定（重要）

一条事实只录一个方向；查询时按语义反推。**禁止**用 `contains` 表达成员（用 `member_of`）。

| relation 文本（建议） | 方向 | 含义 | category | 对称 |
| --- | --- | --- | --- | --- |
| 包含 | organization → organization | 父组织包含子组织（层级） | `包含` | 否 |
| 隶属 / 校友 / 入驻 | person → organization | 人物属于该组织 | `成员` | 否 |
| 领导 / 校长 / 主任 / 创始人 | person → organization | 人物领导该组织 | `领导` | 否 |
| 合作 / 产学研合作 / 孵化合作 | organization → organization | 组织合作/伙伴（只录一条） | `合作` | 仅当 relation 文本属于 `SYMMETRIC_RELATIONS` 时无箭头 |
| 资助 / 投资 | person|organization → organization | 资助关系 | `资助` | 否 |
| 亲属/朋友/同事/师生/恋人/敌对 | person → person | 原有关系，语义不变 | 同左 | 否 |
| 共同创办人 等 | person → person | 人物间合作 | `合作` | 否（人物间「合作」仍是有向关系） |

应用层约束（`validate`/`ingest` 检查）：

- 禁止自环（source 与 target 是同一实体）→ `E035`。
- `包含` 构成的层级图必须无环 → `E034`。
- 同一对实体不允许同时出现 `包含` 与 `隶属` 的等价冲突 → `W012`（保留先录入的一条）。
- 对称关系由 **relation 文本** 判定（`SYMMETRIC_RELATIONS` = `{合作, 产学研合作, 孵化合作, 联合, 伙伴, 战略合作}`）；对称关系反向重复录入 → `W011`，跳过反向边。category=`合作` 但 relation 是「保护/邀请/追随/利用/共同创办人」等人物间关系时仍是**有向**关系。

## 6. 关系去重

- key 为 `(source_type, source_id, target_type, target_id, relation)`；重复 → 跳过并计 `relations_skipped`。
- 重复时：`confidence` 取较大值，`evidence` 追加（`；` 分隔，总长 ≤ 1000 字符），不新增行。
- 同一对实体可有方向相反的两条不同 relation（如 A→B「师父」、B→A「徒弟」）；对称关系只录一条。

## 7. 抽取输入 JSON（v2）

skill `people-network-extract` 的产出，也是 `ingest` 的输入。**v1 仍被接受**（按纯人物处理）。

```json
{
  "version": 2,
  "material": {
    "title": "香港科技大学与李泽湘生态演示数据",
    "source": "support/examples/hkust_li_material.md",
    "content": "原始资料全文（可选，建议保留）"
  },
  "persons": [
    {"name": "李泽湘", "aliases": ["李教授"], "gender": "男", "avatar": "", "tags": ["教授"], "notes": ""}
  ],
  "organizations": [
    {"name": "香港科技大学", "aliases": ["港科大"], "org_type": "school", "avatar": "", "tags": ["高校"], "notes": ""}
  ],
  "relations": [
    {"source": "香港科技大学", "source_type": "organization",
     "target": "电子及计算机工程学系", "target_type": "organization",
     "relation": "包含", "category": "包含", "confidence": 0.95, "evidence": "..."},
    {"source": "李泽湘", "source_type": "person",
     "target": "电子及计算机工程学系", "target_type": "organization",
     "relation": "隶属", "category": "成员", "confidence": 0.9, "evidence": "..."}
  ]
}
```

字段约束：

| 字段 | 必填 | 约束 |
| --- | --- | --- |
| `version` | 是 | `1`（旧格式，纯人物）或 `2` |
| `persons[]` | v2 可空* | 字段同 v1：name/aliases/gender/avatar/tags/notes |
| `organizations[]` | 否 | `name` 必填；`org_type` 见 §2；`aliases/tags/notes/avatar` 同人物 |
| `relations[].source/target` | 是 | 人物名/别名或组织名/别名 |
| `relations[].source_type/target_type` | 否** | `person` / `organization`；缺省按批次与库解析，同名冲突必须显式 |
| `relations[].relation` | 是 | 关系文本 ≤ 50 字符；方向：source 是主体、target 是对象 |
| `relations[].category` | 否 | 枚举见 §8；未知归「其他」 |
| `relations[].color` | 否 | 6 位 hex（不带 `#`），一般留空由导出层配色 |
| `relations[].confidence` | 否 | `0 < x <= 1`，缺省 `1.0` |
| `relations[].evidence` | 否 | 原文片段 ≤ 500 字符 |

\* v2 要求 `persons` 与 `organizations` 至少一个非空。
\** 省略时按「本批 persons → 本批 organizations → 库 persons → 库 organizations」顺序解析；同时命中或都不命中按 `E033`/`E022` 处理。

## 8. category 枚举与配色

导出层使用（hex 不带 `#`）：

| category | color | category | color |
| --- | --- | --- | --- |
| 亲属 | `e07a5f` | 朋友 | `6a994e` |
| 同事 | `4a7fb5` | 师生 | `9b5de5` |
| 恋人 | `d64f8a` | 敌对 | `c0392b` |
| 合作 | `2a9d8f` | 包含 | `e9c46a` |
| 成员 | `0b7285` | 领导 | `f4a261` |
| 资助 | `5c6b73` | 其他 / 未知 | `8d99ae` |

## 9. 导出格式（供可视化 v2）

`python -m people_network export` / `render` 使用：

```json
{
  "nodes": [
    {"id": 1, "role_id": 1, "type": "person", "name": "李泽湘", "avatar": "", "group": 1,
     "tags": ["教授"], "gender": "男", "aliases": ["李教授"], "notes": "..."},
    {"id": 2, "role_id": 2, "type": "organization", "org_type": "school", "name": "香港科技大学",
     "avatar": "", "group": 2, "tags": ["高校"], "notes": "..."}
  ],
  "links": [
    {"source": 0, "target": 2, "relation": "隶属", "category": "成员", "color": "0b7285",
     "source_type": "person", "target_type": "organization",
     "symmetric": false, "confidence": 0.9, "evidence": "..."}
  ]
}
```

- 必填：`nodes[].id/role_id/type/name/avatar/group`，`links[].source/target/relation/category/color/source_type/target_type`。
- 组织节点额外必填 `org_type`；`symmetric` 由 **relation 文本** 判定（`SYMMETRIC_RELATIONS`：合作/产学研合作/孵化合作/联合/伙伴/战略合作 → true），供前端不画箭头；人物间的「保护/邀请/追随/利用」等 `category=合作` 关系仍为有向（画箭头）。
- `links.source/target` 是 **nodes 数组下标**；`color` 由 category 映射，显式 `relations.color` 优先。
- 本地头像由 `render` 复制到 `web/<主题>/img/` 并重写为 `img/<basename>`；http(s) 原样保留。

## 10. v1 → v2 迁移

- `init_db` 检测 `relations` 缺 `source_type`：事务内重建表，旧行全部写 `('person', source_id, 'person', target_id)`；`meta.schema_version` 置 2。
- 迁移幂等；旧库的人物/关系/别名/资料数据不变（行数与抽样校验）。
- v1 JSON 直接可 ingest（`version: 1` 与缺省 `*_type` 按 `person` 处理）。

## 11. 时间与编码

- 时间戳：本地时区 ISO 8601，精确到秒，如 `2026-12-02T18:30:00+08:00`。
- 所有 JSON/文本文件读写一律 UTF-8；CLI 输出中文不转义为 `\uXXXX`。
