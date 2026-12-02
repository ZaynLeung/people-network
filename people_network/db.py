"""SQLite 访问层。

契约见 support/docs/contracts/cli.md §3 与 support/docs/contracts/data-model.md：
连接/初始化、姓名归一化、人物与关系去重写入、统计、搜索、最短关系路径。

本模块只依赖标准库，DDL 唯一来源是 support/schema.sql。
"""

from __future__ import annotations

import json
import sqlite3
import string
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT_ROOT / "web-databases" / "people_network.db"
SCHEMA_PATH = PROJECT_ROOT / "support" / "schema.sql"

UNKNOWN_CATEGORY = "其他"
GENDERS = ("男", "女", "其他")

# 契约要求只把 ASCII 字母转小写，其余字符保持不变。
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def now_iso() -> str:
    """本地时区 ISO 8601 时间戳（精确到秒），如 2026-11-08T01:02:03+08:00。"""

    return datetime.now().astimezone().isoformat(timespec="seconds")


def resolve_db_path(db_path: str | Path | None = None) -> Path:
    """把 --db 参数解析成绝对路径；相对路径按项目根目录解析。"""

    if db_path is None or str(db_path).strip() == "":
        return DEFAULT_DB
    path = Path(db_path).expanduser()
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def resolve_project_path(value: str | Path) -> Path:
    """把项目内相对路径解析为绝对路径；绝对路径原样返回。"""

    path = Path(value).expanduser()
    if path.is_absolute():
        return path
    return PROJECT_ROOT / path


def normalize_name(value: Any) -> str:
    """查重匹配 key：NFKC + 空白折叠 + ASCII 小写。不改变存储原文。"""

    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = " ".join(text.split())
    return text.translate(_ASCII_LOWER)


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _str_list(value: Any) -> list[str]:
    """把任意输入规整成去重后的字符串列表。"""

    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    try:
        items = list(value)
    except TypeError:
        return []
    result: list[str] = []
    for item in items:
        if item is None:
            continue
        text = str(item).strip()
        if text and text not in result:
            result.append(text)
    return result


def parse_tags(value: Any) -> list[str]:
    """解析 persons.tags 里存的 JSON 数组字符串。"""

    if isinstance(value, list):
        return _str_list(value)
    text = _as_text(value)
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return _str_list(parsed)


# ---------------------------------------------------------------------------
# 连接与初始化
# ---------------------------------------------------------------------------


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    """打开数据库连接；row_factory=Row，开启外键约束，父目录按需创建。"""

    path = resolve_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(row[0]) for row in rows}


_SCHEMA_TABLES = ("meta", "materials", "persons", "person_aliases", "relations")
# 删除顺序：先删引用方，再删被引用方，避免外键约束报错。
_DROP_ORDER = ("relations", "person_aliases", "persons", "materials", "meta")


def init_db(conn: sqlite3.Connection, *, force: bool = False) -> bool:
    """执行 support/schema.sql 建表；返回是否新建（force 重建也算新建）。

    同时负责旧库迁移：``person_aliases`` 缺 ``display`` 列时补列并回填
    （data-model.md §3 别名展示保真）。迁移幂等，可对旧 schema 原地升级。
    """

    schema_path = SCHEMA_PATH
    if not schema_path.exists():
        raise FileNotFoundError(f"schema 文件不存在: {schema_path}")

    existing = _table_names(conn)
    already = all(name in existing for name in _SCHEMA_TABLES)
    if force:
        for name in _DROP_ORDER:
            conn.execute(f"DROP TABLE IF EXISTS {name}")
        conn.commit()
        already = False

    conn.executescript(schema_path.read_text(encoding="utf-8"))
    _ensure_person_alias_display(conn)
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', '1')"
    )
    conn.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES('created_at', ?)", (now_iso(),)
    )
    conn.commit()
    return not already


