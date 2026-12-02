"""P2-2 别名展示保真（person_aliases.display）与旧库迁移测试。"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest

from people_network import db, export, ingest

try:  # 支持 discover -s tests（top-level=tests）与 -t .（包模式）两种跑法
    from .support import TempDBTestCase, extraction, person
except ImportError:  # pragma: no cover
    from support import TempDBTestCase, extraction, person


# task-5 之前的 v1 schema：person_aliases 只有 alias / person_id 两列。
OLD_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE materials (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT '',
    content    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE persons (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    gender     TEXT NOT NULL DEFAULT '',
    avatar     TEXT NOT NULL DEFAULT '',
    tags       TEXT NOT NULL DEFAULT '[]',
    notes      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE person_aliases (
    alias     TEXT PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE
);

CREATE INDEX idx_person_aliases_person ON person_aliases(person_id);

CREATE TABLE relations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id   INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    target_id   INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    relation    TEXT NOT NULL,
    category    TEXT NOT NULL DEFAULT '',
    color       TEXT NOT NULL DEFAULT '',
    confidence  REAL NOT NULL DEFAULT 1.0,
    evidence    TEXT NOT NULL DEFAULT '',
    material_id INTEGER REFERENCES materials(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE (source_id, target_id, relation)
);
"""


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")]


class AliasDisplayTests(TempDBTestCase):
    """新库：别名 display 保存首次录入的原始写法。"""

    def test_ascii_alias_case_preserved_in_get_aliases(self) -> None:
        pid, created = db.upsert_person(
            self.conn, person("Alice", aliases=["Ally", "ALICE"])
        )
        self.assertTrue(created)
        # "ALICE" 与 name 归一化后重复，被忽略；ORDER BY 归一化 alias key
        self.assertEqual(db.get_aliases(self.conn, pid), ["Alice", "Ally"])
        # 查找/去重仍用归一化 key
        self.assertEqual(db.find_person(self.conn, "alice")["id"], pid)
        self.assertEqual(db.find_person(self.conn, "ALLY")["id"], pid)

    def test_export_uses_display_not_normalized_key(self) -> None:
        pid, _ = db.upsert_person(
            self.conn, person("Alice", aliases=["Ally", "Dr. Smith"])
        )
        db.upsert_person(self.conn, person("Bob"))
        db.upsert_relation(
            self.conn,
            {"source_id": pid, "target_id": db.find_person(self.conn, "Bob")["id"],
             "relation": "朋友", "category": "朋友"},
        )
        chart = export.build_chart_data(self.conn)
        node = next(item for item in chart["nodes"] if item["name"] == "Alice")
        self.assertEqual(node["aliases"], ["Ally", "Dr. Smith"])
        self.assertNotIn("ally", node["aliases"])
        self.assertNotIn("dr. smith", node["aliases"])

    def test_search_uses_display_but_matches_normalized(self) -> None:
        pid, _ = db.upsert_person(self.conn, person("Alice", aliases=["Ally"]))
        for query in ("alice", "ALICE", "ally", "ALLY"):
            results = db.search_persons(self.conn, query)
            self.assertEqual(len(results), 1, query)
            self.assertEqual(results[0]["id"], pid)
            if query.lower() in ("ally",):
                self.assertEqual(results[0]["match"], "alias")
            self.assertEqual(results[0]["aliases"], ["Ally"])

    def test_repeated_ingest_does_not_overwrite_display(self) -> None:
        first = extraction([person("Alice", aliases=["Ally"])], [])
        ingest.ingest(self.conn, first)
        second = extraction([person("alice", aliases=["ally"])], [])
        result = ingest.ingest(self.conn, second)
        self.assertEqual(result["persons_created"], 0)
        self.assertEqual(result["persons_merged"], 1)
        rows = self.conn.execute(
            "SELECT alias, display FROM person_aliases ORDER BY alias"
        ).fetchall()
        self.assertEqual(
            [(row["alias"], row["display"]) for row in rows],
            [("alice", "Alice"), ("ally", "Ally")],
        )
        chart = export.build_chart_data(self.conn)
        node = next(item for item in chart["nodes"] if item["id"] == 1)
        self.assertEqual(node["aliases"], ["Ally"])
        # 搜索仍命中，且展示原始大小写
        self.assertEqual(db.search_persons(self.conn, "ALICE")[0]["aliases"], ["Ally"])

    def test_name_row_display_is_person_name(self) -> None:
        pid, _ = db.upsert_person(self.conn, person("Ye Wenjie", aliases=["Professor Ye"]))
        rows = {
            row["alias"]: row["display"]
            for row in self.conn.execute(
                "SELECT alias, display FROM person_aliases WHERE person_id=?", (pid,)
            )
        }
        self.assertEqual(rows["ye wenjie"], "Ye Wenjie")
        self.assertEqual(rows["professor ye"], "Professor Ye")

    def test_alias_conflict_keeps_owner_display(self) -> None:
        db.upsert_person(self.conn, person("甲"))
        db.upsert_person(self.conn, person("乙", aliases=["Shared"]))
        db.upsert_person(self.conn, person("甲", aliases=["shared"]))
        row = self.conn.execute(
            "SELECT display, person_id FROM person_aliases WHERE alias='shared'"
        ).fetchone()
        self.assertEqual(row["display"], "Shared")
        self.assertEqual(row["person_id"], db.find_person(self.conn, "乙")["id"])


