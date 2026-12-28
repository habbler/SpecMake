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

    def focused(self, *args, status=0):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "implementations/python/specmake.py"),
             "test", *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout)
        return proc.stdout + proc.stderr

    def test_focused_execution(self):
        receipt = self.root / "metadata/provenance/tests.json"
        receipt.parent.mkdir()
        receipt.write_bytes(b'{"result":"incomplete"}')
        path = self.root / "tests/python/test_billing.py"
        path.write_text(path.read_text().replace("issue(2)", "issue(1)"))
        result = self.focused("--change", "change.json")
        self.assertIn("Ran 3 tests", result)
        self.assertIn("test_retention", result)
        self.assertIn("test_amount", result)
        self.assertNotIn("test_issue", result)
        self.assertIn("FAILED", self.focused("FR-03", status=1))
        self.assertIn("Ran 1 test", self.focused("FR-01", "FR-02"))
        self.assertEqual(receipt.read_bytes(), b'{"result":"incomplete"}')

    def test_static_selection(self):
        path = self.root / "tests/python/test_billing.py"
        path.write_text("raise RuntimeError('imported')\n" + path.read_text())
        (self.root / "change.json").write_text('{"scope":[{"process":"Cancel"}]}')
        result = self.focused("--change", "change.json", "--list")
        self.assertIn("test_duplicate", result)
        self.assertIn("test_amount", result)
        self.assertNotIn("test_issue", result)
        self.assertIn("unknown", self.focused("FR-999", status=2))
        self.focused("--change", "change.json", "FR-01", status=2)

    def test_coverage_fallback(self):
        meta = self.root / "metadata/semantic.json"
        for change in ({"standing":"proposed"}, {"context":{"target":"other"}}):
            data = json.loads(meta.read_text())
            edge = next(e for e in data["edges"] if e["target"] == "FR-03")
            edge.update(standing="accepted", context={"target":"python"})
            edge.update(change)
            meta.write_text(json.dumps(data))
            result = self.focused("FR-03")
            self.assertIn("full discovery", result)
            self.assertIn("Ran 5 tests", result)
        meta.unlink()
        (self.root / "tests/python/test_billing.py").unlink()
        self.assertIn("no tests", self.focused("FR-03", status=1))

    def test_domain_dimensions(self):
        model = {"dimensions": {"Country": {"EU": None, "DE": "EU", "FR": "EU"},
                                "AccountingPrinciple": {"HGB": None, "IFRS": None}},
                 "contexts": {p: {"Country": "DE", "AccountingPrinciple": p}
                              for p in ("HGB", "IFRS")}}
        (self.root / "metadata/relevance.json").write_text(json.dumps(model))
        path = self.root / "metadata/semantic.json"
        data = json.loads(path.read_text())
        for key, clause in zip(("FR-01", "FR-02", "FR-03", "FM-01", "FM-02"),
                               ({}, {"Country": "DE"}, {"Country": "EU"},
                                {"AccountingPrinciple": "HGB"}, {"AccountingPrinciple": "IFRS"})):
            data["nodes"][key]["properties"]["relevancy"] = [clause]
        path.write_text(json.dumps(data))
        result = self.brief([{"Country": "EU"}])
        self.assertEqual(result["contexts"], model["contexts"])
        self.assertEqual(result["entries"]["FM-01"]["status"], "partial")
        self.assertEqual(result["entries"]["FR-02"]["status"], "throughout")
        self.assertEqual(result["diagrams"], {})
        hgb = self.brief([{"AccountingPrinciple": "HGB"}])
        self.assertEqual(hgb["unclassified"], ["NFR-01"])
        self.assertNotIn("FM-02", hgb["entries"])
        self.assertIn("DE", self.brief([{}], markdown=True))
        self.brief([{}, {"Country": "FR", "AccountingPrinciple": "HGB"}], "no declared context")
        self.assertTrue(self.model_query("why", "model:context:HGB", "FM-01")["found"])

    def model_query(self, *args):
        run = subprocess.run([sys.executable, str(ROOT / "implementations/python/specmake.py"),
                              "graph", *args, "--model"], cwd=self.root, text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_model_projection(self):
        hits = self.model_query("find", "ReversalRequest")["matches"]
        key, = [k for k in hits if hits[k]["kind"] == "Interface"]
        flow = self.model_query("show", key)
        self.assertEqual(flow["node"]["location"]["pointer"], "/flows/0")
        roles = {e["basis"]["role"]: e["target"] for e in flow["edges"]}
        self.assertEqual(roles["source"], "model:component:Gateway")
        self.assertEqual(roles["target"], "model:component:Ledger")
        for role, name in (("protocol", "HTTPS POST"), ("payload", "ReversalRequest")):
            node = self.model_query("show", roles[role])["node"]
            self.assertEqual(node["title"], name)
            self.assertEqual(node["properties"]["contract"], "unverified")
        self.assertTrue(self.model_query("why", key, "FM-01")["found"])
        self.assertFalse(self.model_query("why", "model:component:Ledger", "FM-02")["found"])
        transition, = [k for k in self.model_query("find", "Duplicate")["matches"]
                       if k.startswith("model:transition:")]
        self.assertEqual(self.model_query("show", transition)["node"]["properties"]["guard"], "Duplicate")
        path = self.root / "metadata/relevance.json"
        model = json.loads(path.read_text())
        model["flows"].reverse()
        path.write_text(json.dumps(model))
        self.assertEqual(self.model_query("show", key)["node"]["location"]["pointer"], "/flows/2")

    def test_framework_context_parity(self):
        run = subprocess.run([sys.executable, str(ROOT / "implementations/python/specmake.py"),
                              "relevance", "metadata/context-compilation.json", "--json"],
                             cwd=ROOT, capture_output=True, text=True, check=True)
        result = json.loads(run.stdout)
        self.assertEqual(set(result["contexts"]),
                         {"work-30", "work-30-peer", "work-30-queries", "work-30-workflows"})
        self.assertEqual({k for k, v in result["entries"].items() if v["status"] == "throughout"},
                         {"AC-31", "BR-05", "EX-05", "FM-14", "FR-30", "INV-02", "INV-12",
                          "NFR-02", "NFR-03"})
        self.assertEqual(result["entries"]["FR-25"]["status"], "prerequisite")
        self.assertFalse(result["diagnostics"] + result["gaps"] + result["unclassified"])
        self.assertIn("Compiler", result["diagrams"]["component"])
        self.assertIn("Compile", result["diagrams"]["process"])

    def test_polyglot_static_list_and_custom_runner(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        subprocess.run(
            [sys.executable, str(ROOT / "implementations/python/specmake.py"), "init"],
            cwd=root, check=True, capture_output=True, text=True,
        )
        (root / "specmake-data/metadata/provenance").mkdir(parents=True, exist_ok=True)
        (root / "test").mkdir()
        self.assertFalse((root / "tests/python").exists())

        toml = (root / "specmake.toml").read_text() + (
            '\n[test]\ntarget = "javascript"\n'
            'command = ["{python}", "-c", "import sys; print(\'RAN\', sys.argv[1:])", "{tests}", "{paths}"]\n'
        )
        (root / "specmake.toml").write_text(toml)
        (root / "specmake-data/specifications/a.md").write_text("## FR-01 First\nA\n## FR-02 Second\nB\n")
        (root / "test/Spec.js").write_text("function testFirst() {}\nfunction testSecond() {}\n")
        sem = dict(
            version="1",
            nodes={
                "TEST-JS-1": dict(
                    kind="Test",
                    regions=[dict(path="test/Spec.js", role="body", ordinal=0, suffix="\n",
                                  text="function testFirst() {}")],
                ),
                "TEST-JS-2": dict(
                    kind="Test",
                    regions=[dict(path="test/Spec.js", role="body", ordinal=0, suffix="\n",
                                  text="function testSecond() {}")],
                ),
            },
            edges=[
                dict(id="e0", source="TEST-JS-1", target="FR-01", relation="verifies",
                     property="whole@1", context={"target": "javascript"}, standing="accepted",
                     origin="authored", basis={"case": "fixture"}),
                dict(id="e1", source="TEST-JS-2", target="FR-02", relation="verifies",
                     property="whole@1", context={"target": "javascript"}, standing="accepted",
                     origin="authored", basis={"case": "fixture"}),
            ],
        )
        sem_path = root / "specmake-data/metadata/semantic.json"
        sem_path.write_text(json.dumps(sem))
        receipt = root / "specmake-data/metadata/provenance/tests.json"
        receipt.write_bytes(b'{"result":"untouched"}')

        def run_test(*args, status=0):
            proc = subprocess.run(
                [sys.executable, str(ROOT / "implementations/python/specmake.py"), "test", *args],
                cwd=root, capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout)
            return proc.stdout + proc.stderr

        listed = run_test("FR-01", "--list")
        self.assertIn("TEST-JS-1 <- FR-01", listed)
        self.assertNotIn("RAN", listed)

        executed = run_test("FR-01")
        self.assertIn("RAN ['TEST-JS-1', 'test/Spec.js']", executed)
        self.assertEqual(receipt.read_bytes(), b'{"result":"untouched"}')

        sem_path.write_text(json.dumps(dict(version="1", nodes={}, edges=[])))
        empty = run_test("FR-01", status=1)
        self.assertIn("no tests discovered", empty)