def _ensure_person_alias_display(conn: sqlite3.Connection) -> bool:
    """补齐 person_aliases.display 列并回填；返回是否执行了 ALTER。

    - 旧库（v1 schema，只有 alias/person_id）：加列后把 display 回填为归一化 alias；
    - 新库 / 已迁移库：跳过 ALTER，仅回填空 display（幂等）。
    """

    columns = {
        str(row[1])
        for row in conn.execute("PRAGMA table_info(person_aliases)").fetchall()
    }
    altered = False
    if "display" not in columns:
        conn.execute(
            "ALTER TABLE person_aliases ADD COLUMN display TEXT NOT NULL DEFAULT ''"
        )
        altered = True
    conn.execute(
        "UPDATE person_aliases SET display = alias "
        "WHERE display IS NULL OR display = ''"
    )
    conn.commit()
    return altered


# ---------------------------------------------------------------------------
# 查找
# ---------------------------------------------------------------------------


def find_alias_owner(conn: sqlite3.Connection, alias_or_name: Any) -> int | None:
    """返回归一化 alias 对应的 person_id（不存在返回 None）。"""

    key = normalize_name(alias_or_name)
    if not key:
        return None
    row = conn.execute(
        "SELECT person_id FROM person_aliases WHERE alias = ?", (key,)
    ).fetchone()
    if row is None:
        return None
    return int(row[0])


def find_person(conn: sqlite3.Connection, name_or_alias: str) -> sqlite3.Row | None:
    """按姓名或别名（归一化后精确匹配）查人物。"""

    key = normalize_name(name_or_alias)
    if not key:
        return None
    return conn.execute(
        "SELECT p.* FROM person_aliases a JOIN persons p ON p.id = a.person_id "
        "WHERE a.alias = ?",
        (key,),
    ).fetchone()


def get_aliases(conn: sqlite3.Connection, person_id: int) -> list[str]:
    """返回人物的别名展示文本（display 优先，缺失回退归一化 key）。"""

    try:
        rows = conn.execute(
            "SELECT COALESCE(NULLIF(display, ''), alias) AS label "
            "FROM person_aliases WHERE person_id = ? ORDER BY alias",
            (int(person_id),),
        ).fetchall()
    except sqlite3.OperationalError:
        # 尚未迁移的旧库（没有 display 列）
        rows = conn.execute(
            "SELECT alias AS label FROM person_aliases WHERE person_id = ? "
            "ORDER BY alias",
            (int(person_id),),
        ).fetchall()
    return [str(row[0]) for row in rows]


def fetch_alias_entries(conn: sqlite3.Connection) -> list[tuple[int, str, str]]:
    """返回 [(person_id, normalized_alias_key, display)]；兼容旧库缺 display 列。"""

    try:
        rows = conn.execute(
            "SELECT person_id, alias, COALESCE(NULLIF(display, ''), alias) AS label "
            "FROM person_aliases ORDER BY person_id, alias"
        ).fetchall()
        return [
            (int(row[0]), str(row[1]), str(row[2])) for row in rows
        ]
    except sqlite3.OperationalError:
        try:
            rows = conn.execute(
                "SELECT person_id, alias FROM person_aliases "
                "ORDER BY person_id, alias"
            ).fetchall()
            return [(int(row[0]), str(row[1]), str(row[1])) for row in rows]
        except sqlite3.OperationalError:
            return []


# ---------------------------------------------------------------------------
# 写入（去重合并）
# ---------------------------------------------------------------------------


