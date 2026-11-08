"""抽取 JSON 的读取、校验与入库（data-model.md §3/§4/§5，cli.md §2.1/§4）。

错误码（errors）：
  E001 version 不是 1；E010 persons 不是非空数组；E011 name 为空/超长；
  E012 aliases 不是字符串数组；E020 relations 不是数组；E021 source/target 为空；
  E022 source/target 在批次与数据库中都不存在；E023 relation 为空/超长；
  E024 confidence 不在 (0, 1]。
警告码（warnings）：W001 无 content；W002 别名冲突；W003 关系重复；
  W004 未知 category；W005 gender 非法；W006 --fuzzy 疑似同一人物。
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from . import db, export

NAME_MAX = 100
RELATION_MAX = 50
EVIDENCE_MAX = 500
EVIDENCE_TOTAL_MAX = 1000
GENDERS = ("男", "女", "其他")

_HEX_COLOR_RE = re.compile(r"^[0-9a-fA-F]{6}$")
_FUZZY_STRIP_RE = re.compile(r"[^\w]")


class ExtractionError(Exception):
    """输入文件无法读取/解析（CLI 退出码 2）。"""


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _str_list(value: Any) -> list[str]:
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


# ---------------------------------------------------------------------------
# 读取
# ---------------------------------------------------------------------------


def load_extraction(path: str | Path) -> dict:
    """读取抽取 JSON（UTF-8）；失败抛 ExtractionError（CLI 退出码 2）。"""

    resolved = db.resolve_project_path(path)
    try:
        raw = resolved.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ExtractionError(f"E000: 找不到输入文件: {resolved}") from exc
    except OSError as exc:
        raise ExtractionError(f"E000: 无法读取输入文件: {resolved} ({exc})") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ExtractionError(f"E000: JSON 解析失败: {exc}") from exc
    if not isinstance(data, dict):
        raise ExtractionError("E000: JSON 顶层必须是对象")
    return data


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------


def _find_alias_owner_safe(conn: sqlite3.Connection | None, key: str) -> int | None:
    if conn is None or not key:
        return None
    try:
        return db.find_alias_owner(conn, key)
    except sqlite3.OperationalError:
        return None


def _validate_person(
    item: dict, index: int, errors: list[str], warnings: list[str]
) -> dict:
    raw_name = item.get("name")
    name = _as_text(raw_name)
    name_key = db.normalize_name(name)
    if not name or not name_key:
        errors.append(f"E011: persons[{index}].name 不能为空")
    elif len(name) > NAME_MAX:
        errors.append(f"E011: persons[{index}].name 超过 {NAME_MAX} 字符")

    raw_aliases = item.get("aliases", [])
    if raw_aliases is None:
        raw_aliases = []
    aliases: list[str] = []
    if not isinstance(raw_aliases, list) or any(
        not isinstance(alias, str) for alias in raw_aliases
    ):
        errors.append(f"E012: persons[{index}].aliases 必须是字符串数组")
    else:
        for alias in raw_aliases:
            alias = alias.strip()
            if not alias:
                continue
            if len(alias) > NAME_MAX:
                errors.append(
                    f"E012: persons[{index}].aliases 中有超过 {NAME_MAX} 字符的项"
                )
                continue
            if db.normalize_name(alias) == name_key:
                continue
            if alias not in aliases:
                aliases.append(alias)

    gender = _as_text(item.get("gender"))
    if gender and gender not in GENDERS:
        warnings.append(f"W005: gender「{gender}」不在 男/女/其他 内")

    keys = ([name_key] if name_key else []) + [
        db.normalize_name(alias) for alias in aliases
    ]
    keys = [key for key in keys if key]
    return {
        "index": index,
        "name": name,
        "aliases": aliases,
        "gender": gender,
        "avatar": _as_text(item.get("avatar")),
        "tags": _str_list(item.get("tags")),
        "notes": _as_text(item.get("notes")),
        "keys": keys,
    }


def _fuzzy_keys(name: str, aliases: list[str]) -> set[str]:
    """模糊判定 key：归一化后去掉标点/空格（保留中文与字母数字）。"""

    keys: set[str] = set()
    for value in [name, *aliases]:
        key = _FUZZY_STRIP_RE.sub("", db.normalize_name(value))
        if key:
            keys.add(key)
    return keys


def _db_fuzzy_entries(conn: sqlite3.Connection | None) -> list[tuple[set[str], str]]:
    if conn is None:
        return []
    try:
        persons = conn.execute("SELECT id, name FROM persons").fetchall()
        alias_rows = conn.execute(
            "SELECT person_id, alias FROM person_aliases"
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    aliases_by: dict[int, list[str]] = {}
    for row in alias_rows:
        aliases_by.setdefault(int(row["person_id"]), []).append(str(row["alias"]))
    entries: list[tuple[set[str], str]] = []
    for row in persons:
        name = str(row["name"])
        entries.append((_fuzzy_keys(name, aliases_by.get(int(row["id"]), [])), name))
    return entries


def _fuzzy_warnings(
    conn: sqlite3.Connection | None, records: list[dict]
) -> list[str]:
    warnings: list[str] = []
    if not records:
        return warnings
    existing = _db_fuzzy_entries(conn)
    for record in records:
        keys = _fuzzy_keys(record["name"], record["aliases"])
        if not keys:
            continue
        if any(_find_alias_owner_safe(conn, key) is not None for key in record["keys"]):
            # 已能精确命中数据库 → 会合并，不算“疑似”
            continue
        matched = False
        for other_keys, other_name in existing:
            if keys & other_keys:
                warnings.append(
                    f"W006: 疑似同一人物「{record['name']}」与「{other_name}」，未自动合并"
                )
                matched = True
                break
        if matched:
            continue
        for other in records:
            if other["index"] <= record["index"]:
                continue
            if set(record["keys"]) & set(other["keys"]):
                continue  # 精确同名/别名，会合并，不报 W006
            if keys & _fuzzy_keys(other["name"], other["aliases"]):
                warnings.append(
                    f"W006: 疑似同一人物「{record['name']}」与「{other['name']}」，未自动合并"
                )
                break
    return warnings


def validate_extraction(
    conn: sqlite3.Connection | None, data: dict, *, fuzzy: bool = False
) -> tuple[list[str], list[str]]:
    """校验抽取 JSON；返回 (errors, warnings)，不写库。"""

    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(data, dict):
        return ["E000: JSON 顶层必须是对象"], []

    version = data.get("version")
    if not (isinstance(version, int) and not isinstance(version, bool) and version == 1):
        errors.append("E001: version 必须为 1")

    material = data.get("material")
    if not isinstance(material, dict):
        material = {}
    if not _as_text(material.get("content")):
        warnings.append("W001: 未提供 material.content，建议保留原文")

    persons_raw = data.get("persons")
    persons_ok = isinstance(persons_raw, list) and len(persons_raw) > 0
    records: list[dict] = []
    batch_lookup: dict[str, int] = {}
    if not persons_ok:
        errors.append("E010: persons 必须是非空数组")
        persons_raw = []
    else:
        for index, item in enumerate(persons_raw):
            if not isinstance(item, dict):
                errors.append(f"E011: persons[{index}] 必须是对象")
                continue
            record = _validate_person(item, index, errors, warnings)
            records.append(record)
            for key in record["keys"]:
                batch_lookup.setdefault(key, index)

    relations_raw = data.get("relations")
    if relations_raw is None:
        relations_raw = []
    if not isinstance(relations_raw, list):
        errors.append("E020: relations 必须是数组")
        relations_raw = []

    resolution_cache: dict[str, bool] = {}

    def resolvable(name: str) -> bool:
        key = db.normalize_name(name)
        if not key:
            return False
        if key in batch_lookup:
            return True
        if key in resolution_cache:
            return resolution_cache[key]
        ok = _find_alias_owner_safe(conn, key) is not None
        resolution_cache[key] = ok
        return ok

    for index, item in enumerate(relations_raw):
        if not isinstance(item, dict):
            errors.append(f"E021: relations[{index}] 必须是对象")
            continue
        source = _as_text(item.get("source"))
        target = _as_text(item.get("target"))
        if not source or not target:
            errors.append(f"E021: relations[{index}] 的 source/target 不能为空")
        else:
            missing = []
            if not resolvable(source):
                missing.append(source)
            if not resolvable(target):
                missing.append(target)
            if missing:
                errors.append(
                    f"E022: relations[{index}] 的 {'、'.join(missing)} 在批次与数据库中都不存在"
                )
        relation_text = _as_text(item.get("relation"))
        if not relation_text:
            errors.append(f"E023: relations[{index}].relation 不能为空")
        elif len(relation_text) > RELATION_MAX:
            errors.append(
                f"E023: relations[{index}].relation 超过 {RELATION_MAX} 字符"
            )
        if "confidence" in item:
            confidence = item.get("confidence")
            if (
                not isinstance(confidence, (int, float))
                or isinstance(confidence, bool)
                or not (0 < float(confidence) <= 1)
            ):
                errors.append(
                    f"E024: relations[{index}].confidence 必须在 (0, 1] 之间"
                )
        category = _as_text(item.get("category"))
        if category and category not in export.KNOWN_CATEGORIES:
            warnings.append(f"W004: 未知 category「{category}」，按「其他」处理")

    if fuzzy:
        warnings.extend(_fuzzy_warnings(conn, records))

    return errors, warnings


# ---------------------------------------------------------------------------
# 入库
# ---------------------------------------------------------------------------


def _dry_run_connection(conn: sqlite3.Connection) -> sqlite3.Connection:
    """把真实库复制到内存库，dry-run 全部写在副本上，不触碰磁盘。"""

    memory = sqlite3.connect(":memory:")
    memory.row_factory = sqlite3.Row
    memory.execute("PRAGMA foreign_keys = ON")
    try:
        conn.backup(memory)
    except sqlite3.Error:
        # 源库没有 schema / 无法备份时，退化为空的（已建表的）内存库。
        pass
    db.init_db(memory)
    return memory


def _person_payload(item: dict) -> dict:
    name = _as_text(item.get("name"))
    name_key = db.normalize_name(name)
    aliases: list[str] = []
    for alias in _str_list(item.get("aliases")):
        alias = alias.strip()
        if alias and db.normalize_name(alias) != name_key and alias not in aliases:
            aliases.append(alias)
    return {
        "name": name,
        "aliases": aliases,
        "gender": _as_text(item.get("gender")),
        "avatar": _as_text(item.get("avatar")),
        "tags": _str_list(item.get("tags")),
        "notes": _as_text(item.get("notes")),
    }


def _relation_payload(
    item: dict, source_id: int, target_id: int, material_id: int | None
) -> dict:
    raw_category = _as_text(item.get("category"))
    if not raw_category:
        category = ""
    elif raw_category in export.KNOWN_CATEGORIES:
        category = raw_category
    else:
        category = db.UNKNOWN_CATEGORY
    raw_color = _as_text(item.get("color")).lstrip("#")
    color = raw_color.lower() if _HEX_COLOR_RE.match(raw_color) else ""
    confidence = item.get("confidence", 1.0)
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        confidence = 1.0
    if not (0.0 < confidence <= 1.0):
        confidence = 1.0
    return {
        "source_id": source_id,
        "target_id": target_id,
        "relation": _as_text(item.get("relation")),
        "category": category,
        "color": color,
        "confidence": confidence,
        "evidence": _as_text(item.get("evidence"))[:EVIDENCE_MAX],
        "material_id": material_id,
    }


def _resolve_person_id(
    conn: sqlite3.Connection, batch_map: dict[str, int], name: str
) -> int | None:
    key = db.normalize_name(name)
    if key in batch_map:
        return batch_map[key]
    return _find_alias_owner_safe(conn, key)


def ingest(
    conn: sqlite3.Connection,
    data: dict,
    *,
    dry_run: bool = False,
    fuzzy: bool = False,
) -> dict:
    """校验 → 人物去重 → 关系去重 → 写库；dry_run 时不写真实库。"""

    errors, warnings = validate_extraction(conn, data, fuzzy=fuzzy)
    result: dict[str, Any] = {
        "ok": not errors,
        "dry_run": bool(dry_run),
        "material_id": None,
        "persons_created": 0,
        "persons_merged": 0,
        "relations_created": 0,
        "relations_skipped": 0,
        "warnings": warnings,
        "errors": errors,
    }
    if errors:
        return result

    work: sqlite3.Connection | None = None
    try:
        if dry_run:
            work = _dry_run_connection(conn)
            target = work
        else:
            db.init_db(conn)
            target = conn

        material = data.get("material")
        if not isinstance(material, dict):
            material = {}
        material_id = db.insert_material(
            target,
            {
                "title": _as_text(material.get("title")),
                "source": _as_text(material.get("source")),
                "content": _as_text(material.get("content")),
            },
        )
        result["material_id"] = material_id

        persons_raw = data.get("persons")
        if not isinstance(persons_raw, list):
            persons_raw = []
        batch_map: dict[str, int] = {}
        created = merged = 0
        for item in persons_raw:
            payload = _person_payload(item)
            person_id, was_created = db.upsert_person(target, payload)
            if was_created:
                created += 1
            else:
                merged += 1
            for value in [payload["name"], *payload["aliases"]]:
                key = db.normalize_name(value)
                if key:
                    batch_map.setdefault(key, person_id)
            for alias in payload["aliases"]:
                owner = _find_alias_owner_safe(target, db.normalize_name(alias))
                if owner is not None and owner != person_id:
                    warnings.append(f"W002: 别名已被其他人物占用，未覆盖 {alias}")
        result["persons_created"] = created
        result["persons_merged"] = merged

        relations_raw = data.get("relations")
        if not isinstance(relations_raw, list):
            relations_raw = []
        relation_created = relation_skipped = 0
        for item in relations_raw:
            source_name = _as_text(item.get("source"))
            target_name = _as_text(item.get("target"))
            source_id = _resolve_person_id(target, batch_map, source_name)
            target_id = _resolve_person_id(target, batch_map, target_name)
            if source_id is None or target_id is None:
                # validate_extraction 已经保证可解析；这里只做防御。
                errors.append(
                    f"E022: 关系 {source_name}->{target_name} 的人物无法解析"
                )
                continue
            payload = _relation_payload(item, source_id, target_id, material_id)
            _, was_created = db.upsert_relation(target, payload)
            if was_created:
                relation_created += 1
            else:
                relation_skipped += 1
                warnings.append(
                    f"W003: 关系已存在，跳过 {source_name}->{target_name} "
                    f"{_as_text(item.get('relation'))}"
                )
        result["relations_created"] = relation_created
        result["relations_skipped"] = relation_skipped
    finally:
        if work is not None:
            work.close()

    result["ok"] = not errors
    result["errors"] = errors
    return result


__all__ = [
    "ExtractionError",
    "NAME_MAX",
    "RELATION_MAX",
    "EVIDENCE_MAX",
    "EVIDENCE_TOTAL_MAX",
    "GENDERS",
    "load_extraction",
    "validate_extraction",
    "ingest",
]
