# CLI 与 Python 接口契约（v1）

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
| `init` | 建库并建表 | `--db`、`--force` | `{"ok":true,"db":...,"created":true/false}` |
| `ingest` | 把抽取 JSON 入库（校验→去重→写库） | `--input FILE`、`--db`、`--dry-run`、`--fuzzy` | 见 §2.1 |
| `validate` | 只校验不写库 | `--input FILE`、`--db`、`--fuzzy` | `{"ok":true,"errors":[],"warnings":[],"counts":{"persons":N,"relations":N}}` |
| `export` | 导出可视化 JSON | `--out FILE`、`--db` | `{"ok":true,"out":...,"nodes":N,"links":N}` |
| `render` | 从库生成静态可视化站点 | `--db`、`--out-dir`（默认 `web/people-network`）、`--title` | `{"ok":true,"out_dir":...,"index":...,"nodes":N,"links":N,"file_url":...}` |
| `serve` | 渲染并起本地 HTTP 服务（阻塞） | `--db`、`--out-dir`、`--host 127.0.0.1`、`--port 8765`、`--no-browser`、`--no-render` | 先打印 `Serving at http://127.0.0.1:8765/`，直到 Ctrl+C |
| `stats` | 网络统计 | `--db` | `{"ok":true,"persons":N,"relations":N,"materials":N,"categories":{...},"top_connected":[{"name":...","degree":N}]}` |
| `search` | 按姓名/别名/备注搜索 | `--query Q`、`--db`、`--limit 20` | `{"ok":true,"query":...,"results":[...]}` |
| `path` | 两人最短关系路径 | `--from A`、`--to B`、`--db`、`--max-depth 6` | `{"ok":true,"found":true,"length":N,"path":[{"person":...,"relation":...,"direction":"->"}]}` |

### 2.1 `ingest` / `validate` 输出

```json
{
  "ok": true,
  "db": "web-databases/people_network.db",
  "dry_run": false,
  "material_id": 1,
  "persons_created": 12,
  "persons_merged": 3,
  "relations_created": 22,
  "relations_skipped": 2,
  "warnings": ["W003: 关系已存在，跳过 叶文洁->杨冬 母亲"],
  "errors": []
}
```

校验失败时 `ok=false`、`errors` 为 `"E011: persons[2].name 不能为空"` 形式，退出码 2，不写库。

## 3. Python 模块接口（供 viz / 测试 / 后续扩展）

包根：`people_network/`（无 src 布局，无需安装即可 `-m people_network`）。

```python
# people_network/db.py  —— 只依赖 db.py 的公开函数
PROJECT_ROOT: Path            # = Path(__file__).resolve().parent.parent
DEFAULT_DB: Path              # = PROJECT_ROOT / "web-databases" / "people_network.db"

def connect(db_path: str | Path | None = None) -> sqlite3.Connection
    # row_factory=sqlite3.Row；执行 PRAGMA foreign_keys=ON；父目录不存在时创建

def init_db(conn: sqlite3.Connection, *, force: bool = False) -> bool
    # 执行 support/schema.sql；返回是否新建

def normalize_name(value: str) -> str
def find_person(conn, name_or_alias: str) -> sqlite3.Row | None
def upsert_person(conn, payload: dict) -> tuple[int, bool]        # (person_id, created)
def upsert_relation(conn, payload: dict) -> tuple[int, bool]      # (relation_id, created)
def insert_material(conn, payload: dict) -> int
def get_stats(conn) -> dict
def search_persons(conn, query: str, limit: int = 20) -> list[dict]
def shortest_path(conn, a: str, b: str, max_depth: int = 6) -> dict | None

# people_network/ingest.py
def load_extraction(path: str | Path) -> dict
def validate_extraction(conn, data: dict, *, fuzzy: bool = False) -> tuple[list[str], list[str]]  # errors, warnings
def ingest(conn, data: dict, *, dry_run: bool = False, fuzzy: bool = False) -> dict

# people_network/export.py
CATEGORY_COLORS: dict[str, str]          # 见 data-model.md §5
def build_chart_data(conn) -> dict       # {"nodes": [...], "links": [...]}，见 data-model.md §6

# people_network/render.py
def render_site(conn, project_root: Path, out_dir: Path, title: str = "人际网") -> dict
    # 读取 people_network/viz/ 模板 -> 写 out_dir/index.html + data.json + 样式/脚本/vendor/img
    # 返回 {"out_dir": str, "index": str, "nodes": int, "links": int, "file_url": str}

# people_network/serve.py
def serve_site(project_root: Path, out_dir: Path, host: str = "127.0.0.1",
               port: int = 8765, open_browser: bool = True) -> None
    # ThreadingHTTPServer 提供 out_dir；打印 URL；阻塞至 Ctrl+C

# people_network/cli.py
def main(argv: list[str] | None = None) -> int
```

`cli.py` 中 `render`/`serve` 命令必须**函数内延迟 import** `render`/`serve`，保证并行开发时其余命令先可用。

## 4. 错误码（`validate`/`ingest`）

| code | 含义 |
| --- | --- |
| E001 | `version` 不是 1 |
| E010 | `persons` 不是非空数组 |
| E011 | `persons[i].name` 为空/超长 |
| E012 | `persons[i].aliases` 不是字符串数组 |
| E020 | `relations` 不是数组 |
| E021 | `relations[i].source/target` 为空 |
| E022 | `relations[i]` 的 source/target 在批次与数据库中都找不到 |
| E023 | `relations[i].relation` 为空/超长 |
| E024 | `confidence` 不在 `(0, 1]` |
| E000 | 输入文件不存在或不可读（实现补充码） |
| E900 | 运行时/服务错误，如 `serve` 目标目录不存在（实现补充码） |
| W001 | 未提供 `material.content`（建议保留原文） |
| W002 | 别名已被其他人物占用，未覆盖 |
| W003 | 关系重复，已跳过 |
| W004 | 未知 category，按「其他」处理 |
| W005 | gender 不在 `男/女/其他` |
| W006 | `--fuzzy` 发现疑似同一人物（不自动合并） |
