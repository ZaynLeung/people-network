"""SQLite 访问层（schema v2）。

契约见 support/docs/contracts/cli.md §3 与 support/docs/contracts/data-model.md：
连接/初始化（含 v1→v2 自动迁移）、归一化、人物与组织实体、多态关系、
统计、搜索、跨实体最短路径、组织查询（成员 / 层级树 / 人物所属组织）。

本模块只依赖标准库，DDL 唯一来源是 support/schema.sql。
"""

from __future__ import annotations

import json
import sqlite3
import string
import unicodedata
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT_ROOT / "web-databases" / "people_network.db"
SCHEMA_PATH = PROJECT_ROOT / "support" / "schema.sql"

SCHEMA_VERSION = 2
ENTITY_TYPES = ("person", "organization")
ENTITY_TYPE_LABELS = {"person": "人物", "organization": "组织"}
ORG_TYPES = (
    "company",
    "school",
    "government",
    "lab",
    "department",
    "team",
    "incubator",
    "other",
)
DEFAULT_ORG_TYPE = "other"

UNKNOWN_CATEGORY = "其他"
GENDERS = ("男", "女", "其他")

# 契约要求只把 ASCII 字母转小写，其余字符保持不变。
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def now_iso() -> str:
    """本地时区 ISO 8601 时间戳（精确到秒），如 2026-12-02T18:30:00+08:00。"""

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
    """查重匹配 key：NFKC + 空白折叠 + ASCII 小写。人物与组织共用。"""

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
    """解析 tags 列里存的 JSON 数组字符串。"""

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


def org_type_or_default(value: Any) -> str:
    """未知/空 org_type 归 other。"""

    text = _as_text(value)
    if text in ORG_TYPES:
        return text
    return DEFAULT_ORG_TYPE


# ---------------------------------------------------------------------------
# 连接与初始化（含 v1 → v2 迁移）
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


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    except sqlite3.OperationalError:
        return set()
    return {str(row[1]) for row in rows}


def _schema_text() -> str:
    policy_path = SCHEMA_PATH
    if not policy_path.exists():
        raise FileNotFoundError(f"schema 文件不存在: {policy_path}")
    return policy_path.read_text(encoding="utf-8")


def _iter_sql_statements(text: str):
    """按完整语句切分 schema 文本（用于把 DDL 放进显式事务执行）。"""

    buffer = ""
    for line in text.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            buffer = ""
            if statement:
                yield statement
    if buffer.strip():
        yield buffer.strip()


_LEGACY_TABLES = ("meta", "materials", "persons", "person_aliases", "relations")
# 删除顺序：先删引用方，再删被引用方，避免外键约束报错。
_DROP_ORDER = (
    "relations",
    "organization_aliases",
    "organizations",
    "person_aliases",
    "persons",
    "materials",
    "meta",
)


def init_db(conn: sqlite3.Connection, *, force: bool = False) -> bool:
    """建库/建表，并把 v1 库自动迁移到 v2；返回是否新建。

    v1 → v2 迁移在显式事务内完成：重命名旧 relations 表 → 按 schema.sql 建 v2 表
    → 旧行全部写 ``('person', source_id, 'person', target_id)`` → 删除旧表。
    迁移幂等，可对旧库原地升级；旧库人物/关系/别名/资料数据保持不变。
    """

    schema_text = _schema_text()
    existing = _table_names(conn)
    created = not all(name in existing for name in _LEGACY_TABLES)

    if force:
        for name in _DROP_ORDER:
            conn.execute(f"DROP TABLE IF EXISTS {name}")
        conn.commit()
        created = True

    _migrate_v1_relations(conn, schema_text)

    # 建缺失的表/索引（已存在则 no-op）；organization_aliases 等新表在此创建。
    conn.executescript(schema_text)
    _ensure_person_alias_display(conn)
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
        (str(SCHEMA_VERSION),),
    )
    conn.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES('created_at', ?)", (now_iso(),)
    )
    conn.commit()
    return created


def _relations_have_entity_types(conn: sqlite3.Connection) -> bool:
    columns = _table_columns(conn, "relations")
    return {"source_type", "target_type", "source_id", "target_id"} <= columns


