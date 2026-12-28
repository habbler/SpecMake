"""Differential replay. The cold copy shares neither Git history nor either SQLite file."""

from contextlib import closing, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import (
    observations,
    obligations,
    project,
    python_facts,
    semantic,
    specmake,
    verification,
    vocabulary,
)


def edge(key, u, v, selector="whole@1", relation="depends_on"):
    return dict(
        id=key,
        source=u,
        target=v,
        property=selector,
        relation=relation,
        origin="authored",
        standing="accepted",
        context={},
        basis={"case": "EX-04"},
    )


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        self.root.mkdir()
        project.initialize(self.root, False)
        self.area = self.root / "specmake-data"
        self.meta = self.area / "metadata"
        self.path = self.meta / "semantic.json"
        self.db = self.area / ".build/semantic.sqlite"
        self.schema = vocabulary.registry()
        self.data = dict(version="1")
        self.save()
        self.last = None

    def save(self):
        self.path.write_text(json.dumps(self.data))

    def capture(self, root):
        args = type("Options", (), dict(cold=False, audit=False))
        return semantic.collect(root, specmake.index, args, "worktree", "snapshot")[0]

    def replay(self):
        warm = self.capture(self.root)
        with tempfile.TemporaryDirectory() as tmp:
            coldroot = Path(tmp) / "copy"
            shutil.copytree(self.root, coldroot, ignore=shutil.ignore_patterns(".git", ".build"))
            cold = self.capture(coldroot)
            self.assertEqual(warm, cold)
            for key in warm["nodes"]:
                for direction in (False, True):
                    self.assertEqual(
                        semantic.query(warm, key, reverse=direction),
                        semantic.query(cold, key, reverse=direction),
                    )
            if self.last is not None:
                plan = observations.compare(self.last, warm, self.schema)
                self.assertEqual(plan, observations.compare(self.last, cold, self.schema))
            else:
                plan = {}

            def report(root):
                return sorted(p.relative_to(root).as_posix() for p in specmake.plan(root))

            self.assertEqual(report(self.root), report(coldroot))
        self.last = warm
        return plan

    def test_diamond(self):
        nodes = {
            k: dict(kind="Implementation" if k in "FG" else "Artifact", title=k)
            for k in "ABCDEFGHX"
        }
        nodes["A"]["properties"] = {"body@1": 0}
        nodes["X"]["properties"] = {"body@1": 1}
        links = [
            edge("a", "B", "A", "title@1"),
            edge("b", "C", "A", "body@1"),
            edge("c", "D", "B"),
            edge("d", "D", "C"),
            edge("f", "F", "G", relation="calls"),
            edge("g", "G", "F", relation="calls"),
        ]
        self.data.update(
            nodes=nodes,
            edges=links,
            reads={
                "members": dict(
                    consumer="E", target="*", version="1", select={"members": {"kind": "Function"}}
                )
            },
        )
        self.save()
        self.replay()
        self.assertEqual(semantic.query(self.last, "F")["paths"], {"F": [], "G": ["f"]})
        self.assertEqual(semantic.query(self.last, "H")["paths"], {"H": []})
        nodes["A"]["properties"]["body@1"] = 1
        nodes["C"]["title"] = "changed"
        self.save()
        plan = self.replay()
        self.assertEqual(set(plan["recheck"]), {"C", "D"})
        self.assertIn("a", plan["unchanged_observations"])
        links[1]["target"] = "X"
        self.save()
        self.assertIn("C", self.replay()["recheck"])
        self.assertEqual(semantic.query(self.last, "X", reverse=True)["paths"]["D"], ["b", "d"])
        nodes["X"]["properties"]["body@1"] = 2
        self.save()
        self.assertEqual(set(self.replay()["recheck"]), {"C", "D"})
        nodes["Y"] = dict(kind="Function")
        self.save()
        self.assertEqual(set(self.replay()["recheck"]), {"E"})
        del nodes["X"]
        self.save()
        plan = self.replay()
        self.assertTrue(plan["wider_check_required"])
        self.assertEqual(set(plan["recheck"]), {"C", "D"})
        self.assertEqual(self.last["generation"], "partial")
        self.assertIn("b", self.last["edges"])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT id FROM nodes WHERE id='X'").fetchone(), ("X",))
            self.assertEqual(
                db.execute("SELECT value FROM meta WHERE id='attempt'").fetchone(), ("partial",)
            )

    def test_integrity(self):
        self.data.update(
            python=["*.py"], nodes={"A": {"kind": "Artifact"}, "B": {"kind": "Artifact"}}
        )
        self.save()
        src = self.root / "ledger.py"
        src.write_text("def balance(a,b): return a==b\n")
        stats = {}

        def snap():
            return semantic.snapshot(self.root, [], stats=stats)

        baseline = snap()
        self.assertEqual(stats["recomputed"], 3)
        self.assertEqual(snap(), baseline)
        self.assertEqual(stats["recomputed"], 0)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE memo SET value='invalid' WHERE id='python:ledger.py'")
            db.commit()
        self.assertEqual(snap(), baseline)
        self.assertEqual(stats["recomputed"], 1)
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE meta SET value='obsolete' WHERE id='version'")
            db.commit()
        self.assertEqual(snap(), baseline)
        self.assertEqual(stats["recomputed"], 3)
        with patch.object(python_facts, "VERSION", "other"):
            snap()
            self.assertEqual(stats["recomputed"], 3)
        src.write_text("def balance(a,b): return a<=b\n")
        changed = snap()
        plan = observations.compare(baseline, changed, self.schema)
        self.assertIn("possible behavior", plan["categories"]["ledger.balance"])
        self.assertNotIn("interface", plan["categories"]["ledger.balance"])
        src.write_text("def balance(a,b,c): return a<=b\n")
        updated = snap()
        self.assertIn(
            "interface",
            observations.compare(changed, updated, self.schema)["categories"]["ledger.balance"],
        )
        src.write_text("def balance(")
        self.assertEqual(snap()["generation"], "partial")
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(
                json.loads(
                    db.execute("SELECT value FROM nodes WHERE id='ledger.balance'").fetchone()[0]
                ),
                updated["nodes"]["ledger.balance"],
            )

    def git(self, *args, ok=True):
        proc = subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode == 0, ok, proc.stderr + proc.stdout)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def test_revisions(self):
        self.git("init", "-q", "-b", "base")
        source = self.area / "specifications/ledger.md"
        source.write_text("## FR-01 Exact\nOriginal\n## ADR-01 Evidence\nReviewed\n")
        work = self.meta / "obligations/OBL-01.json"
        work.parent.mkdir()
        ob = dict(
            title="Balance",
            kind="decision",
            question="Exact?",
            cases={"one": "one cent"},
            links={"scope": ["FR-01"]},
            escalate=False,
        )
        work.write_text(json.dumps(ob))
        groups = {}
        rows = specmake.index(self.root, interventions=groups)
        ob["resolution"] = obligations.receipt(groups["OBL-01"], rows, ["ADR-01"])
        work.write_text(json.dumps(ob))
        with (self.root / "specmake.toml").open("a") as out:
            out.write(
                '\n[validators.unit]\ncommand=["{python}","-c","print(1)"]\nsubjects=["FR-01"]\n'
            )
        self.assertEqual(verification.verify(self.root, specmake.index), 0)
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(verification.verify(self.root, specmake.index, affected=True), 0)
        self.assertEqual(out.getvalue(), "unit current\n")
        self.commit()
        self.replay()
        self.git("switch", "-qc", "other")
        moved = source.with_name("moved.md")
        source.write_text("€\n" + source.read_text())
        self.assertIn("location", self.replay()["categories"]["FR-01"])
        self.assertEqual(self.last["evidence"]["validators"]["unit"], "passed")
        source.rename(moved)
        self.assertIn("location", self.replay()["categories"]["FR-01"])
        self.assertEqual(self.last["evidence"]["validators"]["unit"], "stale")
        moved.write_text(moved.read_text().replace("Original", "Edited"))
        conflict = source.with_name("second.md")
        conflict.write_text("## FR-02 Second\n")
        self.commit()
        plan = self.replay()
        self.assertEqual(plan["pending_evidence"]["validators"]["unit"], "stale")
        self.assertEqual(plan["pending_evidence"]["obligations"]["OBL-01"], "stale")
        self.git("switch", "-q", "base")
        self.assertFalse(self.replay()["pending_evidence"])
        (source.with_name("first.md")).write_text("## FR-02 First\n")
        self.commit()
        self.replay()
        self.git("merge", "--no-edit", "other")
        with self.assertRaisesRegex(ValueError, "duplicate ID FR-02"):
            self.capture(self.root)
        conflict.unlink()
        self.commit()
        plan = self.replay()
        self.assertEqual(plan["pending_evidence"]["obligations"]["OBL-01"], "stale")
        self.assertEqual(plan["pending_evidence"]["validators"]["unit"], "stale")
        shallow = self.root.parent / "shallow"
        self.git("clone", "-q", "--depth=1", self.root.as_uri(), str(shallow))
        self.assertEqual(self.last, self.capture(shallow))
        shutil.rmtree(self.area / ".build")
        self.assertEqual(self.last, self.capture(self.root))

    def test_git_conflict(self):
        self.git("init", "-q", "-b", "base")
        path = self.area / "specifications/common.md"
        path.write_text("## FR-01 Base\n")
        self.commit()
        self.git("switch", "-qc", "other")
        path.write_text("## FR-01 Other\n")
        self.commit()
        self.git("switch", "-q", "base")
        path.write_text("## FR-01 Main\n")
        self.commit()
        self.git("merge", "other", ok=False)
        path.write_text("## FR-01 Candidate\n")
        with self.assertRaisesRegex(ValueError, "unresolved Git merge"):
            self.capture(self.root)
        self.git("add", ".")
        self.replay()
        self.assertEqual(self.last["nodes"]["FR-01"]["title"], "Candidate")
        trace = self.meta / "dependencies/trace.json"
        trace.write_text('{"FR-01":[],"FR-01":[]}')
        with self.assertRaisesRegex(ValueError, "duplicate keys"):
            self.capture(self.root)

    def test_conflicting_inputs(self):
        path = self.area / "specifications/dirty.md"
        path.write_text("<<<<<<< ours\n## FR-01 First\n=======\n## FR-02 Second\n>>>>>>> theirs\n")
        with self.assertRaisesRegex(ValueError, "merge markers"):
            self.capture(self.root)
        path.write_text("## FR-01 First\n")
        receipt = self.meta / "provenance/validators.json"
        receipt.parent.mkdir()
        receipt.write_text('{"unit":{"result":"failed","result":"passed"}}')
        with self.assertRaisesRegex(ValueError, "duplicate keys"):
            self.capture(self.root)

    def test_binary_whole_file_indexing(self):
        clause = self.area / "specifications/core.md"
        clause.write_text("## FR-99 Core\nBinary fixture clause.\n", encoding="utf-8")
        chunk = self.root / "fixtures/chunk.bin"
        chunk.parent.mkdir(parents=True, exist_ok=True)
        chunk.write_bytes(b"\x80\xff\x00\xfe\xca\xfe")
        toml = self.root / "specmake.toml"
        toml_text = toml.read_text(encoding="utf-8")
        if "[files]" in toml_text:
            toml.write_text(toml_text.replace("[files]\n", '[files]\nBIN-01 = "fixtures/chunk.bin"\n'), encoding="utf-8")
        else:
            toml.write_text(toml_text + '\n[files]\nBIN-01 = "fixtures/chunk.bin"\n', encoding="utf-8")
        pages_target = self.area / "targets/pages.json"
        pages_target.parent.mkdir(parents=True, exist_ok=True)
        pages_target.write_text(
            json.dumps({
                "format": "github-pages",
                "output": "docs/index.html",
                "repository": "example/billing",
                "example": clause.relative_to(self.root).as_posix(),
            }),
            encoding="utf-8",
        )
        cli = [sys.executable, str(Path(specmake.__file__).resolve())]
        build1 = subprocess.run([*cli, "build"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(build1.returncode, 0, build1.stderr + build1.stdout)
        check1 = subprocess.run([*cli, "check"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(check1.returncode, 0, check1.stderr + check1.stdout)
        bin_page = (self.root / "docs/handbook/bin.html").read_text(encoding="utf-8")
        self.assertIn("BIN-01", bin_page)
        self.assertIn("Binary artifact (6 bytes, sha256 ", bin_page)

        chunk.write_bytes(b"\x80\xff\x01\xfe\xca\xfe")
        drift = subprocess.run([*cli, "check"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(drift.returncode, 1, drift.stderr + drift.stdout)
        build2 = subprocess.run([*cli, "build"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(build2.returncode, 0, build2.stderr + build2.stdout)
        check2 = subprocess.run([*cli, "check"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(check2.returncode, 0, check2.stderr + check2.stdout)

        clause.write_bytes(clause.read_bytes() + b"\xff\xfe")
        with self.assertRaises(UnicodeDecodeError):
            specmake.index(self.root)
