"""v0.2 实体模型测试：组织去重/别名、多态关系、E030-E035、W010-W012、导出 v2。"""

from __future__ import annotations

import unittest

from people_network import db, export, ingest

try:  # 支持 discover -s support/tests（top-level=tests）与 -t .（包模式）两种跑法
    from .support import (
        HKUST_PATH,
        TempDBTestCase,
        extraction_v2,
        org,
        person,
        rel2,
    )
except ImportError:  # pragma: no cover
    from support import (
        HKUST_PATH,
        TempDBTestCase,
        extraction_v2,
        org,
        person,
        rel2,
    )


class OrganizationUpsertTests(TempDBTestCase):
    def test_create_then_merge_organization(self) -> None:
        oid, created = db.upsert_organization(
            self.conn,
            org("香港科技大学", aliases=["港科大"], org_type="school", tags=["高校"]),
        )
        self.assertTrue(created)
        self.assertEqual(db.find_org(self.conn, "港科大")["id"], oid)

        oid2, created2 = db.upsert_organization(
            self.conn,
            org(" 香港科技大学 ", aliases=["HKUST"], tags=["香港"], org_type="company"),
        )
        self.assertFalse(created2)
        self.assertEqual(oid, oid2)
        self.assertEqual(len(db.all_organizations(self.conn)), 1)
        row = self.conn.execute(
            "SELECT * FROM organizations WHERE id = ?", (oid,)
        ).fetchone()
        self.assertEqual(row["org_type"], "school")  # 已有具体类型不覆盖
        self.assertEqual(db.parse_tags(row["tags"]), ["高校", "香港"])
        self.assertEqual(db.find_org(self.conn, "HKUST")["id"], oid)

    def test_org_type_upgraded_from_other(self) -> None:
        oid, _ = db.upsert_organization(self.conn, org("某实验室"))
        self.assertEqual(
            self.conn.execute(
                "SELECT org_type FROM organizations WHERE id=?", (oid,)
            ).fetchone()[0],
            "other",
        )
        db.upsert_organization(self.conn, org("某实验室", org_type="lab"))
        self.assertEqual(
            self.conn.execute(
                "SELECT org_type FROM organizations WHERE id=?", (oid,)
            ).fetchone()[0],
            "lab",
        )

    def test_org_alias_display_preserved(self) -> None:
        oid, _ = db.upsert_organization(
            self.conn, org("香港科技大学", aliases=["HKUST", "港科大"])
        )
        aliases = db.get_org_aliases(self.conn, oid)
        self.assertIn("HKUST", aliases)
        self.assertIn("港科大", aliases)

    def test_org_type_unknown_falls_back_to_other(self) -> None:
        oid, _ = db.upsert_organization(self.conn, org("X", org_type="university"))
        self.assertEqual(
            self.conn.execute(
                "SELECT org_type FROM organizations WHERE id=?", (oid,)
            ).fetchone()[0],
            "other",
        )

    def test_person_and_org_aliases_are_independent(self) -> None:
        pid, _ = db.upsert_person(self.conn, person("共享"))
        oid, _ = db.upsert_organization(self.conn, org("共享"))
        self.assertEqual(db.find_person(self.conn, "共享")["id"], pid)
        self.assertEqual(db.find_org(self.conn, "共享")["id"], oid)
        # 同名人物 + 组织：resolve_entity 无法判定
        self.assertIsNone(db.resolve_entity(self.conn, "共享"))
        candidates = db.find_entity_candidates(self.conn, "共享")
        self.assertEqual(
            sorted(entity_type for entity_type, _row in candidates),
            ["organization", "person"],
        )
        # 显式类型可解析
        resolved = db.resolve_entity(self.conn, "共享", "organization")
        assert resolved is not None
        self.assertEqual(resolved[0], "organization")
        self.assertEqual(int(resolved[1]["id"]), oid)


