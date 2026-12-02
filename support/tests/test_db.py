"""db.py 单元测试：schema 初始化、归一化、人物/关系去重、统计/搜索/路径。"""

from __future__ import annotations

import json
import os
import sqlite3
import unittest
from pathlib import Path

from people_network import db, export, ingest

try:  # 支持 discover -s tests（top-level=tests）与 -t .（包模式）两种跑法
    from .support import EXAMPLE_PATH, TempDBTestCase, extraction, person, rel
except ImportError:  # pragma: no cover
    from support import EXAMPLE_PATH, TempDBTestCase, extraction, person, rel


class SchemaTests(TempDBTestCase):
    def test_init_creates_schema_and_reports_created(self) -> None:
        conn = db.connect(os.path.join(self.tmpdir, "fresh.db"))
        self.addCleanup(conn.close)
        self.assertTrue(db.init_db(conn))
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        for name in (
            "meta",
            "materials",
            "persons",
            "person_aliases",
            "organizations",
            "organization_aliases",
            "relations",
        ):
            self.assertIn(name, tables)
        # 第二次 init 不新建
        self.assertFalse(db.init_db(conn))
        version = conn.execute(
            "SELECT value FROM meta WHERE key='schema_version'"
        ).fetchone()[0]
        self.assertEqual(version, "2")
        self.assertIsNotNone(
            conn.execute("SELECT value FROM meta WHERE key='created_at'").fetchone()
        )

    def test_init_force_rebuilds_tables(self) -> None:
        db.upsert_person(self.conn, person("叶文洁"))
        self.assertEqual(len(db.all_persons(self.conn)), 1)
        self.assertTrue(db.init_db(self.conn, force=True))
        self.assertEqual(len(db.all_persons(self.conn)), 0)
        # 外键仍然开启（person_aliases -> persons）
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO person_aliases(alias, person_id, display) "
                "VALUES('x', 999, 'x')"
            )

    def test_connect_creates_parent_directory(self) -> None:
        nested = os.path.join(self.tmpdir, "a", "b", "nested.db")
        conn = db.connect(nested)
        self.addCleanup(conn.close)
        self.assertTrue(os.path.exists(nested))
        self.assertEqual(conn.row_factory, sqlite3.Row)
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)


class NormalizeTests(unittest.TestCase):
    def test_whitespace_and_width_are_normalized(self) -> None:
        self.assertEqual(db.normalize_name("叶文洁"), "叶文洁")
        self.assertEqual(db.normalize_name(" 叶文洁 "), "叶文洁")
        self.assertEqual(db.normalize_name("叶\u3000文洁"), "叶 文洁")
        self.assertEqual(db.normalize_name("  叶   文洁  "), "叶 文洁")
        self.assertEqual(db.normalize_name(""), "")
        self.assertEqual(db.normalize_name(None), "")

    def test_ascii_lowercased_but_chinese_kept(self) -> None:
        self.assertEqual(db.normalize_name("Ye Wenjie"), "ye wenjie")
        self.assertEqual(db.normalize_name("ＹＥ"), "ye")  # 全角字母 NFKC -> 半角
        self.assertEqual(db.normalize_name("托马斯·维德"), "托马斯·维德")

    def test_path_resolution(self) -> None:
        self.assertEqual(db.resolve_db_path(None), db.DEFAULT_DB)
        self.assertEqual(
            db.resolve_db_path("web-databases/x.db"), db.PROJECT_ROOT / "web-databases" / "x.db"
        )
        absolute = os.path.join(self.tmpdir_abs(), "x.db")
        self.assertEqual(db.resolve_db_path(absolute), Path(absolute))

    @staticmethod
    def tmpdir_abs() -> str:
        import tempfile

        return tempfile.gettempdir()


