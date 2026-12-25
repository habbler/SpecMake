import json
from pathlib import Path
import shutil
import tempfile
import unittest

from implementations.python.specmake import ROOT, index


class Workflows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copy(ROOT / "specmake.toml", self.root)
        for folder in (".agents/skills", "metadata", "specifications",
                       "architecture", "rules", "tests/abstract"):
            shutil.copytree(ROOT / folder, self.root / folder)
        self.folder = self.root / ".agents/skills/verify"

    def change(self, **fields):
        path = self.folder / "contract.json"
        value = json.loads(path.read_bytes())
        value.update(fields)
        path.write_text(json.dumps(value), encoding="utf8")

    def test_dependency_chain(self):
        rows = {r["id"]: r for r in index(self.root)}
        self.assertEqual(rows["PROC-07"]["depends"], ["SK-07"])
        self.assertIn("FM-01", rows["SK-07"]["depends"])

    def test_edited_procedure(self):
        before = {r["id"]: r["digest"] for r in index(self.root)}
        with (self.folder / "SKILL.md").open("ab") as file:
            file.write(b"\nCheck an additional case.\n")
        changed = [r["id"] for r in index(self.root) if r["digest"] != before[r["id"]]]
        self.assertEqual(changed, ["PROC-07"])

    def test_name(self):
        self.change(name="other")
        with self.assertRaisesRegex(ValueError, "metadata"):
            index(self.root)

    def test_missing_requirement(self):
        self.change(requires=["FR-999"])
        with self.assertRaisesRegex(ValueError, "unknown IDs"):
            index(self.root)

    def test_duplicate(self):
        self.change(id="SK-01")
        with self.assertRaisesRegex(ValueError, "duplicate workflow"):
            index(self.root)

    def test_bad_version(self):
        self.change(version=True)
        with self.assertRaisesRegex(ValueError, "version"):
            index(self.root)

    def test_missing_checks(self):
        self.change(validators=[])
        with self.assertRaisesRegex(ValueError, "validators"):
            index(self.root)
