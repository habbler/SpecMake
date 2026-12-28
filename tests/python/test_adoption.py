import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import agents, development, obligations, outputs, project, specmake, verification


class Adoption(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        self.area = self.root / "specmake-data"
        self.rules = self.area / "specifications/a.md"
        self.rules.write_text("## BR-01 Intent\nExact\n## FR-01 Entry\nCompare\n## ADR-01 Decision\nYes\n")
        self.trace = self.area / "metadata/dependencies/trace.json"
        self.trace.write_text('{"TEST-01":["FR-01"],"FR-01":["BR-01"]}')
        self.config = self.root / "specmake.toml"
        with self.config.open("a") as out:
            out.write('TEST-01="suite.py"\n[validators.unit]\ncommand=["{python}", "suite.py"]\n'
                      'subjects=["TEST-01"]\ninputs=["src/*.py"]\ntimeout=10\n')
        self.suite = self.root / "suite.py"
        self.suite.write_text("pass")
        self.catalog = self.area / "documentation/catalog.md"
        redirect = contextlib.redirect_stdout(io.StringIO())
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def cli(self, *args):
        with patch.object(sys, "argv", ["specmake", "--project", str(self.root), *args]):
            return specmake.main()

    def test_validate(self):
        self.cli("build")
        self.assertEqual(self.cli("check"), 1)
        self.assertEqual(self.cli("verify", "FR-01"), 0)
        self.assertEqual(self.cli("check"), 0)
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertEqual(self.cli("verify", "--affected"), 0)
        self.suite.write_text("raise SystemExit(7)")
        self.cli("build")
        self.assertEqual(self.cli("check"), 1)
        self.assertEqual(self.cli("verify", "--affected"), 1)
        self.assertEqual(self.cli("check"), 1)
        self.assertEqual(self.state(), "failed")

    def state(self):
        return verification.inspect(self.root, specmake.index(self.root))[0]["unit"]["state"]

    def test_upstream(self):
        self.cli("verify")
        rows = specmake.index(self.root)
        fingerprint = development.inputs(self.root, {}, rows)
        self.rules.write_text(self.rules.read_text().replace("Exact", "Tolerance"))
        self.assertNotEqual(fingerprint, development.inputs(self.root, {}, specmake.index(self.root)))
        self.assertEqual(self.state(), "stale")
        self.cli("verify", "--affected")
        self.trace.write_text('{"TEST-01":["FR-01"]}')
        self.assertEqual(self.state(), "stale")
        self.cli("verify")
        (self.root / "src").mkdir()
        (self.root / "src/new.py").write_text("pass")
        self.assertEqual(self.state(), "stale")

    def claim(self):
        return development.assess(self.root, specmake.index(self.root), {})["requirements"]["FR-01"]

    def ledger(self):
        self.rules.write_text(self.rules.read_text() + "## AC-01 Cases\nReject 99 against 100\n")
        (self.area / "metadata/development.json").write_text(json.dumps({"requirements": {
            "FR-01": ["verified", "Ledger", ["AC-01"], []]}}))
        (self.root / "src").mkdir()
        (self.root / "src/ledger.py").write_text("def accepts(a, b): return a == b\n")
        self.suite.write_text("from src.ledger import accepts\nraise SystemExit(1 if accepts(100, 99) else 0)\n")
        self.cli("verify")
        self.assertEqual(self.claim()["review"], "missing")
        token = self.claim()["token"]
        self.cli("review", "FR-01", "--accept", token, "--reason", "99 must fail against 100")
        self.cli("build")
        self.assertEqual(self.cli("check"), 0)
        return token

    def test_one_cent(self):
        old = self.ledger()
        path = self.area / "metadata/provenance/reviews.json"
        accepted = path.read_bytes()
        self.rules.write_text(self.rules.read_text().replace("Exact", "Allow one cent"))
        self.assertEqual(self.cli("verify", "FR-01"), 0)
        self.assertEqual(self.cli("verify", "--affected"), 0)
        self.cli("build")
        self.assertEqual(self.state(), "passed")
        self.assertEqual(self.claim()["stage"], "review required")
        self.assertEqual(self.cli("check"), 1)
        self.cli("review", "FR-01")
        with self.assertRaises(SystemExit):
            self.cli("review", "FR-01", "--accept", old, "--reason", "obsolete")
        self.assertEqual(path.read_bytes(), accepted)
        self.suite.write_text("from src.ledger import accepts\nraise SystemExit(0 if accepts(100, 99) else 1)\n")
        self.assertEqual(self.cli("verify"), 1)
        with self.assertRaises(SystemExit):
            self.cli("review", "FR-01", "--accept", self.claim()["token"], "--reason", "failed")
        (self.root / "src/ledger.py").write_text("def accepts(a, b): return abs(a-b) <= 1\n")
        self.rules.write_text(self.rules.read_text().replace("Reject", "Accept"))
        self.assertEqual(self.cli("verify"), 0)
        token = self.claim()["token"]
        with self.assertRaises(SystemExit):
            self.cli("review", "FR-01", "--accept", token, "--reason", " ")
        self.cli("review", "FR-01", "--accept", token, "--reason", "99 now passes against 100")
        self.cli("build")
        self.assertEqual(self.cli("check"), 0)

    def test_review_boundary(self):
        self.ledger()
        self.rules.write_text(self.rules.read_text().replace("Yes", "No"))
        self.assertEqual(self.claim()["review"], "current")
        self.trace.write_text('{"TEST-01":["FR-01","ADR-01"],"FR-01":["BR-01"]}')
        self.cli("verify")
        self.assertEqual(self.claim()["review"], "stale")

    def test_obligation(self):
        meta = self.area / "metadata/obligations"
        meta.mkdir()
        path = meta / "OBL-01.json"
        data = dict(title="Review", kind="decision", question="Exact?", escalate=False,
                    cases={"one": "One"}, links={"uses": ["FR-01"]})
        path.write_text(json.dumps(data))
        groups = {}
        rows = specmake.index(self.root, interventions=groups)
        data["resolution"] = obligations.receipt(groups["OBL-01"], rows, ["ADR-01"])
        path.write_text(json.dumps(data))
        specmake.index(self.root, interventions=groups)
        self.assertEqual(groups["OBL-01"]["state"], "resolved")
        self.rules.write_text(self.rules.read_text().replace("Exact", "Tolerance"))
        specmake.index(self.root, interventions=groups)
        self.assertEqual(groups["OBL-01"]["state"], "stale")

    def test_unknown(self):
        import subprocess
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("test", 10)):
            self.assertEqual(self.cli("verify"), 1)
        self.assertEqual(self.state(), "unknown")

    def test_edited_and_concurrent(self):
        self.cli("build")
        self.rules.write_text(self.rules.read_text().replace("Entry", "Updated"))
        inventory = self.catalog.with_name("inventory.json")
        old = inventory.read_bytes()
        plan = specmake.plan(self.root)
        self.catalog.write_bytes(b"manual")
        with self.assertRaisesRegex(ValueError, "concurrent"):
            plan.apply()
        with self.assertRaisesRegex(ValueError, "edited"):
            specmake.plan(self.root).apply()
        self.assertEqual(self.catalog.read_bytes(), b"manual")
        self.assertEqual(inventory.read_bytes(), old)

    def test_mixed(self):
        target = self.area / "targets/catalog.json"
        target.write_text('{"format":"markdown","output":"catalog.md","ownership":"mixed"}')
        self.catalog.parent.mkdir()
        self.catalog.write_bytes(b"intro\n<!-- specmake:start -->\n<!-- specmake:end -->\nnotes")
        self.cli("build")
        self.catalog.write_bytes(self.catalog.read_bytes().replace(b"intro", b"user"))
        self.rules.write_text(self.rules.read_text().replace("Entry", "Updated"))
        self.cli("build")
        self.assertIn(b"Updated", self.catalog.read_bytes())
        self.assertTrue(self.catalog.read_bytes().startswith(b"user"))
        self.catalog.write_bytes(self.catalog.read_bytes().replace(b"Updated", b"Manual"))
        self.assertTrue(specmake.plan(self.root).conflicts)

    def test_protected(self):
        for mode in ("external", "authored"):
            (self.area / "targets/catalog.json").write_text(json.dumps(
                dict(format="markdown", output="catalog.md", ownership=mode)))
            with self.assertRaisesRegex(ValueError, "protected"):
                specmake.plan(self.root).apply()
            self.assertFalse(self.catalog.exists())

    def test_rollback(self):
        batch = specmake.plan(self.root)
        original = outputs.replace
        def fail_second(path, data):
            if path.name == "inventory.json":
                raise OSError("no space")
            original(path, data)
        with patch.object(outputs, "replace", fail_second), self.assertRaises(OSError):
            batch.apply()
        self.assertFalse(self.catalog.exists())

    def test_agent_pack(self):
        guide = self.root / "AGENTS.md"
        guide.write_text("Keep local rules")
        with self.config.open("a") as out:
            out.write('[agents]\nlanguage="python"\nguidance="AGENTS.md"\n')
        self.cli("agents", "init")
        self.assertEqual(self.cli("agents", "check"), 0)
        skills = self.root / ".agents/skills"
        self.assertEqual(len(list(skills.glob("*/SKILL.md"))), 19)
        self.assertIn("repair preview", (skills / "specmake-repair/SKILL.md").read_text())
        guides = ("design", "formalize", "generate-tests", "verify", "architecture-review",
                  "ontology-maintenance", "ontology-reasoning")
        for key in guides:
            original = (specmake.ROOT / ".agents/skills" / key / "SKILL.md").read_text()
            installed = (skills / f"specmake-{key}/SKILL.md").read_text()
            self.assertTrue(installed.startswith(f"---\nname: specmake-{key}\n"))
            self.assertTrue(installed.endswith(original.split("\n---\n", 1)[1].strip() + "\n"))
            self.assertIn("AGENTS.md", installed)
            self.assertIn("project's Python environment", installed)
        skill = skills / "specmake-implement/SKILL.md"
        self.assertIn("Python", skill.read_text())
        self.config.write_text(self.config.read_text().replace('language="python"', 'language="generic"'))
        self.assertEqual(self.cli("agents", "check"), 1)
        self.assertEqual(self.cli("agents", "sync"), 0)
        self.assertEqual(self.cli("agents", "check"), 0)
        skill = skills / "specmake-design/SKILL.md"
        self.assertIn("own toolchain", skill.read_text())
        self.assertIn("typed signature", skill.read_text())
        skill.write_text("user change")
        self.assertEqual(self.cli("agents", "check"), 1)
        with self.assertRaisesRegex(ValueError, "edited"):
            agents.run(self.root, "sync")
        self.assertEqual(skill.read_text(), "user change")
        self.assertEqual(guide.read_text(), "Keep local rules")

    def test_input_race(self):
        self.suite.write_text("from pathlib import Path\nPath('suite.py').write_text('pass')\n")
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            verification.verify(self.root, specmake.index)
        self.assertEqual(self.state(), "missing")

    def test_receipt_consistency(self):
        self.assertEqual(self.cli("verify"), 0)
        _, path, _, saved = verification.inspect(self.root, specmake.index(self.root))
        for code in (1, False, None, 0.0, "0"):
            with self.subTest(code=code):
                saved["unit"]["exit_code"] = code
                path.write_text(json.dumps(saved))
                self.assertEqual(self.state(), "unknown")
        del saved["unit"]["exit_code"]
        path.write_text(json.dumps(saved))
        self.assertEqual(self.state(), "unknown")
        self.assertEqual(self.cli("verify", "--affected"), 0)
        self.assertEqual(self.state(), "passed")
        self.assertEqual(json.loads(path.read_text())["unit"]["exit_code"], 0)

    def test_validator_version(self):
        with self.config.open("a") as out:
            out.write('version="1"\n')
        self.assertEqual(self.cli("verify"), 0)
        self.config.write_text(self.config.read_text().replace('version="1"', 'version="2"'))
        self.assertEqual(self.state(), "stale")

    def test_polyglot_agent_profiles(self):
        with self.config.open("a") as out:
            out.write('[agents]\nlanguage="haskell"\n')
        self.assertEqual(self.cli("agents", "init"), 0)
        self.assertEqual(self.cli("agents", "check"), 0)
        skills = self.root / ".agents/skills"
        self.assertEqual(len(list(skills.glob("*/SKILL.md"))), 19)
        self.assertIn("domain functions pure", (skills / "specmake-design/SKILL.md").read_text())
        self.assertIn("Project profile is haskell.", (skills / "specmake-explore/SKILL.md").read_text())

        profiles = [
            ("shen", "{A --> B}"),
            ("c", "header preconditions"),
            ("javascript", "JSDoc and contract comments"),
        ]
        current = "haskell"
        for lang, marker in profiles:
            with self.subTest(language=lang):
                self.config.write_text(
                    self.config.read_text().replace(f'language="{current}"', f'language="{lang}"')
                )
                current = lang
                self.assertEqual(self.cli("agents", "check"), 1)
                self.assertEqual(self.cli("agents", "sync"), 0)
                self.assertEqual(self.cli("agents", "check"), 0)
                self.assertEqual(len(list(skills.glob("*/SKILL.md"))), 19)
                self.assertIn(marker, (skills / "specmake-design/SKILL.md").read_text())
                self.assertIn(f"Project profile is {lang}.", (skills / "specmake-explore/SKILL.md").read_text())

        self.config.write_text(
            self.config.read_text().replace(f'language="{current}"', 'language="fortran"')
        )
        with self.assertRaisesRegex(ValueError, "unknown language profile fortran"):
            agents.run(self.root, "check")