class PolymorphicRelationTests(TempDBTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.person_id, _ = db.upsert_person(self.conn, person("李泽湘"))
        self.org_id, _ = db.upsert_organization(
            self.conn, org("香港科技大学", org_type="school")
        )

    def test_relation_key_includes_entity_types(self) -> None:
        """相同数字 id、不同实体类型 → 两条独立关系。"""
        _, created_person = db.upsert_relation(
            self.conn,
            {
                "source_type": "person",
                "source_id": 1,
                "target_type": "organization",
                "target_id": 1,
                "relation": "校友",
                "category": "成员",
            },
        )
        _, created_org = db.upsert_relation(
            self.conn,
            {
                "source_type": "organization",
                "source_id": 1,
                "target_type": "organization",
                "target_id": 1,
                "relation": "合作",
                "category": "合作",
            },
        )
        self.assertTrue(created_person)
        self.assertTrue(created_org)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 2
        )

    def test_relation_dedupe_and_merge_with_types(self) -> None:
        payload = {
            "source_type": "person",
            "source_id": self.person_id,
            "target_type": "organization",
            "target_id": self.org_id,
            "relation": "校友",
            "category": "成员",
            "confidence": 0.5,
            "evidence": "证据一",
        }
        rid, created = db.upsert_relation(self.conn, payload)
        self.assertTrue(created)
        payload.update({"confidence": 0.9, "evidence": "证据二"})
        rid2, created2 = db.upsert_relation(self.conn, payload)
        self.assertFalse(created2)
        self.assertEqual(rid, rid2)
        row = self.conn.execute("SELECT * FROM relations").fetchone()
        self.assertAlmostEqual(float(row["confidence"]), 0.9)
        self.assertEqual(row["evidence"], "证据一；证据二")
        self.assertEqual(row["source_type"], "person")
        self.assertEqual(row["target_type"], "organization")

    def test_same_pair_different_direction_is_distinct(self) -> None:
        db.upsert_relation(
            self.conn,
            {
                "source_type": "person",
                "source_id": self.person_id,
                "target_type": "organization",
                "target_id": self.org_id,
                "relation": "校友",
                "category": "成员",
            },
        )
        _, created = db.upsert_relation(
            self.conn,
            {
                "source_type": "organization",
                "source_id": self.org_id,
                "target_type": "person",
                "target_id": self.person_id,
                "relation": "知名校友",
                "category": "其他",
            },
        )
        self.assertTrue(created)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 2
        )


