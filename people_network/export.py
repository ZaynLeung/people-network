"""导出层：把数据库内容转成可视化 JSON（data-model.md §8/§9）。"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import db

# data-model.md §8：category -> color（hex 不带 #，含 v0.2 组织关系）
CATEGORY_COLORS: dict[str, str] = {
    "亲属": "e07a5f",
    "朋友": "6a994e",
    "同事": "4a7fb5",
    "师生": "9b5de5",
    "恋人": "d64f8a",
    "敌对": "c0392b",
    "合作": "2a9d8f",
    "包含": "e9c46a",
    "成员": "0b7285",
    "领导": "f4a261",
    "资助": "5c6b73",
    "其他": "8d99ae",
}

DEFAULT_CATEGORY_COLOR = CATEGORY_COLORS["其他"]
KNOWN_CATEGORIES = tuple(CATEGORY_COLORS)
# data-model.md §5：对称关系按 **relation 文本** 判定（只录一条，前端不画箭头）。
# category=合作 但 relation 是「保护/邀请/追随/利用/共同创办人」等人物间关系时仍是有向关系。
SYMMETRIC_RELATIONS = {
    "合作",
    "产学研合作",
    "孵化合作",
    "联合",
    "伙伴",
    "战略合作",
}

_HEX_RE = re.compile(r"^[0-9a-fA-F]{6}$")


def normalize_category(value: Any) -> str:
    """未知或空 category 统一归「其他」。"""

    text = "" if value is None else str(value).strip()
    if text in CATEGORY_COLORS:
        return text
    return "其他"


def category_color(category: Any, explicit: Any = "") -> str:
    """显式合法 color 优先，否则按 category 映射。"""

    text = "" if explicit is None else str(explicit).strip().lstrip("#")
    if _HEX_RE.match(text):
        return text.lower()
    return CATEGORY_COLORS.get(normalize_category(category), DEFAULT_CATEGORY_COLOR)


def is_symmetric(relation: Any) -> bool:
    """relation 文本是否属于对称关系（合作 / 产学研合作 / 孵化合作 / 联合 / 伙伴 / 战略合作）。"""

    text = "" if relation is None else str(relation).strip()
    return text in SYMMETRIC_RELATIONS


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    try:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
        ).fetchone()
    except sqlite3.OperationalError:
        return False
    return row is not None


def _relations_have_types(conn: sqlite3.Connection) -> bool:
    try:
        columns = {
            str(row[1]) for row in conn.execute("PRAGMA table_info(relations)").fetchall()
        }
    except sqlite3.OperationalError:
        return False
    return {"source_type", "target_type"} <= columns


def _alias_map(
    conn: sqlite3.Connection, entity_type: str
) -> dict[int, list[tuple[str, str]]]:
    mapping: dict[int, list[tuple[str, str]]] = {}
    for entity_id, alias_key, display in db.fetch_alias_entries(conn, entity_type):
        mapping.setdefault(entity_id, []).append((alias_key, display))
    return mapping


def _display_aliases(
    entries: list[tuple[str, str]], name_key: str
) -> list[str]:
    # alias 表里也存了 name 本身（查重需要），展示别名时剔除。
    return [display for alias_key, display in entries if alias_key != name_key]


def build_chart_data(conn: sqlite3.Connection) -> dict:
    """构造 v2 {nodes, links}；links 的 source/target 是 nodes 数组下标。

    节点顺序：人物（按 id 升序）→ 组织（按 id 升序）。v1 纯人物库也能导出
    （所有节点 type=person、所有连线 person→person）。
    """

    nodes: list[dict] = []
    index_by_key: dict[tuple[str, int], int] = {}

    person_aliases = _alias_map(conn, "person")
    org_aliases = _alias_map(conn, "organization")

    try:
        person_rows = conn.execute(
            "SELECT id, name, gender, avatar, tags, notes FROM persons ORDER BY id"
        ).fetchall()
    except sqlite3.OperationalError:
        person_rows = []

    for row in person_rows:
        entity_id = int(row["id"])
        name = str(row["name"])
        name_key = db.normalize_name(name)
        index = len(nodes)
        index_by_key[("person", entity_id)] = index
        nodes.append(
            {
                "id": entity_id,
                "role_id": entity_id,
                "type": "person",
                "name": name,
                "avatar": str(row["avatar"] or ""),
                "group": index + 1,
                "tags": db.parse_tags(row["tags"]),
                "gender": str(row["gender"] or ""),
                "aliases": _display_aliases(
                    person_aliases.get(entity_id, []), name_key
                ),
                "notes": str(row["notes"] or ""),
            }
        )

    org_rows: list[sqlite3.Row] = []
    if _table_exists(conn, "organizations"):
        try:
            org_rows = conn.execute(
                "SELECT id, name, org_type, avatar, tags, notes "
                "FROM organizations ORDER BY id"
            ).fetchall()
        except sqlite3.OperationalError:
            org_rows = []

    for row in org_rows:
        entity_id = int(row["id"])
        name = str(row["name"])
        name_key = db.normalize_name(name)
        index = len(nodes)
        index_by_key[("organization", entity_id)] = index
        nodes.append(
            {
                "id": entity_id,
                "role_id": entity_id,
                "type": "organization",
                "org_type": str(row["org_type"] or db.DEFAULT_ORG_TYPE),
                "name": name,
                "avatar": str(row["avatar"] or ""),
                "group": index + 1,
                "tags": db.parse_tags(row["tags"]),
                "aliases": _display_aliases(org_aliases.get(entity_id, []), name_key),
                "notes": str(row["notes"] or ""),
            }
        )

    if _relations_have_types(conn):
        try:
            relation_rows = conn.execute(
                "SELECT source_type, source_id, target_type, target_id, relation, "
                "category, color, confidence, evidence FROM relations ORDER BY id"
            ).fetchall()
        except sqlite3.OperationalError:
            relation_rows = []
        typed_rows = [
            (
                str(row["source_type"]),
                int(row["source_id"]),
                str(row["target_type"]),
                int(row["target_id"]),
                row,
            )
            for row in relation_rows
        ]
    else:
        # 未迁移的 v1 库：所有关系都是 person → person。
        try:
            relation_rows = conn.execute(
                "SELECT source_id, target_id, relation, category, color, "
                "confidence, evidence FROM relations ORDER BY id"
            ).fetchall()
        except sqlite3.OperationalError:
            relation_rows = []
        typed_rows = [
            ("person", int(row["source_id"]), "person", int(row["target_id"]), row)
            for row in relation_rows
        ]

    links: list[dict] = []
    for source_type, source_id, target_type, target_id, row in typed_rows:
        source_index = index_by_key.get((source_type, source_id))
        target_index = index_by_key.get((target_type, target_id))
        if source_index is None or target_index is None:
            continue
        category = normalize_category(row["category"])
        links.append(
            {
                "source": source_index,
                "target": target_index,
                "relation": str(row["relation"]),
                "category": category,
                "color": category_color(category, row["color"]),
                "source_type": source_type,
                "target_type": target_type,
                "symmetric": is_symmetric(row["relation"]),
                "confidence": float(row["confidence"]),
                "evidence": str(row["evidence"] or ""),
            }
        )

    return {"nodes": nodes, "links": links}


def write_chart_data(
    conn: sqlite3.Connection, out_path: str | Path
) -> tuple[Path, dict]:
    """构建并写出导出 JSON（UTF-8，不转义中文）。返回 (绝对路径, 数据)。"""

    data = build_chart_data(conn)
    path = db.resolve_project_path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path, data


__all__ = [
    "CATEGORY_COLORS",
    "DEFAULT_CATEGORY_COLOR",
    "KNOWN_CATEGORIES",
    "SYMMETRIC_RELATIONS",
    "normalize_category",
    "category_color",
    "is_symmetric",
    "build_chart_data",
    "write_chart_data",
]
