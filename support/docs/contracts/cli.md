# CLI 与 Python 接口契约（v2）

## 0. 运行约定

- 项目根目录：即仓库根（skill 目录往上三层：`.agents/skills/<skill>/../../..`）。
- 解释器：项目根目录下 `.venv` 里的 Python（Windows：`.venv\Scripts\python.exe`；POSIX：`.venv/bin/python`）。
- 所有业务代码仅用 Python 标准库；不 `pip install` 任何运行时依赖。
- 所有命令在**项目根目录**执行：`cd <项目根>` 后运行 `.venv\Scripts\python.exe -m people_network ...`。
- 输出：stdout 打印**单个 UTF-8 JSON 对象**（`ensure_ascii=False`, `indent=2`）；调试信息走 stderr。
- 退出码：`0` 成功；`2` 输入/校验错误（JSON 含 `"ok": false` 与 `"errors"`）；`1` 运行时异常。
- `--db` 缺省 `web-databases/people_network.db`；相对路径按**项目根目录**解析，绝对路径原样使用。

## 1. 子命令

| 命令 | 作用 | 主要参数 | 成功输出要点 |
| --- | --- | --- | --- |
| `init` | 建库/建表/自动迁移 v1→v2 | `--db`、`--force` | `{"ok":true,"db":...,"created":true/false,"schema_version":2}` |
| `ingest` | 把抽取 JSON 入库（校验→去重→写库） | `--input FILE`、`--db`、`--dry-run`、`--fuzzy` | 见 §2.1 |
| `validate` | 只校验不写库 | `--input FILE`、`--db`、`--fuzzy` | `{"ok":true,"errors":[],"warnings":[],"counts":{"persons":N,"organizations":N,"relations":N}}` |
| `export` | 导出可视化 JSON | `--out FILE`、`--db` | `{"ok":true,"out":...,"nodes":N,"links":N}` |
| `render` | 从库生成静态可视化站点 | `--db`、`--out-dir`（默认 `web/people-network`）、`--title` | `{"ok":true,"out_dir":...,"index":...,"nodes":N,"links":N,"file_url":...}` |
| `serve` | 渲染并起本地 HTTP 服务（阻塞） | `--db`、`--out-dir`、`--host 127.0.0.1`、`--port 8765`、`--no-browser`、`--no-render` | 先打印 `Serving at http://127.0.0.1:8765/`，直到 Ctrl+C |
| `stats` | 网络统计 | `--db` | `{"ok":true,"persons":N,"organizations":N,"relations":N,"materials":N,"categories":{...},"relation_types":{...},"top_connected":[{"type":...","name":...","degree":N}]}` |
| `search` | 按名称/别名/备注搜索人物与组织 | `--query Q`、`--type person\|organization\|all`、`--db`、`--limit 20` | `{"ok":true,"query":...,"type":...,"results":[{"type":...,...}]}` |
| `path` | 两人/组织/跨实体最短关系路径 | `--from A`、`--to B`、`--db`、`--max-depth 6` | `{"ok":true,"found":true,"length":N,"path":[{"from":...,"from_type":...,"relation":...,"to":...,"to_type":...,"direction":"->"}]}` |
| `orgs` | 列出组织 | `--type ORG_TYPE`、`--db` | `{"ok":true,"organizations":[{"id","name","org_type","tags","notes","member_count","child_count"}]}` |
| `members` | 查组织成员（`member_of` 反向） | `--org NAME`、`--include-sub`、`--db` | `{"ok":true,"org":{...},"members":[{"person":...,"relation":...,"category":...,"confidence":...}],"sub_orgs":[...]}` |
| `org-tree` | 组织层级树（`包含`） | `--root NAME`、`--max-depth 3`、`--db` | `{"ok":true,"root":...,"tree":{"name","org_type","children":[...]}}` |
| `person-orgs` | 某人物所属/领导的组织 | `--person NAME`、`--db` | `{"ok":true,"person":...,"memberships":[...],"leads":[...]}` |

> 上表「成功输出要点」非穷举：实现可附加字段（如 `aliases`、`evidence`、`org_id`、`org_type` 等），调用方应忽略未知字段，只依赖契约列出的字段。