def upsert_person(conn: sqlite3.Connection, payload: dict) -> tuple[int, bool]:
    """写入人物；命中已有 name/alias 则合并。返回 (person_id, created)。

    ``person_aliases.alias`` 存归一化 key（匹配用），``display`` 存首次录入的
    原始写法（展示用，data-model.md §3）。
    """

    payload = payload or {}
    name = _as_text(payload.get("name"))
    name_key = normalize_name(name)
    aliases = _str_list(payload.get("aliases"))

    # key -> 首次录入的原始写法（name 本身也作为 alias 写入，display=persons.name）
    displays: dict[str, str] = {}
    if name_key:
        displays[name_key] = name
    alias_keys: list[str] = []
    for alias in aliases:
        key = normalize_name(alias)
        if not key or key == name_key or key in displays:
            continue
        displays[key] = alias
        alias_keys.append(key)
    keys = ([name_key] if name_key else []) + alias_keys

    pid: int | None = None
    for key in keys:
        owner = find_alias_owner(conn, key)
        if owner is not None:
            pid = owner
            break

    now = now_iso()
    created = False
    if pid is None:
        cursor = conn.execute(
            "INSERT INTO persons(name, gender, avatar, tags, notes, created_at, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                _as_text(payload.get("gender")),
                _as_text(payload.get("avatar")),
                json.dumps(_str_list(payload.get("tags")), ensure_ascii=False),
                _as_text(payload.get("notes")),
                now,
                now,
            ),
        )
        pid = int(cursor.lastrowid)
        created = True
    else:
        row = conn.execute("SELECT * FROM persons WHERE id = ?", (pid,)).fetchone()
        if row is not None:
            updates: dict[str, Any] = {}
            for field in ("gender", "avatar", "notes"):
                current = row[field] or ""
                incoming = _as_text(payload.get(field))
                if not current and incoming:
                    updates[field] = incoming
            existing_tags = parse_tags(row["tags"])
            merged_tags = list(existing_tags)
            for tag in _str_list(payload.get("tags")):
                if tag not in merged_tags:
                    merged_tags.append(tag)
            if merged_tags != existing_tags:
                updates["tags"] = json.dumps(merged_tags, ensure_ascii=False)
            updates["updated_at"] = now
            assignments = ", ".join(f"{key} = ?" for key in updates)
            conn.execute(
                f"UPDATE persons SET {assignments} WHERE id = ?",
                (*updates.values(), pid),
            )

    for key in keys:
        conn.execute(
            "INSERT OR IGNORE INTO person_aliases(alias, person_id, display) "
            "VALUES(?, ?, ?)",
            (key, pid, displays.get(key, "")),
        )
    conn.commit()
    return pid, created


def _append_evidence(existing: str, incoming: str, limit: int = 1000) -> str:
    existing = _as_text(existing)
    incoming = _as_text(incoming)
    if not incoming:
        return existing
    if not existing:
        return incoming[:limit]
    if incoming in existing:
        return existing
    if existing in incoming:
        return incoming[:limit]
    merged = f"{existing}；{incoming}"
    return merged[:limit]


def upsert_relation(conn: sqlite3.Connection, payload: dict) -> tuple[int, bool]:
    """写入关系；key 为 (source_id, target_id, relation)。返回 (relation_id, created)。"""

    payload = payload or {}
    source_id = int(payload.get("source_id") or 0)
    target_id = int(payload.get("target_id") or 0)
    relation = _as_text(payload.get("relation"))
    category = _as_text(payload.get("category"))
    color = _as_text(payload.get("color"))
    confidence = payload.get("confidence", 1.0)
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        confidence = 1.0
    if not (0.0 < confidence <= 1.0):
        confidence = 1.0
    evidence = _as_text(payload.get("evidence"))[:500]
    material_id = payload.get("material_id")
    now = now_iso()

    row = conn.execute(
        "SELECT * FROM relations WHERE source_id = ? AND target_id = ? AND relation = ?",
        (source_id, target_id, relation),
    ).fetchone()
    if row is None:
        cursor = conn.execute(
            "INSERT INTO relations(source_id, target_id, relation, category, color, "
            "confidence, evidence, material_id, created_at, updated_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                source_id,
                target_id,
                relation,
                category,
                color,
                confidence,
                evidence,
                material_id,
                now,
                now,
            ),
        )
        conn.commit()
        return int(cursor.lastrowid), True

    relation_id = int(row["id"])
    merged_confidence = max(float(row["confidence"]), confidence)
    merged_evidence = _append_evidence(row["evidence"], evidence)
    merged_category = row["category"] or category
    merged_color = row["color"] or color
    merged_material = row["material_id"] if row["material_id"] is not None else material_id
    conn.execute(
        "UPDATE relations SET confidence = ?, evidence = ?, category = ?, color = ?, "
        "material_id = ?, updated_at = ? WHERE id = ?",
        (
            merged_confidence,
            merged_evidence,
            merged_category,
            merged_color,
            merged_material,
            now,
            relation_id,
        ),
    )
    conn.commit()
    return relation_id, False


