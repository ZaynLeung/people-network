"""cli.py 端到端测试：退出码、单对象 JSON 输出、UTF-8、各子命令。"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest

from people_network import cli, db

try:  # 支持 discover -s tests（top-level=tests）与 -t .（包模式）两种跑法
    from .support import EXAMPLE_PATH, TempDBTestCase
except ImportError:  # pragma: no cover
    from support import EXAMPLE_PATH, TempDBTestCase


def run_cli(argv: list[str]) -> tuple[int, dict]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
        code = cli.main(argv)
    text = buffer.getvalue()
    if not text.strip():
        return code, {}
    return code, json.loads(text)


class CliEndToEndTests(TempDBTestCase):
    def setUp(self) -> None:
        super().setUp()
        # 关闭基础类的连接；端到端用例完全通过 CLI 操作一个全新的库文件。
        self.conn.close()
        self.db_path = os.path.join(self.tmpdir, "cli.db")

    def test_full_pipeline(self) -> None:
        code, payload = run_cli(["init", "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["created"])
        self.assertEqual(payload["db"], self.db_path)

        code, payload = run_cli(
            ["ingest", "--input", str(EXAMPLE_PATH), "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["persons_created"], 15)
        self.assertEqual(payload["persons_merged"], 0)
        self.assertEqual(payload["relations_created"], 24)
        self.assertEqual(payload["relations_skipped"], 0)
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["db"], self.db_path)

        # 二次 ingest 幂等
        code, payload = run_cli(
            ["ingest", "--input", str(EXAMPLE_PATH), "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["persons_created"], 0)
        self.assertEqual(payload["relations_skipped"], 24)

        code, payload = run_cli(
            ["validate", "--input", str(EXAMPLE_PATH), "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])
        self.assertEqual(
            payload["counts"],
            {"persons": 15, "organizations": 0, "relations": 24},
        )

        out_path = os.path.join(self.tmpdir, "out", "export.json")
        code, payload = run_cli(
            ["export", "--out", out_path, "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["nodes"], 15)
        self.assertEqual(payload["links"], 24)
        self.assertTrue(os.path.exists(out_path))

        code, payload = run_cli(["stats", "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertEqual(payload["persons"], 15)
        self.assertEqual(payload["relations"], 24)
        self.assertEqual(payload["materials"], 2)  # ingest 跑了两次，各留档一条资料
        self.assertEqual(payload["top_connected"][0]["name"], "叶文洁")

        code, payload = run_cli(["search", "--query", "叶", "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertEqual(payload["query"], "叶")
        self.assertEqual(payload["results"][0]["name"], "叶文洁")

        code, payload = run_cli(
            ["path", "--from", "叶文洁", "--to", "罗辑", "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["found"])
        self.assertEqual(payload["length"], 1)
        self.assertEqual(payload["path"][-1]["relation"], "启示")

    def test_ingest_dry_run_via_cli(self) -> None:
        run_cli(["init", "--db", self.db_path])
        code, payload = run_cli(
            [
                "ingest",
                "--input",
                str(EXAMPLE_PATH),
                "--db",
                self.db_path,
                "--dry-run",
            ]
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["persons_created"], 15)
        conn = db.connect(self.db_path)
        try:
            self.assertEqual(len(db.all_persons(conn)), 0)
        finally:
            conn.close()

    def test_validate_error_exit_code_2(self) -> None:
        bad = {
            "version": 1,
            "persons": [{"name": ""}],
            "relations": [{"source": "甲", "target": "乙", "relation": "朋友"}],
        }
        path = os.path.join(self.tmpdir, "bad.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(bad, handle, ensure_ascii=False)
        code, payload = run_cli(["validate", "--input", path, "--db", self.db_path])
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(any(e.startswith("E011:") for e in payload["errors"]))

    def test_ingest_error_exit_code_2(self) -> None:
        bad = {
            "version": 1,
            "persons": [{"name": "甲"}],
            "relations": [{"source": "甲", "target": "不存在", "relation": "朋友"}],
        }
        path = os.path.join(self.tmpdir, "bad2.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(bad, handle, ensure_ascii=False)
        code, payload = run_cli(["ingest", "--input", path, "--db", self.db_path])
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(any(e.startswith("E022:") for e in payload["errors"]))

    def test_missing_input_file_exit_code_2(self) -> None:
        code, payload = run_cli(
            ["ingest", "--input", os.path.join(self.tmpdir, "nope.json"), "--db", self.db_path]
        )
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["errors"])

    def test_argument_error_exit_code_2(self) -> None:
        code, payload = run_cli(["ingest"])
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("E000:" in error for error in payload["errors"]))

        code, payload = run_cli(["no-such-command"])
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])

    def test_path_unknown_person_exit_code_2(self) -> None:
        run_cli(["init", "--db", self.db_path])
        run_cli(["ingest", "--input", str(EXAMPLE_PATH), "--db", self.db_path])
        code, payload = run_cli(
            ["path", "--from", "叶文洁", "--to", "查无此人", "--db", self.db_path]
        )
        self.assertEqual(code, 2)
        self.assertFalse(payload["ok"])
        self.assertTrue(any("E022:" in error for error in payload["errors"]))

    def test_path_without_connection(self) -> None:
        run_cli(["init", "--db", self.db_path])
        run_cli(["ingest", "--input", str(EXAMPLE_PATH), "--db", self.db_path])
        code, payload = run_cli(
            ["path", "--from", "叶文洁", "--to", "程心", "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["found"])
        self.assertGreaterEqual(payload["length"], 1)

    def test_empty_database_commands(self) -> None:
        for argv in (
            ["stats", "--db", self.db_path],
            ["search", "--query", "叶", "--db", self.db_path],
        ):
            code, payload = run_cli(argv)
            self.assertEqual(code, 0)
            self.assertTrue(payload["ok"])

    def test_export_creates_parent_directories(self) -> None:
        run_cli(["init", "--db", self.db_path])
        out_path = os.path.join(self.tmpdir, "deep", "dir", "export.json")
        code, payload = run_cli(["export", "--out", out_path, "--db", self.db_path])
        self.assertEqual(code, 0)
        self.assertEqual(payload["nodes"], 0)
        self.assertEqual(payload["links"], 0)
        self.assertTrue(os.path.exists(out_path))


class Utf8SubprocessTests(TempDBTestCase):
    """真实子进程验证：中文以 UTF-8 输出、不出现 \\uXXXX 转义、退出码正确。"""

    def setUp(self) -> None:
        super().setUp()
        self.conn.close()
        self.db_path = os.path.join(self.tmpdir, "sub.db")
        self.stdout_path = os.path.join(self.tmpdir, "stdout.txt")
        self.stderr_path = os.path.join(self.tmpdir, "stderr.txt")
        self.last_stderr = ""

    def run_module(self, argv: list[str]) -> tuple[int, str]:
        cmd = [sys.executable, "-m", "people_network", *argv]
        with open(self.stdout_path, "wb") as stdout, open(
            self.stderr_path, "wb"
        ) as stderr:
            completed = subprocess.run(
                cmd,
                cwd=str(db.PROJECT_ROOT),
                stdout=stdout,
                stderr=stderr,
                check=False,
            )
        with open(self.stdout_path, "rb") as handle:
            raw = handle.read()
        with open(self.stderr_path, "rb") as handle:
            self.last_stderr = handle.read().decode("utf-8", errors="replace")
        return completed.returncode, raw.decode("utf-8")

    def test_chinese_output_is_utf8(self) -> None:
        code, text = self.run_module(["init", "--db", self.db_path])
        self.assertEqual(code, 0)
        payload = json.loads(text)
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["created"])

        code, text = self.run_module(
            ["ingest", "--input", str(EXAMPLE_PATH), "--db", self.db_path]
        )
        self.assertEqual(code, 0)
        self.assertNotIn("\\u53f6", text)

        code, text = self.run_module(["stats", "--db", self.db_path])
        self.assertEqual(code, 0)
        payload = json.loads(text)
        self.assertEqual(payload["persons"], 15)
        self.assertEqual(payload["top_connected"][0]["name"], "叶文洁")
        self.assertIn("叶文洁", text)
        self.assertNotIn("\\u53f6", text)

    def test_subprocess_error_exit_codes(self) -> None:
        code, text = self.run_module(
            ["ingest", "--input", os.path.join(self.tmpdir, "nope.json"), "--db", self.db_path]
        )
        self.assertEqual(code, 2)
        payload = json.loads(text)
        self.assertFalse(payload["ok"])
        self.assertTrue(payload["errors"][0].startswith("E000:"))
        self.assertIn("E000:", self.last_stderr)


if __name__ == "__main__":
    unittest.main()
