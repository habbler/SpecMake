"""Independent checks for workflow delivery and missing instructions."""
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from implementations.python import agents, guidance

ROOT = Path(__file__).resolve().parents[2]


class Guidance(unittest.TestCase):
    def test_decisions(self):
        pack = json.loads((ROOT / "implementations/python/workflows.json").read_text())
        installed = dict(agents.procedures(pack, "Local advice", "generic", ""))
        for role, command, limit in [
            ("implement", "capabilities request.json", "no permission"),
            ("triage-issue", "learn observations.json", "independent origins"),
            ("formalize", "rules program.json --cold", "completeness"),
            ("design", "compose manifest.json", "direction"),
            ("impact-analysis", "--model --text", "process pairing"),
            ("explore", "--schema --text", "projected definition"),
            ("verify", "assess --baseline", "trusted framework controller"),
            ("prepare-pull-request", "agents coverage", "owning procedure"),
        ]:
            guide = installed["specmake-" + role].decode()
            self.assertIn(command, guide)
            self.assertIn(limit, guide)
        self.assertNotIn("adjacent [contract]", installed["specmake-implement"].decode())

    def test_specialists(self):
        pack = json.loads((ROOT / "implementations/python/workflows.json").read_text())
        installed = dict(agents.procedures(pack, "Local advice", "generic", ""))
        for name, phrases in [
            ("ontology-maintenance", ["learn observations.json", "cannot approve itself", "mismatched context"]),
            ("ontology-reasoning", ["rules program.json", "Report unknown", "withdrawing a premise"]),
        ]:
            self.assertIn(name + "/SKILL.md", (ROOT / "AGENTS.md").read_text())
            guide = installed["specmake-" + name].decode()
            for phrase in phrases + ["**Inputs**", "**Validators**", "**Preserves**"]:
                self.assertIn(phrase, guide)

    def test_coverage(self):
        self.assertEqual(guidance.violations(ROOT), [])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / ".agents/skills", root / ".agents/skills")
            for path in ["metadata/development.json", "implementations/python/workflows.json", "pyproject.toml"]:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / path, root / path)
            dev = root / "metadata/development.json"
            data = json.loads(dev.read_text())
            data["requirements"]["FR-99"] = ["accepted", "Future", []]
            dev.write_text(json.dumps(data))
            self.assertEqual(guidance.violations(root), [])
            for state in ("implemented", "verified", "released"):
                data["requirements"]["FR-99"][0] = state
                dev.write_text(json.dumps(data))
                self.assertIn("FR-99", str(guidance.violations(root)))
            folder = root / ".agents/skills/ontology-maintenance"
            guide = folder / "SKILL.md"
            guide.write_text(guide.read_text().replace("learn observations.json", "learn wrong.json"))
            self.assertIn("FR-42: missing instruction", str(guidance.violations(root)))
            contract = folder / "contract.json"
            spec = json.loads(contract.read_text())
            spec["requires"].remove("FR-43")
            contract.write_text(json.dumps(spec))
            self.assertIn("FR-43: unknown", str(guidance.violations(root)))
            package = root / "pyproject.toml"
            package.write_text(package.read_text().replace("*/SKILL.md", "other/SKILL.md"))
            self.assertIn("ontology-maintenance: missing portable", str(guidance.violations(root)))
            guide.unlink()
            self.assertIn("FR-38: missing instruction", str(guidance.violations(root)))
