import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from implementations.python.specmake import ROOT, index, plan


class Bootstrap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for folder in (".agents/skills", "metadata", "targets", "specifications", "architecture",
                       "rules", "tests/abstract", "documentation"):
            shutil.copytree(ROOT / folder, self.root / folder)
        self.source = self.root / "specifications/business/intent.md"

    def changes(self):
        return {p.name for p in plan(self.root)}

    def test_recover(self):
        self.assertFalse(self.changes())
        shutil.rmtree(self.root / ".build")
        self.assertFalse(self.changes())

    def test_move(self):
        before = index(self.root)
        self.source.write_bytes("€\n".encode() + self.source.read_bytes())
        self.assertEqual(before, index(self.root))
        db = sqlite3.connect(self.root / ".build/index.sqlite")
        self.addCleanup(db.close)
        pos, line, text = db.execute(
            "SELECT start_byte,start_line,opening FROM artifact WHERE id='BR-01'").fetchone()
        self.assertEqual(line, 4)
        self.assertTrue(self.source.read_bytes()[pos:].startswith(text.encode()))

    def test_body(self):
        self.source.write_bytes(self.source.read_bytes() + b"More detail.\n")
        self.assertEqual(self.changes(), {"inventory.json", "reports.json"})

    def test_title(self):
        self.source.write_bytes(self.source.read_bytes().replace(b"## BR-01 ", b"## BR-01 New "))
        self.assertEqual(self.changes(), {"inventory.json", "catalog.md", "reports.json"})

    def test_duplicate(self):
        self.source.write_bytes(self.source.read_bytes() + b"## BR-01 Collision\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            plan(self.root)

    def test_missing(self):
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, "unknown"):
            plan(self.root)

    def test_edited_report(self):
        (self.root / "documentation/catalog.md").write_bytes(b"edited")
        self.assertEqual(self.changes(), {"catalog.md"})

    def test_targets(self):
        other = self.root / "targets/other.json"
        other.write_text(json.dumps(dict(format="markdown", output="copy.md")))
        self.assertEqual(self.changes(), {"copy.md", "reports.json"})
        other.unlink()
        (self.root / "targets/catalog.json").unlink()
        self.assertEqual(self.changes(), {"reports.json"})
        self.assertTrue((self.root / "documentation/catalog.md").exists())

    def test_conflict(self):
        folder = self.root / "targets"
        shutil.copy(folder / "catalog.json", folder / "second.json")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            plan(self.root)
