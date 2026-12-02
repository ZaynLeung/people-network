"""抽取 JSON 的读取、校验与入库（data-model.md §4-§7，cli.md §2.1/§4）。

v2 支持人物 + 组织实体与多态关系；v1 JSON（version=1）仍可入库（按纯人物处理）。

错误码（errors）：
  E001 version 不是 1/2；E010 persons 不是数组 / v2 下 persons 与 organizations 同时为空；
  E011 persons[i].name 为空/超长；E012 persons[i].aliases 不是字符串数组；
  E020 relations 不是数组；E021 source/target 为空；E022 source/target 在批次与库中都不存在；
  E023 relation 为空/超长；E024 confidence 不在 (0, 1]；
  E030 organizations 不是数组；E031 organizations[i].name 为空/超长；
  E032 organizations[i].aliases 不是字符串数组；
  E033 实体类型无法判定或与显式 *_type 冲突；E034 包含关系成环；E035 关系自环。
警告码（warnings）：W001 无 content；W002 别名冲突；W003 关系重复；
  W004 未知 category；W005 gender 非法；W006 --fuzzy 疑似同一人物；
  W010 未知 org_type；W011 对称关系反向重复；W012 关系方向不符合约定。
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

# 关系语义（data-model.md §5）：category → 允许的实体方向
_CONTAINMENT_CATEGORIES = ("包含",)
_MEMBER_CATEGORIES = ("成员",)
_LEAD_CATEGORIES = ("领导",)
_FUNDING_CATEGORIES = ("资助",)
_PERSON_PERSON_CATEGORIES = ("亲属", "朋友", "同事", "师生", "恋人", "敌对")
_COOPERATION_CATEGORY = "合作"
_MEMBER_RELATIONS = ("隶属", "校友", "入驻", "成员", "成员单位")


class ExtractionError(Exception):
    """输入文件无法读取/解析（CLI 退出码 2）。"""


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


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


def _clean_aliases(raw_aliases: Any, name_key: str, label: str, errors: list[str]) -> list[str]:
    """校验并清理 aliases；错误码由 label 决定（E012 / E032）。"""

    if raw_aliases is None:
        return []
    if not isinstance(raw_aliases, list) or any(
        not isinstance(alias, str) for alias in raw_aliases
    ):
        errors.append(f"{label} 必须是字符串数组")
        return []
    aliases: list[str] = []
    for alias in raw_aliases:
        alias = alias.strip()
        if not alias:
            continue
        if len(alias) > NAME_MAX:
            errors.append(f"{label} 中有超过 {NAME_MAX} 字符的项")
            continue
        if db.normalize_name(alias) == name_key:
            continue
        if alias not in aliases:
            aliases.append(alias)
    return aliases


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
# 记录校验（人物 / 组织）
# ---------------------------------------------------------------------------


def _validate_person_record(
    item: dict, index: int, errors: list[str], warnings: list[str]
) -> dict:
    name = _as_text(item.get("name"))
    name_key = db.normalize_name(name)
    if not name or not name_key:
        errors.append(f"E011: persons[{index}].name 不能为空")
    elif len(name) > NAME_MAX:
        errors.append(f"E011: persons[{index}].name 超过 {NAME_MAX} 字符")

    aliases = _clean_aliases(
        item.get("aliases", []), name_key, f"E012: persons[{index}].aliases", errors
    )
    gender = _as_text(item.get("gender"))
    if gender and gender not in GENDERS:
        warnings.append(f"W005: gender「{gender}」不在 男/女/其他 内")

    keys = ([name_key] if name_key else []) + [
        db.normalize_name(alias) for alias in aliases
    ]
    return {
        "kind": "person",
        "index": index,
        "name": name,
        "aliases": aliases,
        "gender": gender,
        "avatar": _as_text(item.get("avatar")),
        "tags": _str_list(item.get("tags")),
        "notes": _as_text(item.get("notes")),
        "keys": [key for key in keys if key],
    }


def _validate_org_record(
    item: dict, index: int, errors: list[str], warnings: list[str]
) -> dict:
    name = _as_text(item.get("name"))
    name_key = db.normalize_name(name)
    if not name or not name_key:
        errors.append(f"E031: organizations[{index}].name 不能为空")
    elif len(name) > NAME_MAX:
        errors.append(f"E031: organizations[{index}].name 超过 {NAME_MAX} 字符")

    aliases = _clean_aliases(
        item.get("aliases", []),
        name_key,
        f"E032: organizations[{index}].aliases",
        errors,
    )
    raw_type = _as_text(item.get("org_type"))
    if raw_type and raw_type not in db.ORG_TYPES:
        warnings.append(f"W010: 未知 org_type「{raw_type}」，按 other 处理")
    org_type = db.org_type_or_default(raw_type)

    keys = ([name_key] if name_key else []) + [
        db.normalize_name(alias) for alias in aliases
    ]
    return {
        "kind": "organization",
        "index": index,
        "name": name,
        "aliases": aliases,
        "org_type": org_type,
        "avatar": _as_text(item.get("avatar")),
        "tags": _str_list(item.get("tags")),
        "notes": _as_text(item.get("notes")),
        "keys": [key for key in keys if key],
    }


def _prepare_records(
    data: dict, version: int, errors: list[str], warnings: list[str]
) -> tuple[list[dict], list[dict]]:
    """校验实体数组并返回 (persons, organizations) 记录。"""

    persons_raw = data.get("persons")
    orgs_raw = data.get("organizations")
    person_items = persons_raw if isinstance(persons_raw, list) else None
    org_items = orgs_raw if isinstance(orgs_raw, list) else None

    if persons_raw is not None and person_items is None:
        errors.append("E010: persons 必须是数组")
    if orgs_raw is not None and org_items is None:
        errors.append("E030: organizations 必须是数组")
    if version == 1:
        if not person_items:
            errors.append("E010: persons 必须是非空数组")
    else:
        if (not person_items) and (not org_items):
            errors.append("E010: persons 与 organizations 至少一个非空")

    persons: list[dict] = []
    for index, item in enumerate(person_items or []):
        if not isinstance(item, dict):
            errors.append(f"E011: persons[{index}] 必须是对象")
            continue
        record = _validate_person_record(item, index, errors, warnings)
        record["seq"] = len(persons)
        persons.append(record)

    organizations: list[dict] = []
    for index, item in enumerate(org_items or []):
        if not isinstance(item, dict):
            errors.append(f"E031: organizations[{index}] 必须是对象")
            continue
        record = _validate_org_record(item, index, errors, warnings)
        record["seq"] = len(organizations)
        organizations.append(record)

    return persons, organizations


# ---------------------------------------------------------------------------
# 实体解析 / 规范化身份
# ---------------------------------------------------------------------------


def _batch_maps(
    persons: list[dict], organizations: list[dict]
) -> tuple[dict[str, int], dict[str, int]]:
    person_map: dict[str, int] = {}
    org_map: dict[str, int] = {}
    for record in persons:
        for key in record["keys"]:
            person_map.setdefault(key, record["seq"])
    for record in organizations:
        for key in record["keys"]:
            org_map.setdefault(key, record["seq"])
    return person_map, org_map


def _canonical_maps(
    conn: sqlite3.Connection,
    records: list[dict],
    find_owner,
) -> dict[int, tuple[str, Any]]:
    """seq -> ('db', id) 或 ('batch', 首次出现的 seq)，用于合并/成环判定。"""

    canonical: dict[int, tuple[str, Any]] = {}
    key_owner: dict[str, tuple[str, Any]] = {}
    for record in records:
        found: tuple[str, Any] | None = None
        for key in record["keys"]:
            owner_id = find_owner(conn, key)
            if owner_id is not None:
                found = ("db", owner_id)
                break
        if found is None:
            for key in record["keys"]:
                if key in key_owner:
                    found = key_owner[key]
                    break
        if found is None:
            found = ("batch", record["seq"])
        canonical[record["seq"]] = found
        for key in record["keys"]:
            key_owner.setdefault(key, found)
    return canonical


def _resolve_name(
    conn: sqlite3.Connection,
    name: str,
    explicit_type: str | None,
    person_map: dict[str, int],
    org_map: dict[str, int],
) -> tuple[tuple[str, str, Any] | None, str | None]:
    """解析实体名。

    返回 ((kind, entity_type, ref), error_kind)：
      kind ∈ {'batch','db'}；ref 为批次 seq 或数据库 id。
      error_kind ∈ None / 'missing' / 'ambiguous' / 'invalid_type' / 'conflict:<other_type>'。
    解析顺序（data-model.md §7）：本批 persons → 本批 organizations → 库 persons → 库 organizations。
    """

    key = db.normalize_name(name)
    if not key:
        return None, "missing"

    if explicit_type is not None:
        if explicit_type not in db.ENTITY_TYPES:
            return None, "invalid_type"
        own_map = person_map if explicit_type == "person" else org_map
        other_type = "organization" if explicit_type == "person" else "person"
        other_map = org_map if explicit_type == "person" else person_map
        if key in own_map:
            return ("batch", explicit_type, own_map[key]), None
        if key in other_map:
            return None, f"conflict:{other_type}"
        owner = (
            db.find_person_alias_owner(conn, key)
            if explicit_type == "person"
            else db.find_org_alias_owner(conn, key)
        )
        if owner is not None:
            return ("db", explicit_type, owner), None
        other_owner = (
            db.find_org_alias_owner(conn, key)
            if explicit_type == "person"
            else db.find_person_alias_owner(conn, key)
        )
        if other_owner is not None:
            return None, f"conflict:{other_type}"
        return None, "missing"

    batch_person = person_map.get(key)
    batch_org = org_map.get(key)
    if batch_person is not None and batch_org is not None:
        return None, "ambiguous"
    if batch_person is not None:
        return ("batch", "person", batch_person), None
    if batch_org is not None:
        return ("batch", "organization", batch_org), None

    person_owner = db.find_person_alias_owner(conn, key)
    org_owner = db.find_org_alias_owner(conn, key)
    if person_owner is not None and org_owner is not None:
        return None, "ambiguous"
    if person_owner is not None:
        return ("db", "person", person_owner), None
    if org_owner is not None:
        return ("db", "organization", org_owner), None
    return None, "missing"


def _canonical_of(
    resolution: tuple[str, str, Any],
    person_canon: dict[int, tuple[str, Any]],
    org_canon: dict[int, tuple[str, Any]],
) -> tuple[str, tuple[str, Any]]:
    kind, entity_type, ref = resolution
    if kind == "batch":
        canon = person_canon[ref] if entity_type == "person" else org_canon[ref]
        return entity_type, canon
    return entity_type, ("db", ref)


def _resolution_error_message(
    index: int, field: str, name: str, error_kind: str | None
) -> str:
    if error_kind == "ambiguous":
        return (
            f"E033: relations[{index}] 的 {field}「{name}」无法判定实体类型"
            "（人物与组织同名，请显式指定 source_type/target_type）"
        )
    if error_kind == "invalid_type":
        return (
            f"E033: relations[{index}] 的 {field}_type 必须是 person 或 organization"
        )
    if error_kind and error_kind.startswith("conflict:"):
        other = error_kind.split(":", 1)[1]
        return (
            f"E033: relations[{index}] 的 {field}_type 与实体「{name}」的实际类型"
            f"（{other}）冲突"
        )
    return f"E022: relations[{index}] 的 {name} 在批次与数据库中都不存在"


# ---------------------------------------------------------------------------
# 关系语义校验
# ---------------------------------------------------------------------------


def _is_containment(category: str, relation_text: str) -> bool:
    return category in _CONTAINMENT_CATEGORIES or relation_text == "包含"


def _direction_ok(category: str, source_type: str, target_type: str) -> bool:
    """category 的方向约定（data-model.md §5）。空/未知 category 不做约束。"""

    if category in _CONTAINMENT_CATEGORIES:
        return source_type == "organization" and target_type == "organization"
    if category in _MEMBER_CATEGORIES:
        return source_type == "person" and target_type == "organization"
    if category in _LEAD_CATEGORIES:
        return source_type == "person" and target_type == "organization"
    if category in _FUNDING_CATEGORIES:
        return target_type == "organization" and source_type in db.ENTITY_TYPES
    if category in _PERSON_PERSON_CATEGORIES:
        return source_type == "person" and target_type == "person"
    if category == _COOPERATION_CATEGORY:
        return source_type == target_type
    return True


def _db_has_symmetric_reverse(
    conn: sqlite3.Connection,
    source: tuple[str, tuple[str, Any]],
    target: tuple[str, tuple[str, Any]],
) -> bool:
    """数据库里是否已有反向的对称关系（按 relation 文本判定）。"""

    source_type, source_canon = source
    target_type, target_canon = target
    if source_canon[0] != "db" or target_canon[0] != "db":
        return False
    relations = sorted(export.SYMMETRIC_RELATIONS)
    placeholders = ", ".join("?" for _ in relations)
    try:
        row = conn.execute(
            "SELECT 1 FROM relations WHERE source_type = ? AND source_id = ? "
            "AND target_type = ? AND target_id = ? "
            f"AND relation IN ({placeholders}) LIMIT 1",
            (
                target_type,
                int(target_canon[1]),
                source_type,
                int(source_canon[1]),
                *relations,
            ),
        ).fetchone()
    except sqlite3.OperationalError:
        return False
    return row is not None


def _detect_containment_cycle(
    conn: sqlite3.Connection,
    batch_edges: list[tuple[tuple[str, tuple[str, Any]], tuple[str, tuple[str, Any]]]],
    organizations: list[dict],
) -> tuple[list[str], str] | None:
    """检测 包含 图是否成环；返回 (names, message) 或 None。"""

    if not batch_edges:
        return None

    graph: dict[tuple[str, tuple[str, Any]], list[tuple[str, tuple[str, Any]]]] = {}
    db_names: dict[int, str] = {}
    try:
        for row in conn.execute(
            "SELECT source_id, target_id FROM relations "
            "WHERE source_type = 'organization' AND target_type = 'organization' "
            "AND (category = '包含' OR relation = '包含')"
        ):
            source = ("organization", ("db", int(row["source_id"])))
            target = ("organization", ("db", int(row["target_id"])))
            graph.setdefault(source, []).append(target)
        for row in conn.execute("SELECT id, name FROM organizations"):
            db_names[int(row["id"])] = str(row["name"])
    except sqlite3.OperationalError:
        pass

    batch_names = {record["seq"]: record["name"] for record in organizations}
    for source, target in batch_edges:
        graph.setdefault(source, []).append(target)
        graph.setdefault(target, [])

    def name_of(node: tuple[str, tuple[str, Any]]) -> str:
        _entity_type, canon = node
        kind, ref = canon
        if kind == "db":
            return db_names.get(int(ref), f"organization#{ref}")
        return batch_names.get(int(ref), f"organization#{ref}")

    colour: dict[tuple[str, tuple[str, Any]], int] = {}
    stack: list[tuple[str, tuple[str, Any]]] = []

    def visit(node: tuple[str, tuple[str, Any]]):
        colour[node] = 1
        stack.append(node)
        for next_node in graph.get(node, []):
            state = colour.get(next_node, 0)
            if state == 1:
                index = stack.index(next_node)
                return stack[index:] + [next_node]
            if state == 0:
                cycle = visit(next_node)
                if cycle:
                    return cycle
        colour[node] = 2
        stack.pop()
        return None

    for node in list(graph.keys()):
        if colour.get(node, 0) == 0:
            cycle = visit(node)
            if cycle:
                names = [name_of(item) for item in cycle]
                return names, f"E034: 包含关系成环: {'→'.join(names)}"
    return None


def _analyze_relations(
    conn: sqlite3.Connection,
    data: dict,
    version: int,
    persons: list[dict],
    organizations: list[dict],
    *,
    collect_errors: bool,
    errors: list[str] | None,
    warnings: list[str] | None,
) -> list[dict]:
    """解析并语义校验关系；返回写入计划（含 skip/error 标记）。"""

    person_map, org_map = _batch_maps(persons, organizations)
    person_canon = _canonical_maps(conn, persons, db.find_person_alias_owner)
    org_canon = _canonical_maps(conn, organizations, db.find_org_alias_owner)

    relations_raw = data.get("relations")
    if relations_raw is None:
        relations_raw = []
    plan: list[dict] = []
    if not isinstance(relations_raw, list):
        if collect_errors and errors is not None:
            errors.append("E020: relations 必须是数组")
        return plan

    accepted: list[dict] = []
    containment_edges: list[
        tuple[tuple[str, tuple[str, Any]], tuple[str, tuple[str, Any]]]
    ] = []

    def add_error(message: str) -> None:
        if collect_errors and errors is not None:
            errors.append(message)

    for index, item in enumerate(relations_raw):
        entry: dict[str, Any] = {
            "index": index,
            "raw": item,
            "skip": None,
            "error": None,
            "source": None,
            "target": None,
        }
        plan.append(entry)
        if not isinstance(item, dict):
            add_error(f"E021: relations[{index}] 必须是对象")
            entry["error"] = "E021"
            continue

        source_name = _as_text(item.get("source"))
        target_name = _as_text(item.get("target"))
        relation_text = _as_text(item.get("relation"))
        category = _as_text(item.get("category"))

        # 字段级校验（与解析结果无关，全部报告）
        if not source_name or not target_name:
            add_error(f"E021: relations[{index}] 的 source/target 不能为空")
            entry["error"] = "E021"
        if not relation_text:
            add_error(f"E023: relations[{index}].relation 不能为空")
            if entry["error"] is None:
                entry["error"] = "E023"
        elif len(relation_text) > RELATION_MAX:
            add_error(f"E023: relations[{index}].relation 超过 {RELATION_MAX} 字符")
            if entry["error"] is None:
                entry["error"] = "E023"
        if "confidence" in item:
            confidence = item.get("confidence")
            if (
                not isinstance(confidence, (int, float))
                or isinstance(confidence, bool)
                or not (0 < float(confidence) <= 1)
            ):
                add_error(
                    f"E024: relations[{index}].confidence 必须在 (0, 1] 之间"
                )
                if entry["error"] is None:
                    entry["error"] = "E024"
        if category and category not in export.KNOWN_CATEGORIES:
            if warnings is not None:
                warnings.append(f"W004: 未知 category「{category}」，按「其他」处理")

        if not source_name or not target_name:
            continue

        explicit_source = _as_text(item.get("source_type"))
        explicit_target = _as_text(item.get("target_type"))
        source_type = explicit_source or ("person" if version == 1 else None)
        target_type = explicit_target or ("person" if version == 1 else None)
        if explicit_source and explicit_source not in db.ENTITY_TYPES:
            add_error(
                f"E033: relations[{index}] 的 source_type 必须是 person 或 organization"
            )
            entry["error"] = entry["error"] or "E033"
            continue
        if explicit_target and explicit_target not in db.ENTITY_TYPES:
            add_error(
                f"E033: relations[{index}] 的 target_type 必须是 person 或 organization"
            )
            entry["error"] = entry["error"] or "E033"
            continue
        if source_type is not None and source_type not in db.ENTITY_TYPES:
            source_type = None
        if target_type is not None and target_type not in db.ENTITY_TYPES:
            target_type = None

        source_resolution, source_error = _resolve_name(
            conn, source_name, source_type, person_map, org_map
        )
        target_resolution, target_error = _resolve_name(
            conn, target_name, target_type, person_map, org_map
        )
        for field_name, entity_name, error_kind in (
            ("source", source_name, source_error),
            ("target", target_name, target_error),
        ):
            if error_kind is None:
                continue
            add_error(
                _resolution_error_message(
                    index, field_name, entity_name, error_kind
                )
            )
            if entry["error"] is None:
                entry["error"] = "E022" if error_kind == "missing" else "E033"
        if source_resolution is None or target_resolution is None:
            continue

        source_canonical = _canonical_of(source_resolution, person_canon, org_canon)
        target_canonical = _canonical_of(target_resolution, person_canon, org_canon)
        entry["source"] = source_canonical
        entry["target"] = target_canonical

        # 实体身份必须同时包含类型：person#2 与 organization#2 不是同一实体。
        source_key = (source_canonical[0], source_canonical[1])
        target_key = (target_canonical[0], target_canonical[1])

        if source_key == target_key:
            add_error(
                f"E035: relations[{index}] 是自环（source 与 target 是同一实体：{source_name}）"
            )
            entry["error"] = entry["error"] or "E035"
            continue

        if not _direction_ok(category, source_canonical[0], target_canonical[0]):
            if warnings is not None:
                warnings.append(
                    f"W012: relations[{index}] 的 category「{category}」方向不符合约定"
                    f"（{source_canonical[0]}→{target_canonical[0]}），已跳过 "
                    f"{source_name}->{target_name} {relation_text}"
                )
            entry["skip"] = "W012"
            continue

        if export.is_symmetric(relation_text):
            reversed_pairs = {
                (item["target"], item["source"])
                for item in accepted
                if export.is_symmetric(item.get("relation"))
            }
            if (source_key, target_key) in reversed_pairs or (
                _db_has_symmetric_reverse(conn, source_key, target_key)
            ):
                if warnings is not None:
                    warnings.append(
                        f"W011: 对称关系反向重复，跳过 "
                        f"{source_name}->{target_name} {relation_text}"
                    )
                entry["skip"] = "W011"
                continue

        accepted.append(
            {
                "source": source_key,
                "target": target_key,
                "category": category,
                "relation": relation_text,
            }
        )
        if _is_containment(category, relation_text):
            containment_edges.append((source_key, target_key))

    cycle = _detect_containment_cycle(conn, containment_edges, organizations)
    if cycle is not None:
        add_error(cycle[1])

    return plan


# ---------------------------------------------------------------------------
# 校验入口
# ---------------------------------------------------------------------------


def _fuzzy_keys(name: str, aliases: list[str]) -> set[str]:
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


def _fuzzy_warnings(conn: sqlite3.Connection | None, records: list[dict]) -> list[str]:
    warnings: list[str] = []
    if not records:
        return warnings
    existing = _db_fuzzy_entries(conn)
    for record in records:
        keys = _fuzzy_keys(record["name"], record["aliases"])
        if not keys:
            continue
        exact_hit = False
        for key in record["keys"]:
            if db.find_person_alias_owner(conn, key) is not None:
                exact_hit = True
                break
        if exact_hit:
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
            if other["seq"] <= record["seq"]:
                continue
            if set(record["keys"]) & set(other["keys"]):
                continue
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
    version_ok = (
        isinstance(version, int)
        and not isinstance(version, bool)
        and version in (1, 2)
    )
    if not version_ok:
        errors.append("E001: version 必须为 1 或 2")
    effective_version = version if version_ok else 2

    material = data.get("material")
    if not isinstance(material, dict):
        material = {}
    if not _as_text(material.get("content")):
        warnings.append("W001: 未提供 material.content，建议保留原文")

    persons, organizations = _prepare_records(
        data, effective_version, errors, warnings
    )
    _analyze_relations(
        conn,
        data,
        effective_version,
        persons,
        organizations,
        collect_errors=True,
        errors=errors,
        warnings=warnings,
    )
    if fuzzy:
        warnings.extend(_fuzzy_warnings(conn, persons))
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
        pass
    db.init_db(memory)
    return memory


def _person_payload(record: dict) -> dict:
    return {
        "name": record["name"],
        "aliases": list(record["aliases"]),
        "gender": record["gender"],
        "avatar": record["avatar"],
        "tags": list(record["tags"]),
        "notes": record["notes"],
    }


def _org_payload(record: dict) -> dict:
    return {
        "name": record["name"],
        "aliases": list(record["aliases"]),
        "org_type": record["org_type"],
        "avatar": record["avatar"],
        "tags": list(record["tags"]),
        "notes": record["notes"],
    }


def _relation_payload(
    item: dict,
    source_type: str,
    source_id: int,
    target_type: str,
    target_id: int,
    material_id: int | None,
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
        "source_type": source_type,
        "source_id": source_id,
        "target_type": target_type,
        "target_id": target_id,
        "relation": _as_text(item.get("relation")),
        "category": category,
        "color": color,
        "confidence": confidence,
        "evidence": _as_text(item.get("evidence"))[:EVIDENCE_MAX],
        "material_id": material_id,
    }


def _canonical_id(
    entity_type: str,
    canonical: tuple[str, Any],
    record_ids: dict[tuple[str, int], int],
) -> int | None:
    kind, ref = canonical
    if kind == "db":
        return int(ref)
    return record_ids.get((entity_type, int(ref)))


def ingest(
    conn: sqlite3.Connection,
    data: dict,
    *,
    dry_run: bool = False,
    fuzzy: bool = False,
) -> dict:
    """校验 → 人物/组织去重 → 关系去重 → 写库；dry_run 时不写真实库。"""

    errors, warnings = validate_extraction(conn, data, fuzzy=fuzzy)
    result: dict[str, Any] = {
        "ok": not errors,
        "dry_run": bool(dry_run),
        "schema_version": db.SCHEMA_VERSION,
        "material_id": None,
        "persons_created": 0,
        "persons_merged": 0,
        "organizations_created": 0,
        "organizations_merged": 0,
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

        version = data.get("version")
        effective_version = version if version in (1, 2) else 2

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

        persons, organizations = _prepare_records(data, effective_version, [], [])
        record_ids: dict[tuple[str, int], int] = {}

        # 先算关系计划（此时 relations 表尚未写入，判定与 validate 一致）。
        plan = _analyze_relations(
            target,
            data,
            effective_version,
            persons,
            organizations,
            collect_errors=False,
            errors=None,
            warnings=None,
        )

        created = merged = 0
        for record in persons:
            payload = _person_payload(record)
            person_id, was_created = db.upsert_person(target, payload)
            record_ids[("person", record["seq"])] = person_id
            if was_created:
                created += 1
            else:
                merged += 1
            for alias in payload["aliases"]:
                owner = db.find_person_alias_owner(target, db.normalize_name(alias))
                if owner is not None and owner != person_id:
                    warnings.append(f"W002: 别名已被其他实体占用，未覆盖 {alias}")
        result["persons_created"] = created
        result["persons_merged"] = merged

        org_created = org_merged = 0
        for record in organizations:
            payload = _org_payload(record)
            org_id, was_created = db.upsert_organization(target, payload)
            record_ids[("organization", record["seq"])] = org_id
            if was_created:
                org_created += 1
            else:
                org_merged += 1
            for alias in payload["aliases"]:
                owner = db.find_org_alias_owner(target, db.normalize_name(alias))
                if owner is not None and owner != org_id:
                    warnings.append(f"W002: 别名已被其他实体占用，未覆盖 {alias}")
        result["organizations_created"] = org_created
        result["organizations_merged"] = org_merged

        relation_created = relation_skipped = 0
        for entry in plan:
            if entry["error"] is not None:
                # validate 已保证无错误；这里只做防御。
                continue
            if entry["skip"] is not None:
                relation_skipped += 1
                continue
            if entry["source"] is None or entry["target"] is None:
                continue
            source_type, source_canonical = entry["source"]
            target_type, target_canonical = entry["target"]
            source_id = _canonical_id(source_type, source_canonical, record_ids)
            target_id = _canonical_id(
                target_type, target_canonical, record_ids
            )
            if source_id is None or target_id is None:
                errors.append(
                    f"E022: relations[{entry['index']}] 的实体无法解析"
                )
                continue
            item = entry["raw"]
            payload = _relation_payload(
                item,
                source_type,
                source_id,
                target_type,
                target_id,
                material_id,
            )
            _, was_created = db.upsert_relation(target, payload)
            if was_created:
                relation_created += 1
            else:
                relation_skipped += 1
                warnings.append(
                    f"W003: 关系已存在，跳过 "
                    f"{_as_text(item.get('source'))}->{_as_text(item.get('target'))} "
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
