"""Independent finite reference checks for FR-41, FM-25 and AC-42."""
import copy
import itertools
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def rule(head, when, unless=None):
    return dict(version=1, source="fixture", evidence=["AC-42"], head=head,
                when=when, unless=unless or [])


def paths():
    return dict(scope="graph", universe={"Vertex": list("ABC")},
                relations={"edge": ["Vertex", "Vertex"], "reach": ["Vertex", "Vertex"]},
                complete=["edge", "reach"], facts=[["edge", "A", "B"], ["edge", "B", "C"],
                                                   ["edge", "C", "A"]],
                rules={"base": rule(["reach", "?x", "?y"], [["edge", "?x", "?y"]]),
                       "step": rule(["reach", "?x", "?z"],
                                    [["reach", "?x", "?y"], ["edge", "?y", "?z"]])})


def ownership():
    return dict(scope="billing", universe={"Component": ["Ledger", "Journal"], "Module": ["post"]},
                relations={"owns": ["Component", "Module"], "implements": ["Module"],
                           "uncovered": ["Component"]},
                complete=["owns", "uncovered"], facts=[["owns", "Ledger", "post"]],
                rules={"missing": rule(["uncovered", "?c"], [["owns", "?c", "?m"]],
                                        [["implements", "?m"]]),
                       "coverage": rule(None, [["uncovered", "?c"]])})


def reachable(edges):
    # Enumerate walks of lengths one through |V|, including nonempty cycles.
    result = set()
    for n in range(2, 5):
        for walk in itertools.product("ABC", repeat=n):
            if all(pair in edges for pair in zip(walk, walk[1:])):
                result.add((walk[0], walk[-1]))
    return result