class PersonTests(TempDBTestCase):
    def test_create_then_merge_same_person(self) -> None:
        pid, created = db.upsert_person(
            self.conn,
            person("叶文洁", aliases=["叶教授"], gender="女", tags=["物理学家"]),
        )
        self.assertTrue(created)
        self.assertIsNotNone(db.find_person(self.conn, "叶文洁"))
        self.assertIsNotNone(db.find_person(self.conn, "叶教授"))

        # 全角空格 / 首尾空白 / 别名命中都算同一个人
        pid2, created2 = db.upsert_person(
            self.conn,
            person(" 叶文洁 ", aliases=["叶老师"], tags=["红岸基地"], notes="ETO"),
        )
        self.assertFalse(created2)
        self.assertEqual(pid, pid2)
        self.assertEqual(len(db.all_persons(self.conn)), 1)
        self.assertEqual(db.find_person(self.conn, "叶老师")["id"], pid)

        row = self.conn.execute("SELECT * FROM persons WHERE id=?", (pid,)).fetchone()
        self.assertEqual(row["name"], "叶文洁")  # 保留第一次的原文
        self.assertEqual(row["gender"], "女")
        self.assertEqual(row["notes"], "ETO")  # 空字段被补充
        self.assertEqual(json.loads(row["tags"]), ["物理学家", "红岸基地"])  # 并集

    def test_merge_does_not_overwrite_non_empty_fields(self) -> None:
        pid, _ = db.upsert_person(
            self.conn, person("罗辑", gender="男", notes="面壁者", tags=["面壁者"])
        )
        db.upsert_person(
            self.conn, person("罗辑", gender="女", notes="覆盖？", tags=["执剑人"])
        )
        row = self.conn.execute("SELECT * FROM persons WHERE id=?", (pid,)).fetchone()
        self.assertEqual(row["gender"], "男")
        self.assertEqual(row["notes"], "面壁者")
        self.assertEqual(json.loads(row["tags"]), ["面壁者", "执剑人"])

    def test_alias_conflict_does_not_overwrite(self) -> None:
        first, _ = db.upsert_person(self.conn, person("甲", aliases=["共享"]))
        second, _ = db.upsert_person(self.conn, person("乙", aliases=["共享2"]))
        # 乙 占用「共享2」；现在把「共享2」给 甲（name 命中 甲，alias 已被 乙 占用）
        pid, created = db.upsert_person(self.conn, person("甲", aliases=["共享2"]))
        self.assertEqual(pid, first)
        self.assertFalse(created)
        self.assertEqual(db.find_alias_owner(self.conn, "共享2"), second)

    def test_duplicate_aliases_are_deduped(self) -> None:
        pid, created = db.upsert_person(
            self.conn, person("程心", aliases=["程心", "程心", " 程心 "])
        )
        self.assertTrue(created)
        aliases = db.get_aliases(self.conn, pid)
        self.assertEqual(aliases, ["程心"])  # name 本身就写入 alias 表
        db.upsert_person(self.conn, person("程心", aliases=["执剑人", "执剑人"]))
        self.assertEqual(db.get_aliases(self.conn, pid), ["执剑人", "程心"])


class RelationTests(TempDBTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.a, _ = db.upsert_person(self.conn, person("叶文洁"))
        self.b, _ = db.upsert_person(self.conn, person("杨冬"))

    def test_relation_dedupe_and_merge(self) -> None:
        rid, created = db.upsert_relation(
            self.conn,
            {
                "source_id": self.a,
                "target_id": self.b,
                "relation": "母亲",
                "category": "亲属",
                "confidence": 0.5,
                "evidence": "证据一",
            },
        )
        self.assertTrue(created)
        rid2, created2 = db.upsert_relation(
            self.conn,
            {
                "source_id": self.a,
                "target_id": self.b,
                "relation": "母亲",
                "category": "亲属",
                "confidence": 0.9,
                "evidence": "证据二",
            },
        )
        self.assertFalse(created2)
        self.assertEqual(rid, rid2)
        rows = self.conn.execute("SELECT * FROM relations").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertAlmostEqual(rows[0]["confidence"], 0.9)  # 取大
        self.assertEqual(rows[0]["evidence"], "证据一；证据二")  # 追加
        self.assertEqual(rows[0]["category"], "亲属")

    def test_evidence_append_is_idempotent_and_bounded(self) -> None:
        target = db.upsert_relation(
            self.conn,
            {
                "source_id": self.a,
                "target_id": self.b,
                "relation": "母亲",
                "confidence": 0.8,
                "evidence": "同一句",
            },
        )
        db.upsert_relation(
            self.conn,
            {
                "source_id": self.a,
                "target_id": self.b,
                "relation": "母亲",
                "confidence": 0.8,
                "evidence": "同一句",
            },
        )
        row = self.conn.execute(
            "SELECT evidence FROM relations WHERE id=?", (target[0],)
        ).fetchone()
        self.assertEqual(row["evidence"], "同一句")

        db.upsert_relation(
            self.conn,
            {
                "source_id": self.a,
                "target_id": self.b,
                "relation": "母亲",
                "confidence": 0.8,
                "evidence": "长" * 400,
            },
        )
        row = self.conn.execute(
            "SELECT evidence FROM relations WHERE id=?", (target[0],)
        ).fetchone()
        self.assertLessEqual(len(row["evidence"]), 1000)

    def test_reverse_direction_is_distinct(self) -> None:
        db.upsert_relation(
            self.conn,
            {"source_id": self.a, "target_id": self.b, "relation": "母亲"},
        )
        _, created = db.upsert_relation(
            self.conn,
            {"source_id": self.b, "target_id": self.a, "relation": "女儿"},
        )
        self.assertTrue(created)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 2
        )

    def test_default_confidence_and_invalid_fallbacks(self) -> None:
        db.upsert_relation(
            self.conn,
            {"source_id": self.a, "target_id": self.b, "relation": "朋友"},
        )
        db.upsert_relation(
            self.conn,
            {
                "source_id": self.a,
                "target_id": self.b,
                "relation": "同事",
                "confidence": 5,
            },
        )
        for row in self.conn.execute("SELECT confidence FROM relations"):
            self.assertEqual(row["confidence"], 1.0)


