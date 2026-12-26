"""Exercise the CLI against two committed revisions and successive local edits."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from implementations.python import project, specmake, observations, vocabulary


def link(key, src, dst, rel):
    return dict(
        id=key,
        source=src,
        target=dst,
        relation=rel,
        property="title@1",
        context={"target": "python"},
        standing="accepted",
        origin="authored",
        basis={"case": "fixture"},
    )


class Queries(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        project.initialize(self.root, False)
        self.file = self.root / "specmake-data/metadata/semantic.json"
        self.nodes = {
            k: dict(kind=kind, title="same")
            for k, kind in zip(
                "ABCPRS",
                ["Requirement", "Requirement", "Implementation", "Predicate", "Assertion", "Test"],
            )
        }
        self.edges = [
            link("contract", "C", "P", "implements"),
            link("intent", "P", "A", "formalizes"),
        ]
        self.data = dict(
            version="1", nodes=self.nodes, edges=self.edges, environment={"switch": True}, reads={}
        )
        self.schema = vocabulary.registry()

    def graph(self, *args, fail=False):
        self.file.write_text(json.dumps(self.data))
        run = subprocess.run(
            [sys.executable, specmake.__file__, "graph", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        if fail:
            self.assertNotEqual(run.returncode, 0)
            return run.stderr + run.stdout
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout if "--text" in args else json.loads(run.stdout)

    def commit(self):
        self.file.write_text(json.dumps(self.data))
        for args in (
            ["init", "-q"],
            ["add", "."],
            [
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@example.invalid",
                "commit",
                "-qm",
                "fixture",
            ],
        ):
            subprocess.run(["git", *args], cwd=self.root, check=True)

    def test_history(self):
        self.commit()
        self.edges[0]["standing"] = "deferred"
        del self.nodes["R"]
        self.commit()
        self.edges[0]["standing"] = "rejected"
        why = self.graph("why", "A", "C", "--reverse", "--at", "HEAD~1")
        self.assertEqual([e["id"] for e in why["steps"]], ["intent", "contract"])
        self.assertEqual(why["steps"][0]["observation"], "same")
        self.assertEqual(why["status"], "complete")
        plan = self.graph("changes", "--since", "HEAD~1", "--at", "HEAD")
        self.assertEqual(plan["baseline"], why["revision"])
        self.assertEqual(plan["removed_assertions"], ["R"])
        self.assertEqual(plan["orphaned_links"], ["contract"])
        self.assertEqual(plan["decisions"]["contract"]["after"]["standing"], "deferred")
        self.assertEqual(plan["recheck"]["C"][0]["before"]["value"], "same")
        self.assertIn("C python contract", self.graph("changes", "--since", "HEAD~1", "--text"))
        self.assertEqual(
            self.graph("changes", "--since", "HEAD")["decisions"]["contract"]["after"]["standing"],
            "rejected",
        )
        self.assertIn("cannot read", self.graph("snapshot", "--at", "missing-ref", fail=True))

    def test_scope(self):
        gap = self.graph("gaps", "--target", "python")
        self.assertIn("B", gap["without_implementation_path"])
        self.assertNotIn("A", gap["without_implementation_path"])
        self.assertIn("A", self.graph("gaps", "--target", "other")["without_implementation_path"])
        none = self.graph("why", "C", "A", "--target", "other")
        self.assertFalse(none["found"])
        self.assertEqual(none["excluded"]["C"][0]["reason"], "target")
        self.assertEqual(none["status"], "complete")
        self.assertEqual(self.graph("why", "C", "A", "--depth", "1")["status"], "unknown")
        self.assertIn("contract", self.graph("why", "C", "A", "--text"))

    def read(self, name, expr, consumer="S"):
        self.data["reads"][name] = dict(
            consumer=consumer, target="python", version="1", select=expr
        )

    def step(self):
        warm = self.graph("snapshot", "--audit")
        cold = self.graph("snapshot", "--cold")
        self.assertEqual(warm, cold)
        if hasattr(self, "previous"):
            self.assertEqual(
                observations.compare(self.previous, warm, self.schema),
                observations.compare(self.previous, cold, self.schema),
            )
        self.previous = warm
        return warm

    def test_switch(self):
        self.read(
            "choice",
            {
                "if": {"environment": "switch"},
                "equals": True,
                "then": {"node": "A", "property": "title@1"},
                "else": {"node": "B", "property": "title@1"},
            },
        )
        self.read("downstream", {"query": "choice"}, "R")
        a = self.step()
        self.data["environment"]["switch"] = 1
        b = self.step()
        plan = observations.compare(a, b, self.schema)
        self.assertFalse(plan["recheck"])
        self.assertEqual(
            plan["query_changes"]["choice"]["after"]["active"][-1]["selector"]["node"], "B"
        )
        self.nodes["A"]["title"] = "inactive"
        c = self.step()
        self.assertNotIn("S", observations.compare(b, c, self.schema)["recheck"])
        self.nodes["B"]["title"] = "active"
        d = self.step()
        self.assertEqual(set(observations.compare(c, d, self.schema)["recheck"]), {"S", "R"})
        self.assertFalse(observations.compare(c, d, self.schema, "other")["recheck"])
        self.data["reads"]["choice"]["version"] = "2"
        self.assertIn("S", observations.compare(d, self.step(), self.schema)["recheck"])

    def test_collection(self):
        self.read("functions", {"members": {"kind": "Function"}})
        self.read("optional", {"exists": "X"}, "R")
        a = self.step()
        self.assertEqual(a["reads"]["functions"]["output"]["value"], [])
        self.assertIs(a["reads"]["optional"]["output"]["value"], False)
        self.nodes["X"] = dict(kind="Function")
        b = self.step()
        self.assertEqual(set(observations.compare(a, b, self.schema)["recheck"]), {"S", "R"})
        self.assertEqual(
            self.graph("reads", "functions")["reads"]["functions"]["output"]["value"], ["X"]
        )
        self.read("missing", {"environment": "unknown"})
        c = self.step()
        self.assertTrue(observations.compare(c, c, self.schema)["wider_check_required"])
        self.read("cycle", {"query": "cycle"})
        self.assertIn("cyclic", self.graph("reads", fail=True))

    def test_removed_edge(self):
        before = self.step()
        self.edges.pop(0)
        after = self.step()
        self.assertEqual(before["nodes"], after["nodes"])
        plan = observations.compare(before, after, self.schema, "python")
        self.assertEqual(plan["orphaned_links"], ["contract"])
        self.assertEqual(set(plan["recheck"]), {"C"})
        self.assertEqual(plan["recheck"]["C"][0]["before"]["subject"], "P")
        self.assertIsNone(plan["recheck"]["C"][0]["after"])
        other = observations.compare(before, after, self.schema, "other")
        self.assertEqual(other["orphaned_links"], [])
        self.assertFalse(other["recheck"])

    def test_retired_member(self):
        self.read("functions", {"members": {"kind": "Function"}})
        self.nodes["X"] = dict(kind="Function")
        before = self.step()
        self.assertEqual(before["reads"]["functions"]["output"], {"state": "known", "value": ["X"]})
        self.nodes["X"]["retired"] = True
        retired = self.step()
        self.assertEqual(retired["nodes"]["X"]["resolution"], "retired")
        self.assertEqual(retired["reads"]["functions"]["output"], {"state": "known", "value": []})
        self.assertIn("S", observations.compare(before, retired, self.schema)["recheck"])
        del self.nodes["X"]
        removed = self.step()
        self.assertNotIn("S", observations.compare(retired, removed, self.schema)["recheck"])

    def test_incomplete_absence(self):
        self.read("optional", {"exists": "X"}, "R")
        absent = self.step()
        self.assertIs(absent["reads"]["optional"]["output"]["value"], False)
        self.data["python"] = ["missing/*.py"]
        partial = self.step()
        self.assertTrue(partial["diagnostics"])
        query = partial["reads"]["optional"]
        self.assertEqual(query["output"]["state"], "unknown")
        self.assertEqual(query["active"][0]["observation"], query["output"])
        plan = observations.compare(absent, partial, self.schema)
        self.assertIn("R", plan["recheck"])
        self.assertTrue(plan["wider_check_required"])
        del self.data["python"]
        recovered = self.step()
        self.assertFalse(recovered["diagnostics"])
        self.assertEqual(recovered["reads"]["optional"], absent["reads"]["optional"])
        self.assertIn("R", observations.compare(partial, recovered, self.schema)["recheck"])

    def test_signature(self):
        self.data["python"] = ["*.py"]
        file = self.root / "logic.py"
        file.write_text("def balance(a,b): return a==b\n")
        for key, prop in [("interface", "signature@1"), ("claim", "content@1")]:
            self.read(
                key, {"node": "logic.balance", "property": prop}, "R" if key == "interface" else "S"
            )
        a = self.step()
        file.write_text("def balance(a,b): return a<=b\n")
        plan = observations.compare(a, self.step(), self.schema)
        self.assertEqual(set(plan["recheck"]), {"S"})
        self.assertFalse(plan["wider_check_required"])
