import contextlib
import io
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import (
    explorer,
    observations,
    project,
    python_facts,
    regions,
    repair,
    semantic,
    specmake,
    vocabulary,
)


def edge(key, source, target, relation="depends_on", prop="whole@1"):
    return dict(
        id=key,
        source=source,
        target=target,
        relation=relation,
        property=prop,
        context={},
        standing="accepted",
        origin="authored",
        basis={"rule": "fixture"},
    )


class Graph(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        self.area = self.root / "specmake-data"
        self.path = self.area / "metadata/semantic.json"
        self.db = self.area / ".build/semantic.sqlite"
        self.data = {"version": "1"}
        self.schema = vocabulary.registry()
        self.source = self.area / "specifications/ledger.md"
        self.source.write_text(
            "## BR-01 Intent\nBalance\n## FR-01 Rule\nExact\n## FM-01 Predicate\nEquality\n"
        )
        (self.area / "metadata/dependencies/trace.json").write_text(
            '{"FR-01":["BR-01"],"FM-01":["FR-01"]}'
        )

    def graph(self, **kwargs):
        self.path.write_text(json.dumps(self.data))
        return semantic.snapshot(self.root, specmake.index(self.root), **kwargs)

    def cli(self, *args):
        with patch.object(sys, "argv", ["specmake", "--project", str(self.root), *args]):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(specmake.main(), 0)
                return json.loads(out.getvalue())

    def test_profile(self):
        self.data.update(
            vocabulary={"version": "1", "parents": {"money.Currency": "Constraint"}},
            nodes={"Policy": {"kind": "money.Currency"}},
            edges=[edge("valid", "Policy", "FM-01", "constrains")],
        )
        graph = self.graph()
        self.assertIn("valid", graph["edges"])
        for bad in [
            {"Entity": "Constraint"},
            {"money.A": "money.B", "money.B": "money.A"},
            {"money.A": "Missing"},
            {"money.A": ["Entity", "Type"]},
        ]:
            self.data["vocabulary"]["parents"] = bad
            with self.assertRaises(ValueError):
                self.graph()
        self.path.write_text('{"version":"1","version":"2"}')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            vocabulary.load(self.path)
        with self.assertRaisesRegex(ValueError, "version"):
            vocabulary.registry({"version": "2"})
        self.data = dict(
            version="1",
            edges=[
                edge("bad", "FM-01", "BR-01", "calls"),
                edge("missing", "FR-01", "BR-01", "unknown"),
            ],
        )
        with self.assertRaises(ValueError) as problem:
            self.graph()
        self.assertIn("edges[0]", str(problem.exception))
        self.assertIn("edges[1]", str(problem.exception))
        self.data["edges"] = [
            dict(edge("malformed", "FR-01", "BR-01"), basis=None, origin="inferred")
        ]
        with self.assertRaisesRegex(ValueError, "provenance"):
            self.graph()
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(
                {k for (k,) in db.execute("SELECT id FROM edges")}, set(graph["edges"])
            )

    def test_import(self):
        rows = specmake.index(specmake.ROOT)
        self.assertEqual(
            sorted((r["id"], dep) for r in rows for dep in r["depends"]),
            sorted((e["source"], e["target"]) for e in semantic.legacy(rows)),
        )
        self.data["edges"] = [
            edge("p1", "FR-01", "BR-01", prop="content@1"),
            edge("p2", "FR-01", "BR-01", prop="title@1"),
        ]
        g = self.graph()
        self.assertEqual(len(g["edges"]), 4)
        for reverse in [True, False]:
            for key in g["nodes"]:
                old = {p[-1] for p in project.trace(specmake.index(self.root), key, reverse)}
                self.assertEqual(set(semantic.query(g, key, reverse=reverse)["paths"]), old)
        self.data["edges"][1]["target"] = "Missing"
        g = self.graph()
        self.assertEqual(g["gaps"][0]["endpoint"], "Missing")
        self.assertEqual(semantic.query(g, "FR-01")["status"], "partial")
        self.assertEqual(len(self.cli("graph", "pairs")), 2)

    def test_external(self):
        path = self.root / "a.txt"
        path.write_text("start amount end")
        r = regions.anchor(self.root, "a.txt", 6, 12)
        r["search"] = ["*.txt"]
        node = {"kind": "Expression", "regions": [r]}
        self.data["nodes"] = {"Part": node}
        path.rename(self.root / "b.txt")
        (self.root / "b.txt").write_text("€start amount end")
        got = self.graph()["nodes"]["Part"]["regions"][0]["selected"]
        self.assertEqual((got["path"], got["start"], got["column"]), ("b.txt", 9, 8))
        path.write_text("start amount end")
        self.assertEqual(self.graph()["nodes"]["Part"]["resolution"], "ambiguous")
        path.unlink()
        node["regions"].append(dict(text="absent", path="b.txt", role="guard", ordinal=1))
        got = self.graph()["nodes"]["Part"]["regions"][1]
        self.assertEqual((got["resolution"], got["role"], got["ordinal"]), ("missing", "guard", 1))
        node["regions"] = [dict(r, digest="old")]
        self.assertEqual(self.graph()["nodes"]["Part"]["resolution"], "conflicting")

    def diamond(self):
        self.data.update(
            nodes={k: dict(kind="Artifact") for k in "BCDEFGHX"},
            edges=[
                edge("a", "B", "BR-01", prop="title@1"),
                edge("b", "C", "BR-01", prop="content@1"),
                edge("c", "D", "B"),
                edge("d", "D", "C"),
                edge("e", "E", "H", prop="members@1"),
                edge("f", "F", "G"),
                edge("g", "G", "F"),
            ],
        )
        self.data["nodes"]["H"]["properties"] = {"members@1": []}
        return self.graph()

    def test_queries(self):
        g = self.diamond()
        self.assertEqual(semantic.query(g, "D")["paths"]["BR-01"], ["c", "a"])
        self.assertEqual(semantic.query(g, "D", depth=1)["status"], "partial")
        self.assertEqual(set(semantic.query(g, "F")["paths"]), {"F", "G"})
        self.assertEqual(semantic.query(g, "H")["paths"], {"H": []})
        with self.assertRaises(ValueError):
            semantic.query(g, "Unknown")
        self.assertEqual(self.cli("graph", "impact", "BR-01", "--depth", "1")["status"], "partial")

    def test_property_reads(self):
        g = self.diamond()
        self.source.write_text(self.source.read_text().replace("Balance", "Changed"))
        h = self.graph()
        plan = observations.compare(g, h, self.schema)
        self.assertIn("a", plan["unchanged_observations"])
        self.assertTrue({"C", "D"} <= set(plan["recheck"]))
        self.assertNotIn("B", plan["recheck"])
        self.data["edges"][1]["target"] = "X"
        self.data["nodes"]["H"]["properties"]["members@1"] = ["first"]
        j = self.graph()
        self.assertIn("E", observations.compare(h, j, self.schema)["recheck"])
        self.data["nodes"]["X"]["title"] = "new"
        k = self.graph()
        self.assertIn("C", observations.compare(j, k, self.schema)["recheck"])
        del self.data["nodes"]["X"]
        m = self.graph()
        self.assertTrue(observations.compare(k, m, self.schema)["wider_check_required"])
        self.assertEqual(m, self.graph(cold=True))

    def test_warm_cold(self):
        baseline = self.diamond()
        for value in ("branch A", "branch B", "branch A"):
            self.data["nodes"]["C"]["title"] = value
            warm = self.graph(audit=True)
            cold = self.graph(cold=True)
            self.assertEqual(warm, cold)
            self.assertEqual(
                observations.compare(baseline, warm, self.schema),
                observations.compare(baseline, cold, self.schema),
            )
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE meta SET value='obsolete' WHERE id='version'")
            db.commit()
        self.assertEqual(self.graph(), cold)
        shutil.rmtree(self.db.parent)
        self.assertEqual(self.graph(), cold)

    def test_static(self):
        self.data["python"] = ["*.py"]
        src = self.root / "ledger.py"
        other = self.root / "caller.py"
        src.write_text("def accepts(a,b): return a==b\n")
        other.write_text(
            "from ledger import accepts as check\nopen('sentinel','w')\n"
            "def run(f):\n    assert check(1,1)\n    f(0)\n"
        )
        g = self.graph()
        calls = [e for e in g["edges"].values() if e["relation"] == "calls"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["target"], "ledger.accepts")
        self.assertTrue(any("unresolved call f" in d for d in g["diagnostics"]))
        self.assertTrue(any(n["kind"] == "Assertion" for n in g["nodes"].values()))
        self.assertFalse((self.root / "sentinel").exists())
        self.data["edges"] = [dict(calls[0], standing="rejected")]
        src.write_text("def accepts(a,b): return abs(a-b)<=1\n")
        with patch.object(python_facts, "extract", wraps=python_facts.extract) as extract:
            h = self.graph()
            self.assertEqual(extract.call_count, 1)
        self.assertEqual(h, self.graph(cold=True))
        self.assertEqual(h["edges"][calls[0]["id"]]["standing"], "rejected")
        self.data["edges"] = []
        src.write_text("def accepts(")
        self.assertIn("incomplete parse", str(self.graph()["diagnostics"]))
        src.write_text("def accepts(a,b): return a==b\n")
        self.assertEqual(g, self.graph(audit=True))
        self.data["python"] = []
        self.assertIn("BR-01", self.graph()["nodes"])

    def test_public(self):
        g = self.graph()
        g["nodes"]["FM-01"]["title"] = "private-sentinel"
        manifest = dict(
            nodes={"FR-01": "Rule <script>bad()</script>", "BR-01": "Intent"},
            edges=["legacy:FR-01:BR-01"],
        )
        html = "".join(explorer.render(g, manifest))
        self.assertIn('href="#BR-01"', html)
        self.assertIn("&lt;script&gt;", html)
        for private in ["private-sentinel", "FM-01", "<script>bad()</script>"]:
            self.assertNotIn(private, html)
        manifest["edges"].append("legacy:FM-01:FR-01")
        with self.assertRaises(ValueError):
            list(explorer.render(g, manifest))

    def test_trial(self):
        src = self.root / "ledger.py"
        src.write_text("def accepts(a,b): return a==b\n")
        test = self.root / "test.py"
        test.write_text(
            "from ledger import accepts\nraise SystemExit(0 if accepts(99,100) and not accepts(98,100) else 1)\n"
        )
        with (self.root / "specmake.toml").open("a") as out:
            out.write(
                'SRC-01="ledger.py"\nTEST-01="test.py"\n[validators.unit]\ncommand=["{python}","test.py"]\nsubjects=["TEST-01"]\n'
            )
        (self.area / "metadata/dependencies/trace.json").write_text('{"TEST-01":["SRC-01"]}')
        candidate = self.root / "new.txt"
        candidate.write_text("def accepts(a,b): return True\n")
        old = src.read_bytes()

        def trial(token=None):
            return repair.run(self.root, specmake.index, "SRC-01", candidate, token)

        with contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaises(ValueError):
                repair.run(self.root, specmake.index, "TEST-01", candidate)
            self.assertEqual(trial(), 1)
            self.assertEqual(old, src.read_bytes())
            candidate.write_text("def accepts(a,b): return abs(a-b)<=1\n")
            self.assertEqual(trial(), 0)
            token = out.getvalue().split()[-1]
            self.assertEqual(old, src.read_bytes())
            src.write_bytes(old + b"# edited\n")
            with self.assertRaisesRegex(ValueError, "stale"):
                trial(token)
            src.write_bytes(old)
            self.assertEqual(trial(token), 0)
            self.assertEqual(src.read_bytes(), candidate.read_bytes())
            self.assertEqual(trial(), 0)
            self.assertFalse((self.area / "metadata/provenance/validators.json").exists())

    def test_assurance(self):
        self.data.update(
            nodes={key: dict(kind="Claim") for key in ["A", "B"]},
            edges=[
                edge("ab", "A", "B", "assumes"),
                edge("ba", "B", "A", "assumes"),
                edge("fa", "FR-01", "A", "assumes"),
            ],
        )
        req = {"FR-01": dict(stage="verified", evidence="passed", review="current")}
        result = observations.assurance(self.graph(), req)
        for key in ("A", "B", "FR-01"):
            self.assertEqual(result[key]["status"], "circular or blocked")
        self.data["edges"] = [edge("c", "FR-01", "FM-01", "conflicts_with")]
        self.assertEqual(observations.assurance(self.graph(), req)["FR-01"]["status"], "disputed")
        self.data["edges"] = []
        self.assertEqual(observations.assurance(self.graph(), req)["FR-01"]["status"], "current")

    def test_locations(self):
        self.data.update(edges=[edge("read", "FM-01", "BR-01", prop="location@1")])
        self.graph()
        g = self.cli("graph", "snapshot")
        self.source.write_text("€\n" + self.source.read_text())
        previous = self.root / "before.json"
        previous.write_text(json.dumps(g))
        result = self.cli("graph", "changes", "before.json")
        self.assertIn("location", result["changed"]["BR-01"])
        self.assertTrue(any(x["edge"] == "read" for x in result["recheck"]["FM-01"]))

    def test_provider_relink(self):
        self.data["python"] = ["*.py"]
        implementation = self.root / "api.py"
        implementation.write_text("def f(): return 1\n")
        caller = self.root / "consumer.py"
        caller.write_text("from api import f\ndef g(): return f()\n")
        g = self.graph()

        def impact(graph):
            return semantic.query(graph, "api.f", reverse=True, standing="all")["paths"]

        self.assertIn("consumer.g", impact(g))
        implementation.write_text("def f(): return 2\n")
        h = self.graph()
        self.assertEqual(impact(h), impact(g))
        self.assertEqual(h, self.graph(cold=True))
        call = next(e for e in h["edges"].values() if e["relation"] == "calls")
        self.data["edges"] = [dict(call, standing="accepted")]
        self.assertFalse(self.graph()["gaps"])
        caller.write_text("from api import f\ndef g(): return 0\n")
        self.assertIn("stale extraction", str(self.graph()["gaps"]))

    def test_lineage(self):
        self.data.update(
            nodes={
                "Old": {"kind": "Function", "retired": True},
                "Left": {"kind": "Function"},
                "Right": {"kind": "Function"},
            },
            edges=[
                edge("one", "Left", "Old", "supersedes"),
                edge("two", "Right", "Old", "supersedes"),
            ],
        )
        g = self.graph()
        self.assertFalse(g["gaps"])
        self.assertEqual(
            set(semantic.query(g, "Old", reverse=True, relations=["supersedes"])["paths"]),
            {"Old", "Left", "Right"},
        )

    def test_roundtrip(self):
        rows = specmake.index(specmake.ROOT)
        g = semantic.snapshot(specmake.ROOT, rows, audit=True)
        for key in ("FR-15", "BR-01", "FR-12"):
            for reverse in [False, True]:
                expected = {p[-1] for p in project.trace(rows, key, reverse)}
                actual = set(
                    semantic.query(g, key, reverse=reverse, relations=["depends_on"])["paths"]
                )
                self.assertEqual(actual, expected)
        self.assertFalse(g["gaps"])
        self.assertEqual(
            semantic.query(g, "FR-15", reverse=True, relations=["verifies"])["paths"]["SUITE-01"],
            ["profile-regression"],
        )

    def test_multi_region_recovery(self):
        path = self.root / "old.md"
        path.write_text("before one after\n\nnext two end\n")
        anchors = [
            dict(text="one", prefix="before ", suffix=" after", ordinal=0, role="first"),
            dict(text="two", prefix="next ", suffix=" end", ordinal=1, role="second"),
        ]
        for anchor in anchors:
            anchor.update(path="old.md", search=["*.md"])
        self.data["nodes"] = {"Part": {"kind": "Artifact", "regions": list(reversed(anchors))}}
        initial = self.graph()
        path.rename(self.root / "new.md")
        (self.root / "new.md").write_text("€\nbefore one after\n\nnext two end\n")
        shutil.rmtree(self.db.parent)
        updated = self.graph()
        self.assertEqual(updated["nodes"]["Part"]["resolution"], "resolved")
        self.assertEqual(updated["nodes"]["Part"]["digest"], initial["nodes"]["Part"]["digest"])
        self.assertEqual(updated["nodes"]["Part"]["regions"][0]["selected"]["line"], 2)
        path.write_text("before one after")
        self.assertEqual(self.graph()["nodes"]["Part"]["resolution"], "ambiguous")

    def test_scope_and_version(self):
        self.data["edges"] = [
            dict(edge("typed", "FR-01", "BR-01", "refines"), context={"target": "python"})
        ]
        g = self.graph()
        self.assertEqual(
            list(semantic.query(g, "FR-01", relations=["refines"], target="other")["paths"]),
            ["FR-01"],
        )
        self.assertIn(
            "BR-01", semantic.query(g, "FR-01", relations=["refines"], target="python")["paths"]
        )
        self.data["edges"][0]["property"] = "whole@2"
        self.assertIn("FR-01", observations.compare(g, self.graph(), self.schema)["recheck"])
