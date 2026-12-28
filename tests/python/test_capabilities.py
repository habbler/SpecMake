"""AC-41. Exercise the public planner without trusting project code."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CLI = [sys.executable, "-B", str(ROOT / "implementations/python/specmake.py"), "capabilities"]
INPUTS = {"root": "ProjectRoot", "graph": "Graph", "texts": "ClauseTexts", "path": "ChangeFile"}


class Capabilities(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(ROOT / "examples/relevance", self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".build"))
        (self.root / "tests/python/test_billing.py").write_text("raise RuntimeError('imported')")

    def preview(self, **request):
        (self.root / "request.json").write_text(json.dumps(request))
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        run = subprocess.run(CLI + ["request.json"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        return json.loads(run.stdout)

    def test_composition(self):
        result = self.preview(goal="TestNames", inputs=INPUTS, effects=["read"])
        self.assertEqual([s["id"] for s in result["steps"]], ["compile", "select", "names"])
        self.assertEqual(result["steps"][1]["bindings"]["brief"], "compile.brief")
        self.assertEqual(result["steps"][2]["bindings"]["selection"], "select.selection")
        self.assertFalse(result["authorized"])
        self.assertEqual(result["gaps"], [])
        self.assertIn("valid-change", result["pending"])
        self.assertEqual(result["postcondition"], "unobserved")

    def test_gaps(self):
        for inputs, problem in ((dict(INPUTS, brief="TestNames"), "incompatible"),
                                ({"root": "ProjectRoot"}, "unbound")):
            result = self.preview(goal="TestSelection", inputs=inputs, effects=["read"])
            self.assertTrue(any(problem in g for g in result["gaps"]))
            self.assertFalse(result["steps"])
        result = self.preview(goal="DiagnosticStatus", inputs={"names": "TestNames"},
                              effects=["read", "execute", "write"], premises={"trusted-tests": False})
        self.assertIn("unsatisfied trusted-tests", result["gaps"])
        self.assertFalse(result["steps"])

    def test_effect_boundary(self):
        result = self.preview(goal="DiagnosticStatus", inputs=INPUTS, effects=["read"])
        self.assertIn("forbidden write", result["gaps"])
        self.assertIn("forbidden execute", result["gaps"])
        self.assertFalse(result["steps"])
        result = self.preview(goal="DiagnosticStatus", inputs=INPUTS,
                              effects=["read", "execute", "write"], premises={"trusted-tests": True})
        self.assertFalse(result["authorized"])
        self.assertIn("trusted-tests", result["pending"])
        self.assertIn("run", [s["id"] for s in result["steps"]])

    def test_version_evidence(self):
        from implementations.python import capabilities
        operation = capabilities.operations()["run"]
        evidence = dict(id="run", version=operation["version"], result="passed",
                        postcondition=True, invariants=True)
        self.assertEqual(capabilities.observation(operation, evidence), "observed")
        self.assertEqual(capabilities.observation(dict(operation, version="new"), evidence), "stale")
        for field in ("postcondition", "invariants"):
            self.assertEqual(capabilities.observation(operation, dict(evidence, **{field: False})), "failed")

    def test_catalog(self):
        result = json.loads(subprocess.check_output(CLI, cwd=ROOT, text=True))
        contract = json.loads((ROOT / ".agents/skills/verify/contract.json").read_text())
        self.assertEqual(result["workflows"]["SK-07"]["contract"], contract)
        self.assertEqual(result["operations"]["run"]["binding"], "focused.execute")
        self.assertIn("AC-32", result["operations"]["select"]["evidence"])
        self.assertNotIn("SK-07", result["operations"])

    def test_bindings(self):
        import inspect
        from implementations.python import capabilities, focused, relevance
        modules = {"focused": focused, "relevance": relevance}
        for op in capabilities.operations().values():
            module, function = op["binding"].split(".")
            real = inspect.signature(getattr(modules[module], function))
            self.assertEqual(list(op["inputs"]), list(real.parameters))
        self.assertEqual(focused.execution_names({"matches": {"t": []}, "reasons": ["gap"]}), [])
        self.assertEqual(focused.execution_names({"matches": {"t": []}, "reasons": []}), ["t"])

    def test_no_authority_in_request(self):
        for bad in ({"authorized": True}, {"binding": "other.execute"}, {"evidence": {"result": "passed"}},
                    {"effects": ["admin"]}, {"premises": {"trusted-tests": "true"}}):
            (self.root / "bad.json").write_text(json.dumps(dict(goal="TestNames", inputs=INPUTS, **bad)))
            result = subprocess.run(CLI + ["bad.json"], cwd=self.root, capture_output=True)
            self.assertEqual(result.returncode, 2, result.stderr)
