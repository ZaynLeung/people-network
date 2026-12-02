# 人际网数据模型（契约 v1）

本文件是数据库、入库、抽取、可视化四个 skill 的共同契约。改它之前先改这里，再改代码。

## 1. SQLite 表

DDL 唯一来源：`support/schema.sql`。

| 表 | 用途 | 关键约束 |
| --- | --- | --- |
| `meta` | schema 版本、创建时间 | `key` 主键 |
| `materials` | 每批原始资料留档 | — |
| `persons` | 人物 | `name` 保留原始写法；`tags` 为 JSON 数组字符串 |
| `person_aliases` | 归一化别名 → 人物 | `alias` 主键（全局唯一）；`display` 存首发原始写法 |
| `relations` | 有向关系 `source -[relation]-> target` | `(source_id, target_id, relation)` 唯一 |

## 2. 归一化规则（`normalize_name`）

查重匹配用的 key，不改变存储的原文：

1. `unicodedata.normalize("NFKC")`（全角转半角）；
2. 去掉首尾空白，连续空白合并为一个空格；
3. ASCII 字母转小写。

中文名不受大小写影响；`叶文洁`、` 叶文洁 `、`叶文洁`（全角空格）归一化后相同。
**不做**拼音/繁简/模糊匹配；模糊匹配只在 `ingest --fuzzy` 时给 warning，不自动合并。

## 3. 人物去重与合并

- 用 `name` 或任一 `alias` 的归一化值查 `person_aliases`：
  - 命中 → 复用该 `person_id`（计 `persons_merged`）；
  - 未命中 → 新建（计 `persons_created`）。
- 合并时只补充空字段（gender/avatar/notes），`tags` 取并集，别名追加写入；不覆盖已有非空值。
- 别名冲突：某 alias 已属于人物 A，输入又把它给人物 B → **不覆盖**，记 warning `W002`。
- 别名展示保真：`person_aliases.alias` 只存归一化 key 用于匹配；同表 `display` 列保存首次录入的原始写法，`export`/`search` 展示原样（如 `Alice` 不会显示成 `alice`）。
- 旧库迁移限制：给已存在的旧表补 `display` 列时只能按归一化 key 回填，旧数据里 ASCII 别名原来的大小写无法恢复（此后新录入的别名保真）。
- 同名不同人目前无法区分：属于已知限制，需要区分时给不同 `aliases` 或 `notes`。

## 4. 关系去重

- key 为 `(source_id, target_id, relation)`；重复 → 跳过并计 `relations_skipped`。
- 同一对人物可以有两条相反方向的关系（如 A→B「师父」、B→A「徒弟」），但只应在语义需要时同时录入。
- 重复时：`confidence` 取较大值，`evidence` 追加（`；` 分隔，总长 ≤ 1000 字符），不新增行。

## 5. 抽取输入 JSON（v1）

skill `people-network-extract` 的产出，也是 `ingest` 的输入：

```json
{
  "version": 1,
  "material": {
    "title": "三体人物关系演示数据",
    "source": "support/examples/three_body_story.md",
    "content": "原始资料全文（可选，建议保留）"
  },
  "persons": [
    {
      "name": "叶文洁",
      "aliases": ["叶教授", "叶老师"],
      "gender": "女",
      "avatar": "",
      "tags": ["天体物理学家", "红岸基地"],
      "notes": "ETO 精神领袖"
    }
  ],
  "relations": [
    {
      "source": "叶文洁",
      "target": "杨冬",
      "relation": "母亲",
      "category": "亲属",
      "color": "",
      "confidence": 0.95,
      "evidence": "叶文洁是杨冬的母亲"
    }
  ]
}
```

字段约束：

| 字段 | 必填 | 约束 |
| --- | --- | --- |
| `version` | 是 | 必须为 `1` |
| `material` | 否 | 对象；`title/source/content` 字符串，缺省 `""` |
| `persons[].name` | 是 | 非空，≤ 100 字符，NFKC 后不为空 |
| `persons[].aliases` | 否 | 字符串数组，去重，每项 ≤ 100 字符；不得与 `name` 重复 |
| `persons[].gender` | 否 | `男` / `女` / `其他` / `""` |
| `persons[].avatar` | 否 | 项目根目录相对路径（如 `assets/avatars/ye.jpg`）或 http(s) URL；空则由前端首字兜底 |
| `persons[].tags` | 否 | 字符串数组 |
| `persons[].notes` | 否 | 字符串 |
| `relations[].source/target` | 是 | 人物名或别名；先在**本批 persons** 中解析，再查数据库 |
| `relations[].relation` | 是 | 关系文本，≤ 50 字符。方向语义：`source` 是主体、`target` 是对象 |
| `relations[].category` | 否 | 建议枚举，见下；未知归「其他」 |
| `relations[].color` | 否 | 6 位 hex（不带 `#`），一般留空由导出层配色 |
| `relations[].confidence` | 否 | `0 < x <= 1`，缺省 `1.0` |
| `relations[].evidence` | 否 | 支撑关系的原文片段，≤ 500 字符 |

`category` 枚举与配色（导出层使用，hex 不带 `#`）：

| category | color |
| --- | --- |
| 亲属 | `e07a5f` |
| 朋友 | `6a994e` |
| 同事 | `4a7fb5` |
| 师生 | `9b5de5` |
| 恋人 | `d64f8a` |
| 敌对 | `c0392b` |
| 合作 | `2a9d8f` |
| 其他 / 未知 | `8d99ae` |

## 6. 导出格式（供可视化）

`python -m people_network export` / `render` 使用：

```json
{
  "nodes": [
    {"id": 1, "role_id": 1, "name": "叶文洁", "avatar": "", "group": 1,
     "tags": ["天体物理学家"], "gender": "女", "aliases": ["叶教授"], "notes": "ETO 精神领袖"}
  ],
  "links": [
    {"source": 0, "target": 1, "relation": "母亲", "category": "亲属", "color": "e07a5f",
     "confidence": 0.95, "evidence": "叶文洁是杨冬的母亲。"}
  ]
}
```

- 必填：`nodes[].id/role_id/name/avatar/group`，`links[].source/target/relation/category/color`。
- 可选附加字段：`nodes[].tags/gender/aliases/notes`、`links[].confidence/evidence`。前端必须兼容缺失（缺了就少显示，不报错）。
- `nodes` 按 `persons.id` 升序；`role_id` = `persons.id`（前端 pattern id 用）。
- `links.source/target` 是 **nodes 数组下标**（relation-chart 兼容格式）；`color` 由 `category` 映射，显式 `relations.color` 优先。
- 可视化的 `avatar`：本地文件由 `render` 复制到 `web/img/` 并重写为 `img/<basename>`；http(s) URL 原样保留。

## 7. 时间与编码

- 时间戳：本地时区 ISO 8601，精确到秒，如 `2026-11-08T01:02:03+08:00`。
- 所有 JSON/文本文件读写一律 UTF-8；CLI 输出中文不转义为 `\uXXXX`。
