"""Independent omissions, evidence freshness and real index checks for AC-36 to AC-38."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from implementations.python import relevance, relevance_gate, relevance_review as review, specmake
from tests.python.mutation_fixture import install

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
        install(self.root)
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
            self.command(*CLI, "mutation", "run", "--base", base)
            self.git("add", "metadata/provenance/mutation.json")
            result = self.command(*CLI, "hooks", "run", "--base", base, ok=ok)
            if not ok:
                expected = "confirmed" if fingerprint == digest else "obsolete"
                self.assertIn(f"{key}: {expected} relevance finding", result)
                self.assertNotIn("mutation:", result)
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

    def test_region_scoped_witness_preserves_comments(self):
        spans = {
            "hs-reverse": (
                "src/Ledger.hs",
                "module Ledger where\n\n-- unrelated helper above\nissueEntry :: Int -> Int\nissueEntry n = n + 1\n\n",
                "{-@ reverseEntry :: n:Int -> {v:Int | v == -n} @-}\nreverseEntry :: Int -> Int\nreverseEntry n = negate n",
                "\n\n-- unrelated footer\nauditNote :: String\nauditNote = \"ok\"\n",
            ),
            "shen-reverse": (
                "src/lower.shen",
                "(define other-entry\n  X -> (+ X 1))\n\n",
                "\\* contract: negates amount *\\\n(define reverse-entry\n  Amount -> (- 0 Amount))",
                "\n\n(define trailing-entry\n  X -> X)\n",
            ),
            "c-reverse": (
                "src/jit.c",
                "/* helper above */\nint issue_entry(int n) { return n + 1; }\n\n",
                "/*@ ensures \\result == -amount; */\nint reverse_entry(int amount) { return -amount; }",
                "\n\n/* footer */\nint trailing_entry(int n) { return n; }\n",
            ),
            "js-reverse": (
                "src/post.js",
                "// helper above\nexport function issueEntry(n) { return n + 1; }\n\n",
                "/** @param {number} amount @returns {number} */\nexport function reverseEntry(amount) { return -amount; }",
                "\n\n// footer\nexport function trailingEntry(n) { return n; }\n",
            ),
            "dsl-reverse": (
                "rules/posting.dsl",
                "# rule above\nrule issue(n) = n + 1\n\n",
                "# contract: negate amount\nrule reverse(amount) = -amount",
                "\n\n# rule below\nrule trail(n) = n\n",
            ),
        }
        semantic_path = self.root / "metadata/semantic.json"
        semantic_data = json.loads(semantic_path.read_text())
        for node_id, (rel_path, before, body, after) in spans.items():
            target = self.root / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(before + body + after, encoding="utf-8")
            self.data["owners"][rel_path] = "Gateway"
            semantic_data["nodes"][node_id] = {
                "kind": "Function",
                "regions": [{
                    "path": rel_path,
                    "role": "declaration",
                    "ordinal": 0,
                    "prefix": "\n",
                    "suffix": "\n",
                    "text": body,
                }],
            }
            semantic_data["edges"].append({
                "id": f"{node_id}-FM-01",
                "source": node_id,
                "target": "FM-01",
                "relation": "implements",
                "standing": "accepted",
                "origin": "authored",
                "property": "whole@1",
                "context": {"target": "multi"},
                "basis": {"decision": "FM-01"},
            })
        self.path.write_text(json.dumps(self.data))
        semantic_path.write_text(json.dumps(semantic_data))

        key = "FM-01:implements:Gateway"
        finding = self.rows()[key]
        for _, (rel_path, _, _, _) in spans.items():
            self.assertTrue(any(rel_path in item for item in finding["evidence"]), rel_path)
        decision = dict(state="intentional", reason="Multi-language gateway spans reviewed.",
                        fingerprint=finding["fingerprint"])
        self.decisions.write_text(json.dumps({key: decision}))
        self.assertEqual(self.rows()[key]["state"], "intentional")

        # Edits above and below anchored spans shift offsets/lines without changing witnesses.
        for _, (rel_path, before, body, after) in spans.items():
            target = self.root / rel_path
            target.write_text(before + "/* shift */\n\n" + body + "\n\n/* tail */\n" + after, encoding="utf-8")
        shifted = self.rows()[key]
        self.assertEqual(shifted["state"], "intentional")
        self.assertEqual(shifted["fingerprint"], finding["fingerprint"])

        # Editing only a comment/annotation inside an anchored Haskell span marks decision obsolete.
        hs_path, hs_before, hs_body, hs_after = spans["hs-reverse"]
        hs_edited = hs_body.replace("v == -n", "v == n")
        (self.root / hs_path).write_text(hs_before + "/* shift */\n\n" + hs_edited + "\n\n/* tail */\n" + hs_after,
                                         encoding="utf-8")
        semantic_data["nodes"]["hs-reverse"]["regions"][0]["text"] = hs_edited
        semantic_path.write_text(json.dumps(semantic_data))
        hs_row = self.rows()[key]
        self.assertNotEqual(hs_row["fingerprint"], finding["fingerprint"])
        self.assertEqual(hs_row["state"], "obsolete")

        # Restore Haskell span and verify editing only a Shen comment inside its span also marks obsolete.
        (self.root / hs_path).write_text(hs_before + "/* shift */\n\n" + hs_body + "\n\n/* tail */\n" + hs_after,
                                         encoding="utf-8")
        semantic_data["nodes"]["hs-reverse"]["regions"][0]["text"] = hs_body
        semantic_path.write_text(json.dumps(semantic_data))
        self.assertEqual(self.rows()[key]["state"], "intentional")

        shen_path, shen_before, shen_body, shen_after = spans["shen-reverse"]
        shen_edited = shen_body.replace("negates amount", "keeps amount")
        (self.root / shen_path).write_text(
            shen_before + "/* shift */\n\n" + shen_edited + "\n\n/* tail */\n" + shen_after,
            encoding="utf-8",
        )
        semantic_data["nodes"]["shen-reverse"]["regions"][0]["text"] = shen_edited
        semantic_path.write_text(json.dumps(semantic_data))
        shen_row = self.rows()[key]
        self.assertNotEqual(shen_row["fingerprint"], finding["fingerprint"])
        self.assertEqual(shen_row["state"], "obsolete")
