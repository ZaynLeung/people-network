"""单元测试共享工具。"""

from __future__ import annotations

import os
import tempfile
import unittest

from people_network import db

EXAMPLE_PATH = db.PROJECT_ROOT / "support" / "examples" / "three_body_network.json"


class TempDBTestCase(unittest.TestCase):
    """每个测试一个临时数据库文件；不碰 web-databases/people_network.db。"""

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.tmpdir = self._tmpdir.name
        self.db_path = os.path.join(self.tmpdir, "test.db")
        self.conn = db.connect(self.db_path)
        self.addCleanup(self.conn.close)
        db.init_db(self.conn)


def person(name: str, **kwargs) -> dict:
    payload = {
        "name": name,
        "aliases": [],
        "gender": "",
        "avatar": "",
        "tags": [],
        "notes": "",
    }
    payload.update(kwargs)
    return payload


def rel(source: str, target: str, text: str, **kwargs) -> dict:
    payload = {"source": source, "target": target, "relation": text}
    payload.update(kwargs)
    return payload


def extraction(persons: list, relations: list, *, content: str = "原始资料") -> dict:
    return {
        "version": 1,
        "material": {"title": "测试资料", "source": "memory", "content": content},
        "persons": persons,
        "relations": relations,
    }
