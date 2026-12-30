"""AC-33 through AC-35. Exercise independently observed briefs and real Git indexes."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from implementations.python import relevance_gate, specmake
from tests.python.mutation_fixture import install

ROOT = specmake.ROOT
CLI = [sys.executable, str(ROOT / "implementations/python/specmake.py")]


class Adoption(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.tags = self.root / "metadata/semantic.json"
        self.model = self.root / "metadata/relevance.json"

    def copy(self, source=ROOT):
        shutil.copytree(source, self.root, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
            ".git", ".build", "__pycache__", "*.egg-info", ".venv", "dist", "build"))

    def command(self, *args, ok=True):
        result = subprocess.run(args, cwd=self.root, text=True, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result.stdout + result.stderr

    def baseline(self):
        self.command("git", "init", "-q")
        self.command("git", "add", ".")
        self.command("git", "-c", "user.name=Fixture", "-c", "user.email=t@example.org",
                     "commit", "-qm", "base")
        return self.command("git", "rev-parse", "HEAD").strip()

    def test_framework_coverage(self):
        self.copy()
        expected = set()
        for folder in ("specifications", "tests/abstract", "architecture", "rules"):
            for path in (self.root / folder).rglob("*.md"):
                expected.update(re.findall(r"^## ((?:FR|FM|INV|NFR|AC)-\d+) ", path.read_text(), re.M))
        nodes = json.loads(self.tags.read_text())["nodes"]
        self.assertIn("FR-32", expected)
        for key in expected:
            self.assertTrue(nodes[key]["properties"]["relevancy"], key)
        self.assertEqual(relevance_gate.violations(self.root, specmake.index, None, framework=True), [])
        views = self.command(*CLI, "relevance", "--views")
        self.assertEqual(views, (self.root / "documentation/system-views.md").read_text())
        for label in ('subgraph ', '["Context"]', 'Python / Typed edges', 'Compile / Compiler',
                      'Scope revised', 'Execute / Compiler, Runner'):
            self.assertIn(label, views)
        self.assertNotIn("Billing", views)

    def test_expand_brief(self):
        self.copy()
        path = "metadata/context-compilation.json"
        first = json.loads(self.command(*CLI, "relevance", path, "--json"))
        self.assertTrue({"FR-30", "FM-14", "AC-31"} <= first["entries"].keys())
        self.assertTrue({"FR-29", "FR-31"}.isdisjoint(first["entries"]))
        links = {e["edge"]["source"] for e in first["evidence"].values()}
        self.assertIn("relevance.compile_context", links)
        self.assertIn("TEST-132", links)
        old = self.command(*CLI, "test", "--change", path, "--list")
        (self.root / path).write_text('{"scope":[{"requirement":"FR-30"},{"requirement":"FR-31"}]}')
        second = json.loads(self.command(*CLI, "relevance", path, "--json"))
        self.assertTrue({"FR-31", "FM-15", "AC-32"} <= second["entries"].keys())
        self.assertEqual(second["entries"]["FR-30"]["status"], "partial")
        for axis in ("component", "process"):
            self.assertNotEqual(first["diagrams"][axis], second["diagrams"][axis])
        self.assertNotIn("test_focused_execution", old)
        new = self.command(*CLI, "test", "--change", path, "--list")
        self.assertIn("test_focused_execution <- FR-31", new)
        self.assertIn("full discovery", new)

    def test_installed_contracts(self):
        self.copy(ROOT / "examples/relevance")
        self.command(*CLI, "agents", "init")
        self.command(*CLI, "agents", "check")
        for path in (ROOT / ".agents/skills").glob("*/contract.json"):
            contract = json.loads(path.read_text())
            name = path.parent.name
            installed = name if name.startswith("specmake-") else "specmake-" + name
            guide = (self.root / ".agents/skills" / installed / "SKILL.md").read_text()
            self.assertIn("FM-17", contract["requires"])
            self.assertIn(contract["validators"][-1], path.with_name("SKILL.md").read_text())
            for field in ("inputs", "outputs", "validators", "preserves"):
                for item in contract[field]:
                    self.assertIn(item, guide)
            for phrase in ("specmake relevance change.json", "partial matches", "broaden review",
                           "specmake test --change change.json --list", "full discovery", "retired"):
                self.assertIn(phrase, guide)
        self.baseline()
        result = json.loads(self.command(*CLI, "relevance", "change.json", "--json"))
        self.assertIn("NFR-01", result["unclassified"])
        self.assertFalse(self.command("git", "diff", "--name-only"))
        clause = self.root / "specifications/addition.md"
        clause.write_text("## INV-55 Accounting scope\n")
        data = json.loads(self.tags.read_text())
        data["nodes"]["INV-55"] = {"properties":{"relevancy":[{"component":"Accounting"}]}}
        self.tags.write_text(json.dumps(data))
        updated = json.loads(self.command(*CLI, "relevance", "change.json", "--json"))
        self.assertIn("INV-55", updated["entries"])
        self.assertEqual(result["diagrams"], updated["diagrams"])

    def test_staged_relevance(self):
        self.copy()
        base = self.baseline()
        original = self.tags.read_bytes()
        data = json.loads(original)
        del data["nodes"]["INV-03"]
        self.tags.write_text(json.dumps(data))
        self.command("git", "add", "metadata/semantic.json")
        self.tags.write_bytes(original)
        local = self.command("sh", ".githooks/pre-commit", ok=False)
        ci = self.command("sh", ".githooks/pre-commit", base, ok=False)
        self.assertIn("INV-03 (specifications/formal/invariants.md)", local)
        self.assertEqual(local, ci)
        self.command("git", "add", "metadata/semantic.json")
        self.command("sh", ".githooks/pre-commit")
        (self.root / "documentation/system-views.md").write_text("stale")
        self.command("git", "add", "documentation/system-views.md")
        self.assertIn("stale views", self.command("sh", ".githooks/pre-commit", base, ok=False))

    def test_invalid_models(self):
        self.copy(ROOT / "examples/relevance")
        config = self.root / "specmake.toml"
        initial = config.read_text()
        source = self.model.read_bytes()
        for mode in ("incremental", "complete"):
            config.write_text(initial + f'\n[relevance]\nmode="{mode}"\n')
            for field, key, value in [("component", "Billing", "Ledger"),
                                      ("flows", 0, ["Ghost", "Ledger", "HTTP", "Event"]),
                                      ("flows", 0, ["Gateway", "Ledger", "HTTP", " "]),
                                      ("contexts", "issue", dict(requirement="FR-03", component="Ghost", process="Issue"))]:
                model = json.loads(source)
                model[field][key] = value
                self.model.write_text(json.dumps(model))
                with self.assertRaisesRegex(ValueError, "metadata/relevance.json"):
                    relevance_gate.violations(self.root, specmake.index, None)
            self.model.write_bytes(source)
            original = self.tags.read_bytes()
            for selectors in ([], [{}], [{"component":"Ledger","process":"Issue"}], [{"process":"Unknown"}]):
                data = json.loads(original)
                data["nodes"]["FR-01"]["properties"]["relevancy"] = selectors
                self.tags.write_text(json.dumps(data))
                errors = relevance_gate.violations(self.root, specmake.index, None)
                self.assertTrue(any("metadata/semantic.json: FR-01" in e for e in errors), errors)
            self.tags.write_bytes(original)

    def test_incremental_identity(self):
        self.copy(ROOT / "examples/relevance")
        config = self.root / "specmake.toml"
        config.write_text(config.read_text() + '\n[relevance]\nmode="incremental"\n')
        clause = self.root / "specifications/more.md"
        clause.write_text("## INV-55 Legacy gap\n")
        install(self.root)
        self.command(*CLI, "build")
        base = self.baseline()
        self.assertEqual(len(relevance_gate.violations(self.root, specmake.index, None)), 2)
        clause.rename(clause.with_name("moved.md"))
        self.command("git", "add", ".")
        self.command(*CLI, "mutation", "run")
        self.command("git", "add", "metadata/provenance/mutation.json")
        self.command(*CLI, "hooks", "run")
        data = json.loads(self.tags.read_text())
        data["nodes"]["INV-55"] = {"properties":{"relevancy":[{"process":"Cancel"}]}}
        self.tags.write_text(json.dumps(data))
        self.command("git", "add", ".")
        self.command(*CLI, "mutation", "run", "--base", base)
        self.command("git", "add", "metadata/provenance/mutation.json")
        self.command(*CLI, "hooks", "run", "--base", base)
        del data["nodes"]["FR-01"]
        self.tags.write_text(json.dumps(data))
        self.command("git", "add", ".")
        self.command(*CLI, "mutation", "run", "--base", base)
        self.command("git", "add", "metadata/provenance/mutation.json")
        for args in ([], ["--base", base]):
            result = self.command(*CLI, "hooks", "run", *args, ok=False)
            self.assertIn("FR-01", result)
            self.assertNotIn("mutation:", result)