class IngestFixtureMixin:
    def load_sample(self) -> dict:
        return ingest.load_extraction(EXAMPLE_PATH)

    def ingest_sample(self, *, dry_run: bool = False) -> dict:
        return ingest.ingest(self.conn, self.load_sample(), dry_run=dry_run)


class StatsSearchPathTests(TempDBTestCase, IngestFixtureMixin):
    def test_stats_after_ingest(self) -> None:
        self.ingest_sample()
        stats = db.get_stats(self.conn)
        self.assertEqual(stats["persons"], 15)
        self.assertEqual(stats["organizations"], 0)
        self.assertEqual(stats["relations"], 24)
        self.assertEqual(stats["materials"], 1)
        self.assertEqual(sum(stats["categories"].values()), 24)
        self.assertEqual(stats["categories"]["同事"], 6)
        self.assertEqual(stats["relation_types"], {"person->person": 24})
        self.assertGreaterEqual(len(stats["top_connected"]), 1)
        top = stats["top_connected"][0]
        self.assertEqual(top["type"], "person")
        self.assertEqual(top["name"], "叶文洁")
        self.assertEqual(top["degree"], 6)
        self.assertLessEqual(len(stats["top_connected"]), 10)

    def test_stats_on_uninitialised_database(self) -> None:
        conn = db.connect(os.path.join(self.tmpdir, "empty.db"))
        self.addCleanup(conn.close)
        stats = db.get_stats(conn)
        self.assertEqual(
            stats,
            {
                "persons": 0,
                "organizations": 0,
                "relations": 0,
                "materials": 0,
                "categories": {},
                "relation_types": {},
                "top_connected": [],
            },
        )

    def test_search_by_name_alias_notes(self) -> None:
        db.upsert_person(self.conn, person("叶文洁", aliases=["叶教授"], notes="红岸基地"))
        db.upsert_person(self.conn, person("罗辑", notes="面壁者，叶文洁的启发对象"))
        db.upsert_person(self.conn, person("史强"))

        by_name = db.search_persons(self.conn, "叶")
        self.assertEqual([item["name"] for item in by_name], ["叶文洁", "罗辑"])
        self.assertEqual(by_name[0]["match"], "name")
        self.assertEqual(by_name[1]["match"], "notes")

        by_alias = db.search_persons(self.conn, "叶教授")
        self.assertEqual(len(by_alias), 1)
        self.assertEqual(by_alias[0]["name"], "叶文洁")
        self.assertEqual(by_alias[0]["match"], "alias")
        # 展示别名时不应把 name 本身算进去
        self.assertEqual(by_alias[0]["aliases"], ["叶教授"])

        self.assertEqual(db.search_persons(self.conn, ""), [])
        self.assertEqual(db.search_persons(self.conn, "不存在"), [])
        self.assertEqual(len(db.search_persons(self.conn, "叶", limit=1)), 1)

    def test_search_supports_ascii_case_insensitive(self) -> None:
        db.upsert_person(self.conn, person("Alice", aliases=["Ally"]))
        self.assertEqual(len(db.search_persons(self.conn, "alice")), 1)
        self.assertEqual(len(db.search_persons(self.conn, "ALLY")), 1)

    def test_shortest_path_edges_and_directions(self) -> None:
        a, _ = db.upsert_person(self.conn, person("A"))
        b, _ = db.upsert_person(self.conn, person("B"))
        c, _ = db.upsert_person(self.conn, person("C"))
        db.upsert_person(self.conn, person("孤岛"))
        db.upsert_relation(self.conn, {"source_id": a, "target_id": b, "relation": "朋友"})
        db.upsert_relation(self.conn, {"source_id": b, "target_id": c, "relation": "同事"})

        result = db.shortest_path(self.conn, "A", "C")
        self.assertIsNotNone(result)
        assert result is not None
        self.assertTrue(result["found"])
        self.assertEqual(result["length"], 2)
        self.assertEqual([step["to"] for step in result["path"]], ["A", "B", "C"])
        self.assertEqual(
            [step["relation"] for step in result["path"]], ["", "朋友", "同事"]
        )
        self.assertEqual(
            [step["direction"] for step in result["path"]], ["", "->", "->"]
        )
        self.assertEqual(
            [step["to_type"] for step in result["path"]], ["person", "person", "person"]
        )

        reverse = db.shortest_path(self.conn, "C", "A")
        assert reverse is not None
        self.assertEqual(reverse["length"], 2)
        self.assertEqual([step["direction"] for step in reverse["path"]], ["", "<-", "<-"])

        self.assertIsNone(db.shortest_path(self.conn, "A", "孤岛"))
        self.assertIsNone(db.shortest_path(self.conn, "A", "C", max_depth=1))

        same = db.shortest_path(self.conn, "A", "A")
        assert same is not None
        self.assertEqual(same["length"], 0)
        self.assertEqual(len(same["path"]), 1)

        self.assertIsNone(db.shortest_path(self.conn, "A", "不存在"))

    def test_shortest_path_sample_network(self) -> None:
        self.ingest_sample()
        result = db.shortest_path(self.conn, "叶文洁", "罗辑")
        assert result is not None
        self.assertEqual(result["length"], 1)
        self.assertEqual(result["path"][-1]["relation"], "启示")
        self.assertEqual(result["path"][-1]["direction"], "->")

    def test_shortest_path_prefers_fewer_hops(self) -> None:
        ids = {}
        for name in ["甲", "乙", "丙", "丁"]:
            ids[name], _ = db.upsert_person(self.conn, person(name))
        db.upsert_relation(self.conn, {"source_id": ids["甲"], "target_id": ids["丙"], "relation": "直达"})
        db.upsert_relation(self.conn, {"source_id": ids["甲"], "target_id": ids["乙"], "relation": "绕路1"})
        db.upsert_relation(self.conn, {"source_id": ids["乙"], "target_id": ids["丁"], "relation": "绕路2"})
        db.upsert_relation(self.conn, {"source_id": ids["丁"], "target_id": ids["丙"], "relation": "绕路3"})
        result = db.shortest_path(self.conn, "甲", "丙")
        assert result is not None
        self.assertEqual(result["length"], 1)
        self.assertEqual(result["path"][-1]["relation"], "直达")