def _migrate_v1_relations(conn: sqlite3.Connection, schema_text: str) -> bool:
    """v1 relations（无 source_type）→ v2 多态 relations；返回是否迁移。"""

    if "relations" not in _table_names(conn):
        return False
    columns = _table_columns(conn, "relations")
    if {"source_type", "target_type"} <= columns:
        return False

    conn.execute("BEGIN")
    try:
        conn.execute("ALTER TABLE relations RENAME TO relations_v1_backup")
        for statement in _iter_sql_statements(schema_text):
            if statement.lstrip().upper().startswith("PRAGMA"):
                continue
            conn.execute(statement)
        backup_columns = _table_columns(conn, "relations_v1_backup")
        missing = {"source_id", "target_id", "relation"} - backup_columns
        if missing:
            raise RuntimeError(f"v1 relations 表缺少列，无法迁移: {sorted(missing)}")
        conn.execute(
            "INSERT INTO relations ("
            "source_type, source_id, target_type, target_id, relation, category, "
            "color, confidence, evidence, material_id, created_at, updated_at"
            ") SELECT 'person', source_id, 'person', target_id, relation, category, "
            "color, confidence, evidence, material_id, created_at, updated_at "
            "FROM relations_v1_backup"
        )
        conn.execute("DROP TABLE relations_v1_backup")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return True


def _ensure_person_alias_display(conn: sqlite3.Connection) -> bool:
    """补齐 person_aliases.display 列并回填；返回是否执行了 ALTER（v0.1 → v0.1.1）。"""

    columns = _table_columns(conn, "person_aliases")
    if not columns:
        return False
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


def schema_version(conn: sqlite3.Connection) -> int:
    """返回库里的 schema_version（读不到时按 SCHEMA_VERSION）。"""

    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
    except sqlite3.OperationalError:
        return SCHEMA_VERSION
    if row is None:
        return SCHEMA_VERSION
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return SCHEMA_VERSION


# ---------------------------------------------------------------------------
# 查找（人物 / 组织 / 别名 / 实体解析）
# ---------------------------------------------------------------------------


