import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from io import StringIO

from implementations.python import development, project, specmake


class Development(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        area = self.root / "specmake-data"
        self.meta = area / "metadata"
        (self.meta / "provenance").mkdir()
        (area / "targets/status.json").write_text('{"format":"development","output":"status.md"}')
        self.source = area / "specifications/a.md"
        self.source.write_text("## FR-01 Entry\nA\n## AC-01 Exact\nB\n")
        self.test = self.root / "verification.py"
        self.test.write_text("pass")
        self.config = {"evidence_inputs": ["verification.py"], "requirements": {
            "FR-01": ["verified", "Balanced", ["AC-01"], ["test_check.Entry.test_exact"]]},
            "milestones": [["Start", "Check entries", [], ["FR-01"]]]}
        (self.meta / "development.json").write_text(json.dumps(self.config))
        self.record = self.meta / "provenance/tests.json"
        self.receipt = dict(inputs=development.inputs(self.root, self.config, specmake.index(self.root)),
                            passed=["test_check.Entry.test_exact"], result="passed")
        self.record.write_text(json.dumps(self.receipt))
        self.accept()

    def accept(self):
        token = self.assess()["requirements"]["FR-01"]["token"]
        with patch("sys.stdout", new_callable=StringIO):
            development.review(self.root, specmake.index, "FR-01", token, "Checked exact amounts against AC-01")

    def test_record_refresh_cannot_approve(self):
        self.source.write_text(self.source.read_text().replace("Entry", "Changed"))
        self.receipt["inputs"] = development.inputs(self.root, self.config, specmake.index(self.root))
        self.record.write_text(json.dumps(self.receipt))
        data = self.assess()
        claim = data["requirements"]["FR-01"]
        self.assertEqual((claim["evidence"], claim["review"], claim["stage"]),
                         ("passed", "stale", "review required"))
        self.assertEqual(data["milestones"][0][2], "0/1")
        for html in (False, True):
            self.assertIn("FR-01 · contract review stale", development.report(data, html))
        self.accept()
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "verified")

    def test_acceptance_and_mapping(self):
        self.source.write_text(self.source.read_text() + "Additional case")
        self.assertEqual(self.assess()["requirements"]["FR-01"]["review"], "stale")
        self.source.write_text("## FR-01 Entry\nA\n## AC-01 Exact\nB\n")
        self.config["requirements"]["FR-01"][1] = "Different claim"
        (self.meta / "development.json").write_text(json.dumps(self.config))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["review"], "stale")

    def assess(self):
        groups = {}
        rows = specmake.index(self.root, interventions=groups)
        return development.assess(self.root, rows, groups)

    def test_views(self):
        data = self.assess()
        self.assertEqual(data["milestones"][0][1], "complete")
        with patch("sys.stdout", new_callable=StringIO) as out:
            development.console(data, "progress")
        report = specmake.plan(self.root)[self.root / "specmake-data/documentation/status.md"]
        for view in (report.decode(), development.report(data, html=True), out.getvalue()):
            self.assertIn("verified", view)
            self.assertIn("Balanced", view)

    def test_active_blockers(self):
        data = self.assess()
        data["work"] = {
            "OBL-01": dict(title="Done", state="resolved", blocked_by=[]),
            "OBL-02": dict(title="Ready", state="open", blocked_by=["OBL-01"]),
            "OBL-03": dict(title="Waiting", state="blocked", blocked_by=["OBL-01", "OBL-02"]),
        }

        def blockers():
            rows = next(rows for title, _, rows in development.tables(data)
                        if title == "Outstanding work")
            return {row[0]: row[3] for row in rows}

        self.assertEqual(blockers(), {"OBL-02": "", "OBL-03": "OBL-02"})
        data["work"]["OBL-01"]["state"] = "stale"
        data["work"]["OBL-02"]["state"] = "blocked"
        self.assertEqual(blockers()["OBL-03"], "OBL-01 OBL-02")

    def test_stale(self):
        self.test.write_text("raise Exception")
        self.assertEqual(self.assess()["suite"], "stale")
        self.assertEqual(self.assess()["requirements"]["FR-01"]["review"], "stale")
        self.test.write_text("pass")
        self.source.write_text("## FR-01 Entry\nChanged\n## AC-01 Exact\nB\n")
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")

    def test_blocker(self):
        folder = self.meta / "obligations"
        folder.mkdir()
        (folder / "OBL-01.json").write_text(json.dumps(dict(title="Review", kind="decision",
            question="Allow?", links={"scope": ["FR-01"]}, cases={"case": "One"}, escalate=False)))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")

        with self.assertRaisesRegex(ValueError, "blockers"):
            self.accept()

    def test_released_needs_review(self):
        self.config["requirements"]["FR-01"][0] = "released"
        (self.meta / "development.json").write_text(json.dumps(self.config))
        self.receipt["inputs"] = development.inputs(self.root, self.config, specmake.index(self.root))
        self.record.write_text(json.dumps(self.receipt))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")
        self.accept()
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "released")
        (self.meta / "provenance/reviews.json").unlink()
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")

    def test_missing(self):
        self.receipt["passed"] = []
        self.record.write_text(json.dumps(self.receipt))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")
        self.source.write_text(self.source.read_text() + "## FR-02 New\n")
        self.assertEqual(self.assess()["requirements"]["FR-02"]["stage"], "unmapped")

    def test_deferred(self):
        path = self.meta / "development.json"
        self.config["deferred_milestones"] = ["Start"]
        path.write_text(json.dumps(self.config))
        self.assertEqual(self.assess()["milestones"][0][1], "review required")
        self.config["requirements"]["FR-01"][0] = "in progress"
        path.write_text(json.dumps(self.config))
        self.assertEqual(self.assess()["milestones"][0][1:3], ["deferred", "0/1"])
        self.config["deferred_milestones"] = ["Typo"]
        path.write_text(json.dumps(self.config))
        with self.assertRaisesRegex(ValueError, "unknown deferred"):
            self.assess()
