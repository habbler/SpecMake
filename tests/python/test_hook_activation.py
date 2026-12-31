"""AC-30 exercises Git rather than a simulated hook directory."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from implementations.python.specmake import ROOT
from tests.python.mutation_fixture import install


class Activation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "with spaces"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "test@example.invalid")
        self.hook = self.root / ".git/hooks/pre-commit"

    def git(self, *args, ok=True):
        result = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout + result.stderr

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(ROOT / "implementations/python/specmake.py"),
                                 *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result.stdout + result.stderr

    def test_activation(self):
        self.cli("init")
        self.assertTrue(os.access(self.hook, os.X_OK))
        raw = self.hook.read_bytes()
        self.cli("hooks", "install")
        self.assertEqual(raw, self.hook.read_bytes())
        self.cli("build")
        self.cli("check")
        self.hook.chmod(0o644)
        self.assertIn("inactive", self.cli("check", ok=False))
        self.assertIn("warning", self.cli("build"))
        self.cli("hooks", "install", ok=False)
        self.hook.unlink()
        self.assertIn("inactive", self.cli("check", ok=False))
        self.cli("hooks", "install")
        self.cli("check")

    def test_consumer_index(self):
        self.cli("init")
        self.cli("build")
        self.git("add", ".")
        # Ordinary unenrolled consumers and their first commit are preserved.
        self.git("commit", "-qm", "ordinary initial")
        # Optional mutation policy does not alter ordinary hook admission.
        install(self.root)
        self.git("add", ".")
        self.git("commit", "-qm", "configured without receipt")
        examples = self.root / "fixture-examples.json"
        examples.write_text("[16,18,20,21]\n")
        self.git("add", ".")
        self.cli("mutation", "run")
        receipt = self.root / "metadata/provenance/mutation.json"
        original_receipt = receipt.read_bytes()
        examples.write_text("[16,18,20,21,22]\n")
        self.git("add", ".")
        self.git("commit", "-qm", "configured with stale receipt")
        self.assertEqual(receipt.read_bytes(), original_receipt)
        rule = self.root / "specmake-data/specifications/rule.md"
        rule.write_text("## FR-01 New\n")
        self.git("add", ".")
        tree = self.git("write-tree")
        rule.unlink()
        self.assertIn("stale", self.git("commit", "-qm", "incomplete", ok=False))
        self.assertEqual(self.git("write-tree"), tree)
        self.assertFalse(rule.exists())

    def test_manager(self):
        self.git("config", "core.hooksPath", "custom")
        self.hook = self.root / "custom/pre-commit"
        self.hook.parent.mkdir()
        raw = b"#!/bin/sh\nspecmake hooks run || exit $?\n"
        self.hook.write_bytes(raw)
        self.hook.chmod(0o755)
        self.assertIn("warning", self.cli("init", "--existing"))
        self.cli("hooks", "install", ok=False)
        self.assertEqual(self.hook.read_bytes(), raw)
        self.assertEqual(self.git("config", "core.hooksPath").strip(), "custom")
        self.cli("hooks", "register")
        self.cli("hooks", "status")
        self.hook.write_bytes(b"#!/bin/sh\nexit 0\n")
        self.cli("hooks", "status", ok=False)
        self.cli("hooks", "register", ok=False)

    def test_parent(self):
        self.root = self.root / "nested"
        self.root.mkdir()
        self.cli("init")
        self.cli("build")
        self.cli("check")
        self.assertFalse(self.hook.exists())

    def test_framework(self):
        (self.root / "specmake.toml").write_text((ROOT / "specmake.toml").read_text())
        folder = self.root / ".githooks"
        folder.mkdir()
        gate = folder / "pre-commit"
        gate.write_bytes((ROOT / ".githooks/pre-commit").read_bytes())
        gate.chmod(0o755)
        self.git("add", ".")
        self.cli("hooks", "status", ok=False)
        self.git("config", "core.hooksPath", ".githooks")
        self.cli("hooks", "status")
        gate.write_text("#!/bin/sh\nexit 0\n")
        self.cli("hooks", "status", ok=False)