def _alias_owner(conn: sqlite3.Connection, alias_table: str, fk_column: str, key: str):
    try:
        row = conn.execute(
            f"SELECT {fk_column} FROM {alias_table} WHERE alias = ?", (key,)
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    return int(row[0])


def find_person_alias_owner(conn: sqlite3.Connection, alias_or_name: Any) -> int | None:
    key = normalize_name(alias_or_name)
    if not key:
        return None
    return _alias_owner(conn, "person_aliases", "person_id", key)


def find_org_alias_owner(conn: sqlite3.Connection, alias_or_name: Any) -> int | None:
    key = normalize_name(alias_or_name)
    if not key:
        return None
    return _alias_owner(conn, "organization_aliases", "organization_id", key)


def find_alias_owner(conn: sqlite3.Connection, alias_or_name: Any) -> int | None:
    """兼容旧接口：返回别名对应的人物 id。"""

    return find_person_alias_owner(conn, alias_or_name)


def _find_entity(
    conn: sqlite3.Connection, alias_table: str, fk_column: str, entity_table: str, name
) -> sqlite3.Row | None:
    key = normalize_name(name)
    if not key:
        return None
    try:
        return conn.execute(
            f"SELECT e.* FROM {alias_table} a JOIN {entity_table} e "
            f"ON e.id = a.{fk_column} WHERE a.alias = ?",
            (key,),
        ).fetchone()
    except sqlite3.OperationalError:
        return None


def find_person(conn: sqlite3.Connection, name_or_alias: str) -> sqlite3.Row | None:
    """按姓名或别名（归一化后精确匹配）查人物。"""

    return _find_entity(
        conn, "person_aliases", "person_id", "persons", name_or_alias
    )


def find_org(conn: sqlite3.Connection, name_or_alias: str) -> sqlite3.Row | None:
    """按名称或别名（归一化后精确匹配）查组织。"""

    return _find_entity(
        conn,
        "organization_aliases",
        "organization_id",
        "organizations",
        name_or_alias,
    )


def find_entity_candidates(
    conn: sqlite3.Connection, name_or_alias: str
) -> list[tuple[str, sqlite3.Row]]:
    """返回名字命中的全部实体（人物在前、组织在后）；用于同名冲突判定。"""

    candidates: list[tuple[str, sqlite3.Row]] = []
    person = find_person(conn, name_or_alias)
    if person is not None:
        candidates.append(("person", person))
    organization = find_org(conn, name_or_alias)
    if organization is not None:
        candidates.append(("organization", organization))
    return candidates


def resolve_entity(
    conn: sqlite3.Connection, name: str, entity_type: str | None = None
) -> tuple[str, sqlite3.Row] | None:
    """解析实体为 (type, row)；同名冲突或找不到时返回 None。"""

    if entity_type:
        if entity_type not in ENTITY_TYPES:
            return None
        row = find_person(conn, name) if entity_type == "person" else find_org(conn, name)
        if row is None:
            return None
        return (entity_type, row)
    candidates = find_entity_candidates(conn, name)
    if len(candidates) != 1:
        return None
    return candidates[0]


def _alias_labels(
    conn, alias_table: str, fk_column: str, entity_id: int
) -> list[str]:
    try:
        rows = conn.execute(
            f"SELECT COALESCE(NULLIF(display, ''), alias) AS label "
            f"FROM {alias_table} WHERE {fk_column} = ? ORDER BY alias",
            (int(entity_id),),
        ).fetchall()
    except sqlite3.OperationalError:
        try:
            rows = conn.execute(
                f"SELECT alias AS label FROM {alias_table} WHERE {fk_column} = ? "
                "ORDER BY alias",
                (int(entity_id),),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
    return [str(row[0]) for row in rows]


def get_aliases(conn: sqlite3.Connection, person_id: int) -> list[str]:
    """返回人物的别名展示文本（display 优先，缺失回退归一化 key）。"""

    return _alias_labels(conn, "person_aliases", "person_id", person_id)


def get_org_aliases(conn: sqlite3.Connection, org_id: int) -> list[str]:
    """返回组织的别名展示文本。"""

    return _alias_labels(conn, "organization_aliases", "organization_id", org_id)


def fetch_alias_entries(
    conn: sqlite3.Connection, entity_type: str = "person"
) -> list[tuple[int, str, str]]:
    """返回 [(entity_id, normalized_alias_key, display)]；兼容旧库缺 display 列。"""

    if entity_type == "organization":
        alias_table, fk_column = "organization_aliases", "organization_id"
    else:
        alias_table, fk_column = "person_aliases", "person_id"
    try:
        rows = conn.execute(
            f"SELECT {fk_column}, alias, COALESCE(NULLIF(display, ''), alias) AS label "
            f"FROM {alias_table} ORDER BY {fk_column}, alias"
        ).fetchall()
        return [(int(row[0]), str(row[1]), str(row[2])) for row in rows]
    except sqlite3.OperationalError:
        try:
            rows = conn.execute(
                f"SELECT {fk_column}, alias FROM {alias_table} "
                f"ORDER BY {fk_column}, alias"
            ).fetchall()
            return [(int(row[0]), str(row[1]), str(row[1])) for row in rows]
        except sqlite3.OperationalError:
            return []


# ---------------------------------------------------------------------------
# 写入：人物 / 组织 / 关系 / 资料
# ---------------------------------------------------------------------------


def _prepare_key_displays(
    name: str, aliases: list[str]
) -> tuple[list[str], dict[str, str]]:
    """(归一化 keys, key -> 首次录入的展示原文)。name 也作为 alias 写入。"""

    name_key = normalize_name(name)
    displays: dict[str, str] = {}
    if name_key:
        displays[name_key] = name
    keys: list[str] = [name_key] if name_key else []
    for alias in aliases:
        key = normalize_name(alias)
        if not key or key == name_key or key in displays:
            continue
        displays[key] = alias
        keys.append(key)
    return keys, displays


def _merged_tags(existing: list[str], incoming: list[str]) -> list[str]:
    merged = list(existing)
    for tag in incoming:
        if tag not in merged:
            merged.append(tag)
    return merged


def upsert_person(conn: sqlite3.Connection, payload: dict) -> tuple[int, bool]:
    """写入人物；命中已有 name/alias 则合并。返回 (person_id, created)。"""

    payload = payload or {}
    name = _as_text(payload.get("name"))
    aliases = _str_list(payload.get("aliases"))
    keys, displays = _prepare_key_displays(name, aliases)

    pid: int | None = None
    for key in keys:
        owner = find_person_alias_owner(conn, key)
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
            merged_tags = _merged_tags(existing_tags, _str_list(payload.get("tags")))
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


def upsert_organization(
    conn: sqlite3.Connection, payload: dict
) -> tuple[int, bool]:
    """写入组织；命中已有 name/alias 则合并。返回 (organization_id, created)。"""

    payload = payload or {}
    name = _as_text(payload.get("name"))
    aliases = _str_list(payload.get("aliases"))
    incoming_type = org_type_or_default(payload.get("org_type"))
    keys, displays = _prepare_key_displays(name, aliases)

    oid: int | None = None
    for key in keys:
        owner = find_org_alias_owner(conn, key)
        if owner is not None:
            oid = owner
            break

    now = now_iso()
    created = False
    if oid is None:
        cursor = conn.execute(
            "INSERT INTO organizations(name, org_type, avatar, tags, notes, "
            "created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (
                name,
                incoming_type,
                _as_text(payload.get("avatar")),
                json.dumps(_str_list(payload.get("tags")), ensure_ascii=False),
                _as_text(payload.get("notes")),
                now,
                now,
            ),
        )
        oid = int(cursor.lastrowid)
        created = True
    else:
        row = conn.execute(
            "SELECT * FROM organizations WHERE id = ?", (oid,)
        ).fetchone()
        if row is not None:
            updates: dict[str, Any] = {}
            current_type = row["org_type"] or ""
            # other/空 视为未填，可被更具体的类型补充；已有具体类型不覆盖。
            if current_type in ("", DEFAULT_ORG_TYPE) and incoming_type not in (
                "",
                DEFAULT_ORG_TYPE,
            ):
                updates["org_type"] = incoming_type
            for field in ("avatar", "notes"):
                current = row[field] or ""
                incoming = _as_text(payload.get(field))
                if not current and incoming:
                    updates[field] = incoming
            existing_tags = parse_tags(row["tags"])
            merged_tags = _merged_tags(existing_tags, _str_list(payload.get("tags")))
            if merged_tags != existing_tags:
                updates["tags"] = json.dumps(merged_tags, ensure_ascii=False)
            updates["updated_at"] = now
            assignments = ", ".join(f"{key} = ?" for key in updates)
            conn.execute(
                f"UPDATE organizations SET {assignments} WHERE id = ?",
                (*updates.values(), oid),
            )

    for key in keys:
        conn.execute(
            "INSERT OR IGNORE INTO organization_aliases(alias, organization_id, display) "
            "VALUES(?, ?, ?)",
            (key, oid, displays.get(key, "")),
        )
    conn.commit()
    return oid, created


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
    """写入多态关系；key 为 (source_type, source_id, target_type, target_id, relation)。"""

    payload = payload or {}
    source_type = _as_text(payload.get("source_type")) or "person"
    target_type = _as_text(payload.get("target_type")) or "person"
    if source_type not in ENTITY_TYPES:
        source_type = "person"
    if target_type not in ENTITY_TYPES:
        target_type = "person"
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
        "SELECT * FROM relations WHERE source_type = ? AND source_id = ? "
        "AND target_type = ? AND target_id = ? AND relation = ?",
        (source_type, source_id, target_type, target_id, relation),
    ).fetchone()
    if row is None:
        cursor = conn.execute(
            "INSERT INTO relations(source_type, source_id, target_type, target_id, "
            "relation, category, color, confidence, evidence, material_id, "
            "created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                source_type,
                source_id,
                target_type,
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
# 统计
# ---------------------------------------------------------------------------


def _person_degrees(conn: sqlite3.Connection) -> dict[int, int]:
    if _relations_have_entity_types(conn):
        rows = conn.execute(
            "SELECT person_id, COUNT(*) AS n FROM ("
            "  SELECT source_id AS person_id FROM relations WHERE source_type = 'person'"
            "  UNION ALL "
            "  SELECT target_id AS person_id FROM relations WHERE target_type = 'person'"
            ") GROUP BY person_id"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT person_id, COUNT(*) AS n FROM ("
            "  SELECT source_id AS person_id FROM relations"
            "  UNION ALL SELECT target_id AS person_id FROM relations"
            ") GROUP BY person_id"
        ).fetchall()
    return {int(row["person_id"]): int(row["n"]) for row in rows}


def _org_degrees(conn: sqlite3.Connection) -> dict[int, int]:
    if not _relations_have_entity_types(conn):
        return {}
    try:
        rows = conn.execute(
            "SELECT org_id, COUNT(*) AS n FROM ("
            "  SELECT source_id AS org_id FROM relations "
            "  WHERE source_type = 'organization'"
            "  UNION ALL "
            "  SELECT target_id AS org_id FROM relations "
            "  WHERE target_type = 'organization'"
            ") GROUP BY org_id"
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    return {int(row["org_id"]): int(row["n"]) for row in rows}


def get_stats(conn: sqlite3.Connection) -> dict:
    """网络统计：人物/组织/关系/资料、分类分布、实体类型分布、连接度最高节点。"""

    stats: dict[str, Any] = {
        "persons": 0,
        "organizations": 0,
        "relations": 0,
        "materials": 0,
        "categories": {},
        "relation_types": {},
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
        try:
            stats["organizations"] = int(
                conn.execute("SELECT COUNT(*) FROM organizations").fetchone()[0]
            )
        except sqlite3.OperationalError:
            stats["organizations"] = 0

        categories: dict[str, int] = {}
        for row in conn.execute(
            "SELECT COALESCE(NULLIF(category, ''), ?) AS category, COUNT(*) AS n "
            "FROM relations GROUP BY category ORDER BY n DESC, category ASC",
            (UNKNOWN_CATEGORY,),
        ):
            categories[str(row["category"])] = int(row["n"])
        stats["categories"] = categories

        if _relations_have_entity_types(conn):
            relation_types: dict[str, int] = {}
            for row in conn.execute(
                "SELECT source_type, target_type, COUNT(*) AS n FROM relations "
                "GROUP BY source_type, target_type "
                "ORDER BY n DESC, source_type ASC, target_type ASC"
            ):
                key = f"{row['source_type']}->{row['target_type']}"
                relation_types[key] = int(row["n"])
            stats["relation_types"] = relation_types
        elif stats["relations"]:
            stats["relation_types"] = {"person->person": stats["relations"]}
        else:
            stats["relation_types"] = {}

        person_degrees = _person_degrees(conn)
        org_degrees = _org_degrees(conn)
        combined: list[tuple[int, str, int, str]] = []
        for row in conn.execute("SELECT id, name FROM persons ORDER BY id"):
            pid = int(row["id"])
            combined.append(
                (person_degrees.get(pid, 0), "person", pid, str(row["name"]))
            )
        try:
            for row in conn.execute("SELECT id, name FROM organizations ORDER BY id"):
                oid = int(row["id"])
                combined.append(
                    (org_degrees.get(oid, 0), "organization", oid, str(row["name"]))
                )
        except sqlite3.OperationalError:
            pass
        combined.sort(key=lambda item: (-item[0], item[1], item[2]))
        stats["top_connected"] = [
            {"type": type_name, "name": name, "degree": degree}
            for degree, type_name, _ident, name in combined
            if degree > 0
        ][:10]
    except sqlite3.OperationalError:
        # 数据库还没建表时按空网络处理。
        return stats
    return stats


# ---------------------------------------------------------------------------
# 搜索
# ---------------------------------------------------------------------------


def _person_search_rows(conn: sqlite3.Connection, needle: str) -> list[dict]:
    try:
        persons = conn.execute(
            "SELECT id, name, gender, avatar, tags, notes FROM persons ORDER BY id"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    aliases_by: dict[int, list[tuple[str, str]]] = {}
    for person_id, alias_key, display in fetch_alias_entries(conn, "person"):
        aliases_by.setdefault(person_id, []).append((alias_key, display))
    degrees = _person_degrees(conn)

    results: list[dict] = []
    for person in persons:
        person_id = int(person["id"])
        name = str(person["name"])
        name_key = normalize_name(name)
        entries = aliases_by.get(person_id, [])
        aliases = [display for key, display in entries if key != name_key]
        notes_key = normalize_name(person["notes"])
        if needle in name_key:
            match = "name"
        elif any(needle in key for key, _display in entries):
            match = "alias"
        elif needle in notes_key:
            match = "notes"
        else:
            continue
        results.append(
            {
                "type": "person",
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
    return results


def _org_search_rows(conn: sqlite3.Connection, needle: str) -> list[dict]:
    try:
        orgs = conn.execute(
            "SELECT id, name, org_type, avatar, tags, notes FROM organizations ORDER BY id"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    aliases_by: dict[int, list[tuple[str, str]]] = {}
    for org_id, alias_key, display in fetch_alias_entries(conn, "organization"):
        aliases_by.setdefault(org_id, []).append((alias_key, display))
    degrees = _org_degrees(conn)

    results: list[dict] = []
    for org in orgs:
        org_id = int(org["id"])
        name = str(org["name"])
        name_key = normalize_name(name)
        entries = aliases_by.get(org_id, [])
        aliases = [display for key, display in entries if key != name_key]
        notes_key = normalize_name(org["notes"])
        if needle in name_key:
            match = "name"
        elif any(needle in key for key, _display in entries):
            match = "alias"
        elif needle in notes_key:
            match = "notes"
        else:
            continue
        results.append(
            {
                "type": "organization",
                "id": org_id,
                "name": name,
                "org_type": str(org["org_type"] or DEFAULT_ORG_TYPE),
                "aliases": aliases,
                "tags": parse_tags(org["tags"]),
                "notes": str(org["notes"] or ""),
                "degree": degrees.get(org_id, 0),
                "match": match,
            }
        )
    return results


def search_entities(
    conn: sqlite3.Connection, query: str, entity_type: str = "all", limit: int = 20
) -> list[dict]:
    """按名称/别名/备注搜索人物与组织。entity_type ∈ {all, person, organization}。"""

    needle = normalize_name(query)
    if not needle:
        return []
    try:
        limit = max(1, int(limit))
    except (TypeError, ValueError):
        limit = 20
    if entity_type not in ("all", "person", "organization"):
        entity_type = "all"

    results: list[dict] = []
    if entity_type in ("all", "person"):
        results.extend(_person_search_rows(conn, needle))
    if entity_type in ("all", "organization"):
        results.extend(_org_search_rows(conn, needle))
    return results[:limit]


def search_persons(conn: sqlite3.Connection, query: str, limit: int = 20) -> list[dict]:
    """兼容旧接口：只搜索人物。"""

    return search_entities(conn, query, entity_type="person", limit=limit)


# ---------------------------------------------------------------------------
# 最短关系路径（跨实体）
# ---------------------------------------------------------------------------


def _relation_edges(
    conn: sqlite3.Connection,
) -> list[tuple[str, int, str, int, str]]:
    """[(source_type, source_id, target_type, target_id, relation)]"""

    if _relations_have_entity_types(conn):
        rows = conn.execute(
            "SELECT source_type, source_id, target_type, target_id, relation "
            "FROM relations ORDER BY id"
        ).fetchall()
        return [
            (
                str(row["source_type"]),
                int(row["source_id"]),
                str(row["target_type"]),
                int(row["target_id"]),
                str(row["relation"]),
            )
            for row in rows
        ]
    try:
        rows = conn.execute(
            "SELECT source_id, target_id, relation FROM relations ORDER BY id"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [
        ("person", int(row["source_id"]), "person", int(row["target_id"]), str(row["relation"]))
        for row in rows
    ]


def _entity_names(conn: sqlite3.Connection) -> dict[tuple[str, int], str]:
    names: dict[tuple[str, int], str] = {}
    try:
        for row in conn.execute("SELECT id, name FROM persons"):
            names[("person", int(row["id"]))] = str(row["name"])
    except sqlite3.OperationalError:
        pass
    try:
        for row in conn.execute("SELECT id, name FROM organizations"):
            names[("organization", int(row["id"]))] = str(row["name"])
    except sqlite3.OperationalError:
        pass
    return names


def shortest_path(
    conn: sqlite3.Connection, a: str, b: str, max_depth: int = 6
) -> dict | None:
    """跨实体最短关系路径（边无向遍历，记录真实方向）。

    返回 {"found": True, "length": int, "path": [{"from","from_type","relation",
    "to","to_type","direction"}]}；找不到实体/路径时返回 None。
    """

    start = resolve_entity(conn, a)
    end = resolve_entity(conn, b)
    if start is None or end is None:
        return None
    try:
        max_depth = int(max_depth)
    except (TypeError, ValueError):
        max_depth = 6
    if max_depth < 0:
        return None

    start_node = (start[0], int(start[1]["id"]))
    end_node = (end[0], int(end[1]["id"]))
    names = _entity_names(conn)
    if start_node == end_node:
        return {
            "found": True,
            "length": 0,
            "path": [
                {
                    "from": "",
                    "from_type": "",
                    "relation": "",
                    "to": names.get(start_node, ""),
                    "to_type": start_node[0],
                    "direction": "",
                }
            ],
        }

    adjacency: dict[tuple[str, int], list[tuple[tuple[str, int], str, str]]] = {}
    for source_type, source_id, target_type, target_id, relation in _relation_edges(conn):
        source_node = (source_type, source_id)
        target_node = (target_type, target_id)
        adjacency.setdefault(source_node, []).append((target_node, relation, "->"))
        adjacency.setdefault(target_node, []).append((source_node, relation, "<-"))

    parent: dict[tuple[str, int], tuple[tuple[str, int], str, str] | None] = {
        start_node: None
    }
    queue: deque[tuple[tuple[str, int], int]] = deque([(start_node, 0)])
    found = False
    while queue and not found:
        node, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for next_node, relation, direction in adjacency.get(node, []):
            if next_node in parent:
                continue
            parent[next_node] = (node, relation, direction)
            if next_node == end_node:
                found = True
                break
            queue.append((next_node, depth + 1))

    if end_node not in parent:
        return None

    chain: list[tuple[tuple[str, int], tuple[str, int], str, str]] = []
    current = end_node
    while parent[current] is not None:
        previous, relation, direction = parent[current]  # type: ignore[misc]
        chain.append((previous, current, relation, direction))
        current = previous
    chain.reverse()

    path = [
        {
            "from": "",
            "from_type": "",
            "relation": "",
            "to": names.get(start_node, ""),
            "to_type": start_node[0],
            "direction": "",
        }
    ]
    for previous, current, relation, direction in chain:
        path.append(
            {
                "from": names.get(previous, ""),
                "from_type": previous[0],
                "relation": relation,
                "to": names.get(current, ""),
                "to_type": current[0],
                "direction": direction,
            }
        )
    return {"found": True, "length": len(chain), "path": path}


# ---------------------------------------------------------------------------
# 组织查询
# ---------------------------------------------------------------------------


def _org_children(conn: sqlite3.Connection, org_id: int) -> list[sqlite3.Row]:
    """直接子组织（relations: organization -包含-> organization）。"""

    try:
        return conn.execute(
            "SELECT o.* FROM relations r JOIN organizations o "
            "ON o.id = r.target_id "
            "WHERE r.source_type = 'organization' AND r.source_id = ? "
            "AND r.target_type = 'organization' "
            "AND (r.category = '包含' OR r.relation = '包含') ORDER BY o.id",
            (int(org_id),),
        ).fetchall()
    except sqlite3.OperationalError:
        return []


def _descendant_orgs(
    conn: sqlite3.Connection, org_id: int
) -> list[sqlite3.Row]:
    """全部子孙组织（BFS，防环）。"""

    result: list[sqlite3.Row] = []
    seen = {int(org_id)}
    queue: deque[int] = deque([int(org_id)])
    while queue:
        current = queue.popleft()
        for child in _org_children(conn, current):
            child_id = int(child["id"])
            if child_id in seen:
                continue
            seen.add(child_id)
            result.append(child)
            queue.append(child_id)
    return result


def _org_info(conn: sqlite3.Connection, row: sqlite3.Row, *, counts: bool = True) -> dict:
    org_id = int(row["id"])
    name = str(row["name"])
    name_key = normalize_name(name)
    info = {
        "id": org_id,
        "name": name,
        "org_type": str(row["org_type"] or DEFAULT_ORG_TYPE),
        # alias 表里也存了 name 本身（查重需要），展示别名时剔除。
        "aliases": [
            alias for alias in get_org_aliases(conn, org_id) if normalize_name(alias) != name_key
        ],
        "tags": parse_tags(row["tags"]),
        "notes": str(row["notes"] or ""),
    }
    if counts:
        info["member_count"] = _org_member_count(conn, org_id)
        info["child_count"] = len(_org_children(conn, org_id))
    return info


def _org_member_count(conn: sqlite3.Connection, org_id: int) -> int:
    try:
        return int(
            conn.execute(
                "SELECT COUNT(DISTINCT source_id) FROM relations "
                "WHERE source_type = 'person' AND target_type = 'organization' "
                "AND target_id = ? "
                "AND (category = '成员' OR relation IN ('隶属', '校友', '入驻', '成员'))",
                (int(org_id),),
            ).fetchone()[0]
        )
    except sqlite3.OperationalError:
        return 0


_MEMBER_RELATIONS = ("隶属", "校友", "入驻", "成员", "成员单位")


def list_organizations(
    conn: sqlite3.Connection, org_type: str | None = None
) -> list[dict]:
    """列出组织（可按 org_type 过滤），带 member_count / child_count。"""

    try:
        if org_type:
            rows = conn.execute(
                "SELECT * FROM organizations WHERE org_type = ? ORDER BY id",
                (org_type,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM organizations ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        return []
    return [_org_info(conn, row) for row in rows]


def org_members(
    conn: sqlite3.Connection, org_name: str, include_sub: bool = False
) -> dict | None:
    """组织成员（person -成员-> organization 反向查询），可选包含子组织。"""

    org = find_org(conn, org_name)
    if org is None:
        return None
    root_id = int(org["id"])
    scope: list[tuple[int, str]] = [(root_id, str(org["name"]))]
    descendants = _descendant_orgs(conn, root_id)
    sub_orgs: list[dict] = []
    if include_sub:
        for child in descendants:
            sub_orgs.append(
                {
                    "id": int(child["id"]),
                    "name": str(child["name"]),
                    "org_type": str(child["org_type"] or DEFAULT_ORG_TYPE),
                }
            )
        scope.extend((int(child["id"]), str(child["name"])) for child in descendants)
    else:
        for child in _org_children(conn, root_id):
            sub_orgs.append(
                {
                    "id": int(child["id"]),
                    "name": str(child["name"]),
                    "org_type": str(child["org_type"] or DEFAULT_ORG_TYPE),
                }
            )

    members: list[dict] = []
    seen: set[tuple[int, int]] = set()
    for oid, org_label in scope:
        try:
            rows = conn.execute(
                "SELECT r.*, p.name AS person_name FROM relations r "
                "JOIN persons p ON p.id = r.source_id "
                "WHERE r.source_type = 'person' AND r.target_type = 'organization' "
                "AND r.target_id = ? "
                "AND (r.category = '成员' OR r.relation IN ('隶属','校友','入驻','成员')) "
                "ORDER BY r.confidence DESC, p.id ASC",
                (oid,),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
        for row in rows:
            person_id = int(row["source_id"])
            if (oid, person_id) in seen:
                continue
            seen.add((oid, person_id))
            members.append(
                {
                    "person": str(row["person_name"]),
                    "person_id": person_id,
                    "org": org_label,
                    "org_id": oid,
                    "relation": str(row["relation"]),
                    "category": str(row["category"] or ""),
                    "confidence": float(row["confidence"]),
                    "evidence": str(row["evidence"] or ""),
                }
            )
    return {"org": _org_info(conn, org), "members": members, "sub_orgs": sub_orgs}


def org_tree(
    conn: sqlite3.Connection, root_name: str, max_depth: int = 3
) -> dict | None:
    """组织层级树（包含关系），max_depth 为根以下的层数（默认 3 → 最多 4 层）。"""

    root = find_org(conn, root_name)
    if root is None:
        return None
    try:
        max_depth = int(max_depth)
    except (TypeError, ValueError):
        max_depth = 3
    if max_depth < 0:
        max_depth = 0

    def build(row: sqlite3.Row, depth: int, seen: set[int]) -> dict:
        node = {
            "id": int(row["id"]),
            "name": str(row["name"]),
            "org_type": str(row["org_type"] or DEFAULT_ORG_TYPE),
            "children": [],
        }
        if depth >= max_depth:
            return node
        org_id = int(row["id"])
        for child in _org_children(conn, org_id):
            child_id = int(child["id"])
            if child_id in seen:
                continue
            seen.add(child_id)
            node["children"].append(build(child, depth + 1, seen))
            seen.discard(child_id)
        return node

    return build(root, 0, {int(root["id"])})


def person_orgs(conn: sqlite3.Connection, person_name: str) -> dict | None:
    """某人物所属（成员）与领导的组织。"""

    person = find_person(conn, person_name)
    if person is None:
        return None
    person_id = int(person["id"])
    person_name = str(person["name"])
    person_name_key = normalize_name(person_name)
    try:
        rows = conn.execute(
            "SELECT r.*, o.name AS org_name, o.org_type AS org_type FROM relations r "
            "JOIN organizations o ON o.id = r.target_id "
            "WHERE r.source_type = 'person' AND r.source_id = ? "
            "AND r.target_type = 'organization' "
            "ORDER BY r.confidence DESC, o.id ASC",
            (person_id,),
        ).fetchall()
    except sqlite3.OperationalError:
        rows = []

    memberships: list[dict] = []
    leads: list[dict] = []
    for row in rows:
        entry = {
            "org": str(row["org_name"]),
            "org_id": int(row["target_id"]),
            "org_type": str(row["org_type"] or DEFAULT_ORG_TYPE),
            "relation": str(row["relation"]),
            "category": str(row["category"] or ""),
            "confidence": float(row["confidence"]),
            "evidence": str(row["evidence"] or ""),
        }
        category = str(row["category"] or "")
        if category == "成员" or str(row["relation"]) in _MEMBER_RELATIONS:
            memberships.append(entry)
        elif category == "领导":
            leads.append(entry)

    return {
        "person": {
            "id": person_id,
            "name": person_name,
            "gender": str(person["gender"] or ""),
            "avatar": str(person["avatar"] or ""),
            "aliases": [
                alias
                for alias in get_aliases(conn, person_id)
                if normalize_name(alias) != person_name_key
            ],
            "tags": parse_tags(person["tags"]),
            "notes": str(person["notes"] or ""),
        },
        "memberships": memberships,
        "leads": leads,
    }


# ---------------------------------------------------------------------------
# 调试/测试辅助
# ---------------------------------------------------------------------------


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


def all_organizations(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    try:
        return conn.execute("SELECT * FROM organizations ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        return []


def all_relations(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    try:
        return conn.execute("SELECT * FROM relations ORDER BY id").fetchall()
    except sqlite3.OperationalError:
        return []


__all__ = [
    "PROJECT_ROOT",
    "DEFAULT_DB",
    "SCHEMA_PATH",
    "SCHEMA_VERSION",
    "ENTITY_TYPES",
    "ENTITY_TYPE_LABELS",
    "ORG_TYPES",
    "DEFAULT_ORG_TYPE",
    "UNKNOWN_CATEGORY",
    "GENDERS",
    "now_iso",
    "resolve_db_path",
    "resolve_project_path",
    "normalize_name",
    "parse_tags",
    "org_type_or_default",
    "connect",
    "init_db",
    "schema_version",
    "find_alias_owner",
    "find_person_alias_owner",
    "find_org_alias_owner",
    "find_person",
    "find_org",
    "find_entity_candidates",
    "resolve_entity",
    "get_aliases",
    "get_org_aliases",
    "fetch_alias_entries",
    "upsert_person",
    "upsert_organization",
    "upsert_relation",
    "insert_material",
    "get_stats",
    "search_entities",
    "search_persons",
    "shortest_path",
    "list_organizations",
    "org_members",
    "org_tree",
    "person_orgs",
    "fetch_materials",
    "all_persons",
    "all_organizations",
    "all_relations",
]
