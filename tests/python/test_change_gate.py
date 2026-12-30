"""AC-29. Use independent small witnesses and real Git transactions."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys
import unittest
from contextlib import contextmanager
from unittest.mock import patch
import json

from implementations.python import change_gate, mutation
from tests.python.mutation_fixture import install

ROOT = Path(__file__).resolve().parents[2]


class ChangeGate(unittest.TestCase):
    def test_change_boundary(self):
        path = "implementations/python/mod.py"
        before = b"def f():\n    return 1\n"
        self.assertEqual(change_gate.changed(path, before, b"\n" + before), [])
        self.assertEqual(
            change_gate.changed(
                path, before, b"# module comment\n\ndef f():\n    # body comment\n    return 1\n"
            ),
            [],
        )
        self.assertEqual(
            change_gate.changed(path, b"VALUE = 1\n", b"# comment\nVALUE = 1\n\n"),
            [],
        )
        for after in (
            b"@cache\n" + before,
            before.replace(b"1", b"2"),
            before.replace(b"1", b"True"),
            before.replace(b"1", b"1.0"),
        ):
            self.assertEqual(change_gate.changed(path, before, after), ["mod.f"])
        self.assertEqual(change_gate.changed(path, b"VALUE = 1\n", b"VALUE = True\n"), [path])
        self.assertEqual(change_gate.changed(path, b"VALUE = 1\n", b"VALUE = 1.0\n"), [path])
        nested = b"def f():\n    def g(): pass\n    return g()\n"
        self.assertEqual(change_gate.changed(path, before, nested), ["mod.f", "mod.f.g"])
        self.assertEqual(change_gate.changed(path, before, None), [path])
        self.assertEqual(change_gate.changed(path, None, b"FLAG = True"), [path])
        with self.assertRaises(ValueError):
            change_gate.changed(path, before, b"def broken(")

    def test_contract_witness(self):
        rows = [dict(id=k, depends=deps, digest="d", path="rules.md") for k, deps in
                [("AC-01", ["FM-01"]), ("FM-01", ["FR-01"]), ("FR-01", []), ("FR-02", [])]]
        claim = dict(cases=["AC-01"], stage="implemented", evidence="passed")
        self.assertEqual(change_gate.missing("FR-01", claim, rows, {"FR-01"}, set()), [])
        for key, value in [("cases", []), ("stage", "proposed"), ("evidence", "stale")]:
            self.assertTrue(change_gate.missing("FR-01", {**claim, key: value}, rows, {"FR-01"}, set()))
        self.assertTrue(change_gate.missing("FR-01", claim, rows, set(), set()))
        self.assertTrue(change_gate.missing("FR-01", claim, rows, {"FR-01"}, {"FR-01"}))
        self.assertTrue(change_gate.missing("FR-02", claim, rows, {"FR-02"}, set()))
        rows[0]["depends"] = ["FR-01"]
        self.assertTrue(change_gate.missing("FR-01", claim, rows, {"FR-01"}, set()))

    def test_binding_standing(self):
        edge = dict(context={"target": "python"}, standing="accepted")
        self.assertTrue(change_gate.eligible(edge))
        self.assertFalse(change_gate.eligible(dict(edge, standing="proposed")))
        self.assertFalse(change_gate.eligible(dict(edge, context={"target": "other"})))

    def test_staged_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "engine"
            shutil.copytree(ROOT, root, ignore=shutil.ignore_patterns(
                ".git", ".build", "__pycache__", "*.egg-info", ".venv", "dist", "build"))
            def git(*args, ok=True):
                result = subprocess.run(["git", *args], cwd=root, text=True, capture_output=True)
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                return result.stdout + result.stderr

            git("init", "-q")
            git("config", "user.name", "Test")
            git("config", "user.email", "test@example.invalid")
            git("config", "core.hooksPath", ".githooks")
            git("add", ".")
            git("commit", "--no-verify", "-qm", "fixture")
            helper = root / "implementations/python/new_feature.py"
            helper.write_text("def unbound(): return 42\n")
            git("add", str(helper))
            tree = git("write-tree")
            helper.unlink()
            result = git("commit", "-qm", "incomplete", ok=False)
            self.assertIn("new_feature.unbound", result)
            self.assertEqual(tree, git("write-tree"))
            self.assertFalse(helper.exists())
            git("reset", "-q", "HEAD")
            helper.write_text("def unbound(): return 42\n")
            (root / "docs").mkdir(exist_ok=True)
            (root / "docs/note.md").write_text("Documentation only.\n")
            git("add", "docs/note.md")
            # The enrolled framework requires mutation evidence for the changed input.
            result = git("commit", "-qm", "docs without evidence", ok=False)
            self.assertIn("mutation:", result)
            self.assertTrue(helper.exists())
            self.assertNotEqual(subprocess.run(["sh", ".githooks/pre-commit", "missing-base"],
                                               cwd=root, capture_output=True).returncode, 0)

    def test_mutation_snapshot_precedes_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "candidate"
            root.mkdir()
            (root / "specmake.toml").write_text('[project]\nname="fixture"\nschema=1\nworkspace="."\n[sources]\nsections=[]\n')
            install(root)
            base = Path(tmp) / "base"
            shutil.copytree(root, base)
            (root / "fixture-examples.json").write_text("[16,18,20,21]\n")
            data = mutation.policy(root)
            faults = mutation._derive_faults(base, root, data)[0]
            receipt = mutation.campaign(
                root, data, ["age-boundary"], [],
                base=base, obligations=faults.get("required", []),
            )
            self.assertTrue(receipt["summary"]["passed"])
            path = root / mutation.RECEIPT
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(receipt))

            @contextmanager
            def previous(*args):
                yield base, "a" * 40

            def index_checks(old, candidate, changes):
                for folder in (old, candidate):
                    (folder / ".build").mkdir(exist_ok=True)
                    (folder / ".build/index.sqlite").write_text("disposable")
                return []

            with (patch.object(change_gate.revisions, "tree", previous),
                  patch.object(change_gate, "subjects", return_value=["fixture.f"]),
                  patch.object(change_gate, "violations", side_effect=index_checks),
                  patch.object(change_gate.guidance, "violations", return_value=[]),
                  patch.object(change_gate.relevance_gate, "violations", return_value=[])):
                self.assertEqual(change_gate.run(root, root, "fixture"), 0)
