"""Public CLI checks against a disposable project."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class RelevanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(ROOT / "examples/relevance", self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".build"))
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def brief(self, scope, error=None, markdown=False):
        (self.root / "change.json").write_text(json.dumps({"scope": scope}))
        run = subprocess.run(
            [sys.executable, str(ROOT / "implementations/python/specmake.py"),
             "relevance", "change.json"] + ([] if markdown else ["--json"]),
            cwd=self.root, text=True, capture_output=True)
        if error:
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn(error, run.stderr)
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout if markdown else json.loads(run.stdout)

    def test_inheritance_and_evidence(self):
        result = self.brief([{"component": "Accounting", "process": "Cancel"}])
        self.assertEqual(set(result["entries"]), {"FM-01", "FR-02", "FR-01"})
        self.assertEqual(result["entries"]["FM-01"]["matches"], ["post", "record"])
        self.assertEqual(result["unclassified"], ["NFR-01"])
        self.assertEqual(result["evidence"]["reverse-amount"]["locations"][0]["line"], 3)

    def test_partial(self):
        items = self.brief([{"requirement": "FR-02"}])["entries"]
        self.assertEqual(items["FR-01"]["status"], "throughout")
        self.assertEqual(items["FM-01"]["status"], "partial")
        self.assertEqual(items["FM-02"]["matches"], ["check"])

    def test_union_preserves_pairings(self):
        result = self.brief([{"component": "Gateway", "process": "Issue"},
                             {"component": "Accounting", "process": "Cancel"}])
        self.assertEqual(set(result["contexts"]), {"issue", "post", "record"})
        self.assertNotIn("FM-02", result["entries"])

    def test_diagrams(self):
        report = self.brief([{"process": "Reverse"}], markdown=True)
        self.assertEqual(report.count("```mermaid"), 2)
        for label in ("Accounting", "HTTPS POST / ReversalRequest", "Reverse / Ledger",
                      "Duplicate", "Reversal invariant", "posting.py#3"):
            self.assertIn(label, report)

    def test_bad_selectors(self):
        self.brief([{"component": "Unknown"}], "unknown component")
        self.brief([{"process": "Issue", "component": "Ledger"}], "no declared context")
        self.brief([{"proces": "Cancel"}], "invalid selector")

    def test_cycle(self):
        path = self.root / "metadata/relevance.json"
        model = json.loads(path.read_text())
        model["component"]["Billing"] = "Ledger"
        path.write_text(json.dumps(model))
        self.brief([{}], "cycle")

    def test_prerequisite_is_not_implicit_scope(self):
        path = self.root / "metadata/semantic.json"
        data = json.loads(path.read_text())
        del data["nodes"]["FR-02"], data["nodes"]["FR-01"]
        path.write_text(json.dumps(data))
        result = self.brief([{"process": "Reverse"}])
        self.assertEqual(result["entries"]["FR-01"]["status"], "prerequisite")
        self.assertIn("FR-01", result["unclassified"])
