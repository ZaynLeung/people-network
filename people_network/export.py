"""导出层：把数据库内容转成可视化 JSON（data-model.md §5/§6）。"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import db

# data-model.md §5：category -> color（hex 不带 #）
CATEGORY_COLORS: dict[str, str] = {
    "亲属": "e07a5f",
    "朋友": "6a994e",
    "同事": "4a7fb5",
    "师生": "9b5de5",
    "恋人": "d64f8a",
    "敌对": "c0392b",
    "合作": "2a9d8f",
    "其他": "8d99ae",
}

DEFAULT_CATEGORY_COLOR = CATEGORY_COLORS["其他"]
KNOWN_CATEGORIES = tuple(CATEGORY_COLORS)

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


def build_chart_data(conn: sqlite3.Connection) -> dict:
    """构造 {nodes, links}；links 的 source/target 是 nodes 数组下标。"""

    nodes: list[dict] = []
    index_by_person_id: dict[int, int] = {}
    try:
        person_rows = conn.execute(
            "SELECT id, name, gender, avatar, tags, notes FROM persons ORDER BY id"
        ).fetchall()
        relation_rows = conn.execute(
            "SELECT source_id, target_id, relation, category, color, confidence, evidence "
            "FROM relations ORDER BY id"
        ).fetchall()
    except sqlite3.OperationalError:
        return {"nodes": [], "links": []}

    # person_id -> [(归一化 alias key, display 原始写法)]
    alias_map: dict[int, list[tuple[str, str]]] = {}
    for person_id, alias_key, display in db.fetch_alias_entries(conn):
        alias_map.setdefault(person_id, []).append((alias_key, display))

    for row in person_rows:
        person_id = int(row["id"])
        name = str(row["name"])
        index = len(nodes)
        index_by_person_id[person_id] = index
        # person_aliases 里也存了 name 本身（查重需要），展示别名时剔除；
        # 展示用 display 原始写法（data-model.md §3），匹配才用归一化 key。
        name_key = db.normalize_name(name)
        aliases = [
            display
            for alias_key, display in alias_map.get(person_id, [])
            if alias_key != name_key
        ]
        nodes.append(
            {
                # 必填字段（data-model.md §6）
                "id": person_id,
                "role_id": person_id,
                "name": name,
                "avatar": str(row["avatar"] or ""),
                "group": index + 1,
                "tags": db.parse_tags(row["tags"]),
                # 可选附加字段（Lead 裁决，便于浮层展示）
                "gender": str(row["gender"] or ""),
                "aliases": aliases,
                "notes": str(row["notes"] or ""),
            }
        )

    links: list[dict] = []
    for row in relation_rows:
        source_index = index_by_person_id.get(int(row["source_id"]))
        target_index = index_by_person_id.get(int(row["target_id"]))
        if source_index is None or target_index is None:
            continue
        category = normalize_category(row["category"])
        links.append(
            {
                # 必填字段
                "source": source_index,
                "target": target_index,
                "relation": str(row["relation"]),
                "category": category,
                "color": category_color(category, row["color"]),
                # 可选附加字段（Lead 裁决，便于浮层展示证据/置信度）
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
    "normalize_category",
    "category_color",
    "build_chart_data",
    "write_chart_data",
]