class MigrationTests(unittest.TestCase):
    """旧库：init_db 自动 ALTER 补 display 列并回填，幂等可重复执行。"""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmpdir = self._tmpdir.name
        self.path = os.path.join(self.tmpdir, "old.db")
        conn = sqlite3.connect(self.path)
        conn.executescript(OLD_SCHEMA_SQL)
        conn.execute(
            "INSERT INTO persons(id, name, created_at, updated_at) "
            "VALUES(1, 'Alice', 't', 't')"
        )
        conn.execute(
            "INSERT INTO persons(id, name, created_at, updated_at) "
            "VALUES(2, '叶文洁', 't', 't')"
        )
        conn.execute(
            "INSERT INTO person_aliases(alias, person_id) VALUES('alice', 1)"
        )
        conn.execute(
            "INSERT INTO person_aliases(alias, person_id) VALUES('ally', 1)"
        )
        conn.execute(
            "INSERT INTO person_aliases(alias, person_id) VALUES('叶教授', 2)"
        )
        conn.commit()
        conn.close()

    def test_old_schema_migrated_and_backfilled(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        self.assertNotIn("display", _columns(conn, "person_aliases"))

        db.init_db(conn)

        self.assertIn("display", _columns(conn, "person_aliases"))
        rows = conn.execute(
            "SELECT alias, display FROM person_aliases ORDER BY alias"
        ).fetchall()
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertEqual(row["display"], row["alias"])  # 回填为归一化 key
        # 迁移后显示与查询都正常
        chart = export.build_chart_data(conn)
        alice = next(node for node in chart["nodes"] if node["name"] == "Alice")
        self.assertEqual(alice["aliases"], ["ally"])
        self.assertEqual(db.search_persons(conn, "ally")[0]["name"], "Alice")
        self.assertEqual(
            db.get_aliases(conn, 2), ["叶教授"]  # 旧库里缺 display，回填后仍正常
        )

    def test_migration_is_idempotent_and_keeps_existing_display(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        db.init_db(conn)
        conn.execute(
            "UPDATE person_aliases SET display='Ally' WHERE alias='ally'"
        )
        conn.commit()

        created = db.init_db(conn)  # 第二次 init，不应报错也不应覆盖 display
        self.assertFalse(created)
        row = conn.execute(
            "SELECT display FROM person_aliases WHERE alias='ally'"
        ).fetchone()
        self.assertEqual(row["display"], "Ally")
        self.assertEqual(_columns(conn, "person_aliases").count("display"), 1)

    def test_migrated_database_accepts_new_ingest_and_preserves_display(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        db.init_db(conn)

        data = extraction(
            [person("Alice", aliases=["Ally", "A. Chen"]), person("Bob")],
            [],
        )
        result = ingest.ingest(conn, data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["persons_created"], 1)  # Bob
        self.assertEqual(result["persons_merged"], 1)  # Alice 命中旧库
        rows = {
            row["alias"]: row["display"]
            for row in conn.execute("SELECT alias, display FROM person_aliases")
        }
        self.assertEqual(rows["alice"], "alice")  # 旧库回填值，不覆盖
        self.assertEqual(rows["ally"], "ally")  # 已存在，保留迁移回填值
        self.assertEqual(rows["a. chen"], "A. Chen")  # 新别名写入原始写法
        chart = export.build_chart_data(conn)
        alice = next(node for node in chart["nodes"] if node["name"] == "Alice")
        self.assertEqual(alice["aliases"], ["A. Chen", "ally"])

    def test_export_works_before_migration_via_fallback(self) -> None:
        # 未迁移的旧库：export/search 不能崩，先用归一化 key 兜底展示。
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        chart = export.build_chart_data(conn)
        alice = next(node for node in chart["nodes"] if node["name"] == "Alice")
        self.assertEqual(alice["aliases"], ["ally"])
        self.assertEqual(db.search_persons(conn, "ally")[0]["aliases"], ["ally"])

    def test_init_force_rebuild_creates_display_column(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        self.assertTrue(db.init_db(conn, force=True))
        self.assertIn("display", _columns(conn, "person_aliases"))
        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0], 0
        )

    def test_migrated_db_persists_and_reopens(self) -> None:
        conn = db.connect(self.path)
        db.init_db(conn)
        conn.close()
        reopened = db.connect(self.path)
        self.addCleanup(reopened.close)
        db.init_db(reopened)  # 再次打开也不会重复 ALTER
        row = reopened.execute(
            "SELECT display FROM person_aliases WHERE alias='ally'"
        ).fetchone()
        self.assertEqual(row["display"], "ally")


if __name__ == "__main__":
    unittest.main()
