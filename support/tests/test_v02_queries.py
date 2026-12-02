"""v0.2 查询与 CLI 测试：组织查询、跨实体路径、stats/search/export 与新增命令。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import unittest

from people_network import cli, db, ingest

try:  # 支持 discover -s support/tests（top-level=tests）与 -t .（包模式）两种跑法
    from .support import HKUST_PATH, TempDBTestCase, extraction_v2, org, person, rel2
except ImportError:  # pragma: no cover
    from support import HKUST_PATH, TempDBTestCase, extraction_v2, org, person, rel2


def run_cli(argv: list[str]) -> tuple[int, dict]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(argv)
    text = buffer.getvalue()
    if not text.strip():
        return code, {}
    return code, json.loads(text)


class HkustQueryFixture(TempDBTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.data = ingest.load_extraction(HKUST_PATH)
        result = ingest.ingest(self.conn, self.data)
        self.assertTrue(result["ok"], result["errors"])


class OrgQueryTests(HkustQueryFixture):
    def test_list_organizations(self) -> None:
        organizations = db.list_organizations(self.conn)
        self.assertEqual(len(organizations), 7)
        for item in organizations:
            for key in ("id", "name", "org_type", "tags", "notes", "member_count", "child_count"):
                self.assertIn(key, item)
            self.assertNotIn(item["name"], item["aliases"])
        school = db.list_organizations(self.conn, org_type="school")
        self.assertEqual([item["name"] for item in school], ["香港科技大学"])
        self.assertEqual(db.list_organizations(self.conn, org_type="team"), [])

    def test_org_members_direct(self) -> None:
        result = db.org_members(self.conn, "香港科技大学")
        assert result is not None
        self.assertEqual(result["org"]["name"], "香港科技大学")
        self.assertEqual(result["org"]["org_type"], "school")
        self.assertEqual([member["person"] for member in result["members"]], ["汪滔"])
        self.assertEqual(
            [item["name"] for item in result["sub_orgs"]], ["香港科技大学工学院"]
        )
        member = result["members"][0]
        for key in ("person", "relation", "category", "confidence"):
            self.assertIn(key, member)

    def test_org_members_include_sub(self) -> None:
        result = db.org_members(self.conn, "港科大", include_sub=True)
        assert result is not None
        names = {member["person"] for member in result["members"]}
        self.assertEqual(names, {"汪滔", "李泽湘", "高秉强"})
        self.assertEqual(len(result["sub_orgs"]), 3)

    def test_org_members_unknown_org(self) -> None:
        self.assertIsNone(db.org_members(self.conn, "不存在的组织"))

    def test_org_tree_four_levels(self) -> None:
        tree = db.org_tree(self.conn, "香港科技大学")
        assert tree is not None
        self.assertEqual(tree["name"], "香港科技大学")
        self.assertEqual(tree["org_type"], "school")
        level2 = tree["children"][0]
        self.assertEqual(level2["name"], "香港科技大学工学院")
        level3 = level2["children"][0]
        self.assertEqual(level3["name"], "电子及计算机工程学系")
        level4 = level3["children"][0]
        self.assertEqual(level4["name"], "自动化技术研究中心")
        self.assertEqual(level4["children"], [])

    def test_org_tree_max_depth(self) -> None:
        tree = db.org_tree(self.conn, "香港科技大学", max_depth=1)
        assert tree is not None
        self.assertEqual(len(tree["children"]), 1)
        self.assertEqual(tree["children"][0]["children"], [])

    def test_org_tree_unknown(self) -> None:
        self.assertIsNone(db.org_tree(self.conn, "不存在的组织"))
        self.assertIsNone(db.org_tree(self.conn, "李泽湘"))  # 人物不是组织

    def test_person_orgs(self) -> None:
        result = db.person_orgs(self.conn, "李泽湘")
        assert result is not None
        self.assertEqual(result["person"]["name"], "李泽湘")
        self.assertEqual(
            [item["org"] for item in result["memberships"]],
            ["电子及计算机工程学系"],
        )
        self.assertEqual(
            {item["org"] for item in result["leads"]},
            {"自动化技术研究中心", "松山湖机器人产业基地"},
        )
        self.assertNotIn("李泽湘", result["person"]["aliases"])
        self.assertIn("李教授", result["person"]["aliases"])

    def test_person_orgs_unknown(self) -> None:
        self.assertIsNone(db.person_orgs(self.conn, "不存在的人"))

    def test_search_entities_filter(self) -> None:
        all_results = db.search_entities(self.conn, "港")
        self.assertTrue(all_results)
        self.assertTrue(any(item["type"] == "organization" for item in all_results))
        organizations = db.search_entities(
            self.conn, "港", entity_type="organization"
        )
        self.assertTrue(organizations)
        self.assertTrue(all(item["type"] == "organization" for item in organizations))
        persons = db.search_entities(self.conn, "李", entity_type="person")
        self.assertTrue(all(item["type"] == "person" for item in persons))
        # 组织搜索 "Frank"（汪滔的别名）不应命中组织
        self.assertEqual(
            db.search_entities(self.conn, "Frank", entity_type="organization"), []
        )
        # 组织别名展示原始大小写
        by_alias = db.search_entities(
            self.conn, "HKUST", entity_type="organization"
        )
        self.assertEqual(len(by_alias), 1)
        self.assertIn("HKUST", by_alias[0]["aliases"])

    def test_cross_entity_shortest_path(self) -> None:
        result = db.shortest_path(self.conn, "汪滔", "叶玉如")
        assert result is not None
        self.assertEqual(result["length"], 2)
        steps = result["path"]
        self.assertEqual(
            [(step["to"], step["to_type"]) for step in steps],
            [("汪滔", "person"), ("香港科技大学", "organization"), ("叶玉如", "person")],
        )
        self.assertEqual(
            [step["direction"] for step in steps], ["", "->", "<-"]
        )

    def test_shortest_path_person_to_org(self) -> None:
        result = db.shortest_path(self.conn, "李泽湘", "大疆创新")
        assert result is not None
        self.assertEqual(result["length"], 1)
        step = result["path"][-1]
        self.assertEqual(step["from_type"], "person")
        self.assertEqual(step["to_type"], "organization")
        self.assertEqual(step["relation"], "早期投资")
        self.assertEqual(step["direction"], "->")

    def test_shortest_path_org_hierarchy(self) -> None:
        result = db.shortest_path(self.conn, "香港科技大学", "自动化技术研究中心")
        assert result is not None
        self.assertEqual(result["length"], 3)
        self.assertEqual(
            [step["to_type"] for step in result["path"]],
            ["organization", "organization", "organization", "organization"],
        )


class CliV02CommandTests(HkustQueryFixture):
    def test_stats(self) -> None:
        code, payload = run_cli(["stats", "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertEqual(payload["persons"], 8)
        self.assertEqual(payload["organizations"], 7)
        self.assertEqual(payload["relations"], 26)
        self.assertEqual(payload["relation_types"]["person->organization"], 13)
        self.assertIn("type", payload["top_connected"][0])

    def test_orgs(self) -> None:
        code, payload = run_cli(["orgs", "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertEqual(len(payload["organizations"]), 7)
        code, payload = run_cli(["orgs", "--type", "school", "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertEqual(len(payload["organizations"]), 1)
        code, payload = run_cli(["orgs", "--type", "not-a-type", "--db", self.db_path])
        self.assertEqual(code, 2)  # 非法 org_type 属参数错误

    def test_members(self) -> None:
        code, payload = run_cli(
            ["members", "--org", "香港科技大学", "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(payload["members"]), 1)
        code, payload = run_cli(
            [
                "members",
                "--org",
                "香港科技大学",
                "--include-sub",
                "--db",
                self.db_path,
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(payload["members"]), 3)
        self.assertEqual(len(payload["sub_orgs"]), 3)

    def test_members_unknown_org(self) -> None:
        code, payload = run_cli(
            ["members", "--org", "不存在", "--db", self.db_path]
        )
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("E022" in error for error in payload["errors"]))

    def test_org_tree(self) -> None:
        code, payload = run_cli(
            ["org-tree", "--root", "香港科技大学", "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["root"], "香港科技大学")
        self.assertEqual(payload["tree"]["children"][0]["name"], "香港科技大学工学院")

    def test_person_orgs(self) -> None:
        code, payload = run_cli(
            ["person-orgs", "--person", "李泽湘", "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["person"]["name"], "李泽湘")
        self.assertEqual(len(payload["leads"]), 2)

    def test_search_type(self) -> None:
        code, payload = run_cli(
            ["search", "--query", "港", "--type", "organization", "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["type"], "organization")
        self.assertTrue(payload["results"])
        self.assertTrue(
            all(item["type"] == "organization" for item in payload["results"])
        )

    def test_path_cross_entity(self) -> None:
        code, payload = run_cli(
            ["path", "--from", "汪滔", "--to", "叶玉如", "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["found"])
        self.assertEqual(payload["length"], 2)
        self.assertIn("to_type", payload["path"][-1])

    def test_path_ambiguous_entity(self) -> None:
        conn = db.connect(os.path.join(self.tmpdir, "ambig.db"))
        self.addCleanup(conn.close)
        db.init_db(conn)
        db.upsert_person(conn, person("同名"))
        db.upsert_organization(conn, org("同名"))
        code, payload = run_cli(
            ["path", "--from", "同名", "--to", "同名", "--db", os.path.join(self.tmpdir, "ambig.db")]
        )
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("E033" in error for error in payload["errors"]))


class CliV02PipelineTests(TempDBTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.conn.close()
        self.db_path = os.path.join(self.tmpdir, "v2cli.db")

    def test_full_v2_pipeline(self) -> None:
        code, payload = run_cli(["init", "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertEqual(payload["schema_version"], 2)
        self.assertTrue(payload["created"])

        code, payload = run_cli(
            ["validate", "--input", str(HKUST_PATH), "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            payload["counts"], {"persons": 8, "organizations": 7, "relations": 26}
        )

        code, payload = run_cli(
            ["ingest", "--input", str(HKUST_PATH), "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["schema_version"], 2)
        self.assertEqual(payload["persons_created"], 8)
        self.assertEqual(payload["organizations_created"], 7)
        self.assertEqual(payload["relations_created"], 26)

        out_path = os.path.join(self.tmpdir, "export_v2.json")
        code, payload = run_cli(
            ["export", "--out", out_path, "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["nodes"], 15)
        self.assertEqual(payload["links"], 26)
        with open(out_path, encoding="utf-8") as handle:
            chart = json.load(handle)
        self.assertEqual(chart["nodes"][0]["type"], "person")
        self.assertEqual(chart["nodes"][8]["type"], "organization")

    def test_ingest_bad_v2_input_exit_2(self) -> None:
        bad = extraction_v2(
            [person("甲")],
            [org("乙", org_type="company")],
            [rel2("甲", "甲", "朋友", category="朋友")],
            content="x",
        )
        path = os.path.join(self.tmpdir, "bad_v2.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(bad, handle, ensure_ascii=False)
        code, payload = run_cli(["ingest", "--input", path, "--db", self.db_path])
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(any(error.startswith("E035:") for error in payload["errors"]))


if __name__ == "__main__":
    unittest.main()
