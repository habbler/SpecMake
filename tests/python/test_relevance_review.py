"""Independent omissions, evidence freshness and real index checks for AC-36 to AC-38."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from implementations.python import relevance, relevance_gate, relevance_review as review, specmake

ROOT = specmake.ROOT
CLI = [sys.executable, str(ROOT / "implementations/python/specmake.py")]


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        shutil.copytree(ROOT / "examples/relevance", self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".build", "__pycache__"))
        self.path = self.root / "metadata/relevance-evidence.json"
        self.data = dict(owners={"posting.py":"Gateway", "tests/python/test_billing.py":"Gateway"},
                         terms={}, history={})
        self.path.write_text(json.dumps(self.data))
        self.decisions = self.root / "metadata/relevance-decisions.json"

    def command(self, *args, ok=True):
        result = subprocess.run(args, cwd=self.root, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result.stdout + result.stderr

    def rows(self):
        return review.report(self.root, specmake.index)["findings"]

    def git(self, *args):
        return self.command("git", *args).strip()

    def init(self):
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.org")
        self.command(*CLI, "build")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        return self.git("rev-parse", "HEAD")

    def test_framework_omissions(self):
        graph, texts = relevance.snapshot(ROOT, specmake.index)
        model = json.loads((ROOT / "metadata/relevance.json").read_text())
        data = review.evidence(ROOT, ROOT, model, True)
        for key in ("BR-01", "BR-02", "BR-03", "BR-04", "BR-05", "BR-06"):
            self.assertTrue(graph["nodes"][key]["properties"]["relevancy"])
        for component, key in [("Repair","FR-27"), ("Graph","FR-27"),
                               ("Validators","FR-27"), ("Reports","FR-11"), ("Workspace","FR-12")]:
            change = {"scope":[{"component":component}]}
            row = relevance.compile_context(model, change, graph, texts)["entries"][key]
            self.assertIn(row["status"], ("partial", "throughout"))
            model["contexts"] = {k:v for k,v in model["contexts"].items()
                                 if (v["requirement"], v["component"]) != (key, component)}
            before = json.dumps(model)
            signal = "history" if key == "FR-12" else "text"
            self.assertIn(f"{key}:{signal}:{component}", review.findings(model, graph, texts, data))
            self.assertEqual(json.dumps(model), before)
        report = review.report(ROOT, specmake.index, True)
        self.assertEqual(report["unclassified"], [])
        self.assertFalse(review.violations(report["findings"], {}))

    def test_independent_signals(self):
        model = json.loads((self.root / "metadata/relevance.json").read_text())
        graph, texts = relevance.snapshot(self.root, specmake.index)
        data = review.evidence(self.root, self.root, model, False)
        texts["FR-03"] += " Handle ReversalRequest and use Journal."
        graph["nodes"]["FR-02"]["properties"]["relevancy"] = [
            {"process":"Cancel", "component":"Accounting"}]
        graph["edges"]["requires"] = dict(source="FR-02", target="FR-03",
                                            standing="accepted", relation="depends_on")
        rows = review.findings(model, graph, texts, data)
        for key in ("FM-01:implements:Gateway", "FM-01:verifies:Gateway", "FR-03:text:Journal",
                    "FR-03:interface:Ledger", "FR-02:process:Gateway", "FR-02:dependency:FR-03"):
            self.assertIn(key, rows)
        graph["edges"]["requires"]["standing"] = "proposed"
        self.assertNotIn("FR-02:dependency:FR-03", review.findings(model, graph, texts, data))
        self.data["owners"].pop("posting.py")
        self.path.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(ValueError, "missing component owner"):
            self.rows()

    def test_recorded_history(self):
        self.init()
        src = next((self.root / "specifications").glob("*.md"))
        self.data["owners"]["posting.py"] = "Ledger"
        self.path.write_text(json.dumps(self.data))
        for i in range(2):
            src.write_text(src.read_text().replace("## FR-03 ", "## FR-03 Changed "))
            with (self.root / "posting.py").open("a") as out:
                out.write("# changed\n")
            self.git("commit", "-qam", str(i))
        for rev, expected in (("HEAD", False), ("HEAD^", True)):
            raw = self.command(*CLI, "relevance-review", "--history", "HEAD", rev)
            self.data["history"] = json.loads(raw)
            self.path.write_text(json.dumps(self.data))
            self.assertEqual("FR-03:history:Ledger" in self.rows(), expected)

    def test_disposition_freshness(self):
        key = "FM-01:implements:Gateway"
        finding = self.rows()[key]
        self.assertEqual(finding["state"], "unreviewed")
        decision = dict(state="confirmed", reason="Posting belongs to the gateway.",
                        fingerprint=finding["fingerprint"])
        self.decisions.write_text(json.dumps({key:decision}))
        self.assertEqual(self.rows()[key]["state"], "confirmed")
        decision["state"] = "intentional"
        self.decisions.write_text(json.dumps({key:decision}))
        before = self.decisions.read_bytes()
        self.assertEqual(self.rows()[key]["state"], "intentional")
        self.assertEqual(before, self.decisions.read_bytes())
        self.path.write_text(json.dumps(self.data, sort_keys=True))
        self.assertEqual(self.rows()[key]["state"], "intentional")
        clause = next((self.root / "specifications").glob("*.md"))
        original = clause.read_text()
        clause.write_text(original.replace("Reversal invariant", "Updated invariant"))
        self.assertEqual(self.rows()[key]["state"], "obsolete")
        clause.write_text(original)
        self.assertEqual(self.rows()[key]["state"], "intentional")
        with (self.root / "posting.py").open("a") as out:
            out.write("# unrelated edit\n")
        self.assertEqual(self.rows()[key]["state"], "intentional")
        implementation = self.root / "posting.py"
        implementation.write_text(implementation.read_text().replace("return -amount", "return amount"))
        self.assertEqual(self.rows()[key]["state"], "obsolete")
        self.data["owners"]["posting.py"] = "Ledger"
        self.path.write_text(json.dumps(self.data))
        self.assertEqual(self.rows()[key]["state"], "obsolete")
        decision["reason"] = " "
        self.decisions.write_text(json.dumps({key:decision}))
        with self.assertRaisesRegex(ValueError, "invalid relevance decision"):
            self.rows()
        self.decisions.write_text('{"same":{}, "same":{}}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.rows()

    def test_incremental_review(self):
        config = self.root / "specmake.toml"
        with config.open("a") as file:
            file.write('\n[relevance]\nmode="incremental"\nreview=true\n')
        base = self.init()
        self.command(*CLI, "hooks", "run")
        rows = self.rows()
        self.assertTrue(review.violations(rows, {}))
        self.assertFalse(review.violations(rows, rows))
        changed = {k:dict(v, fingerprint="f"*64) for k,v in rows.items()}
        self.assertTrue(review.violations(rows, changed))
        self.assertTrue(review.violations({"other":next(iter(rows.values()))}, rows))
        self.assertTrue(review.violations(rows, {k:dict(v, state="intentional") for k,v in rows.items()}))
        self.data["terms"] = {"Ledger":["Issuing"]}
        self.path.write_text(json.dumps(self.data))
        self.git("add", ".")
        self.path.write_text("{}")
        local = self.command(*CLI, "hooks", "run", ok=False)
        ci = self.command(*CLI, "hooks", "run", "--base", base, ok=False)
        for result in (local, ci):
            self.assertIn("FR-03:text:Ledger: unreviewed", result)
        self.path.write_text(json.dumps(self.data))
        key = "FR-03:text:Ledger"
        digest = self.rows()[key]["fingerprint"]
        for state, fingerprint, ok in [("intentional",digest,True), ("confirmed",digest,False),
                                        ("intentional","0"*64,False)]:
            self.decisions.write_text(json.dumps({key:dict(state=state, reason="Separate ledger review.",
                                                           fingerprint=fingerprint)}))
            self.git("add", ".")
            self.command(*CLI, "hooks", "run", "--base", base, ok=ok)
        self.assertTrue(relevance_gate.violations(self.root, specmake.index, None))
        # Isolate complete review from missing legacy coverage.
        config.write_text(config.read_text().replace("incremental", "complete"))
        tags = self.root / "metadata/semantic.json"
        semantic = json.loads(tags.read_text())
        semantic["nodes"]["NFR-01"] = {"properties":{"relevancy":[{"process":"Invoice"}]}}
        tags.write_text(json.dumps(semantic))
        self.decisions.unlink()
        self.git("add", ".")
        self.assertIn("unreviewed relevance finding", self.command(*CLI, "hooks", "run", ok=False))
