"""AC-29. Use independent small witnesses and real Git transactions."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from implementations.python import change_gate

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

            # A configured optional campaign may have no receipt at all.
            (root / "metadata/provenance/mutation.json").unlink(missing_ok=True)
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
            (root / "docs/note.md").write_text("Documentation only.\n")
            git("add", "docs/note.md")
            git("commit", "-qm", "docs")
            self.assertTrue(helper.exists())
            self.assertNotEqual(subprocess.run(["sh", ".githooks/pre-commit", "missing-base"],
                                               cwd=root, capture_output=True).returncode, 0)