class IngestHkustTests(TempDBTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.data = ingest.load_extraction(HKUST_PATH)

    def test_validate_has_no_errors_or_warnings(self) -> None:
        errors, warnings = ingest.validate_extraction(self.conn, self.data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_ingest_counts_and_contents(self) -> None:
        result = ingest.ingest(self.conn, self.data)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual(result["persons_created"], 8)
        self.assertEqual(result["persons_merged"], 0)
        self.assertEqual(result["organizations_created"], 7)
        self.assertEqual(result["organizations_merged"], 0)
        self.assertEqual(result["relations_created"], 26)
        self.assertEqual(result["relations_skipped"], 0)
        self.assertEqual(result["warnings"], [])
        self.assertEqual(len(db.all_persons(self.conn)), 8)
        self.assertEqual(len(db.all_organizations(self.conn)), 7)

        stats = db.get_stats(self.conn)
        self.assertEqual(stats["persons"], 8)
        self.assertEqual(stats["organizations"], 7)
        self.assertEqual(stats["relations"], 26)
        self.assertEqual(
            stats["relation_types"],
            {
                "person->organization": 13,
                "person->person": 7,
                "organization->organization": 6,
            },
        )
        top = stats["top_connected"][0]
        self.assertEqual(top["name"], "李泽湘")
        self.assertEqual(top["type"], "person")

        # 组织别名 display 保真
        org_row = db.find_org(self.conn, "港科大")
        self.assertIsNotNone(org_row)
        self.assertIn("HKUST", db.get_org_aliases(self.conn, int(org_row["id"])))

    def test_second_ingest_is_idempotent(self) -> None:
        first = ingest.ingest(self.conn, self.data)
        self.assertTrue(first["ok"])
        second = ingest.ingest(self.conn, self.data)
        self.assertTrue(second["ok"])
        self.assertEqual(second["persons_created"], 0)
        self.assertEqual(second["persons_merged"], 8)
        self.assertEqual(second["organizations_created"], 0)
        self.assertEqual(second["organizations_merged"], 7)
        self.assertEqual(second["relations_created"], 0)
        self.assertEqual(second["relations_skipped"], 26)
        self.assertEqual(
            len([w for w in second["warnings"] if w.startswith("W003:")]), 26
        )
        self.assertEqual(len(db.all_persons(self.conn)), 8)
        self.assertEqual(len(db.all_organizations(self.conn)), 7)

    def test_dry_run_does_not_write(self) -> None:
        result = ingest.ingest(self.conn, self.data, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["persons_created"], 8)
        self.assertEqual(result["organizations_created"], 7)
        self.assertEqual(len(db.all_persons(self.conn)), 0)
        self.assertEqual(len(db.all_organizations(self.conn)), 0)


class ValidationErrorCodeTests(TempDBTestCase):
    def errors_of(self, data: dict, *, fuzzy: bool = False) -> list[str]:
        errors, _ = ingest.validate_extraction(self.conn, data, fuzzy=fuzzy)
        return errors

    def warnings_of(self, data: dict) -> list[str]:
        _, warnings = ingest.validate_extraction(self.conn, data)
        return warnings

    def assert_has_code(self, values: list[str], code: str) -> None:
        self.assertTrue(
            any(value.startswith(code + ":") for value in values),
            f"缺少 {code}，实际={values}",
        )

    def test_e030_organizations_not_array(self) -> None:
        data = {"version": 2, "persons": [person("甲")], "organizations": {"a": 1}}
        self.assert_has_code(self.errors_of(data), "E030")

    def test_e031_organization_name(self) -> None:
        data = extraction_v2([], [org("  ")], [])
        self.assert_has_code(self.errors_of(data), "E031")
        data = extraction_v2([], [org("组" * 101)], [])
        self.assert_has_code(self.errors_of(data), "E031")
        data = extraction_v2([], ["不是对象"], [])
        self.assert_has_code(self.errors_of(data), "E031")

    def test_e032_organization_aliases(self) -> None:
        data = extraction_v2([], [org("A", aliases="别名")], [])
        self.assert_has_code(self.errors_of(data), "E032")
        data = extraction_v2([], [org("A", aliases=[1])], [])
        self.assert_has_code(self.errors_of(data), "E032")

    def test_e033_ambiguous_person_and_org_same_name(self) -> None:
        data = extraction_v2(
            [person("同名"), person("乙")],
            [org("同名")],
            [rel2("同名", "乙", "朋友", category="朋友")],
        )
        errors = self.errors_of(data)
        self.assert_has_code(errors, "E033")
        self.assertTrue(any("同名" in error for error in errors))

    def test_e033_explicit_type_conflicts_with_actual_entity(self) -> None:
        data = extraction_v2(
            [person("李泽湘")],
            [org("香港科技大学")],
            [
                rel2(
                    "香港科技大学",
                    "李泽湘",
                    "校长",
                    source_type="person",
                    target_type="person",
                    category="领导",
                )
            ],
        )
        self.assert_has_code(self.errors_of(data), "E033")

    def test_e033_invalid_explicit_type(self) -> None:
        data = extraction_v2(
            [person("甲"), person("乙")],
            [],
            [
                rel2(
                    "甲",
                    "乙",
                    "朋友",
                    source_type="human",
                    target_type="person",
                    category="朋友",
                )
            ],
        )
        self.assert_has_code(self.errors_of(data), "E033")

    def test_e034_containment_cycle(self) -> None:
        data = extraction_v2(
            [],
            [org("A", org_type="department"), org("B", org_type="department")],
            [
                rel2(
                    "A",
                    "B",
                    "包含",
                    source_type="organization",
                    target_type="organization",
                    category="包含",
                ),
                rel2(
                    "B",
                    "A",
                    "包含",
                    source_type="organization",
                    target_type="organization",
                    category="包含",
                ),
            ],
        )
        errors = self.errors_of(data)
        self.assert_has_code(errors, "E034")
        result = ingest.ingest(self.conn, data)
        self.assertFalse(result["ok"])
        self.assertEqual(len(db.all_organizations(self.conn)), 0)

    def test_e034_cycle_across_batches(self) -> None:
        """库中已有 A 包含 B，再入库 B 包含 A 也成环。"""
        first = extraction_v2(
            [],
            [org("A", org_type="department"), org("B", org_type="department")],
            [
                rel2(
                    "A",
                    "B",
                    "包含",
                    source_type="organization",
                    target_type="organization",
                    category="包含",
                )
            ],
        )
        self.assertTrue(ingest.ingest(self.conn, first)["ok"])
        second = extraction_v2(
            [],
            [],
            [
                rel2(
                    "B",
                    "A",
                    "包含",
                    source_type="organization",
                    target_type="organization",
                    category="包含",
                )
            ],
        )
        self.assert_has_code(self.errors_of(second), "E034")

    def test_e035_self_loop(self) -> None:
        data = extraction_v2(
            [person("甲")],
            [],
            [rel2("甲", "甲", "朋友", category="朋友")],
        )
        self.assert_has_code(self.errors_of(data), "E035")
        result = ingest.ingest(self.conn, data)
        self.assertFalse(result["ok"])
        self.assertEqual(len(db.all_persons(self.conn)), 0)

    def test_e035_org_self_loop(self) -> None:
        data = extraction_v2(
            [],
            [org("A", org_type="department")],
            [
                rel2(
                    "A",
                    "A",
                    "包含",
                    source_type="organization",
                    target_type="organization",
                    category="包含",
                )
            ],
        )
        self.assert_has_code(self.errors_of(data), "E035")

    def test_w010_unknown_org_type(self) -> None:
        data = extraction_v2([], [org("某机构", org_type="university")], [])
        warnings = self.warnings_of(data)
        self.assertTrue(any(w.startswith("W010:") for w in warnings))
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        row = db.find_org(self.conn, "某机构")
        self.assertEqual(row["org_type"], "other")

    def test_w011_symmetric_reverse_in_batch_skipped(self) -> None:
        data = extraction_v2(
            [],
            [org("A", org_type="company"), org("B", org_type="school")],
            [
                rel2(
                    "A",
                    "B",
                    "产学研合作",
                    source_type="organization",
                    target_type="organization",
                    category="合作",
                    confidence=0.8,
                ),
                rel2(
                    "B",
                    "A",
                    "产学研合作",
                    source_type="organization",
                    target_type="organization",
                    category="合作",
                    confidence=0.7,
                ),
            ],
        )
        warnings = self.warnings_of(data)
        self.assertTrue(any(w.startswith("W011:") for w in warnings))
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["relations_created"], 1)
        self.assertEqual(result["relations_skipped"], 1)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 1
        )

    def test_w011_symmetric_reverse_against_database(self) -> None:
        first = extraction_v2(
            [],
            [org("A", org_type="company"), org("B", org_type="school")],
            [
                rel2(
                    "A",
                    "B",
                    "合作",
                    source_type="organization",
                    target_type="organization",
                    category="合作",
                )
            ],
        )
        self.assertTrue(ingest.ingest(self.conn, first)["ok"])
        second = extraction_v2(
            [],
            [org("A", org_type="company"), org("B", org_type="school")],
            [
                rel2(
                    "B",
                    "A",
                    "合作",
                    source_type="organization",
                    target_type="organization",
                    category="合作",
                )
            ],
        )
        warnings = self.warnings_of(second)
        self.assertTrue(any(w.startswith("W011:") for w in warnings))
        result = ingest.ingest(self.conn, second)
        self.assertTrue(result["ok"])
        self.assertEqual(result["relations_created"], 0)
        self.assertEqual(result["relations_skipped"], 1)

    def test_w011_only_applies_to_symmetric_relation_texts(self) -> None:
        """category=合作 的人物有向关系不触发 W011，反向两条都保留。"""
        data = extraction_v2(
            [person("甲"), person("乙")],
            [],
            [
                rel2("甲", "乙", "保护", category="合作", confidence=0.8),
                rel2("乙", "甲", "保护", category="合作", confidence=0.7),
            ],
        )
        self.assertEqual(self.errors_of(data), [])
        warnings = self.warnings_of(data)
        self.assertFalse(any(w.startswith("W011:") for w in warnings))
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["relations_created"], 2)
        self.assertEqual(result["relations_skipped"], 0)

    def test_w012_direction_mismatch_skipped(self) -> None:
        data = extraction_v2(
            [person("甲"), person("乙")],
            [],
            [rel2("甲", "乙", "包含", category="包含")],
        )
        warnings = self.warnings_of(data)
        self.assertTrue(any(w.startswith("W012:") for w in warnings))
        result = ingest.ingest(self.conn, data)
        self.assertTrue(result["ok"])
        self.assertEqual(result["relations_created"], 0)
        self.assertEqual(result["relations_skipped"], 1)

    def test_w012_contains_between_orgs_ok(self) -> None:
        data = extraction_v2(
            [],
            [org("A", org_type="department"), org("B", org_type="department")],
            [
                rel2(
                    "A",
                    "B",
                    "包含",
                    source_type="organization",
                    target_type="organization",
                    category="包含",
                )
            ],
        )
        self.assertEqual(self.errors_of(data), [])
        self.assertEqual(self.warnings_of(data), [])