def insert_material(conn: sqlite3.Connection, payload: dict) -> int:
    """写入 materials 留档，返回 material_id。"""

    payload = payload or {}
    cursor = conn.execute(
        "INSERT INTO materials(title, source, content, created_at) VALUES(?, ?, ?, ?)",
        (
            _as_text(payload.get("title")),
            _as_text(payload.get("source")),
            _as_text(payload.get("content")),
            now_iso(),
        ),
    )
    conn.commit()
    return int(cursor.lastrowid)


# ---------------------------------------------------------------------------
# 查询：统计 / 搜索 / 路径
# ---------------------------------------------------------------------------


def get_stats(conn: sqlite3.Connection) -> dict:
    """网络统计：人物/关系/资料数量、关系分类分布、连接度最高的人物。"""

    stats: dict[str, Any] = {
        "persons": 0,
        "relations": 0,
        "materials": 0,
        "categories": {},
        "top_connected": [],
    }
    try:
        stats["persons"] = int(
            conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
        )
        stats["relations"] = int(
            conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0]
        )
        stats["materials"] = int(
            conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0]
        )
        categories: dict[str, int] = {}
        for row in conn.execute(
            "SELECT COALESCE(NULLIF(category, ''), ?) AS category, COUNT(*) AS n "
            "FROM relations GROUP BY category ORDER BY n DESC, category ASC",
            (UNKNOWN_CATEGORY,),
        ):
            categories[str(row["category"])] = int(row["n"])
        stats["categories"] = categories
        rows = conn.execute(
            "SELECT p.id AS id, p.name AS name, COUNT(r.id) AS degree "
            "FROM persons p LEFT JOIN relations r "
            "ON r.source_id = p.id OR r.target_id = p.id "
            "GROUP BY p.id ORDER BY degree DESC, p.id ASC"
        ).fetchall()
        top = [
            {"name": str(row["name"]), "degree": int(row["degree"])}
            for row in rows
            if int(row["degree"]) > 0
        ][:10]
        stats["top_connected"] = top
    except sqlite3.OperationalError:
        # 数据库还没建表时按空网络处理。
        return stats
    return stats


