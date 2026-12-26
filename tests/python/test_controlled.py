import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import controlled, outputs, specmake


class Controlled(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        source = specmake.ROOT / "examples/posting"
        self.root = home / "project"
        self.folder = home / "candidate"
        shutil.copytree(source / "project", self.root, ignore=controlled.ignore)
        shutil.copytree(source / "candidate", self.folder, ignore=controlled.ignore)
        self.manifest = self.root / "metadata/implementations.json"
        self.policy = json.loads(self.manifest.read_text())
        self.fixed = self.root / "src/fixed.py"
        self.receipt = self.root / "metadata/provenance/implementations.json"

    def save(self):
        self.manifest.write_text(json.dumps(self.policy))

    def run_patch(self, accept=None, folder=True, execute=True):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            controlled.run(
                self.root, specmake.index, self.folder if folder else None, accept, execute
            )
        return json.loads(out.getvalue())

    def cli(self, *args, rc=0):
        with (
            patch.object(sys, "argv", ["specmake", "--project", str(self.root), *args]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(specmake.main(), rc, out.getvalue())
        return out.getvalue()

    def test_posting(self):
        before = controlled.snapshot(self.root)
        with patch("subprocess.run", side_effect=AssertionError):
            plan = json.loads(self.cli("repair", "plan", str(self.folder)))
        self.assertIn("Reject -6", plan["cases"]["AC-01"])
        self.assertEqual(set(plan["diffs"]), {"config/limit.json", "src/fixed.py"})
        preview = json.loads(self.cli("repair", "preview", str(self.folder)))
        self.assertEqual(before, controlled.snapshot(self.root))
        self.assertEqual(preview["checks"]["before"], {"boundaries": "failed"})
        self.assertEqual(len(preview["checks"]["without"]), 2)
        self.assertEqual(preview["checks"]["after"], {"boundaries": "passed"})
        self.cli("repair", "apply", str(self.folder), "--accept", preview["accept"])
        self.assertTrue(self.receipt.exists())
        self.assertFalse((self.receipt.parent / "validators.json").exists())
        self.assertEqual(self.run_patch(execute=False)["writes"], [])
        self.assertEqual(self.run_patch()["diffs"], {})
        self.assertEqual(
            before["src/configurable.py"], controlled.snapshot(self.root)["src/configurable.py"]
        )
        self.cli("verify")
        self.cli("build")
        self.cli("check")
        (self.folder / "config/limit.json").write_text("5\n\n")
        with self.assertRaisesRegex(ValueError, "preserve existing"):
            self.run_patch()

    def test_protected(self):
        before = controlled.snapshot(self.root)
        for rel in ["check.py", "rules.md", "specmake.toml", "src/configurable.py"]:
            extra = self.folder / rel
            extra.write_text("")
            with self.assertRaisesRegex(ValueError, "protected"):
                self.run_patch()
            extra.unlink()
        candidate = self.folder / "src/fixed.py"
        candidate.write_text("# replace header\n" + candidate.read_text())
        with self.assertRaisesRegex(ValueError, "protected region"):
            self.run_patch()
        candidate.write_text(self.fixed.read_text().replace("<= 1", "< 5"))
        with self.assertRaisesRegex(ValueError, "candidate failed"):
            self.run_patch()
        self.assertEqual(before, controlled.snapshot(self.root))

    def test_obsolete(self):
        token = self.run_patch()["accept"]
        for path in [self.fixed, self.root / "rules.md", self.folder / "config/limit.json"]:
            original = path.read_bytes()
            changed = original.replace(b"<= 1", b"<= 0") if path == self.fixed else original + b"\n"
            path.write_bytes(changed)
            with self.assertRaisesRegex(ValueError, "stale"):
                self.run_patch(token)
            self.assertEqual(path.read_bytes(), changed)
            path.write_bytes(original)
        self.assertFalse(self.receipt.exists())

    def test_unavailable(self):
        token = self.run_patch()["accept"]
        before = controlled.snapshot(self.root)
        original = controlled.run_checks

        def unavailable(stage, index):
            if stage.name == "after":
                with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("check", 1)):
                    return original(stage, index)
            return original(stage, index)

        with (
            patch.object(controlled, "run_checks", unavailable),
            self.assertRaisesRegex(ValueError, "unknown"),
        ):
            self.run_patch(token)
        self.assertEqual(before, controlled.snapshot(self.root))

    def test_rollback(self):
        token = self.run_patch()["accept"]
        old = controlled.snapshot(self.root)
        replace = outputs.replace

        def interrupt(path, data):
            if path == self.fixed:
                raise OSError("second write")
            replace(path, data)

        with (
            patch.object(outputs, "replace", interrupt),
            self.assertRaisesRegex(OSError, "second write"),
        ):
            self.run_patch(token)
        self.assertEqual(old, controlled.snapshot(self.root))

    def test_owners(self):
        self.run_patch(self.run_patch()["accept"])
        old = self.fixed.read_bytes()
        server = self.policy["targets"]["server"]
        server["dimensions"]["persistence"] = "remote"
        self.save()
        self.cli("check", rc=1)
        plan = self.run_patch()
        self.assertNotIn("src/fixed.py", plan["ownership_changes"])
        self.assertEqual(plan["writes"], ["metadata/provenance/implementations.json"])
        self.run_patch(plan["accept"])
        del self.policy["targets"]["server"]
        self.policy["outputs"]["comparison"]["owners"] = ["local"]
        self.save()
        self.run_patch(self.run_patch()["accept"])
        self.assertEqual(self.fixed.read_bytes(), old)
        self.fixed.write_bytes(old + b"# edited\n")
        self.policy["outputs"] = {}
        self.policy["targets"] = {}
        self.save()
        plan = self.run_patch(folder=False)
        self.assertEqual(plan["ownership_changes"]["src/fixed.py"]["orphan"], "modified")
        self.assertEqual(plan["ownership_changes"]["config/limit.json"]["orphan"], "unchanged")
        self.run_patch(plan["accept"], folder=False)
        self.assertEqual(self.fixed.read_bytes(), old + b"# edited\n")
        self.assertEqual(self.run_patch(folder=False)["writes"], [])

    def test_conflicts(self):
        item = self.policy["outputs"]["comparison"]
        item["axes"].append("persistence")
        self.save()
        with self.assertRaisesRegex(ValueError, "incompatible persistence"):
            self.run_patch()
        item["axes"].pop()
        self.policy["outputs"]["other"] = item
        self.save()
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.run_patch()
        del self.policy["outputs"]["other"]
        self.policy["targets"]["local"]["extends"] = "server"
        self.save()
        with self.assertRaisesRegex(ValueError, "circular"):
            self.run_patch()

    def test_unnecessary(self):
        self.policy["outputs"]["unrelated"] = dict(
            self.policy["outputs"]["limit"], path="src/configurable.py"
        )
        self.save()
        (self.folder / "src/configurable.py").write_bytes(
            (self.root / "src/configurable.py").read_bytes() + b"\n"
        )
        with self.assertRaisesRegex(ValueError, "preserve existing"):
            self.run_patch()

    def test_generate(self):
        self.run_patch(self.run_patch()["accept"])
        self.policy["outputs"]["adapter"] = dict(
            self.policy["outputs"]["limit"], path="src/adapter.py"
        )
        self.save()
        with (self.root / "check.py").open("a") as out:
            out.write(
                "\nfrom src.adapter import backend\nif backend != 'sqlite': raise SystemExit(1)\n"
            )
        (self.folder / "src/adapter.py").write_text("backend = 'sqlite'\n")
        self.assertIn("src/adapter.py", self.run_patch(execute=False)["missing"])
        plan = self.run_patch()
        self.run_patch(plan["accept"])
        self.assertEqual(self.run_patch()["writes"], [])

    def test_one_cent(self):
        # Independent literal answers for EX-01, with a second implementation left alone.
        del self.policy["outputs"]["limit"]
        self.save()
        (self.folder / "config/limit.json").unlink()
        (self.root / "rules.md").write_text(
            "## BR-01 Within one cent\n## AC-01 Accept 99 through 101 against 100\n"
        )
        (self.root / "check.py").write_text(
            "from src.fixed import accepts\n"
            "for credit,want in [(98,False),(99,True),(100,True),(101,True),(102,False)]:\n"
            "    if accepts(100-credit) is not want: raise SystemExit(credit)\n"
        )
        self.fixed.write_text(self.fixed.read_text().replace("<= 1", "== 0"))
        before = subprocess.run([sys.executable, "-B", "check.py"], cwd=self.root)
        self.assertEqual(before.returncode, 99)
        (self.folder / "src/fixed.py").write_text(self.fixed.read_text().replace("== 0", "<= 1"))
        (self.folder / "check.py").write_text("pass")
        with self.assertRaisesRegex(ValueError, "protected"):
            self.run_patch()
        (self.folder / "check.py").unlink()
        token = self.run_patch()["accept"]
        self.run_patch(token)
        self.assertEqual(self.run_patch(execute=False)["writes"], [])

    def test_blocker(self):
        directory = self.root / "metadata/obligations"
        directory.mkdir()
        (directory / "OBL-01.json").write_text(
            json.dumps(
                dict(
                    title="Review",
                    kind="decision",
                    escalate=True,
                    question="Limit?",
                    cases={"example": "2 cents"},
                    links={"scope": ["SRC-01"]},
                )
            )
        )
        self.assertEqual(
            self.run_patch(execute=False)["outputs"]["src/fixed.py"]["blockers"], ["OBL-01"]
        )
        with self.assertRaisesRegex(ValueError, "unresolved obligations"):
            self.run_patch()

    def test_during_checks(self):
        token = self.run_patch()["accept"]
        original = controlled.run_checks

        def edit(stage, index):
            result = original(stage, index)
            if stage.name == "after":
                self.fixed.write_text("# concurrent work")
            return result

        with (
            patch.object(controlled, "run_checks", edit),
            self.assertRaisesRegex(ValueError, "inputs changed"),
        ):
            self.run_patch(token)
        self.assertEqual(self.fixed.read_text(), "# concurrent work")
        self.assertEqual((self.root / "config/limit.json").read_text(), "1\n")

    def test_workspace_addition(self):
        token = self.run_patch()["accept"]
        original = controlled.run_checks
        extra = self.root / "notes.txt"
        before = controlled.snapshot(self.root)

        def edit(stage, index):
            result = original(stage, index)
            if stage.name == "after":
                extra.write_text("concurrent work")
            return result

        with (
            patch.object(controlled, "run_checks", edit),
            self.assertRaisesRegex(ValueError, "inputs changed"),
        ):
            self.run_patch(token)
        self.assertEqual(extra.read_text(), "concurrent work")
        before["notes.txt"] = outputs.sha(extra.read_bytes())
        self.assertEqual(controlled.snapshot(self.root), before)

    def test_candidate_edit(self):
        token = self.run_patch()["accept"]
        original = controlled.run_checks
        candidate = self.folder / "src/fixed.py"
        changed = candidate.read_text().replace("<= 5", "<= 6")
        self.assertNotEqual(changed, candidate.read_text())
        before = controlled.snapshot(self.root)

        def edit(stage, index):
            result = original(stage, index)
            if stage.name == "after":
                candidate.write_text(changed)
            return result

        with (
            patch.object(controlled, "run_checks", edit),
            self.assertRaisesRegex(ValueError, "inputs changed"),
        ):
            self.run_patch(token)
        self.assertEqual(candidate.read_text(), changed)
        self.assertEqual(controlled.snapshot(self.root), before)

    def test_staged_writes(self):
        checker = self.root / "check.py"
        checker.write_text(
            "import os\nfrom pathlib import Path\n"
            "if Path.cwd().name == os.getenv('SPECMAKE_TEST_WRITE_STAGE'):\n"
            "    Path('unexpected.txt').write_text('side effect')\n" + checker.read_text()
        )
        source = self.root
        before = controlled.snapshot(source)
        for name in ("before", "omit-0", "omit-1", "after"):
            with (
                self.subTest(stage=name),
                patch.dict("os.environ", {"SPECMAKE_TEST_WRITE_STAGE": name}),
            ):
                self.root = source.parent / ("trial-" + name)
                shutil.copytree(source, self.root)
                with patch.dict("os.environ", {"SPECMAKE_TEST_WRITE_STAGE": ""}):
                    token = self.run_patch()["accept"]
                with self.assertRaisesRegex(ValueError, "validator modified staged files"):
                    self.run_patch(token)
                self.assertEqual(controlled.snapshot(self.root), before)
