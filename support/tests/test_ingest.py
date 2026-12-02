"""ingest.py 单元测试：读取、校验错误码、dry-run、幂等与去重计数。"""

from __future__ import annotations

import json
import os
import unittest

from people_network import db, ingest

try:  # 支持 discover -s tests（top-level=tests）与 -t .（包模式）两种跑法
    from .support import EXAMPLE_PATH, TempDBTestCase, extraction, person, rel
except ImportError:  # pragma: no cover
    from support import EXAMPLE_PATH, TempDBTestCase, extraction, person, rel


class LoadExtractionTests(TempDBTestCase):
    def test_loads_example_file(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["persons"]), 15)
        self.assertEqual(len(data["relations"]), 24)

    def test_loads_relative_path_against_project_root(self) -> None:
        data = ingest.load_extraction("support/examples/three_body_network.json")
        self.assertEqual(len(data["persons"]), 15)

    def test_missing_file_raises_extraction_error(self) -> None:
        with self.assertRaises(ingest.ExtractionError):
            ingest.load_extraction(os.path.join(self.tmpdir, "nope.json"))

    def test_invalid_json_raises_extraction_error(self) -> None:
        path = os.path.join(self.tmpdir, "bad.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{not json")
        with self.assertRaises(ingest.ExtractionError):
            ingest.load_extraction(path)

    def test_non_object_json_raises_extraction_error(self) -> None:
        path = os.path.join(self.tmpdir, "list.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("[1, 2, 3]")
        with self.assertRaises(ingest.ExtractionError):
            ingest.load_extraction(path)


class ValidateErrorCodeTests(TempDBTestCase):
    def errors_of(self, data: dict, *, fuzzy: bool = False) -> list[str]:
        errors, _ = ingest.validate_extraction(self.conn, data, fuzzy=fuzzy)
        return errors

    def warnings_of(self, data: dict, *, fuzzy: bool = False) -> list[str]:
        _, warnings = ingest.validate_extraction(self.conn, data, fuzzy=fuzzy)
        return warnings

    def assert_has_code(self, errors: list[str], code: str) -> None:
        self.assertTrue(
            any(error.startswith(code + ":") for error in errors),
            f"缺少 {code}，实际 errors={errors}",
        )

    def test_valid_example_has_no_errors_or_warnings(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        errors, warnings = ingest.validate_extraction(self.conn, data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_e001_version(self) -> None:
        data = extraction([person("甲")], [])
        data["version"] = 3
        self.assert_has_code(self.errors_of(data), "E001")
        data["version"] = "1"
        self.assert_has_code(self.errors_of(data), "E001")
        # v2 是合法版本
        data["version"] = 2
        self.assertNotIn("E001", " ".join(self.errors_of(data)))

    def test_e010_persons(self) -> None:
        self.assert_has_code(self.errors_of({"version": 1, "persons": []}), "E010")
        self.assert_has_code(self.errors_of({"version": 1}), "E010")
        self.assert_has_code(
            self.errors_of({"version": 1, "persons": "甲"}), "E010"
        )

    def test_e011_name(self) -> None:
        self.assert_has_code(
            self.errors_of(extraction([{"name": "   "}], [])), "E011"
        )
        self.assert_has_code(
            self.errors_of(extraction([{"name": "名" * 101}], [])), "E011"
        )
        self.assert_has_code(
            self.errors_of(extraction(["不是对象"], [])), "E011"
        )

    def test_e012_aliases(self) -> None:
        self.assert_has_code(
            self.errors_of(extraction([person("甲", aliases="乙")], [])), "E012"
        )
        self.assert_has_code(
            self.errors_of(extraction([person("甲", aliases=[1, 2])], [])), "E012"
        )
        self.assert_has_code(
            self.errors_of(
                extraction([person("甲", aliases=["别" * 101])], [])
            ),
            "E012",
        )

    def test_e020_relations(self) -> None:
        data = {"version": 1, "persons": [person("甲")], "relations": {"a": 1}}
        self.assert_has_code(self.errors_of(data), "E020")

    def test_e021_source_target(self) -> None:
        data = extraction([person("甲")], [rel("", "甲", "朋友")])
        self.assert_has_code(self.errors_of(data), "E021")
        data = extraction([person("甲")], [rel("甲", "  ", "朋友")])
        self.assert_has_code(self.errors_of(data), "E021")
        data = extraction([person("甲")], ["不是对象"])
        self.assert_has_code(self.errors_of(data), "E021")

    def test_e022_unknown_person(self) -> None:
        data = extraction([person("甲")], [rel("甲", "不存在的人", "朋友")])
        errors = self.errors_of(data)
        self.assert_has_code(errors, "E022")
        self.assertTrue(any("不存在的人" in error for error in errors))

    def test_e022_resolves_from_database(self) -> None:
        db.upsert_person(self.conn, person("叶文洁"))
        data = extraction([person("罗辑")], [rel("叶文洁", "罗辑", "启示")])
        self.assertEqual(self.errors_of(data), [])

    def test_e023_relation_text(self) -> None:
        data = extraction([person("甲"), person("乙")], [rel("甲", "乙", " ")])
        self.assert_has_code(self.errors_of(data), "E023")
        data = extraction([person("甲"), person("乙")], [rel("甲", "乙", "关" * 51)])
        self.assert_has_code(self.errors_of(data), "E023")

    def test_e024_confidence(self) -> None:
        for value in (0, 1.5, -0.1, "high", None):
            data = extraction(
                [person("甲"), person("乙")], [rel("甲", "乙", "朋友", confidence=value)]
            )
            self.assert_has_code(self.errors_of(data), "E024")
        data = extraction(
            [person("甲"), person("乙")], [rel("甲", "乙", "朋友", confidence=1)]
        )
        self.assertEqual(self.errors_of(data), [])

    def test_multiple_errors_are_all_reported(self) -> None:
        data = {
            "version": 3,
            "persons": [{"name": ""}],
            "relations": [{"source": "", "target": "", "relation": "", "confidence": 0}],
        }
        errors = self.errors_of(data)
        for code in ("E001", "E011", "E021", "E023", "E024"):
            self.assert_has_code(errors, code)

    def test_w001_missing_content(self) -> None:
        data = {"version": 1, "persons": [person("甲")]}
        warnings = self.warnings_of(data)
        self.assertTrue(any(warning.startswith("W001:") for warning in warnings))
        data_no_content = extraction([person("甲")], [], content="")
        warnings = self.warnings_of(data_no_content)
        self.assertTrue(any(warning.startswith("W001:") for warning in warnings))

    def test_w004_unknown_category(self) -> None:
        data = extraction(
            [person("甲"), person("乙")], [rel("甲", "乙", "朋友", category="玄学")]
        )
        warnings = self.warnings_of(data)
        self.assertTrue(any(warning.startswith("W004:") for warning in warnings))

    def test_w005_invalid_gender(self) -> None:
        data = extraction([person("甲", gender="未知")], [])
        warnings = self.warnings_of(data)
        self.assertTrue(any(warning.startswith("W005:") for warning in warnings))
        self.assertEqual(
            self.warnings_of(extraction([person("甲", gender="其他")], [])), []
        )

    def test_w006_fuzzy(self) -> None:
        db.upsert_person(self.conn, person("托马斯·维德"))
        data = extraction([person("托马斯维德")], [])
        self.assertEqual(
            [w for w in self.warnings_of(data, fuzzy=False) if w.startswith("W006")],
            [],
        )
        warnings = self.warnings_of(data, fuzzy=True)
        self.assertTrue(any(warning.startswith("W006:") for warning in warnings))

    def test_w006_fuzzy_within_batch(self) -> None:
        data = extraction([person("托马斯·维德"), person("托马斯维德")], [])
        warnings = self.warnings_of(data, fuzzy=True)
        self.assertTrue(any(warning.startswith("W006:") for warning in warnings))

    def test_validate_does_not_write(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        ingest.validate_extraction(self.conn, data)
        self.assertEqual(len(db.all_persons(self.conn)), 0)
        self.assertEqual(db.fetch_materials(self.conn), [])


class IngestCountTests(TempDBTestCase):
    def test_first_ingest_counts(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["warnings"], [])
        self.assertFalse(result["dry_run"])
        self.assertEqual(result["persons_created"], 15)
        self.assertEqual(result["persons_merged"], 0)
        self.assertEqual(result["relations_created"], 24)
        self.assertEqual(result["relations_skipped"], 0)
        self.assertIsInstance(result["material_id"], int)
        self.assertEqual(len(db.all_persons(self.conn)), 15)

    def test_second_ingest_is_idempotent(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        ingest.ingest(self.conn, data)
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["persons_created"], 0)
        self.assertEqual(result["persons_merged"], 15)
        self.assertEqual(result["relations_created"], 0)
        self.assertEqual(result["relations_skipped"], 24)
        self.assertEqual(len(db.all_persons(self.conn)), 15)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 24
        )
        w003 = [w for w in result["warnings"] if w.startswith("W003:")]
        self.assertEqual(len(w003), 24)
        self.assertIn("W003: 关系已存在，跳过 叶文洁->杨冬 母亲", w003)

    def test_duplicate_persons_within_batch_are_merged(self) -> None:
        data = extraction(
            [person("叶文洁", aliases=["叶教授"]), person(" 叶文洁 ", notes="补充")],
            [],
        )
        result = ingest.ingest(self.conn, data)
        self.assertEqual(result["persons_created"], 1)
        self.assertEqual(result["persons_merged"], 1)
        self.assertEqual(len(db.all_persons(self.conn)), 1)
        row = db.find_person(self.conn, "叶文洁")
        self.assertEqual(row["notes"], "补充")

    def test_duplicate_relations_within_batch_are_skipped(self) -> None:
        data = extraction(
            [person("甲"), person("乙")],
            [
                rel("甲", "乙", "朋友", confidence=0.6, evidence="证据一"),
                rel("甲", "乙", "朋友", confidence=0.9, evidence="证据二"),
            ],
        )
        result = ingest.ingest(self.conn, data)
        self.assertEqual(result["relations_created"], 1)
        self.assertEqual(result["relations_skipped"], 1)
        self.assertTrue(any(w.startswith("W003:") for w in result["warnings"]))
        row = self.conn.execute("SELECT * FROM relations").fetchone()
        self.assertAlmostEqual(row["confidence"], 0.9)
        self.assertEqual(row["evidence"], "证据一；证据二")

    def test_known_category_and_color_stored(self) -> None:
        data = extraction(
            [person("甲"), person("乙")],
            [rel("甲", "乙", "同事", category="同事", color="#AABBCC", evidence="原文")],
        )
        ingest.ingest(self.conn, data)
        row = self.conn.execute("SELECT * FROM relations").fetchone()
        self.assertEqual(row["category"], "同事")
        self.assertEqual(row["color"], "aabbcc")
        self.assertEqual(row["evidence"], "原文")

    def test_unknown_category_stored_as_other(self) -> None:
        data = extraction(
            [person("甲"), person("乙")], [rel("甲", "乙", "玄学", category="玄学")]
        )
        result = ingest.ingest(self.conn, data)
        self.assertTrue(any(w.startswith("W004:") for w in result["warnings"]))
        row = self.conn.execute("SELECT category FROM relations").fetchone()
        self.assertEqual(row["category"], "其他")

    def test_material_is_archived(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        result = ingest.ingest(self.conn, data)
        materials = db.fetch_materials(self.conn)
        self.assertEqual(len(materials), 1)
        self.assertEqual(int(materials[0]["id"]), result["material_id"])
        self.assertEqual(materials[0]["title"], "三体人物关系演示数据")
        self.assertIn("叶文洁", materials[0]["content"])

    def test_evidence_is_truncated(self) -> None:
        data = extraction(
            [person("甲"), person("乙")], [rel("甲", "乙", "朋友", evidence="证" * 800)]
        )
        ingest.ingest(self.conn, data)
        row = self.conn.execute("SELECT evidence FROM relations").fetchone()
        self.assertEqual(len(row["evidence"]), 500)

    def test_alias_conflict_warns_w002_and_keeps_owner(self) -> None:
        first, _ = db.upsert_person(self.conn, person("甲"))
        second, _ = db.upsert_person(self.conn, person("乙", aliases=["共享"]))
        data = extraction([person("甲", aliases=["共享"])], [])
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        self.assertTrue(any(w.startswith("W002:") for w in result["warnings"]))
        self.assertEqual(db.find_alias_owner(self.conn, "共享"), second)
        self.assertEqual(db.find_alias_owner(self.conn, "甲"), first)

    def test_ingest_with_errors_does_not_write(self) -> None:
        data = extraction(
            [person("甲")], [rel("甲", "不存在的人", "朋友")]
        )
        result = ingest.ingest(self.conn, data)
        self.assertFalse(result["ok"])
        self.assertTrue(any(e.startswith("E022:") for e in result["errors"]))
        self.assertEqual(result["persons_created"], 0)
        self.assertEqual(len(db.all_persons(self.conn)), 0)

    def test_ingest_creates_schema_when_missing(self) -> None:
        conn = db.connect(os.path.join(self.tmpdir, "no_init.db"))
        self.addCleanup(conn.close)
        result = ingest.ingest(conn, extraction([person("甲")], []))
        self.assertTrue(result["ok"])
        self.assertEqual(len(db.all_persons(conn)), 1)


class DryRunTests(TempDBTestCase):
    def test_dry_run_reports_but_does_not_write(self) -> None:
        data = ingest.load_extraction(EXAMPLE_PATH)
        result = ingest.ingest(self.conn, data, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["persons_created"], 15)
        self.assertEqual(result["relations_created"], 24)
        self.assertEqual(len(db.all_persons(self.conn)), 0)
        self.assertEqual(db.fetch_materials(self.conn), [])
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 0
        )

    def test_dry_run_on_populated_db_keeps_state(self) -> None:
        ingest.ingest(self.conn, ingest.load_extraction(EXAMPLE_PATH))
        new_data = extraction(
            [person("新人")], [rel("新人", "叶文洁", "认识", category="朋友")]
        )
        result = ingest.ingest(self.conn, new_data, dry_run=True)
        self.assertEqual(result["persons_created"], 1)
        self.assertEqual(result["relations_created"], 1)
        self.assertEqual(len(db.all_persons(self.conn)), 15)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 24
        )
        self.assertIsNone(db.find_person(self.conn, "新人"))

    def test_dry_run_on_uninitialised_db_does_not_create_tables(self) -> None:
        path = os.path.join(self.tmpdir, "dry_uninit.db")
        conn = db.connect(path)
        self.addCleanup(conn.close)
        result = ingest.ingest(conn, extraction([person("甲")], []), dry_run=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["persons_created"], 1)
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        self.assertEqual(tables, set())


if __name__ == "__main__":
    unittest.main()