class Rules(unittest.TestCase):
    def test_fixed_point(self):
        from implementations.python import rules
        doc = paths()
        for remove in (False, True):
            if remove:
                doc["facts"].remove(["edge", "B", "C"])
            expected = reachable({tuple(f[1:]) for f in doc["facts"]})
            warm = rules.evaluate(doc)
            self.assertEqual(warm, rules.evaluate(doc, cold=True))
            self.assertEqual({tuple(d["atom"][1:]) for d in warm["derived"]}, expected)
            self.assertEqual(len(expected), 3 if remove else 9)
            self.assertTrue(all(d["when"] and d["version"] == 1 for d in warm["derived"]))
        doc["rules"]["step"]["version"] = 2
        doc["rules"]["step"]["when"] = [["edge", "?x", "?z"]]
        self.assertEqual(rules.evaluate(doc), rules.evaluate(doc, cold=True))
        self.assertEqual(len(rules.evaluate(doc)["derived"]), 2)

    def test_completeness(self):
        from implementations.python import rules
        doc = ownership()
        self.assertEqual(rules.evaluate(doc)["constraints"]["coverage"]["status"], "unknown")
        self.assertEqual(rules.evaluate(doc)["derived"], [])
        doc["complete"].append("implements")
        result = rules.evaluate(doc)
        self.assertEqual(result["constraints"]["coverage"]["status"], "violation")
        self.assertEqual(result["derived"][0]["atom"], ["uncovered", "Ledger"])
        self.assertEqual(result["derived"][0]["unless"], [["implements", "post"]])
        doc["facts"].append(["implements", "post"])
        self.assertEqual(rules.evaluate(doc)["constraints"]["coverage"]["status"], "clear-in-scope")
        doc["facts"].pop()
        doc["complete"].remove("implements")
        self.assertEqual(rules.evaluate(doc)["constraints"]["coverage"]["status"], "unknown")

    def test_invalid_rules(self):
        from implementations.python import rules
        for bad in (rule(["uncovered", "?m"], [["implements", "?m"]]),
                    rule(["uncovered", "?c"], [["implements", "?m"]]),
                    rule(["uncovered", "?c"], [["owns", "?c", "?m"]], [["uncovered", "?c"]]),
                    rule(None, [["owns", "?c", "?m"]], [["implements", "?other"]])):
            doc = ownership()
            doc["rules"]["bad"] = bad
            with self.assertRaises(ValueError):
                rules.evaluate(doc)
        doc = ownership()
        doc["facts"].append(["owns", "post", "Ledger"])
        with self.assertRaises(ValueError):
            rules.evaluate(doc)

    def test_uncertain_solver(self):
        from implementations.python import rules
        doc = ownership()
        doc["complete"].append("implements")
        for reason in ("timeout", "unsupported"):
            doc["unknown"] = [{"atom": ["implements", "post"], "reason": reason}]
            result = rules.evaluate(doc)
            self.assertEqual(result["constraints"]["coverage"]["status"], "unknown")
            self.assertEqual(result["derived"], [])
            self.assertEqual(result["unknown"], doc["unknown"])
        doc["rules"]["inverse"] = rule(["implements", "post"], [["owns", "Ledger", "post"]],
                                       [["uncovered", "Ledger"]])
        with self.assertRaises(ValueError):
            rules.evaluate(doc)

    def test_separate_support(self):
        from implementations.python import rules
        doc = paths()
        doc["facts"].append(["reach", "A", "B"])
        original = copy.deepcopy(doc)
        result = rules.evaluate(doc)
        self.assertEqual(doc, original)
        self.assertIn(["reach", "A", "B"], result["authored"])
        self.assertIn(["reach", "A", "B"], [d["atom"] for d in result["derived"]])
        doc["denied"] = [["reach", "C", "B"]]
        result = rules.evaluate(doc)
        self.assertEqual(result["status"], "contradiction")
        self.assertEqual(result["contradictions"], doc["denied"])
        self.assertFalse(result["verified"])

    def test_cli_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            doc = paths()
            doc["relations"]["depends_on"] = ["Vertex", "Vertex"]
            doc["rules"]["dependency"] = rule(["depends_on", "?x", "?y"], [["reach", "?x", "?y"]])
            (root / "rules.json").write_text(json.dumps(doc))
            (root / "mandatory").write_text("pending")
            before = {p: p.read_bytes() for p in root.iterdir()}
            run = subprocess.run([sys.executable, "-B", str(ROOT / "implementations/python/specmake.py"),
                                  "rules", "rules.json"], cwd=root, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            result = json.loads(run.stdout)
            self.assertTrue(any(d["rule"] == "dependency" for d in result["derived"]))
            self.assertFalse(result["verified"])
            self.assertEqual(before, {p: p.read_bytes() for p in root.iterdir()})

    def test_mandatory_validator(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copytree(ROOT / "examples/revalidation", root, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(".build"))
            cmd = [sys.executable, "-B", str(ROOT / "implementations/python/specmake.py")]
            (root / "candidate.py").write_text("def accepts(d, c): return True\n")
            doc = dict(scope="ledger", universe={"Claim": ["Balance", "Amount"]},
                       relations={"depends_on": ["Claim", "Claim"]}, complete=[], facts=[],
                       rules={"proposal": rule(["depends_on", "Balance", "Amount"], [])})
            (root / "proposal.json").write_text(json.dumps(doc))
            out = subprocess.check_output(cmd + ["rules", "proposal.json"], cwd=root)
            self.assertEqual(json.loads(out)["derived"][0]["atom"], ["depends_on", "Balance", "Amount"])
            run = subprocess.run(cmd + ["verify", "--affected"], cwd=root, capture_output=True, text=True)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertIn("running balance", run.stdout + run.stderr)
            receipts = json.loads((root / "metadata/provenance/validators.json").read_text())
            self.assertEqual(receipts["balance"]["result"], "failed")
            self.assertEqual(receipts["balance"]["witness"]["subject"], "candidate")

    def test_strata(self):
        from implementations.python import rules
        doc = ownership()
        doc["complete"].append("implements")
        doc["relations"]["classified"] = ["Component"]
        doc["rules"]["opposite"] = rule(["classified", "?c"], [["owns", "?c", "?m"]],
                                        [["uncovered", "?c"]])
        doc["unknown"] = [dict(atom=["implements", "post"], reason="timeout")]
        self.assertEqual(rules.evaluate(doc)["derived"], [])
        doc["unknown"] = []
        doc["facts"].append(["implements", "post"])
        self.assertEqual([x["atom"] for x in rules.evaluate(doc)["derived"]], [["classified", "Ledger"]])
