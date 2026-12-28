"""Independent examples for AC-58."""
import json
from pathlib import Path
import sys
import subprocess
import shutil
import tempfile
import unittest
from implementations.python import mutation


class Mutation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "specmake.toml").write_text('[project]\nname="fixture"\nschema=1\nworkspace="."\n[sources]\nsections=[]\n[mutation]\npolicy="policy.json"\n')
        (self.root / "metadata/dependencies").mkdir(parents=True)
        (self.root / "metadata/dependencies/trace.json").write_text("{}")
        (self.root / "metadata/provenance").mkdir(parents=True)
        (self.root / "metadata/provenance/reports.json").write_text("{}\n")
        (self.root / "rule.txt").write_text("age >= 18")
        (self.root / "examples.json").write_text("[16,20]")
        (self.root / "plugin.py").write_text('''import json,sys
request=json.load(sys.stdin)
print(json.dumps({'version':1,'mutants':[{'id':k,'path':'rule.txt','old':'>=','new':'>'} for k in request['cases']]}))
''')
        (self.root / "oracle.py").write_text('''import json
from pathlib import Path
ages=json.loads(Path('examples.json').read_text())
rule=Path('rule.txt').read_text()
failures=[age for age in ages if (age >= 18 if '>=' in rule else age > 18) != (age >= 18)]
print(json.dumps({'outcome':'killed','witness':failures} if failures else {'outcome':'pass'}))
''')
        self.data = {"version": 1, "timeout": 5, "minimum_score": 1,
                     "mutator": [sys.executable, "{controller}/plugin.py"],
                     "cases": {"boundary": {"subject": "FR-01", "kind": "requirement", "target": "generic",
                         "operator": "boundary", "path": "rule.txt", "old": ">=", "new": ">", "covers": ["*"],
                         "check": [sys.executable, "{controller}/oracle.py"], "control": {"outcome": "pass"},
                         "expected": {"outcome": "killed", "witness": [18]}}}}
        (self.root / "policy.json").write_text(json.dumps(self.data))

    def test_boundary_and_freshness(self):
        first = mutation.campaign(self.root, self.data, ["boundary"], [])
        self.assertEqual(first["summary"]["counts"], {"survived": 1})
        self.assertFalse(first["summary"]["passed"])
        (self.root / "examples.json").write_text("[16,18,20]")
        second = mutation.campaign(self.root, self.data, ["boundary"], [])
        self.assertEqual(second["summary"]["dynamic_score"], 1)
        self.assertTrue(second["summary"]["passed"])
        self.assertEqual((self.root / "rule.txt").read_text(), "age >= 18")
        path = self.root / mutation.RECEIPT
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(second))
        self.assertEqual(mutation.violations(self.root, None), [])
        (self.root / "examples.json").write_text("[18]")
        self.assertIn("stale", mutation.violations(self.root, None)[0])

    def test_omission_and_unrelated_failure(self):
        plugin = self.root / "plugin.py"
        plugin.write_text('print(\'{"version":1,"mutants":[]}\')')
        result = mutation.campaign(self.root, self.data, ["boundary"], [])
        self.assertEqual(result["summary"]["counts"], {"missing": 1})
        self.assertIsNone(result["summary"]["dynamic_score"])
        self.assertFalse(result["summary"]["passed"])
        plugin.write_text('import json; print(json.dumps({"version":1,"mutants":[{"id":"boundary","path":"rule.txt","old":">=","new":">"}]}))')
        oracle = self.root / "oracle.py"
        oracle.write_text('import json; from pathlib import Path; print(json.dumps({"outcome":"pass"} if ">=" in Path("rule.txt").read_text() else {"outcome":"killed","witness":[99]}))')
        result = mutation.campaign(self.root, self.data, ["boundary"], [])
        self.assertEqual(result["summary"]["counts"], {"inconclusive": 1})
        self.assertFalse(result["summary"]["passed"])

    def test_noop_and_ambiguous(self):
        case = self.data["cases"]["boundary"]
        with self.assertRaisesRegex(ValueError, "no-op"):
            mutation.substitute(self.root, case, {"id":"boundary", "path":"rule.txt", "old":">=", "new":">="})
        (self.root / "rule.txt").write_text(">= >=")
        with self.assertRaisesRegex(ValueError, "exactly once"):
            mutation.substitute(self.root, case, {"id":"boundary", "path":"rule.txt", "old":">=", "new":">"})

    def test_staged_campaign(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)
        git("init", "-q")
        git("config", "user.name", "Mutation fixture")
        git("config", "user.email", "fixture@example.invalid")
        git("add", ".")
        git("commit", "-qm", "control")
        (self.root / "examples.json").write_text("[16,18,20]")
        git("add", "examples.json")
        (self.root / "examples.json").write_text("[16,20]")
        self.assertEqual(mutation.run(self.root, None, False), 0)
        self.assertEqual((self.root / "examples.json").read_text(), "[16,20]")
        git("add", mutation.RECEIPT)
        self.assertEqual(mutation.hook_activation.run(self.root), 0)
        (self.root / "examples.json").write_text("[17,20]")
        git("add", "examples.json")
        with self.assertRaisesRegex(ValueError, "stale"):
            mutation.hook_activation.run(self.root)

    def test_compiled_target(self):
        compiler = shutil.which("cc")
        if compiler is None:
            self.skipTest("C compiler unavailable")
        (self.root / "age.c").write_text("int main(void) { int age = 18; return age >= 18 ? 0 : 1; }\n")
        (self.root / "plugin.py").write_text('import json; print(json.dumps({"version":1,"mutants":[{"id":"boundary","path":"age.c","old":">=","new":">"}]}))')
        (self.root / "oracle.py").write_text("import json,subprocess; subprocess.run(["+repr(compiler)+", 'age.c', '-o', 'age'], check=True); run=subprocess.run(['./age']); print(json.dumps({'outcome':'pass'} if run.returncode==0 else {'outcome':'killed','witness':[18]}))")
        case = self.data["cases"]["boundary"]
        case.update({"path":"age.c", "kind":"implementation", "target":"c"})
        result = mutation.campaign(self.root, self.data, ["boundary"], [])
        self.assertEqual(result["summary"]["counts"], {"killed": 1})
        self.assertTrue(result["summary"]["passed"])
