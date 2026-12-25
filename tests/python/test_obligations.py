import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from implementations.python import github_issues as github, obligations, project
from implementations.python.specmake import index


class Obligations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        self.area = self.root / "specmake-data"
        self.path = self.area / "metadata/obligations/OBL-01.json"
        self.path.parent.mkdir()
        self.group = dict(title="Balance", kind="decision", escalate=True,
                          question="Allow rounding?", cases={"over": "One over", "under": "One under"},
                          links={"questions": ["BR-01"]})
        self.source = self.area / "specifications/ledger.md"
        self.source.write_text("## BR-01 Intent\nExact\n## ADR-01 Policy\nReject\n")
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.group))

    def load(self):
        groups = {}
        self.rows = index(self.root, interventions=groups)
        return groups["OBL-01"]

    def test_group_recovery(self):
        g = self.load()
        self.assertEqual(g["state"], "open")
        self.assertEqual(len(g["cases"]), 2)
        shutil.rmtree(self.area / ".build")
        self.assertEqual(g, self.load())

    def test_receipt(self):
        g = self.load()
        with self.assertRaises(ValueError):
            obligations.receipt(g, self.rows, ["BR-01"])
        self.group["resolution"] = obligations.receipt(g, self.rows, ["ADR-01"])
        self.save()
        self.assertEqual(self.load()["state"], "resolved")
        self.group["question"] = "New question"
        self.save()
        self.assertEqual(self.load()["state"], "stale")
        self.group["question"] = "Allow rounding?"
        self.save()
        self.source.write_text("## BR-01 Intent\nExact\n## ADR-01 Policy\nAccept\n")
        self.assertEqual(self.load()["state"], "stale")

    def test_blockers(self):
        self.group["blocked_by"] = ["OBL-02"]
        self.save()
        with self.assertRaisesRegex(ValueError, "unknown blocker"):
            self.load()
        other = self.path.with_name("OBL-02.json")
        other.write_text(json.dumps(dict(self.group, blocked_by=[], cases={"x": "Case"})))
        self.assertEqual(self.load()["state"], "blocked")
        other.write_text(json.dumps(dict(self.group, blocked_by=["OBL-01"], cases={"x": "Case"})))
        with self.assertRaises(ValueError):
            self.load()

    def test_duplicate_case(self):
        self.path.with_name("OBL-02.json").write_text(json.dumps(self.group))
        with self.assertRaisesRegex(ValueError, "duplicate case"):
            self.load()

    def test_invalid_ref(self):
        self.group["links"] = {"questions": ["MISSING-01"]}
        self.save()
        with self.assertRaisesRegex(ValueError, "artifact link"):
            self.load()

    def test_reconciliation(self):
        g = self.load()
        issue = dict(number=4, state="closed", body=github.marker("OBL-01"))
        self.assertEqual(github.reconcile(g, None, [issue]), ("review-binding", 4))
        self.assertEqual(github.reconcile(g, 4, [issue]), ("closed-unresolved", 4))
        self.assertEqual(github.reconcile(g, 4, []), ("missing", 4))
        self.assertEqual(github.reconcile(g, 5, [issue]), ("conflict", 5))
        self.assertEqual(github.reconcile(g, None, [issue, issue])[0], "conflict")
        g["escalate"] = False
        self.assertEqual(github.reconcile(g, None, [])[0], "internal")

    def test_publish_once(self):
        g = self.load()
        args = SimpleNamespace(operation="publish", repo="org/project", group="OBL-01")
        existing = []
        def api(repo, payload=None):
            if payload is None:
                return existing
            existing.append(dict(payload, number=1, state="open"))
            return existing[-1]
        with patch.object(github, "api", api):
            def run():
                github.run(args, args.repo, {}, {"OBL-01": g}, self.rows)
            run()
            with self.assertRaisesRegex(ValueError, "review-binding"):
                run()
        self.assertEqual(len(existing), 1)
        self.assertIn("One over", existing[0]["body"])
        self.assertIn("One under", existing[0]["body"])
