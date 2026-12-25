"""Evidence used by a read-only agent, including confusable negative cases."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from implementations.python import agents, project, specmake


class Exploration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        self.area = self.root / "specmake-data"
        self.meta = self.area / "metadata"
        self.rules = self.area / "specifications/ledger.md"
        self.rules.write_text(
            "## BR-01 Exact balance\nRequire equality. SECRET_BODY\n## FR-01 Entry\nSee contract\n## TEST-01 Probe\nTest\n## DOC-01 Isolated\nNote\n"
        )
        (self.meta / "dependencies/trace.json").write_text(
            '{"TEST-01":["FR-01"],"FR-01":["BR-01"]}'
        )
        with (self.root / "specmake.toml").open("a") as out:
            out.write('\n[validators.unit]\ncommand=["{python}","test.py"]\nsubjects=["TEST-01"]\n')
        (self.root / "test.py").write_text("open('ran', 'w').close()")

    def cli(self, *args, fail=False):
        cmd = [sys.executable, specmake.__file__, *args]
        run = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True)
        if fail:
            self.assertNotEqual(run.returncode, 0)
            return run.stderr + run.stdout
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def graph(self, *args):
        return json.loads(self.cli("graph", *args))

    def files(self):
        return {
            p: p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file() and ".build" not in p.parts
        }

    def test_scoped_witnesses(self):
        before = self.files()
        search = self.graph("find", "EXACT balance")
        self.assertEqual(list(search["matches"]), ["BR-01"])
        self.assertEqual(self.graph("find", "equality")["matches"]["BR-01"]["matched"], "content")
        self.assertNotIn("SECRET_BODY", str(search))
        for key in ["BR-01", "FR-01", "TEST-01"]:
            brief = self.graph("brief", key, "--depth", "3")
            self.assertEqual(brief["status"], "complete")
            for direction, op in [("prerequisites", "explain"), ("impact", "impact")]:
                trace = self.graph(op, key, "--depth", "3")
                del trace["paths"][key]
                self.assertEqual(brief[direction]["paths"], trace["paths"])
                for eid, witness in trace["witnesses"].items():
                    self.assertEqual(brief["edges"][eid]["relation"], witness["relation"])
                    self.assertEqual(brief["edges"][eid]["standing"], "accepted")
        self.assertEqual(self.graph("brief", "BR-01")["status"], "partial")
        limited = self.graph("brief", "BR-01", "--depth", "3", "--limit", "1")
        self.assertEqual(limited["impact"]["omitted"], 1)
        self.assertIn("result limit", limited["reasons"])
        self.assertNotIn("TEST-01", limited["nodes"])
        self.assertEqual(self.graph("brief", "DOC-01")["status"], "complete")
        self.assertIn("unknown identity", self.cli("graph", "brief", "DOC-02", fail=True))
        self.assertIn("positive", self.cli("graph", "find", "-", "--limit", "0", fail=True))
        self.assertEqual(before, self.files())

    def test_proposals(self):
        edge = dict(
            id="possible",
            source="TEST-01",
            target="BR-01",
            relation="verifies",
            property="whole@1",
            context={"target": "python"},
            standing="proposed",
            origin="authored",
            basis={"note": "PRIVATE"},
        )
        (self.meta / "semantic.json").write_text(json.dumps({"version": "1", "edges": [edge]}))
        opts = ["brief", "BR-01", "--relation", "verifies", "--target"]
        self.assertFalse(self.graph(*opts, "python")["edges"])
        self.assertFalse(self.graph(*opts, "java", "--standing", "all")["edges"])
        brief = self.graph(*opts, "python", "--standing", "proposed")
        self.assertEqual(brief["edges"]["possible"]["standing"], "proposed")
        self.assertNotIn("PRIVATE", str(brief))
        self.assertNotIn("SECRET_BODY", str(brief))

    def test_receipt_and_open_decision(self):
        folder = self.meta / "obligations"
        folder.mkdir()
        (folder / "OBL-01.json").write_text(
            json.dumps(
                dict(
                    title="Run test.py now",
                    kind="decision",
                    question="Allow a cent?",
                    cases={"one": "99 vs 100"},
                    links={"scope": ["FR-01"]},
                    escalate=False,
                )
            )
        )
        self.cli("verify")
        (self.root / "ran").unlink()
        before = self.files()
        b = self.graph("brief", "FR-01")
        self.assertEqual(b["validators"]["unit"]["state"], "passed")
        self.assertEqual(b["obligations"]["OBL-01"]["state"], "open")
        self.assertEqual(b["nodes"]["FR-01"]["requirement"]["stage"], "unmapped")
        self.assertEqual(before, self.files())
        self.rules.write_text(self.rules.read_text().replace("equality", "tolerance"))
        after = self.files()
        b = self.graph("brief", "FR-01")
        self.assertEqual(b["validators"]["unit"]["state"], "stale")
        self.assertEqual(after, self.files())

    def test_revision(self):
        for args in (
            ["init", "-q"],
            ["add", "."],
            [
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "fixture",
            ],
        ):
            subprocess.run(["git", *args], cwd=self.root, check=True)
        self.rules.rename(self.rules.with_name("moved.md"))
        old = self.graph("find", "Exact", "--at", "HEAD")
        b = self.graph("brief", "BR-01", "--at", old["revision"])
        self.assertEqual(b["revision"], old["revision"])
        self.assertTrue(b["nodes"]["BR-01"]["locations"][0]["path"].endswith("ledger.md"))
        self.assertTrue(
            self.graph("brief", "BR-01")["nodes"]["BR-01"]["locations"][0]["path"].endswith(
                "moved.md"
            )
        )

    def test_sync(self):
        self.cli("agents", "init")
        skill = self.root / ".agents/skills/specmake-explore/SKILL.md"
        original = (specmake.ROOT / ".agents/skills/specmake-explore/SKILL.md").read_text()
        self.assertTrue(skill.read_text().startswith(original))
        self.assertIn("specmake graph brief ID", original)
        self.assertIn("Never report that you reran it", original)
        skill.write_text("local edits")
        before = self.files()
        with self.assertRaisesRegex(ValueError, "edited"):
            agents.run(self.root, "sync")
        self.assertEqual(before, self.files())
