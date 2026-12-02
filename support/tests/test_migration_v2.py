"""v1 → v2 迁移测试与 v1 JSON 兼容测试（data-model.md §10）。"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from people_network import db, export, ingest

try:  # 支持 discover -s support/tests（top-level=tests）与 -t .（包模式）两种跑法
    from .support import EXAMPLE_PATH, HKUST_PATH, TempDBTestCase, extraction
except ImportError:  # pragma: no cover
    from support import EXAMPLE_PATH, HKUST_PATH, TempDBTestCase, extraction


# v0.1 schema：person_aliases 无 display 列；relations 无 source_type/target_type。
V1_SCHEMA_SQL = """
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

CREATE INDEX idx_relations_source ON relations(source_id);
CREATE INDEX idx_relations_target ON relations(target_id);
"""


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")]


class V1ToV2MigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmpdir = self._tmpdir.name
        self.path = os.path.join(self.tmpdir, "v1.db")
        conn = sqlite3.connect(self.path)
        conn.executescript(V1_SCHEMA_SQL)
        now = "2026-01-01T00:00:00+08:00"
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('schema_version', '1')"
        )
        conn.execute(
            "INSERT INTO persons(id, name, gender, avatar, tags, notes, created_at, updated_at) "
            "VALUES(1, '叶文洁', '女', '', '[\"物理学家\"]', 'ETO 精神领袖', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO persons(id, name, created_at, updated_at) VALUES(2, '杨冬', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO persons(id, name, created_at, updated_at) VALUES(3, '罗辑', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO person_aliases(alias, person_id) VALUES('叶文洁', 1)"
        )
        conn.execute(
            "INSERT INTO person_aliases(alias, person_id) VALUES('叶教授', 1)"
        )
        conn.execute(
            "INSERT INTO person_aliases(alias, person_id) VALUES('杨冬', 2)"
        )
        conn.execute(
            "INSERT INTO materials(id, title, source, content, created_at) "
            "VALUES(1, '三体资料', 'memory', '叶文洁是杨冬的母亲', ?)",
            (now,),
        )
        conn.execute(
            "INSERT INTO relations(source_id, target_id, relation, category, color, "
            "confidence, evidence, material_id, created_at, updated_at) "
            "VALUES(1, 2, '母亲', '亲属', '', 0.95, '叶文洁是杨冬的母亲', 1, ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO relations(source_id, target_id, relation, category, color, "
            "confidence, evidence, material_id, created_at, updated_at) "
            "VALUES(1, 3, '启示', '其他', '', 0.8, '叶文洁启示罗辑', 1, ?, ?)",
            (now, now),
        )
        conn.commit()
        conn.close()

    def test_init_migrates_v1_database_to_v2(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        self.assertNotIn("source_type", _columns(conn, "relations"))
        self.assertNotIn("display", _columns(conn, "person_aliases"))
        self.assertNotIn("organizations", {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        })

        created = db.init_db(conn)
        self.assertFalse(created)  # 旧库不算新建
        self.assertEqual(db.schema_version(conn), 2)
        self.assertEqual(
            conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0],
            "2",
        )
        # 新表就位
        self.assertIn("display", _columns(conn, "person_aliases"))
        self.assertIn("source_type", _columns(conn, "relations"))
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        self.assertIn("organizations", tables)
        self.assertIn("organization_aliases", tables)

        # 行数一致
        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM persons").fetchone()[0], 3
        )
        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 2
        )
        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM person_aliases").fetchone()[0], 3
        )
        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0], 1
        )

        # 旧关系全部标记为 person → person，字段抽样一致
        rows = conn.execute(
            "SELECT source_type, source_id, target_type, target_id, relation, "
            "category, confidence, evidence FROM relations ORDER BY relation"
        ).fetchall()
        self.assertEqual(
            [(row["source_type"], row["target_type"]) for row in rows],
            [("person", "person"), ("person", "person")],
        )
        self.assertEqual(
            [(int(row["source_id"]), int(row["target_id"])) for row in rows],
            [(1, 3), (1, 2)],
        )
        self.assertEqual(rows[0]["relation"], "启示")
        self.assertEqual(rows[1]["relation"], "母亲")
        self.assertAlmostEqual(float(rows[1]["confidence"]), 0.95)
        self.assertEqual(rows[1]["evidence"], "叶文洁是杨冬的母亲")

        # 别名 display 回填
        displays = {
            row["alias"]: row["display"]
            for row in conn.execute("SELECT alias, display FROM person_aliases")
        }
        self.assertEqual(displays["叶教授"], "叶教授")
        self.assertEqual(displays["叶文洁"], "叶文洁")

    def test_migration_is_idempotent_and_second_init_keeps_data(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        db.init_db(conn)
        snapshot = [
            tuple(row) for row in conn.execute("SELECT * FROM relations ORDER BY id")
        ]
        created = db.init_db(conn)
        self.assertFalse(created)
        self.assertEqual(
            [tuple(row) for row in conn.execute("SELECT * FROM relations ORDER BY id")],
            snapshot,
        )
        self.assertEqual(db.schema_version(conn), 2)
        # 再打开一次也不重复迁移
        conn.close()
        reopened = db.connect(self.path)
        self.addCleanup(reopened.close)
        db.init_db(reopened)
        self.assertEqual(
            reopened.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 2
        )

    def test_export_after_migration_is_all_person(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        db.init_db(conn)
        chart = export.build_chart_data(conn)
        self.assertEqual(len(chart["nodes"]), 3)
        self.assertEqual(len(chart["links"]), 2)
        for node in chart["nodes"]:
            self.assertEqual(node["type"], "person")
        for link in chart["links"]:
            self.assertEqual(link["source_type"], "person")
            self.assertEqual(link["target_type"], "person")
        self.assertIn("叶文洁", [node["name"] for node in chart["nodes"]])

    def test_migrated_db_accepts_v2_ingest(self) -> None:
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        db.init_db(conn)
        data = {
            "version": 2,
            "material": {"content": "x"},
            "persons": [{"name": "叶文洁", "aliases": ["叶教授"]}],
            "organizations": [
                {"name": "香港科技大学", "aliases": ["港科大"], "org_type": "school"}
            ],
            "relations": [
                {
                    "source": "叶文洁",
                    "source_type": "person",
                    "target": "香港科技大学",
                    "target_type": "organization",
                    "relation": "校友",
                    "category": "成员",
                    "confidence": 0.8,
                }
            ],
        }
        result = ingest.ingest(conn, data)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["persons_created"], 0)
        self.assertEqual(result["persons_merged"], 1)
        self.assertEqual(result["organizations_created"], 1)
        self.assertEqual(result["relations_created"], 1)
        self.assertIsNotNone(db.find_org(conn, "港科大"))


class V1JsonCompatibilityTests(TempDBTestCase):
    def test_three_body_v1_json_validates_and_ingests(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        self.assertEqual(data["version"], 1)
        errors, warnings = ingest.validate_extraction(self.conn, data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual(result["persons_created"], 15)
        self.assertEqual(result["organizations_created"], 0)
        self.assertEqual(result["relations_created"], 24)
        # 全部是 person → person
        rows = self.conn.execute(
            "SELECT DISTINCT source_type, target_type FROM relations"
        ).fetchall()
        self.assertEqual([(row[0], row[1]) for row in rows], [("person", "person")])
        # 幂等
        second = ingest.ingest(self.conn, data)
        self.assertEqual(second["persons_created"], 0)
        self.assertEqual(second["persons_merged"], 15)
        self.assertEqual(second["relations_skipped"], 24)

    def test_v1_json_with_free_text_relations_still_works(self) -> None:
        data = extraction(
            [{"name": "甲"}, {"name": "乙"}],
            [{"source": "甲", "target": "乙", "relation": "朋友"}],
        )
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["relations_created"], 1)

    def test_hkust_example_is_v2(self) -> None:
        data = ingest.load_extraction(HKUST_PATH)
        self.assertEqual(data["version"], 2)
        self.assertEqual(len(data["persons"]), 8)
        self.assertEqual(len(data["organizations"]), 7)
        self.assertEqual(len(data["relations"]), 26)


if __name__ == "__main__":
    unittest.main()