class ExportDataTests(TempDBTestCase, IngestFixtureMixin):
    def test_v1_category_cooperation_links_stay_directed(self) -> None:
        """v1 三体库：category=合作 的 5 条人物关系仍是有向（symmetric=false）。"""
        self.ingest_sample()
        chart = export.build_chart_data(self.conn)
        cooperation = [
            link for link in chart["links"] if link["category"] == "合作"
        ]
        self.assertEqual(len(cooperation), 5)
        for link in cooperation:
            self.assertFalse(link["symmetric"], link["relation"])
        relation_texts = {link["relation"] for link in cooperation}
        self.assertEqual(relation_texts, {"保护", "邀请", "追随", "利用"})

    def test_build_chart_data_shape(self) -> None:
        self.ingest_sample()
        chart = export.build_chart_data(self.conn)
        self.assertEqual(len(chart["nodes"]), 15)
        self.assertEqual(len(chart["links"]), 24)
        # 必填字段（v2 增加 type）
        for node in chart["nodes"]:
            for key in ("id", "role_id", "type", "name", "avatar", "group", "tags"):
                self.assertIn(key, node)
            self.assertEqual(node["role_id"], node["id"])
            self.assertEqual(node["type"], "person")
        # 可选字段（Lead 裁决）
        for node in chart["nodes"]:
            for key in ("gender", "aliases", "notes"):
                self.assertIn(key, node)
        ids = [node["id"] for node in chart["nodes"]]
        self.assertEqual(ids, sorted(ids))
        for link in chart["links"]:
            for key in (
                "source",
                "target",
                "relation",
                "category",
                "color",
                "source_type",
                "target_type",
                "symmetric",
            ):
                self.assertIn(key, link)
            self.assertIn("evidence", link)
            self.assertIn("confidence", link)
            self.assertEqual(link["source_type"], "person")
            self.assertEqual(link["target_type"], "person")
            self.assertTrue(0 <= link["source"] < len(chart["nodes"]))
            self.assertTrue(0 <= link["target"] < len(chart["nodes"]))

    def test_colors_follow_category(self) -> None:
        self.ingest_sample()
        chart = export.build_chart_data(self.conn)
        for link in chart["links"]:
            self.assertEqual(
                link["color"], export.CATEGORY_COLORS[link["category"]]
            )
        by_relation = {(link["source"], link["target"]): link for link in chart["links"]}
        node_index = {node["id"]: index for index, node in enumerate(chart["nodes"])}
        ye = node_index[db.find_person(self.conn, "叶文洁")["id"]]
        yang = node_index[db.find_person(self.conn, "杨冬")["id"]]
        self.assertEqual(by_relation[(ye, yang)]["color"], "e07a5f")

    def test_explicit_color_wins_and_unknown_category_falls_back(self) -> None:
        a, _ = db.upsert_person(self.conn, person("A"))
        b, _ = db.upsert_person(self.conn, person("B"))
        db.upsert_relation(
            self.conn,
            {
                "source_id": a,
                "target_id": b,
                "relation": "自定义",
                "category": "亲属",
                "color": "123abc",
            },
        )
        db.upsert_relation(
            self.conn,
            {
                "source_id": b,
                "target_id": a,
                "relation": "未知分类",
                "category": "不存在的分类",
            },
        )
        chart = export.build_chart_data(self.conn)
        colors = {link["relation"]: link["color"] for link in chart["links"]}
        categories = {link["relation"]: link["category"] for link in chart["links"]}
        self.assertEqual(colors["自定义"], "123abc")
        self.assertEqual(categories["未知分类"], "其他")
        self.assertEqual(colors["未知分类"], "8d99ae")

    def test_write_chart_data_and_empty_database(self) -> None:
        self.ingest_sample()
        out = os.path.join(self.tmpdir, "sub", "chart.json")
        written, data = export.write_chart_data(self.conn, out)
        self.assertTrue(os.path.exists(written))
        with open(written, encoding="utf-8") as handle:
            raw = handle.read()
        self.assertIn("叶文洁", raw)  # 中文不转义
        loaded = json.loads(raw)
        self.assertEqual(len(loaded["nodes"]), 15)

        empty = db.connect(os.path.join(self.tmpdir, "empty.db"))
        self.addCleanup(empty.close)
        self.assertEqual(export.build_chart_data(empty), {"nodes": [], "links": []})

    def test_category_colors_match_contract(self) -> None:
        self.assertEqual(
            export.CATEGORY_COLORS,
            {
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
            },
        )
        self.assertEqual(
            export.SYMMETRIC_RELATIONS,
            {"合作", "产学研合作", "孵化合作", "联合", "伙伴", "战略合作"},
        )
        self.assertTrue(export.is_symmetric("合作"))
        self.assertTrue(export.is_symmetric("产学研合作"))
        self.assertFalse(export.is_symmetric("包含"))
        # category=合作 但 relation 是人物间有向关系时不对称
        self.assertFalse(export.is_symmetric("保护"))
        self.assertFalse(export.is_symmetric("邀请"))
        self.assertFalse(export.is_symmetric("追随"))
        self.assertFalse(export.is_symmetric("利用"))


if __name__ == "__main__":
    unittest.main()