### 2.1 `ingest` / `validate` 输出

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
  "warnings": ["W011: 对称关系反向重复，跳过 ..."],
  "errors": []
}
```

校验失败时 `ok=false`、`errors` 为 `"E011: persons[2].name 不能为空"` 形式，退出码 2，不写库。

## 3. Python 模块接口

包根：`people_network/`（无 src 布局，无需安装即可 `-m people_network`）。

```python
# people_network/db.py
PROJECT_ROOT: Path            # = Path(__file__).resolve().parent.parent
DEFAULT_DB: Path              # = PROJECT_ROOT / "web-databases" / "people_network.db"
ENTITY_TYPES = ("person", "organization")
ORG_TYPES = ("company","school","government","lab","department","team","incubator","other")
SCHEMA_VERSION = 2

def connect(db_path=None) -> sqlite3.Connection
def init_db(conn, *, force: bool = False) -> bool          # 含 v1→v2 自动迁移
def normalize_name(value) -> str
def find_person(conn, name_or_alias) -> sqlite3.Row | None
def find_org(conn, name_or_alias) -> sqlite3.Row | None
def resolve_entity(conn, name, entity_type=None) -> tuple[str, sqlite3.Row] | None
def upsert_person(conn, payload) -> tuple[int, bool]
def upsert_organization(conn, payload) -> tuple[int, bool]
def upsert_relation(conn, payload) -> tuple[int, bool]     # payload 含 source_type/target_type
def insert_material(conn, payload) -> int
def get_stats(conn) -> dict
def search_entities(conn, query, entity_type="all", limit=20) -> list[dict]
def shortest_path(conn, a, b, max_depth=6) -> dict | None  # 跨实体
def org_members(conn, org_name, include_sub=False) -> dict
def org_tree(conn, root_name, max_depth=3) -> dict | None
def person_orgs(conn, person_name) -> dict | None

# people_network/ingest.py
def load_extraction(path) -> dict
def validate_extraction(conn, data, *, fuzzy=False) -> tuple[list[str], list[str]]
def ingest(conn, data, *, dry_run=False, fuzzy=False) -> dict

# people_network/export.py
CATEGORY_COLORS, SYMMETRIC_RELATIONS      # 对称关系按 relation 文本判定
def build_chart_data(conn) -> dict       # v2 格式见 data-model.md §9

# people_network/render.py / serve.py / cli.py：签名不变
```

`cli.py` 中 `render`/`serve` 命令必须**函数内延迟 import** `render`/`serve`。

## 4. 错误码（`validate`/`ingest`）

| code | 含义 |
| --- | --- |
| E001 | `version` 不是 1 或 2 |
| E010 | `persons` 不是数组 / v2 下 persons 与 organizations 同时为空 |
| E011 | `persons[i].name` 为空/超长 |
| E012 | `persons[i].aliases` 不是字符串数组 |
| E020 | `relations` 不是数组 |
| E021 | `relations[i].source/target` 为空 |
| E022 | `relations[i]` 的 source/target 在批次与数据库中都找不到 |
| E023 | `relations[i].relation` 为空/超长 |
| E024 | `confidence` 不在 `(0, 1]` |
| E030 | `organizations` 不是数组 |
| E031 | `organizations[i].name` 为空/超长 |
| E032 | `organizations[i].aliases` 不是字符串数组 |
| E033 | 实体类型无法判定或与显式 `*_type` 冲突 |
| E034 | `包含` 关系成环 |
| E035 | 关系自环（source 与 target 是同一实体） |
| E000 | 输入文件不存在或不可读（实现补充码） |
| E900 | 运行时/服务错误，如 `serve` 目标目录不存在（实现补充码） |
| W001 | 未提供 `material.content` |
| W002 | 别名已被其他实体占用，未覆盖 |
| W003 | 关系重复，已跳过 |
| W004 | 未知 category，按「其他」处理 |
| W005 | gender 不在 `男/女/其他` |
| W006 | `--fuzzy` 发现疑似同一人物（不自动合并） |
| W010 | 未知 org_type，按 `other` 处理 |
| W011 | 对称关系（relation 文本属于 `SYMMETRIC_RELATIONS`）反向重复，跳过 |
| W012 | 关系方向与 category 约定不符（如 `包含` 用于人物） |
