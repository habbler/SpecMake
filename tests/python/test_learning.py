"""AC-43: challenge proposals against immutable Git inputs and independent review."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def observation(**changes):
    item = dict(kind="type", key="billing.Currency", value="Constraint", provider="agent",
                version="1", locator="billing.csv#2", premises=["FR-01"],
                question="Which postings share a unit?", example="EUR plus EUR",
                counterexample="EUR plus GBP")
    item.update(changes)
    return item


class Learning(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(ROOT / "examples/relevance", self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".build", "__pycache__"))
        self.meta = self.root / "metadata"
        self.log = self.meta / "learning-reviews.json"
        self.write("learning-reviewers", {"reviewers": ["maintainer"]})
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.org")
        self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, text=True).strip()

    def commit(self):
        self.git("add", "metadata", "specmake.toml", "specifications", "posting.py", "tests")
        self.git("commit", "-qm", "snapshot")

    def write(self, name, data):
        (self.meta / (name + ".json")).write_text(json.dumps(data))

    def learn(self, *items, at="HEAD", fail=False):
        (self.root / "incoming.json").write_text(json.dumps({"observations": items}))
        run = subprocess.run([sys.executable, "-B", str(ROOT / "implementations/python/specmake.py"),
                              "learn", "incoming.json", "--at", at], cwd=self.root,
                             text=True, capture_output=True)
        self.assertEqual(run.returncode, 2 if fail else 0, run.stderr)
        return run.stderr if fail else json.loads(run.stdout)

    def decide(self, entry, state, reviewer="maintainer", **extra):
        history = json.loads(self.log.read_text()) if self.log.exists() else {"events": []}
        history["events"].append(dict(proposal=entry["proposal"], state=state,
                                      reviewer=reviewer, reason="Reviewed the independent case", **extra))
        self.write("learning-reviews", history)
        self.commit()

    def test_owner_omission(self):
        data = json.loads((self.meta / "semantic.json").read_text())
        del data["nodes"]["FM-01"]
        self.write("semantic", data)
        self.write("relevance-evidence", {"owners": {"posting.py": "Ledger",
                   "tests/python/test_billing.py": "Gateway"}, "terms": {}, "history": {}})
        self.commit()
        before = self.git("status", "--porcelain", "--untracked-files=no")
        rows = self.learn()["proposals"]
        real = rows["classification:FM-01:Ledger"]
        self.assertEqual(real["validation"], "valid")
        self.assertEqual(real["standing"], "proposed")
        self.assertIn("FM-01", real["impact"])
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=no"), before)
        self.assertFalse((self.root / ".build").exists())
        misleading = rows["classification:FM-01:Gateway"]
        self.decide(misleading, "intentional")
        self.assertEqual(self.learn()["proposals"][misleading["id"]]["standing"], "intentional")
        self.assertNotIn("FM-01", json.loads((self.meta / "semantic.json").read_text())["nodes"])

    def test_independent_decision(self):
        item = observation()
        key = "type:billing.Currency"
        entry = self.learn(item)["proposals"][key]
        self.assertEqual(entry["validation"], "valid")
        self.assertFalse(entry["eligible"])
        self.decide(entry, "approved")
        current = self.learn(item, item)["proposals"][key]
        self.assertTrue(current["eligible"])
        for change in (dict(version="2"), dict(locator="another"), dict(value="Artifact"),
                       dict(counterexample="mismatched unit")):
            row = self.learn(observation(**change))["proposals"][key]
            self.assertEqual(row["standing"], "reopened")
            self.assertFalse(row["eligible"])
        absent = self.learn()["proposals"][key]
        self.assertEqual(absent["standing"], "reopened")
        self.assertFalse(absent["eligible"])
        (self.root / "posting.py").write_text("changed = True\n")
        self.commit()
        self.assertEqual(self.learn(item)["proposals"][key]["standing"], "reopened")

    def test_history(self):
        item = observation()
        key = "type:billing.Currency"
        initial = self.git("rev-parse", "HEAD")
        first = self.learn(item)["proposals"][key]
        self.decide(first, "rejected")
        rejected = self.git("rev-parse", "HEAD")
        self.decide(first, "superseded", replacement="type:billing.Unit")
        self.decide(first, "retired")
        self.assertEqual(self.learn(item, at=initial)["proposals"][key]["standing"], "proposed")
        self.assertEqual(self.learn(item, at=rejected)["proposals"][key]["standing"], "rejected")
        report = self.learn(item)
        self.assertEqual([e["state"] for e in report["history"]], ["rejected", "superseded", "retired"])
        self.assertEqual(report["proposals"][key]["standing"], "retired")
        self.assertEqual(report["snapshot"], first["proposal"]["base"])
        self.write("learning-reviews", {"events": []})
        self.commit()
        self.assertIn("append", self.learn(item, fail=True))

    def test_invalid_isolation(self):
        baseline = self.learn()["snapshot"]
        for item in (observation(key="Entity"), observation(value="Missing"),
                     observation(kind="relation", value={"source": "Bad", "target": "Wrong", "role": "read"})):
            result = self.learn(item)
            row, = result["proposals"].values()
            self.assertEqual(row["validation"], "invalid")
            self.assertFalse(row["eligible"])
            self.assertEqual(result["snapshot"], baseline)
        conflict = self.learn(observation(), observation(value="Artifact"))
        self.assertEqual(conflict["proposals"]["type:billing.Currency"]["validation"], "invalid")
        self.assertEqual(self.learn()["snapshot"], baseline)

    def test_no_self_approval(self):
        self.learn(observation(standing="approved"), fail=True)
        item = observation(provider="maintainer")
        entry = self.learn(item)["proposals"]["type:billing.Currency"]
        self.decide(entry, "approved")
        self.assertIn("independent", self.learn(item, fail=True))

    def test_unresolved(self):
        item = observation(premises=["not-here", "also-missing"])
        entry = self.learn(item)["proposals"]["type:billing.Currency"]
        self.assertEqual(entry["validation"], "unknown")
        self.assertEqual(set(entry["unresolved"]), set(item["premises"]))
        self.decide(entry, "approved")
        self.assertFalse(self.learn(item)["proposals"]["type:billing.Currency"]["eligible"])

    def test_other_candidates(self):
        relation = observation(kind="relation", key="billing.requires",
                               value={"source": "Requirement", "target": "Entity", "role": "read"})
        mapping = observation(kind="mapping", key="map1",
                              value={"source": "FR-02", "target": "FM-01", "relation": "depends_on"})
        capability = observation(kind="capability", key="summarize", value={
            "inputs": {"a": "Artifact"}, "outputs": {"b": "Documentation"}, "effects": ["read"]})
        constraint = observation(kind="constraint", key="missing", value={
            "scope": "billing", "universe": {"T": ["A"]}, "relations": {"seen": ["T"]},
            "complete": [], "facts": [], "rules": {"missing": {"head": None, "when": [],
            "unless": [["seen", "A"]], "version": 1, "source": "example", "evidence": ["FR-01"]}}})
        rows = self.learn(relation, mapping, capability, constraint)["proposals"]
        self.assertEqual(rows["constraint:missing"]["validation"], "unknown")
        for key in ("relation:billing.requires", "mapping:map1", "capability:summarize"):
            self.assertEqual(rows[key]["validation"], "valid")
            self.assertFalse(rows[key]["eligible"])

    def test_uncommitted_review(self):
        item = observation()
        key = "type:billing.Currency"
        entry = self.learn(item)["proposals"][key]
        fake = dict(proposal=entry["proposal"], reviewer="agent", state="approved", reason="trust me")
        self.write("learning-reviews", {"events": [fake]})
        self.assertFalse(self.learn(item)["proposals"][key]["eligible"])
        self.write("learning-reviewers", {"reviewers": ["agent"]})
        self.commit()
        self.assertIn("independent", self.learn(item, fail=True))