class ExportV2Tests(TempDBTestCase):
    def setUp(self) -> None:
        super().setUp()
        ingest.ingest(self.conn, ingest.load_extraction(HKUST_PATH))

    def test_nodes_and_links_shape(self) -> None:
        chart = export.build_chart_data(self.conn)
        self.assertEqual(len(chart["nodes"]), 15)
        self.assertEqual(len(chart["links"]), 26)
        person_nodes = [node for node in chart["nodes"] if node["type"] == "person"]
        org_nodes = [
            node for node in chart["nodes"] if node["type"] == "organization"
        ]
        self.assertEqual(len(person_nodes), 8)
        self.assertEqual(len(org_nodes), 7)
        for node in chart["nodes"]:
            for key in ("id", "role_id", "type", "name", "avatar", "group"):
                self.assertIn(key, node)
        for node in org_nodes:
            self.assertIn("org_type", node)
            self.assertIn(node["org_type"], db.ORG_TYPES)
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
            self.assertIn(link["source_type"], db.ENTITY_TYPES)
            self.assertIn(link["target_type"], db.ENTITY_TYPES)
            self.assertTrue(0 <= link["source"] < len(chart["nodes"]))
            self.assertTrue(0 <= link["target"] < len(chart["nodes"]))
        # nodes 下标与类型一致
        for link in chart["links"]:
            self.assertEqual(
                chart["nodes"][link["source"]]["type"], link["source_type"]
            )
            self.assertEqual(
                chart["nodes"][link["target"]]["type"], link["target_type"]
            )

    def test_v02_colors_and_symmetric_flag(self) -> None:
        chart = export.build_chart_data(self.conn)
        by_category: dict[str, str] = {}
        for link in chart["links"]:
            by_category[link["category"]] = link["color"]
        self.assertEqual(by_category["包含"], "e9c46a")
        self.assertEqual(by_category["成员"], "0b7285")
        self.assertEqual(by_category["领导"], "f4a261")
        self.assertEqual(by_category["资助"], "5c6b73")
        # symmetric 由 relation 文本判定（data-model.md §9）
        for link in chart["links"]:
            self.assertEqual(
                link["symmetric"],
                link["relation"] in export.SYMMETRIC_RELATIONS,
                link["relation"],
            )
        symmetric_texts = {
            link["relation"] for link in chart["links"] if link["symmetric"]
        }
        self.assertEqual(symmetric_texts, {"产学研合作", "孵化合作"})
        mutual = [
            link for link in chart["links"] if link["relation"] == "共同创办人"
        ]
        self.assertTrue(mutual)
        for link in mutual:
            self.assertFalse(link["symmetric"])

    def test_org_aliases_display_in_nodes(self) -> None:
        chart = export.build_chart_data(self.conn)
        hkust = next(
            node for node in chart["nodes"] if node["name"] == "香港科技大学"
        )
        self.assertIn("HKUST", hkust["aliases"])
        self.assertIn("港科大", hkust["aliases"])
        self.assertNotIn("香港科技大学", hkust["aliases"])


if __name__ == "__main__":
    unittest.main()
