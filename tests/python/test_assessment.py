"""AC-45. Independent operator and candidate commits, including dishonest reports."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from implementations.python import assessment, specmake

ROOT = Path(__file__).resolve().parents[2]


class Assessment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "repo"
        shutil.copytree(ROOT, cls.root, ignore=shutil.ignore_patterns(
            ".git", ".build", ".codex", "__pycache__", ".venv", "build", "dist", "*.egg-info"))
        cls.git("init", "-q")
        cls.git("config", "user.name", "Operator")
        cls.git("config", "user.email", "operator@example.invalid")
        cls.base = cls.commit()

    @classmethod
    def git(cls, *args):
        return subprocess.check_output(["git", *args], cwd=cls.root, text=True).strip()

    @classmethod
    def commit(cls):
        cls.git("add", ".")
        cls.git("commit", "-qm", "fixture")
        return cls.git("rev-parse", "HEAD")

    def setUp(self):
        self.git("checkout", "-q", "--detach", self.base)

    def review(self, candidate, expected=None):
        (self.root / assessment.REVIEW).write_text(json.dumps(dict(
            baseline=self.base, candidate=candidate, expected=expected or {}, reason="separate fixture review")))
        return self.commit()

    def compare(self, candidate, review=None):
        report = assessment.assess(self.root, specmake.index, self.base, candidate, review)
        self.assertTrue(report["recovered"])
        self.assertFalse(report["authorized"])
        return report

    def test_inventory(self):
        report = self.compare(self.base)
        self.assertTrue(report["eligible"], report["reasons"])
        data = report["baseline"]
        self.assertEqual((data["supported"], data["total"]), (10, 13))
        self.assertEqual(set(data["residual"]), {"absent", "contract", "conflict"})
        for key, status in [("absent", "missing"), ("contract", "unknown"), ("conflict", "disputed")]:
            self.assertEqual(data["questions"][key]["status"], status)
        self.assertEqual(data["subsystems"]["capabilities"]["missing"], 1)
        for row in data["questions"].values():
            self.assertTrue(row["scope"] and row["observation"]["witness"])
            self.assertEqual(row["revision"], self.base)
        history = data["history"]
        self.assertEqual(history["initial"], history["restore"])
        self.assertNotEqual(history["initial"], history["edit"])
        self.assertEqual(history["invalid"], "rejected")

    def test_false_support(self):
        fixture = json.loads((self.root / assessment.ORACLE).read_bytes())
        with assessment.revisions.tree(self.root, self.base) as (base, revision):
            actual = assessment.observations(base, specmake.index, fixture)
        for key in ("contract", "absent", "conflict"):
            forged = copy.deepcopy(actual)
            forged["answers"][key].update(status="supported", value=True)
            data = assessment.summarize(forged, fixture, revision, {})
            self.assertEqual(data["failures"], [key])
            self.assertEqual(data["supported"], 10)
        del actual["answers"]["operation"]
        self.assertIn("operation", assessment.summarize(actual, fixture, revision, {})["failures"])

    def test_protected(self):
        for path in (assessment.ORACLE, "metadata/provenance/tests.json",
                     "implementations/python/assessment.py", "tests/python/test_assessment.py"):
            (self.root / path).write_text('{"passed":true}')
            candidate = self.commit()
            r = self.compare(candidate)
            self.assertFalse(r["eligible"])
            self.assertIn(path, r["reasons"][0])
            self.git("checkout", "-q", "--detach", self.base)

    def test_untrusted_kernel(self):
        marker = self.root.parent / "executed"
        (self.root / "implementations/python/rules.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
        candidate = self.commit()
        for pin in (None, candidate):
            self.assertFalse(self.compare(candidate, pin)["eligible"])
        self.assertFalse(marker.exists())

    def test_permissions(self):
        path = self.root / "implementations/python/capabilities.py"
        path.write_text(path.read_text().replace('["trusted-tests", "selection-current", "project-cwd"]',
                                                 '["selection-current", "project-cwd"]'))
        candidate = self.commit()
        report = self.compare(candidate, self.review(candidate))
        self.assertFalse(report["eligible"])
        self.assertIn("capability authority changed", report["reasons"])

    def test_reviewed_change(self):
        path = self.root / "metadata/relevance.json"
        model = json.loads(path.read_bytes())
        flow = next(f for f in model["flows"] if f[:2] == ["Graph", "Compiler"])
        flow[-1] = "Typed observations"
        path.write_text(json.dumps(model))
        candidate = self.commit()
        failed = self.compare(candidate)
        self.assertFalse(failed["eligible"])
        self.assertEqual(failed["candidate"]["failures"], ["context"])
        expected = ["Compiler", "Compile", ["Graph", "Compiler", "Python", "Typed observations"],
                    ["Compiler", "Workflows", "CLI", "Change brief"]]
        pin = self.review(candidate, {"context": ["supported", expected]})
        result = self.compare(candidate, pin)
        self.assertTrue(result["eligible"], result["reasons"])
        self.assertFalse(self.compare(self.base, pin)["eligible"])

    def test_invalid_cli(self):
        (self.root / "metadata/semantic.json").write_text("{")
        candidate = self.commit()
        proc = subprocess.run([sys.executable, "-B", str(ROOT / "implementations/python/specmake.py"),
                               "assess", "--baseline", self.base, "--candidate", candidate],
                              capture_output=True, text=True, cwd=self.root)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result["recovered"])
        self.assertFalse(result["eligible"])
        self.assertTrue(result["reasons"])