def search_persons(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[dict]:
    """按姓名/别名/备注模糊搜索人物。"""

    needle = normalize_name(query)
    if not needle:
        return []
    try:
        limit = max(1, int(limit))
    except (TypeError, ValueError):
        limit = 20
    try:
        persons = conn.execute(
            "SELECT id, name, gender, avatar, tags, notes FROM persons ORDER BY id"
        ).fetchall()
        degree_rows = conn.execute(
            "SELECT person_id, COUNT(*) AS n FROM ("
            "  SELECT source_id AS person_id FROM relations"
            "  UNION ALL SELECT target_id AS person_id FROM relations"
            ") GROUP BY person_id"
        ).fetchall()
    except sqlite3.OperationalError:
        return []

    aliases_by: dict[int, list[tuple[str, str]]] = {}
    for person_id, alias_key, display in fetch_alias_entries(conn):
        aliases_by.setdefault(person_id, []).append((alias_key, display))
    degrees = {int(row["person_id"]): int(row["n"]) for row in degree_rows}

    results: list[dict] = []
    for person in persons:
        person_id = int(person["id"])
        name = str(person["name"])
        name_key = normalize_name(name)
        entries = aliases_by.get(person_id, [])
        # person_aliases 里也存了 name 本身（查重需要），展示别名时剔除；
        # 展示用 display 原始写法，匹配仍用归一化 alias key。
        aliases = [
            display for alias_key, display in entries if alias_key != name_key
        ]
        notes_key = normalize_name(person["notes"])
        if needle in name_key:
            match = "name"
        elif any(needle in alias_key for alias_key, _ in entries):
            match = "alias"
        elif needle in notes_key:
            match = "notes"
        else:
            continue
        results.append(
            {
                "id": person_id,
                "name": name,
                "aliases": aliases,
                "gender": str(person["gender"] or ""),
                "tags": parse_tags(person["tags"]),
                "notes": str(person["notes"] or ""),
                "degree": degrees.get(person_id, 0),
                "match": match,
            }
        )
        if len(results) >= limit:
            break
    return results


def shortest_path(
    conn: sqlite3.Connection, a: str, b: str, max_depth: int = 6
) -> dict | None:
    """两人之间的最短关系路径（关系边无向遍历，记录真实方向）。

    找不到人物或路径时返回 None；找到时返回
    {"found": True, "length": int, "path": [{"from","person","relation","direction"}]}。
    """

    start = find_person(conn, a)
    end = find_person(conn, b)
    if start is None or end is None:
        return None
    try:
        max_depth = int(max_depth)
    except (TypeError, ValueError):
        max_depth = 6
    if max_depth < 0:
        return None

    start_id = int(start["id"])
    end_id = int(end["id"])
    if start_id == end_id:
        return {
            "found": True,
            "length": 0,
            "path": [
                {"from": "", "person": str(start["name"]), "relation": "", "direction": ""}
            ],
        }

    try:
        persons = conn.execute("SELECT id, name FROM persons").fetchall()
        relations = conn.execute(
            "SELECT source_id, target_id, relation FROM relations ORDER BY id"
        ).fetchall()
    except sqlite3.OperationalError:
        return None

    names = {int(row["id"]): str(row["name"]) for row in persons}
    adjacency: dict[int, list[tuple[int, str, str]]] = {}
    for row in relations:
        source_id = int(row["source_id"])
        target_id = int(row["target_id"])
        relation = str(row["relation"])
        adjacency.setdefault(source_id, []).append((target_id, relation, "->"))
        adjacency.setdefault(target_id, []).append((source_id, relation, "<-"))

    from collections import deque

    parent: dict[int, tuple[int, str, str] | None] = {start_id: None}
    queue: deque[tuple[int, int]] = deque([(start_id, 0)])
    found = False
    while queue and not found:
        node, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for next_id, relation, direction in adjacency.get(node, []):
            if next_id in parent:
                continue
            parent[next_id] = (node, relation, direction)
            if next_id == end_id:
                found = True
                break
            queue.append((next_id, depth + 1))

    if end_id not in parent:
        return None

    chain: list[tuple[int, int, str, str]] = []
    current = end_id
    while parent[current] is not None:
        previous, relation, direction = parent[current]  # type: ignore[misc]
        chain.append((previous, current, relation, direction))
        current = previous
    chain.reverse()

    path = [{"from": "", "person": names.get(start_id, ""), "relation": "", "direction": ""}]
    for previous, current, relation, direction in chain:
        path.append(
            {
                "from": names.get(previous, ""),
                "person": names.get(current, ""),
                "relation": relation,
                "direction": direction,
            }
        )
    return {"found": True, "length": len(chain), "path": path}


def fetch_materials(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """按 id 升序返回 materials（调试/测试用）。"""

    try:
        return conn.execute("SELECT * FROM materials ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        return []


def all_persons(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    try:
        return conn.execute("SELECT * FROM persons ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        return []


__all__ = [
    "PROJECT_ROOT",
    "DEFAULT_DB",
    "SCHEMA_PATH",
    "UNKNOWN_CATEGORY",
    "GENDERS",
    "now_iso",
    "resolve_db_path",
    "resolve_project_path",
    "normalize_name",
    "parse_tags",
    "connect",
    "init_db",
    "find_alias_owner",
    "find_person",
    "get_aliases",
    "fetch_alias_entries",
    "upsert_person",
    "upsert_relation",
    "insert_material",
    "get_stats",
    "search_persons",
    "shortest_path",
    "fetch_materials",
    "all_persons",
]
