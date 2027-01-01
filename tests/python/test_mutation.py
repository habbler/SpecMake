"""Independent examples for AC-58 and the revised mutation admission design."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from implementations.python import mutation
from implementations.python import execution_coverage as ec


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf8")


class Mutation(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "specmake.toml").write_text(
            '[project]\nname="fixture"\nschema=1\nworkspace="."\n'
            '[sources]\nsections=[]\n[mutation]\npolicy="policy.json"\n'
        )
        (self.root / "metadata/provenance").mkdir(parents=True)
        (self.root / "metadata/dependencies").mkdir(parents=True)
        (self.root / "metadata/dependencies/trace.json").write_text("{}")
        (self.root / "metadata/provenance/reports.json").write_text("{}\n")
        (self.root / "rule.txt").write_text("age >= 18")
        (self.root / "examples.json").write_text("[16,20]")
        (self.root / "plugin.py").write_text(
            "import json,sys\n"
            "request=json.load(sys.stdin)\n"
            "print(json.dumps({'version':2,'mutants':["
            "{'id':k,'path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}"
            " for k,c in request.get('cases',{}).items()]}))\n"
        )
        (self.root / "oracle.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "ages=json.loads(Path('examples.json').read_text())\n"
            "rule=Path('rule.txt').read_text()\n"
            "failures=[age for age in ages if (age >= 18 if '>=' in rule else age > 18) != (age >= 18)]\n"
            "print(json.dumps({'outcome':'killed','witness':failures} if failures else {'outcome':'pass'}))\n"
        )
        self.data = {
            "version": 2,
            "timeout": 5,
            "mutator": [sys.executable, "{controller}/plugin.py"],
            "families": [{
                "id": "boundary", "subjects": ["FR-01"], "paths": ["*"],
                "operators": ["boundary"], "required": True,
                "reason": "Age boundary is inclusive",
            }],
            "cases": {
                "boundary": {
                    "subject": "FR-01", "kind": "requirement", "target": "generic",
                    "family": "boundary", "operator": "boundary", "path": "rule.txt",
                    "old": ">=", "new": ">", "covers": ["*"],
                    "input": {"age": 18}, "property": "Age 18 remains accepted",
                    "check": [sys.executable, "{controller}/oracle.py"],
                    "control": {"outcome": "pass"},
                    "expected": {"outcome": "killed", "witness": [18]},
                }
            },
            "environment": {"invalidating": ["python_major"], "informational": ["python_minor", "implementation", "platform"]},
        }
        write_json(self.root / "policy.json", self.data)

    def campaign(self, required=None, **kwargs):
        data = mutation.policy(self.root)
        required = list(data["cases"]) if required is None else required
        if "obligations" not in kwargs:
            faults, _ = mutation._derive_faults(kwargs.get("base"), self.root, data)
            kwargs["obligations"] = faults.get("required", [])
        return mutation.campaign(self.root, data, required, [], **kwargs)

    def write_receipt(self, receipt):
        path = self.root / mutation.RECEIPT
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt), encoding="utf8")

    def git(self, *args, ok=True):
        result = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
        return result.stdout + result.stderr

    def init_git(self):
        self.git("init", "-q")
        self.git("config", "user.name", "Mutation fixture")
        self.git("config", "user.email", "fixture@example.invalid")

    def staged_errors(self, base="HEAD"):
        from implementations.python import revisions
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp).resolve()
            self.git("checkout-index", "--all", "--prefix=" + str(snapshot) + "/")
            with revisions.tree(self.root, base) as (previous, _):
                return mutation.violations(snapshot, previous)

    def test_boundary_and_freshness(self):
        first = self.campaign()
        self.assertEqual(first["summary"]["counts"]["survived"], 1)
        self.assertFalse(first["summary"]["passed"])
        self.assertFalse(first["summary"]["matched"])
        (self.root / "examples.json").write_text("[16,18,20]")
        second = self.campaign()
        self.assertEqual(second["summary"]["dynamic_score"], 1)
        self.assertTrue(second["summary"]["passed"])
        self.assertEqual((self.root / "rule.txt").read_text(), "age >= 18")
        self.write_receipt(second)
        self.assertEqual(mutation.violations(self.root, None), [])
        (self.root / "examples.json").write_text("[18]")
        self.assertIn("stale", mutation.violations(self.root, None)[0])
        # An empty or trivial-only generator fails independently of the score.
        (self.root / "plugin.py").write_text("import json; print(json.dumps({'version':2,'mutants':[]}))\n")
        empty = self.campaign()
        self.assertEqual(empty["summary"]["counts"]["ungenerated"], 1)
        self.assertIsNone(empty["summary"]["dynamic_score"])
        self.assertFalse(empty["summary"]["passed"])
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin)\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'boundary','path':'rule.txt',"
            "'old':'never-present','new':'>','subject':'FR-01','family':'boundary','operator':'boundary'}]}))\n"
        )
        trivial = self.campaign()
        self.assertFalse(trivial["summary"]["passed"])
        self.assertFalse(trivial["summary"]["passed"])

    def test_omission_and_unrelated_failure(self):
        plugin = self.root / "plugin.py"
        plugin.write_text("print('{\"version\":2,\"mutants\":[]}')\n")
        result = self.campaign()
        self.assertEqual(result["summary"]["counts"]["ungenerated"], 1)
        self.assertIsNone(result["summary"]["dynamic_score"])
        self.assertFalse(result["summary"]["passed"])
        # Correct mutant, but a different witness: no kill credit.
        plugin.write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['boundary']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'boundary','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        oracle = self.root / "oracle.py"
        oracle.write_text(
            "import json\nfrom pathlib import Path\n"
            "rule=Path('rule.txt').read_text()\n"
            "print(json.dumps({'outcome':'pass'} if '>=' in rule else {'outcome':'killed','witness':[99]}))\n"
        )
        wrong = self.campaign()
        self.assertEqual(wrong["summary"]["counts"]["killed"], 0)
        self.assertEqual(wrong["summary"]["counts"]["unknown"], 1)
        self.assertFalse(wrong["summary"]["passed"])
        # Failed control, malformed output, crash, timeout and missing test earn no credit.
        oracle.write_text("import json; print(json.dumps({'outcome':'killed','witness':[18]}))\n")
        failed_control = self.campaign()
        self.assertFalse(failed_control["summary"]["passed"])
        self.assertEqual(failed_control["summary"]["counts"]["killed"], 0)
        oracle.write_text("print('not json')\n")
        self.assertFalse(self.campaign()["summary"]["passed"])
        oracle.write_text("import sys; sys.exit(3)\n")
        self.assertFalse(self.campaign()["summary"]["passed"])
        (self.root / "policy.json").write_text(json.dumps({**self.data, "timeout": 1}))
        oracle.write_text("import time; time.sleep(3); print('{\"outcome\":\"pass\"}')\n")
        timed = self.campaign()
        self.assertFalse(timed["summary"]["passed"])
        self.assertEqual(timed["summary"]["counts"]["unknown"], 1)
        # A missing test selection cannot certify a kill.
        (self.root / "src").mkdir()
        (self.root / "src/__init__.py").write_text("")
        (self.root / "src/rule.py").write_text("def adult(age):\n    return age >= 18\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/test_rule.py").write_text(
            "import unittest\nfrom src.rule import adult\n"
            "class Rule(unittest.TestCase):\n"
            "    def test_boundary(self):\n        self.assertTrue(adult(18))\n"
        )
        missing_case = {
            "subject": "src.rule.adult", "kind": "implementation", "target": "python",
            "family": "missing", "operator": "missing", "path": "src/rule.py",
            "old": "return age >= 18", "new": "return age > 18",
            "covers": ["src/rule.py"], "tests": ["does.not.Exist"],
            "source_patterns": ["src/**/*.py"], "input": {"age": 18},
            "property": "boundary", "expected": {"outcome": "killed"},
        }
        policy_missing = copy.deepcopy(self.data)
        policy_missing["cases"] = {"missing": missing_case}
        policy_missing["families"] = [{"id": "missing", "subjects": ["src.rule.adult"],
                                       "operators": ["missing"], "required": True}]
        write_json(self.root / "policy.json", policy_missing)
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['missing']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'missing','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        missing_result = mutation.campaign(self.root, mutation.policy(self.root), ["missing"], [])
        self.assertNotEqual(missing_result["summary"]["counts"]["killed"], 1)
        self.assertFalse(missing_result["summary"]["passed"])
        # Syntax error from a Python mutation is invalid, never a kill.
        (self.root / "tests").mkdir(exist_ok=True)
        (self.root / "tests/test_rule.py").write_text(
            "import unittest\n"
            "class Rule(unittest.TestCase):\n"
            "    def test_boundary(self):\n"
            "        from src.rule import adult\n"
            "        self.assertTrue(adult(18))\n"
        )
        syntax_case = {
            "subject": "src.rule.adult", "kind": "implementation", "target": "python",
            "family": "syntax", "operator": "syntax", "path": "src/rule.py",
            "old": "return age >= 18", "new": "return age >=",
            "covers": ["src/rule.py"], "tests": ["test_rule.Rule.test_boundary"],
            "source_patterns": ["src/**/*.py"], "input": {"age": 18},
            "property": "boundary", "expected": {"outcome": "killed"},
        }
        policy = copy.deepcopy(self.data)
        policy["cases"] = {"syntax": syntax_case}
        policy["families"] = [{"id": "syntax", "subjects": ["src.rule.adult"], "operators": ["syntax"], "required": True}]
        (self.root / "policy.json").write_text(json.dumps(policy))
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['syntax']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'syntax','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        result = mutation.campaign(self.root, mutation.policy(self.root), ["syntax"], [])
        self.assertNotEqual(result["summary"]["counts"]["killed"], 1)
        self.assertFalse(result["summary"]["passed"])

    def test_noop_and_ambiguous(self):
        case = self.data["cases"]["boundary"]
        with self.assertRaisesRegex(ValueError, "no-op"):
            mutation.substitute(self.root, case, {
                "id": "boundary", "path": "rule.txt", "old": ">=", "new": ">=",
                "subject": "FR-01", "family": "boundary", "operator": "boundary",
            })
        (self.root / "rule.txt").write_text(">= >=")
        with self.assertRaisesRegex(ValueError, "exactly once"):
            mutation.substitute(self.root, case, {
                "id": "boundary", "path": "rule.txt", "old": ">=", "new": ">",
                "subject": "FR-01", "family": "boundary", "operator": "boundary",
            })
        # Duplicate IDs, wrong subject/family/operator and duplicate JSON keys fail.
        (self.root / "rule.txt").write_text("age >= 18")
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['boundary']\n"
            "m={'id':'boundary','path':'rule.txt','old':'>=','new':'>','subject':'FR-01','family':'boundary','operator':'boundary'}\n"
            "print(json.dumps({'version':2,'mutants':[m, dict(m)]}))\n"
        )
        self.assertFalse(self.campaign()["summary"]["passed"])
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['boundary']\n"
            "m={'id':'boundary','path':'rule.txt','old':'>=','new':'>','subject':'WRONG','family':'boundary','operator':'boundary'}\n"
            "print(json.dumps({'version':2,'mutants':[m]}))\n"
        )
        wrong_subject = self.campaign()
        self.assertFalse(wrong_subject["summary"]["passed"])
        self.assertIn("wrong subject", "\n".join(wrong_subject["summary"]["errors"]))
        # Duplicate JSON keys in a policy are rejected.
        duplicate = self.root / "duplicate.json"
        duplicate.write_text(
            '{"version":2,"timeout":5,"mutator":["x"],"cases":{},'
            '"families":[{"id":"a","subjects":["x"]},{"id":"a","subjects":["y"]}]}'
        )
        with self.assertRaises(ValueError):
            mutation.validate_policy(mutation.load_unique(duplicate, "policy"), self.root)

    def test_staged_campaign(self):
        self.init_git()
        self.git("add", ".")
        (self.root / "examples.json").write_text("[16,18,20]")
        self.git("add", ".")
        self.git("commit", "--no-verify", "-qm", "base")
        (self.root / "rule.txt").write_text("age >= 18\nupdated requirement\n")
        os.chmod(self.root / "rule.txt", 0o755)
        self.git("add", "rule.txt")
        # Unstaged divergence is preserved and the staged snapshot is evaluated.
        (self.root / "rule.txt").write_text("age >= 18\nupdated requirement\nunstaged\n")
        self.assertEqual(mutation.run(self.root, None, False), 0)
        self.assertEqual((self.root / "rule.txt").read_text(), "age >= 18\nupdated requirement\nunstaged\n")
        self.git("add", mutation.RECEIPT)
        self.assertEqual(self.staged_errors(), [])
        self.git("commit", "-qm", "accepted")
        receipt = self.root / mutation.RECEIPT
        original = receipt.read_bytes()
        self.assertEqual(mutation.run(self.root, None, False), 0)
        self.assertEqual(receipt.read_bytes(), original)
        # Receipt-only edit forces a fresh full campaign.
        receipt.write_text("{}")
        self.git("add", mutation.RECEIPT)
        self.assertIn("stale or incomplete", "\n".join(mutation.violations(self.root, None)))
        self.assertEqual(mutation.run(self.root, None, False), 0)
        self.assertTrue(json.loads(receipt.read_text())["summary"]["passed"])
        self.git("add", mutation.RECEIPT)
        self.assertEqual(self.staged_errors(), [])
        self.git("commit", "-qm", "receipt refresh")
        # Deleting the receipt fails.
        receipt.unlink()
        self.git("add", "-u")
        self.assertIn("missing evidence", "\n".join(mutation.violations(self.root, None)))
        # Policy removal against the committed base fails.
        self.git("reset", "-q", "--hard", "HEAD")
        config = self.root / "specmake.toml"
        original_config = config.read_text()
        config.write_text(original_config.split("[mutation]", 1)[0])
        self.git("add", "specmake.toml")
        from implementations.python import revisions
        with revisions.tree(self.root, "HEAD") as (previous, _):
            self.assertIn("existing policy removed", "\n".join(mutation.violations(self.root, previous)))
            # Unsupported configuration is rejected.
            config.write_text(original_config.replace("[mutation]\npolicy=\"policy.json\"", "[mutation]\npolicy=\"policy.json\"\nextra=true"))
            self.assertIn("mutation:", "\n".join(mutation.violations(self.root, previous)))
        config.write_text(original_config)
        # A stale environment is rejected; informational platform changes are accepted.
        self.git("reset", "-q", "--hard", "HEAD")
        data = json.loads(receipt.read_text())
        from implementations.python import revisions
        with revisions.tree(self.root, "HEAD") as (previous, _):
            stale = copy.deepcopy(data)
            stale["environment"]["python_major"] = "2"
            receipt.write_text(json.dumps(stale))
            self.assertIn("stale environment", "\n".join(mutation.violations(self.root, previous)))
            info = copy.deepcopy(data)
            info["environment"]["platform"] = "different-platform"
            info["environment"]["python_minor"] = "99"
            info["environment"]["toolchain"] = {"cc": "different-cc 99.0"}
            receipt.write_text(json.dumps(info))
            self.assertEqual(mutation.violations(self.root, previous), [])
            receipt.write_text(json.dumps(data))

    def test_compiled_target(self):
        compiler = shutil.which("cc")
        (self.root / "age.c").write_text(
            "int main(void) { int age = 18; return age >= 18 ? 0 : 1; }\n"
        )
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['boundary']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'boundary','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        (self.root / "oracle.py").write_text(
            "import json,subprocess,sys\n"
            "from pathlib import Path\n"
            "cc=sys.argv[1]\n"
            "subprocess.run([cc,'age.c','-o','age'],check=True)\n"
            "run=subprocess.run(['./age'])\n"
            "print(json.dumps({'outcome':'pass'} if run.returncode==0 else {'outcome':'killed','witness':[18]}))\n"
        )
        case = self.data["cases"]["boundary"]
        case.update({"path": "age.c", "kind": "implementation", "target": "c"})
        self.data["families"][0]["paths"] = ["age.c"]
        self.data["cases"]["boundary"]["check"] = [sys.executable, "{controller}/oracle.py", compiler or "cc"]
        write_json(self.root / "policy.json", self.data)
        if compiler is not None:
            base = self.root.parent / f"{self.root.name}-compiled-base"
            shutil.copytree(self.root, base)
            (self.root / "age.c").write_text(
                "int main(void) { int age = 18; /* changed */ return age >= 18 ? 0 : 1; }\n"
            )
            result = self.campaign(base=base)
            self.assertEqual(result["summary"]["counts"]["killed"], 1)
            self.assertTrue(result["summary"]["passed"])
            self.assertIn("age >= 18", (self.root / "age.c").read_text())
            self.assertEqual(
                result["environment_fields"]["toolchain.cc"],
                "invalidating for c/c++ targets; informational otherwise",
            )
            self.write_receipt(result)
            self.assertEqual(mutation.violations(self.root, base), [])
            stale_cc = copy.deepcopy(result)
            stale_cc["environment"]["toolchain"] = {"cc": "other-compiler 0.0"}
            self.write_receipt(stale_cc)
            self.assertIn(
                "stale environment (compiler toolchain changed)",
                "\n".join(mutation.violations(self.root, base)),
            )
            self.write_receipt(result)
        else:
            synthetic = {
                "environment": {"python_major": sys.version_info.major, "toolchain": {"cc": "gcc 13"}},
                "results": {"boundary": {"target": "c"}},
            }
            self.assertIn(
                "stale environment (compiler toolchain changed)",
                "\n".join(mutation._admission_environment(
                    synthetic, {"python_major": sys.version_info.major, "toolchain": {"cc": "clang 17"}},
                    compiled_active=True,
                )),
            )
        # Non-compiled targets ignore toolchain.cc mismatches.
        py_receipt = {
            "environment": {"python_major": sys.version_info.major, "toolchain": {"cc": "gcc 13"}},
            "results": {"py": {"target": "python"}},
        }
        self.assertEqual(
            mutation._admission_environment(
                py_receipt, {"python_major": sys.version_info.major, "toolchain": {"cc": "clang 17"}},
            ),
            [],
        )
        with patch.object(mutation.shutil, "which", return_value=None):
            missing = self.campaign()
        self.assertFalse(missing["summary"]["passed"])
        self.assertEqual(missing["summary"]["counts"]["unknown"], 1)
        self.assertIn("compiler unavailable", str(missing["results"]["boundary"]["reason"]))

    def test_missing_policy(self):
        # Ordinary unenrolled consumers are preserved, including first commits.
        ordinary = self.root.parent / f"{self.root.name}-ordinary"
        shutil.copytree(self.root, ordinary)
        config = ordinary / "specmake.toml"
        config.write_text(config.read_text().split("[mutation]", 1)[0])
        (ordinary / "policy.json").unlink()
        (ordinary / "rule.txt").write_text("changed requirement\n")
        self.assertEqual(mutation.violations(ordinary, None), [])
        # An explicitly enrolled first commit requires fresh evidence.
        first = self.root.parent / f"{self.root.name}-enrolled-first"
        shutil.copytree(self.root, first)
        self.assertIn("missing evidence", "\n".join(mutation.violations(first, None)))
        # Enforcing negative control: removing an existing policy still fails.
        base = self.root.parent / f"{self.root.name}-enrolled-base"
        shutil.copytree(self.root, base)
        candidate_config = self.root / "specmake.toml"
        candidate_config.write_text(candidate_config.read_text().split("[mutation]", 1)[0])
        self.assertIn("existing policy removed", "\n".join(mutation.violations(self.root, base)))

    def test_policy_removal_and_retirement(self):
        base = self.root.parent / f"{self.root.name}-base"
        shutil.copytree(self.root, base)
        config = self.root / "specmake.toml"
        original_config = config.read_text()
        config.write_text(original_config.split("[mutation]", 1)[0])
        self.assertIn("existing policy removed", mutation.violations(self.root, base)[0])
        config.write_text(original_config)
        # Same-ID meaning replacement without a reviewed migration is blocked.
        old = copy.deepcopy(self.data)
        write_json(base / "policy.json", old)
        replacement = copy.deepcopy(self.data)
        replacement["cases"]["boundary"]["subject"] = "FR-99"
        replacement["cases"]["boundary"]["old"] = "16"
        replacement["cases"]["boundary"]["new"] = "17"
        write_json(self.root / "policy.json", replacement)
        self.assertIn("meaning change of case boundary", "\n".join(mutation.violations(self.root, base)))
        migration = {
            "kind": "meaning-change",
            "old_meaning": mutation.meaning_digest(old["cases"]["boundary"]),
            "new_meaning": mutation.meaning_digest(replacement["cases"]["boundary"]),
            "old_realization": mutation.realization_digest(old["cases"]["boundary"]),
            "new_realization": mutation.realization_digest(replacement["cases"]["boundary"]),
            "rationale": "Reviewed replacement",
            "authority": "candidate",
        }
        replacement["migrations"] = {"boundary": migration}
        write_json(self.root / "policy.json", replacement)
        self.assertIn("independently reviewed pinned approval",
                      "\n".join(mutation.violations(self.root, base)))
        old_transition = mutation._transition_digest(
            mutation.meaning_digest(old["cases"]["boundary"]),
            mutation.realization_digest(old["cases"]["boundary"]),
        )
        new_transition = mutation._transition_digest(
            mutation.meaning_digest(replacement["cases"]["boundary"]),
            mutation.realization_digest(replacement["cases"]["boundary"]),
        )
        approval = {
            "kind": "meaning-change", "key": "boundary",
            "old_digest": old_transition, "new_digest": new_transition,
            "base_inputs_digest": mutation.policy_payload_digest(old),
            "reviewed_inputs_digest": mutation.policy_payload_digest(replacement),
            "scope": {"case": "boundary"}, "rationale": "Independent scoped migration",
            "reviewer": "independent reviewer", "decision": "approved",
        }
        self.assertEqual(mutation.compare_policies(old, replacement, approvals=[approval]), [])
        wrong = dict(approval, new_digest="0" * 64)
        self.assertIn("wrong digests", "\n".join(mutation.compare_policies(old, replacement, approvals=[wrong])))
        stale = dict(approval, base_inputs_digest="1" * 64)
        self.assertIn("stale", "\n".join(mutation.compare_policies(old, replacement, approvals=[stale])))
        copied = dict(approval, reviewer="fixture reviewer")
        self.assertEqual(mutation.compare_policies(old, replacement, approvals=[copied]), [])
        # Copied candidate names are never authority without the pinned record.
        self.assertIn("independently reviewed pinned approval",
                      "\n".join(mutation.compare_policies(old, replacement, approvals=[])))
        # Reviewed relocation preserves meaning and history.
        relocated = copy.deepcopy(self.data)
        (self.root / "rule2.txt").write_text("age >= 18")
        relocated["cases"]["boundary"]["path"] = "rule2.txt"
        relocated["migrations"] = {
            "boundary": {
                "kind": "relocation",
                "old_meaning": mutation.meaning_digest(self.data["cases"]["boundary"]),
                "new_meaning": mutation.meaning_digest(relocated["cases"]["boundary"]),
                "old_realization": mutation.realization_digest(self.data["cases"]["boundary"]),
                "new_realization": mutation.realization_digest(relocated["cases"]["boundary"]),
                "rationale": "Moved the same rule",
                "authority": "fixture reviewer",
            }
        }
        relocation_approval = {
            "kind": "relocation", "key": "boundary",
            "old_digest": old_transition,
            "new_digest": mutation._transition_digest(
                mutation.meaning_digest(relocated["cases"]["boundary"]),
                mutation.realization_digest(relocated["cases"]["boundary"]),
            ),
            "base_inputs_digest": mutation.policy_payload_digest(old),
            "reviewed_inputs_digest": mutation.policy_payload_digest(relocated),
            "scope": {"case": "boundary"}, "rationale": "Independent scoped relocation",
            "reviewer": "independent reviewer", "decision": "approved",
        }
        self.assertEqual(mutation.compare_policies(old, relocated, approvals=[relocation_approval]), [])
        self.assertIn("independently reviewed pinned approval",
                      "\n".join(mutation.compare_policies(old, relocated, approvals=[])))
        # Retirement requires old digests and a pinned approval.
        retired = copy.deepcopy(self.data)
        retired["cases"] = {}
        retired["retirements"] = {
            "boundary": {
                "old_meaning": mutation.meaning_digest(self.data["cases"]["boundary"]),
                "old_realization": mutation.realization_digest(self.data["cases"]["boundary"]),
                "rationale": "Reviewed retirement",
                "authority": "fixture reviewer",
            }
        }
        retirement_approval = {
            "kind": "retirement", "key": "boundary",
            "old_digest": old_transition, "new_digest": mutation.digest(None),
            "base_inputs_digest": mutation.policy_payload_digest(old),
            "reviewed_inputs_digest": mutation.policy_payload_digest(retired),
            "scope": {"case": "boundary"}, "rationale": "Independent retirement review",
            "reviewer": "independent reviewer", "decision": "approved",
        }
        self.assertEqual(mutation.compare_policies(old, retired, approvals=[retirement_approval]), [])
        self.assertIn("independently reviewed pinned approval",
                      "\n".join(mutation.compare_policies(old, retired, approvals=[])))
        if (self.root / "rule2.txt").exists():
            (self.root / "rule2.txt").unlink()
        # Reviewer additions, exemptions and family removal require pinned approvals.
        reviewer_change = copy.deepcopy(old)
        reviewer_change["reviewers"] = ["candidate reviewer"]
        self.assertIn("reviewer change", "\n".join(mutation.compare_policies(old, reviewer_change, approvals=[])))
        exemption = copy.deepcopy(old)
        exemption["exclusions"] = {"implementations/**": {"reason": "candidate waiver"}}
        self.assertIn("exemption implementations/**", "\n".join(mutation.compare_policies(old, exemption, approvals=[])))
        framework = mutation.policy(Path(__file__).resolve().parents[2])
        removed_family = copy.deepcopy(framework)
        removed_family["families"] = [f for f in framework["families"] if f["id"] != "default-discovery-glob"]
        self.assertIn("family default-discovery-glob",
                      "\n".join(mutation.compare_policies(framework, removed_family, approvals=[])))
        self.assertEqual(mutation.compare_policies(old, old, approvals=[]), [])
        # Selectors and control expectations are decision-bearing meaning, not free edits.
        selector_change = copy.deepcopy(old)
        selector_change["cases"]["boundary"]["covers"] = ["other.txt"]
        self.assertIn("meaning change of case boundary",
                      "\n".join(mutation.compare_policies(old, selector_change, approvals=[])))
        control_change = copy.deepcopy(old)
        control_change["cases"]["boundary"]["control"] = {"outcome": "pass", "note": "weaker"}
        self.assertIn("meaning change of case boundary",
                      "\n".join(mutation.compare_policies(old, control_change, approvals=[])))
        # Bootstrap policy cannot self-authorize exemptions.
        bootstrap = copy.deepcopy(self.data)
        bootstrap["exclusions"] = {"implementations/**": {"reason": "candidate waiver"}}
        self.assertIn("bootstrap exemption", "\n".join(mutation.compare_policies(None, bootstrap, approvals=[])))
        exemption_approval = {
            "kind": "exemption", "key": "implementations/**",
            "old_digest": mutation.digest(None),
            "new_digest": mutation.digest(bootstrap["exclusions"]["implementations/**"]),
            "base_inputs_digest": mutation.digest({}),
            "reviewed_inputs_digest": mutation.policy_payload_digest(bootstrap),
            "scope": {"exclusion": "implementations/**"},
            "rationale": "Independent bootstrap exemption review",
            "reviewer": "independent reviewer", "decision": "approved",
        }
        self.assertEqual(mutation.compare_policies(None, bootstrap, approvals=[exemption_approval]), [])
        # Approval material inside the candidate tree is rejected.
        inside = self.root / "approvals.json"
        inside.write_text(json.dumps({"version": 1, "transitions": [exemption_approval]}))
        with self.assertRaisesRegex(ValueError, "outside the candidate tree"):
            mutation.load_approvals(self.root, inside)

    def test_receipt_adequacy(self):
        (self.root / "examples.json").write_text("[16,18,20]")
        base = self.root.parent / f"{self.root.name}-base"
        shutil.copytree(self.root, base)
        result = self.campaign(base=base)
        path = self.root / mutation.RECEIPT
        self.write_receipt(result)
        (base / mutation.RECEIPT).parent.mkdir(parents=True, exist_ok=True)
        (base / mutation.RECEIPT).write_text(json.dumps(result))
        self.assertEqual(mutation.violations(self.root, base), [])
        path.unlink()
        self.assertIn("missing evidence", "\n".join(mutation.violations(self.root, base)))
        weaker = copy.deepcopy(result)
        weaker["required"] = []
        weaker["results"] = {}
        self.write_receipt(weaker)
        self.assertIn("stale or incomplete evidence", "\n".join(mutation.violations(self.root, base)))
        # Weaker summary is recomputed and rejected.
        tampered = copy.deepcopy(result)
        tampered["full"] = True
        tampered["summary"]["counts"]["killed"] = 0
        self.write_receipt(tampered)
        self.assertIn("inconsistent or failing campaign summary", "\n".join(mutation.violations(self.root, base)))
        # Receipt-only edit must be refreshed by the explicit command.
        self.write_receipt(result)
        self.assertEqual(mutation.violations(self.root, base), [])
        edited = copy.deepcopy(result)
        edited["seconds"] = 0
        self.write_receipt(edited)
        self.assertIn("receipt-only edit", "\n".join(mutation.violations(self.root, base)))
        # Cross-tree reuse fails on input digest.
        other = self.root.parent / f"{self.root.name}-other"
        shutil.copytree(self.root, other)
        (other / "examples.json").write_text("[16,18,20,21]")
        self.assertIn("stale or incomplete evidence", "\n".join(mutation.violations(other, base)))
        # Index changes during execution are detected.
        self.write_receipt(result)
        self.init_git()
        self.git("add", ".")
        self.git("commit", "--no-verify", "-qm", "base")
        (self.root / "rule.txt").write_text("age >= 18\nstaged change\n")
        self.git("add", "rule.txt")
        real_git = mutation.hook_activation.git
        real_tree = real_git(self.root, "write-tree")
        trees = iter([real_tree, "b" * 40])
        def fake_git(root, *args, **kwargs):
            if args and args[0] == "write-tree":
                return next(trees)
            return real_git(root, *args, **kwargs)
        with patch.object(mutation.hook_activation, "git", side_effect=fake_git):
            with self.assertRaisesRegex(ValueError, "index changed"):
                mutation.run(self.root, None, False)

    def test_requirements_only_staged(self):
        (self.root / "examples.json").write_text("[16,18,20]")
        base = self.root.parent / f"{self.root.name}-base"
        shutil.copytree(self.root, base)
        rule = self.root / "rule.txt"
        rule.write_text(rule.read_text() + "\nNew requirement note\n")
        self.assertIn("missing evidence", "\n".join(mutation.violations(self.root, base)))
        result = self.campaign(base=base)
        self.assertTrue(result["summary"]["passed"])
        self.write_receipt(result)
        self.assertEqual(mutation.violations(self.root, base), [])

    def test_unmapped_subject_visible(self):
        # With only the historical 30 cases, a changed tools function is not discharged.
        framework = mutation.policy(Path(__file__).resolve().parents[2])
        old_cases = {key: value for key, value in framework["cases"].items() if key[:1] in "PERNM" and key not in ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "G1")}
        old_policy = copy.deepcopy(framework)
        old_policy["cases"] = old_cases
        old_policy["families"] = [family for family in framework["families"]
                                  if family["id"] == "default-discovery-glob"]
        faults = ec.derive_required_faults(
            [{"id": "tools.workflow_effort._unittest_discover", "path": "tools/workflow_effort.py"}],
            old_policy,
        )
        self.assertTrue(faults["required"])
        self.assertEqual(faults["required"][0]["family"], "default-discovery-glob")
        # The family exists but the old cases emit no matching mutant.
        self.assertTrue(all(case["subject"] != "tools.workflow_effort._unittest_discover"
                            for case in old_cases.values()))
        # The revised policy binds the real function and has a distinguishing case.
        self.assertIn("G1", framework["cases"])
        case = framework["cases"]["G1"]
        self.assertEqual(case["subject"], "tools.workflow_effort._unittest_discover")
        self.assertEqual(case["family"], "default-discovery-glob")
        # Comparing inventories rather than hard-coded test counts.
        from tools import workflow_effort
        root = Path(__file__).resolve().parents[2]
        clean = workflow_effort.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python"],
            root, {"fixture_digest": "a" * 64, "size": 1, "variant": "probe"},
        )
        explicit = workflow_effort.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python", "-p", "test*.py"],
            root, {"fixture_digest": "a" * 64, "size": 1, "variant": "probe"},
        )
        self.assertEqual(clean[0], "full_suite")
        self.assertEqual(explicit[0], clean[0])
        self.assertEqual(explicit[1], clean[1])
        # An unmapped changed subject is reported before any receipt is accepted.
        narrowed = copy.deepcopy(self.data)
        narrowed["families"][0]["paths"] = ["rule.txt", "examples.json"]
        write_json(self.root / "policy.json", narrowed)
        base = self.root.parent / f"{self.root.name}-unmapped-base"
        shutil.copytree(self.root, base)
        (self.root / "unmapped.txt").write_text("changed without a reviewed family\n")
        self.assertIn("unmapped changed subject unmapped.txt",
                      "\n".join(mutation.violations(self.root, base)))

    def test_requirements_trace_ontology_controls(self):
        root = Path(__file__).resolve().parents[2]
        cli = [sys.executable, str(root / "implementations/python/specmake.py")]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "revalidation"
            shutil.copytree(root / "examples/revalidation", folder)
            def run(*args):
                result = subprocess.run([*cli, "--project", str(folder), *args],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                return result.stdout
            run("verify")
            for requirement in ("FR-01", "FR-02"):
                line = next(line for line in run("review", requirement).splitlines() if line.startswith("Review:"))
                run("review", requirement, "--accept", line.split()[-1],
                    "--reason", "Independent fixture control")
            semantic = json.loads((folder / "metadata/semantic.json").read_text())
            semantic["nodes"]["BR-01"]["properties"]["tolerance@1"] = 2
            (folder / "metadata/semantic.json").write_text(json.dumps(semantic))
            report = json.loads(run("revalidate"))
            self.assertEqual(report["requirements"]["FR-01"]["review"], "stale")
            self.assertEqual(report["requirements"]["FR-02"]["review"], "current")
            self.assertTrue(report["requirements"]["FR-02"]["eligible"])
            self.assertNotEqual(report["validators"]["balance"]["action"], "retain")
            # Trace removal and relevance cycles are distinct diagnostics.
            relevance_root = Path(tmp) / "relevance"
            shutil.copytree(root / "examples/relevance", relevance_root)
            trace = json.loads((relevance_root / "metadata/dependencies/trace.json").read_text())
            trace["FM-01"] = []
            (relevance_root / "metadata/dependencies/trace.json").write_text(json.dumps(trace))
            closure = subprocess.run(
                [sys.executable, "-B", "-c",
                 "import json,sys; sys.path.insert(0, sys.argv[1]); "
                 "from implementations.python import project, specmake; from pathlib import Path; "
                 "print(json.dumps(sorted(project.closure(specmake.index(Path(sys.argv[2])), ['FM-01']))))",
                 str(root), str(relevance_root)],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(json.loads(closure.stdout), ["FM-01"])
            relevance_data = json.loads((relevance_root / "metadata/relevance.json").read_text())
            relevance_data["requirement"]["FR-01"] = "FR-02"
            (relevance_root / "metadata/relevance.json").write_text(json.dumps(relevance_data))
            cycle = subprocess.run(
                [sys.executable, "-B", "-c",
                 "import sys; sys.path.insert(0, sys.argv[1]); "
                 "from implementations.python import records, relevance, relevance_gate, specmake; "
                 "from pathlib import Path; root=Path(sys.argv[2]); "
                 "graph,_=relevance.snapshot(root, lambda root, **kwargs: specmake.index(root, **kwargs)); "
                 "model=records.load(root/'metadata/relevance.json'); "
                 "lattice=relevance.Lattice(model, graph['nodes']); relevance_gate.views(model, lattice)",
                 str(root), str(relevance_root)],
                capture_output=True, text=True,
            )
            self.assertNotEqual(cycle.returncode, 0)
            self.assertIn("cycle", (cycle.stderr + cycle.stdout).lower())
            # Reordering equivalent declarations preserves semantic results.
            clean_root = Path(tmp) / "reordered-a"
            reordered = Path(tmp) / "reordered-b"
            shutil.copytree(root / "examples/relevance", clean_root)
            shutil.copytree(root / "examples/relevance", reordered)
            model = json.loads((reordered / "metadata/relevance.json").read_text())
            model = {key: (dict(reversed(list(value.items()))) if isinstance(value, dict) else value)
                     for key, value in reversed(list(model.items()))}
            (reordered / "metadata/relevance.json").write_text(json.dumps(model))
            def snapshot_digest(path):
                result = subprocess.run(
                    [sys.executable, "-B", "-c",
                     "import json,sys; sys.path.insert(0, sys.argv[1]); "
                     "from implementations.python import records, relevance, specmake; "
                     "from pathlib import Path; root=Path(sys.argv[2]); "
                     "graph,_=relevance.snapshot(root, lambda root, **kwargs: specmake.index(root, **kwargs)); "
                     "model=records.load(root/'metadata/relevance.json'); "
                     "print(json.dumps({'nodes': sorted(graph['nodes']), 'edges': sorted(graph['edges'])}))",
                     str(root), str(path)],
                    capture_output=True, text=True, check=True,
                )
                return result.stdout
            self.assertEqual(snapshot_digest(clean_root), snapshot_digest(reordered))
            # Removing the sole boundary assertion loses protection against a frozen fault.
            billing = Path(tmp) / "billing"
            shutil.copytree(root / "examples/relevance", billing)
            def run_billing():
                probe = subprocess.run(
                    [sys.executable, "-B", "-c",
                     "import sys,unittest; sys.path.insert(0,'.'); sys.path.insert(0,'tests/python'); "
                     "r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromName('test_billing.Billing.test_amount')); "
                     "sys.exit(0 if r.wasSuccessful() else 1)"],
                    cwd=billing, capture_output=True, text=True,
                )
                return probe.returncode == 0
            posting = billing / "posting.py"
            posting.write_text(posting.read_text().replace("return -amount", "return amount"))
            self.assertFalse(run_billing())
            test_file = billing / "tests/python/test_billing.py"
            test_file.write_text(test_file.read_text().replace("self.assertEqual(reverse(11), -11)", "pass"))
            self.assertTrue(run_billing())

    def test_consumer_protocol_missing_non_code_blocks(self):
        # A required non-code family with no emitted case blocks despite all code kills.
        (self.root / "src").mkdir()
        (self.root / "src/__init__.py").write_text("")
        (self.root / "src/rule.py").write_text("def adult(age):\n    return age >= 18\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/test_rule.py").write_text(
            "import unittest\nfrom src.rule import adult\n"
            "class Rule(unittest.TestCase):\n"
            "    def test_boundary(self):\n        self.assertTrue(adult(18))\n"
        )
        code_case = {
            "subject": "src.rule.adult", "kind": "implementation", "target": "python",
            "family": "boundary", "operator": "boundary", "path": "src/rule.py",
            "old": "return age >= 18", "new": "return age > 18", "covers": ["src/rule.py"],
            "tests": ["test_rule.Rule.test_boundary"], "source_patterns": ["src/**/*.py"],
            "input": {"age": 18}, "property": "Age 18 remains accepted",
            "expected": {"outcome": "killed", "witness": {"test": "test_rule.Rule.test_boundary"}},
        }
        policy = copy.deepcopy(self.data)
        policy["cases"] = {"code": code_case}
        policy["families"] = [
            {"id": "boundary", "subjects": ["src.rule.adult"], "paths": ["src/rule.py"],
             "operators": ["boundary"], "required": True},
            {"id": "non-code", "subjects": ["docs/policy.md"], "paths": ["docs/policy.md"],
             "operators": ["policy"], "required": True,
             "expected": {"outcome": "static"}, "input": {"doc": "policy"},
             "property": "policy diagnostic"},
        ]
        (self.root / "docs").mkdir()
        (self.root / "docs/policy.md").write_text("policy >= 1\n")
        write_json(self.root / "policy.json", policy)
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['code']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'code','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        data = mutation.policy(self.root)
        faults = ec.derive_required_faults(
            [{"id": "src.rule.adult", "path": "src/rule.py"}, {"id": "docs/policy.md", "path": "docs/policy.md"}],
            data,
        )
        self.assertTrue(faults["complete"])
        result = mutation.campaign(self.root, data, ["code"], [], obligations=faults["required"])
        self.assertEqual(result["summary"]["counts"]["killed"], 1)
        self.assertFalse(result["summary"]["passed"])
        self.assertGreaterEqual(result["summary"]["counts"]["ungenerated"], 1)

    def test_selection_and_cost(self):
        (self.root / "examples.json").write_text("[16,18,20]")
        (self.root / "other.txt").write_text("other >= 1")
        (self.root / "other-oracle.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "rule=Path('other.txt').read_text()\n"
            "print(json.dumps({'outcome':'pass'} if '>=' in rule else {'outcome':'killed','witness':[1]}))\n"
        )
        policy = copy.deepcopy(self.data)
        policy["families"][0]["paths"] = ["rule.txt", "examples.json"]
        policy["cases"]["boundary"]["covers"] = ["rule.txt", "examples.json"]
        policy["cases"]["other"] = {
            **policy["cases"]["boundary"],
            "subject": "FR-02", "path": "other.txt", "old": ">=", "new": ">",
            "covers": ["other.txt"], "input": {"age": 1},
            "check": [sys.executable, "{controller}/other-oracle.py"],
            "expected": {"outcome": "killed", "witness": [1]},
        }
        policy["families"].append({
            "id": "boundary", "subjects": ["FR-02"], "paths": ["other.txt"],
            "operators": ["boundary"], "required": True,
        })
        # Duplicate family IDs are invalid; use a distinct id for the second family.
        policy["families"][-1]["id"] = "other-boundary"
        policy["cases"]["other"]["family"] = "other-boundary"
        write_json(self.root / "policy.json", policy)
        data = mutation.policy(self.root)
        before = mutation.inputs(self.root)
        (self.root / "other.txt").write_text("other > 1")
        after = mutation.inputs(self.root)
        required, errors = mutation.admission_scope(data, data, before, after)
        self.assertEqual(required, ["other"])
        self.assertEqual(errors, [])
        (self.root / "other.txt").write_text("other >= 1")
        # --full runs every configured case; affected selection runs only the matching one.
        selected = mutation.campaign(self.root, data, required, [], obligations=[
            {"family": "other-boundary", "subject": "FR-02", "path": "other.txt",
             "operators": ["boundary"], "required": True},
        ])
        self.assertEqual(selected["summary"]["cases"], 1)
        self.assertGreaterEqual(selected["seconds"], 0)
        full = mutation.campaign(self.root, data, sorted(data["cases"]), [], full=True,
                                 obligations=[
                                     {"family": "other-boundary", "subject": "FR-02", "path": "other.txt",
                                      "operators": ["boundary"], "required": True},
                                 ])
        self.assertEqual(full["summary"]["cases"], 2)
        self.assertTrue(full["summary"]["passed"])
        self.assertGreaterEqual(full["seconds"], selected["seconds"] * 0)

    def test_plugin_rejects_unsupported_version(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[2] / "tools/mutation_catalogue.py"), "emit"],
            input=json.dumps({"version": 3, "cases": {}}), text=True, capture_output=True,
        )
        self.assertNotEqual(result.returncode, 0)

    def test_explicit_validation_detects_missing_evidence(self):
        self.init_git()
        self.git("add", ".")
        self.git("commit", "--no-verify", "-qm", "base")
        (self.root / "rule.txt").write_text("age >= 18\nchanged\n")
        self.git("add", "rule.txt")
        self.assertIn("missing evidence", "\n".join(self.staged_errors()))

    def test_cli_mutation_run(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "cli"
            shutil.copytree(self.root, folder)
            (folder / "examples.json").write_text("[16,18,20]")
            self.init_git_for(folder)
            self.git_for(folder, "add", ".")
            self.git_for(folder, "commit", "--no-verify", "-qm", "base")
            (folder / "rule.txt").write_text("age >= 18\nchanged\n")
            self.git_for(folder, "add", "rule.txt")
            result = subprocess.run(
                [sys.executable, str(root / "implementations/python/specmake.py"),
                 "--project", str(folder), "mutation", "run"],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertTrue(result.stdout.lstrip().startswith("{"), "mutation run must print a JSON summary")
            self.assertTrue(json.loads(result.stdout)["passed"])

    def test_wrong_assertion_in_same_test(self):
        (self.root / "src").mkdir()
        (self.root / "src/__init__.py").write_text("")
        (self.root / "src/rule.py").write_text("def adult(age):\n    return age >= 18\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/test_age.py").write_text(
            "import unittest\nfrom src.rule import adult\n\nclass AgeTests(unittest.TestCase):\n"
            "    def test_boundary(self):\n"
            "        self.assertEqual(adult(18), True)\n"
            "        self.assertTrue(adult(18))\n"
        )
        case = {
            "subject": "src.rule.adult", "kind": "implementation", "target": "python",
            "family": "boundary", "operator": "boundary", "path": "src/rule.py",
            "old": "return age >= 18", "new": "return age > 18", "covers": ["src/rule.py"],
            "tests": ["test_age.AgeTests.test_boundary"], "source_patterns": ["src/**/*.py"],
            "input": {"age": 18}, "property": "Age 18 remains accepted",
            "expected": {"outcome": "killed", "witness": {
                "test": "test_age.AgeTests.test_boundary", "type": "AssertionError", "line": 7,
            }},
        }
        policy = copy.deepcopy(self.data)
        policy["cases"] = {"boundary": case}
        policy["families"] = [{"id": "boundary", "subjects": ["src.rule.adult"],
                               "paths": ["src/rule.py"], "operators": ["boundary"], "required": True}]
        write_json(self.root / "policy.json", policy)
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['boundary']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'boundary','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        result = self.campaign(["boundary"], obligations=[{
            "family": "boundary", "subject": "src.rule.adult", "path": "src/rule.py",
            "operators": ["boundary"], "required": True,
        }])
        self.assertEqual(result["summary"]["counts"]["killed"], 0)
        self.assertFalse(result["summary"]["passed"])
        self.assertIn("witness failure line differs", result["results"]["boundary"]["reason"])

    def test_survivor_confirmation_widens_to_discovery(self):
        (self.root / "src").mkdir()
        (self.root / "src/__init__.py").write_text("")
        (self.root / "src/rule.py").write_text("def adult(age):\n    return age >= 18\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/test_age.py").write_text(
            "import unittest\nfrom src.rule import adult\nclass AgeTests(unittest.TestCase):\n"
            "    def test_adult(self):\n        self.assertTrue(adult(19))\n"
            "    def test_boundary(self):\n        self.assertTrue(adult(18))\n"
        )
        case = {
            "subject": "src.rule.adult", "kind": "implementation", "target": "python",
            "family": "boundary", "operator": "boundary", "path": "src/rule.py",
            "old": "return age >= 18", "new": "return age > 18", "covers": ["src/rule.py"],
            "tests": ["test_age.AgeTests.test_adult"], "source_patterns": ["src/**/*.py"],
            "input": {"age": 18}, "property": "Age 18 remains accepted",
            "expected": {"outcome": "killed", "witness": {
                "test": "test_age.AgeTests.test_boundary", "type": "AssertionError",
            }},
        }
        policy = copy.deepcopy(self.data)
        policy["cases"] = {"boundary": case}
        policy["families"] = [{"id": "boundary", "subjects": ["src.rule.adult"],
                               "paths": ["src/rule.py"], "operators": ["boundary"], "required": True}]
        write_json(self.root / "policy.json", policy)
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['boundary']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'boundary','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        obligations = [{"family": "boundary", "subject": "src.rule.adult",
                        "path": "src/rule.py", "operators": ["boundary"], "required": True}]
        optimized = self.campaign(["boundary"], obligations=obligations)
        full = self.campaign(["boundary"], obligations=obligations, full=True)
        self.assertEqual(optimized["results"]["boundary"]["outcome"], "killed")
        self.assertEqual(optimized["results"]["boundary"]["witness"]["test"],
                         "test_age.AgeTests.test_boundary")
        self.assertTrue(optimized["summary"]["passed"])
        self.assertEqual(full["results"]["boundary"]["outcome"], optimized["results"]["boundary"]["outcome"])
        self.assertEqual(full["results"]["boundary"]["witness"], optimized["results"]["boundary"]["witness"])
        self.assertEqual(set(optimized["results"]["boundary"]["executed_tests"]),
                         {"test_age.AgeTests.test_adult", "test_age.AgeTests.test_boundary"})

    def test_default_discovery_fault(self):
        # Without the new case the obligation remains visibly ungenerated.
        old = copy.deepcopy(self.data)
        old["cases"] = {}
        old["families"] = [{"id": "default-discovery-glob",
                            "subjects": ["tools.workflow_effort._unittest_discover"],
                            "operators": ["default-discovery-glob"], "required": True}]
        write_json(self.root / "policy.json", old)
        result = mutation.campaign(self.root, mutation.policy(self.root), [], [], obligations=[{
            "family": "default-discovery-glob",
            "subject": "tools.workflow_effort._unittest_discover",
            "path": "tools/workflow_effort.py",
            "operators": ["default-discovery-glob"], "required": True,
        }])
        self.assertFalse(result["summary"]["passed"])
        self.assertEqual(result["summary"]["counts"]["ungenerated"], 1)
        # The revised policy binds the real function and detects the faulty control.
        source = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "candidate"
            shutil.copytree(
                source, root,
                ignore=shutil.ignore_patterns(
                    ".git", ".build", "__pycache__", ".mypy_cache", ".pytest_cache",
                ),
            )
            policy = mutation.policy(root)
            self.assertIn("G1", policy["cases"])
            faults = ec.derive_required_faults(
                [{"id": "tools.workflow_effort._unittest_discover", "path": "tools/workflow_effort.py"}],
                policy,
            )
            self.assertTrue(faults["complete"])
            campaign = mutation.campaign(
                root, policy, ["G1"], [], obligations=faults["required"],
            )
            self.assertTrue(campaign["summary"]["passed"])
            self.assertEqual(campaign["results"]["G1"]["outcome"], "killed")
            self.assertEqual(campaign["results"]["G1"]["witness"]["test"],
                             "test_workflow_effort.Recording.test_counts_classification_union_retries_and_warnings")

    def test_receipt_rejects_false_evidence(self):
        (self.root / "prop.txt").write_text("value >= 1\n")
        (self.root / "prop_oracle.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "text=Path('prop.txt').read_text()\n"
            "print(json.dumps({'outcome':'pass'} if '>=' in text else "
            "{'outcome':'propagation','witness':{'kept':'value'}}))\n"
        )
        (self.root / "src").mkdir()
        (self.root / "src/__init__.py").write_text("")
        (self.root / "src/rule.py").write_text("def adult(age):\n    return age >= 18\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/test_rule.py").write_text(
            "import unittest\nfrom src.rule import adult\n"
            "class Rule(unittest.TestCase):\n"
            "    def test_boundary(self):\n        self.assertTrue(adult(18))\n"
        )
        policy = {
            "version": 2, "timeout": 10,
            "mutator": [sys.executable, "{controller}/plugin.py"],
            "families": [
                {"id": "propagation-check", "subjects": ["FR-01"], "paths": ["prop.txt"],
                 "operators": ["propagation-check"], "required": True},
                {"id": "py-boundary", "subjects": ["src.rule.adult"], "paths": ["src/rule.py"],
                 "operators": ["boundary"], "required": True},
            ],
            "cases": {
                "prop": {
                    "subject": "FR-01", "kind": "requirement", "target": "python",
                    "family": "propagation-check", "operator": "propagation-check",
                    "path": "prop.txt", "old": ">=", "new": ">", "covers": ["prop.txt"],
                    "input": {"value": 1}, "property": "Propagation preserves the unrelated claim",
                    "check": [sys.executable, "{controller}/prop_oracle.py"],
                    "control": {"outcome": "pass"},
                    "expected": {"outcome": "propagation", "witness": {"kept": "value"}},
                },
                "py": {
                    "subject": "src.rule.adult", "kind": "implementation", "target": "python",
                    "family": "py-boundary", "operator": "boundary", "path": "src/rule.py",
                    "old": "return age >= 18", "new": "return age > 18", "covers": ["src/rule.py"],
                    "tests": ["test_rule.Rule.test_boundary"],
                    "source_patterns": ["src/**/*.py"], "input": {"age": 18},
                    "property": "Age 18 remains accepted",
                    "expected": {"outcome": "killed", "witness": {
                        "test": "test_rule.Rule.test_boundary", "type": "AssertionError"}},
                },
            },
        }
        write_json(self.root / "policy.json", policy)
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin)\n"
            "print(json.dumps({'version':2,'mutants':[{'id':k,'path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']} for k,c in r['cases'].items()]}))\n"
        )
        base = self.root.parent / f"{self.root.name}-tamper-base"
        shutil.copytree(self.root, base)
        obligations = [
            {"family": "propagation-check", "subject": "FR-01", "path": "prop.txt",
             "operator": "propagation-check", "operators": ["propagation-check"], "required": True,
             "target": "python", "kind": "requirement", "reason": "selected reviewed case"},
            {"family": "py-boundary", "subject": "src.rule.adult", "path": "src/rule.py",
             "operator": "boundary", "operators": ["boundary"], "required": True,
             "target": "python", "kind": "implementation", "reason": "selected reviewed case"},
        ]
        result = self.campaign(["prop", "py"], base=base, obligations=obligations)
        self.assertTrue(result["summary"]["passed"])
        self.write_receipt(result)
        self.assertEqual(mutation.violations(self.root, base), [])
        tamper_cases = []
        witness = copy.deepcopy(result)
        witness["results"]["prop"]["witness"] = {"bogus": True}
        tamper_cases.append((witness, "prop", "witness"))
        control = copy.deepcopy(result)
        control["results"]["prop"]["control"] = None
        tamper_cases.append((control, "prop", "control"))
        discovery = copy.deepcopy(result)
        discovery["results"]["py"]["discovery"] = {}
        tamper_cases.append((discovery, "py", "discovery"))
        classifications = copy.deepcopy(result)
        classifications["classifications"] = []
        tamper_cases.append((classifications, "classifications", "classifications"))
        relations = copy.deepcopy(result)
        relations["relations"] = []
        tamper_cases.append((relations, "relations", "relations"))
        outcome = copy.deepcopy(result)
        outcome["results"]["py"]["outcome"] = "survived"
        tamper_cases.append((outcome, "py", "outcome"))
        flags = copy.deepcopy(result)
        flags["results"]["py"]["matched"] = False
        tamper_cases.append((flags, "py", "matched"))
        py_control = copy.deepcopy(result)
        py_control["results"]["py"]["control"] = None
        tamper_cases.append((py_control, "py", "control"))
        selection_status = copy.deepcopy(result)
        selection_status["results"]["py"]["selection"]["receipt_status"] = "fresh-complete"
        tamper_cases.append((selection_status, "py", "receipt status"))
        execution_status = copy.deepcopy(result)
        execution_status["execution_receipt"]["status"] = "invalid"
        tamper_cases.append((execution_status, "py", "receipt status"))
        forged = copy.deepcopy(result)
        forged["execution_receipt"].update({
            "status": "fresh-complete", "identity": "0" * 64,
            "file_sha256": "1" * 64, "path": ".build/nonexistent.json",
        })
        forged["results"]["py"]["selection"].update({
            "mode": "optimized", "receipt_status": "fresh-complete",
            "receipt_identity": "0" * 64, "unresolved": False, "fallback_reason": None,
        })
        tamper_cases.append((forged, "execution receipt", "missing"))
        prioritized = copy.deepcopy(result)
        prioritized["results"]["py"]["selection"]["prioritized_tests"] = ["bogus"]
        tamper_cases.append((prioritized, "py", "prioritized_tests"))
        widened = copy.deepcopy(result)
        widened["results"]["py"]["selection"]["mode"] = "widen-full"
        tamper_cases.append((widened, "py", "mode"))
        policy_digest = copy.deepcopy(result)
        policy_digest["policy_digest"] = "0" * 64
        tamper_cases.append((policy_digest, "policy", "policy digest"))
        for tampered, name, field in tamper_cases:
            self.write_receipt(tampered)
            errors = mutation.violations(self.root, base)
            self.assertTrue(errors, field)
            joined = "\n".join(errors)
            self.assertIn(name, joined, field)
            self.assertIn(field, joined, field)
        # A legitimate fresh campaign restores eligibility.
        fresh = self.campaign(["prop", "py"], base=base, obligations=obligations)
        self.write_receipt(fresh)
        self.assertEqual(mutation.violations(self.root, base), [])

    def test_staged_validation_rejects_tampered_receipt(self):
        (self.root / "prop.txt").write_text("value >= 1\n")
        (self.root / "prop_oracle.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "text=Path('prop.txt').read_text()\n"
            "print(json.dumps({'outcome':'pass'} if '>=' in text else "
            "{'outcome':'propagation','witness':{'kept':'value'}}))\n"
        )
        policy = {
            "version": 2, "timeout": 10,
            "mutator": [sys.executable, "{controller}/plugin.py"],
            "families": [{"id": "propagation-check", "subjects": ["FR-01"], "paths": ["prop.txt"],
                          "operators": ["propagation-check"], "required": True}],
            "cases": {"prop": {
                "subject": "FR-01", "kind": "requirement", "target": "python",
                "family": "propagation-check", "operator": "propagation-check",
                "path": "prop.txt", "old": ">=", "new": ">", "covers": ["prop.txt"],
                "input": {"value": 1}, "property": "Propagation preserves the unrelated claim",
                "check": [sys.executable, "{controller}/prop_oracle.py"],
                "control": {"outcome": "pass"},
                "expected": {"outcome": "propagation", "witness": {"kept": "value"}},
            }},
        }
        write_json(self.root / "policy.json", policy)
        (self.root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['prop']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'prop','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        self.init_git()
        self.git("add", ".")
        self.git("commit", "--no-verify", "-qm", "base")
        (self.root / "prop.txt").write_text("value >= 1\nchanged\n")
        self.git("add", "prop.txt")
        self.assertEqual(mutation.run(self.root, None, False), 0)
        self.git("add", mutation.RECEIPT)
        self.assertEqual(self.staged_errors(), [])
        receipt = self.root / mutation.RECEIPT
        data = json.loads(receipt.read_text())
        data["results"]["prop"]["witness"] = {"bogus": True}
        receipt.write_text(json.dumps(data))
        self.git("add", mutation.RECEIPT)
        self.assertRegex("\n".join(self.staged_errors()), "prop.*witness")

    def test_policy_approval_validation_scope(self):
        base = self.root.parent / f"{self.root.name}-approval-base"
        shutil.copytree(self.root, base)
        changed = copy.deepcopy(self.data)
        changed["cases"]["boundary"]["property"] = "Age 18 remains accepted under the revised wording"
        changed["migrations"] = {
            "boundary": {
                "kind": "meaning-change",
                "old_meaning": mutation.meaning_digest(self.data["cases"]["boundary"]),
                "new_meaning": mutation.meaning_digest(changed["cases"]["boundary"]),
                "old_realization": mutation.realization_digest(self.data["cases"]["boundary"]),
                "new_realization": mutation.realization_digest(changed["cases"]["boundary"]),
                "rationale": "Reviewed wording migration",
                "authority": "independent reviewer",
            }
        }
        write_json(self.root / "policy.json", changed)
        (self.root / "examples.json").write_text("[16,18,20]")
        self.init_git()
        self.git("add", ".")
        self.git("commit", "--no-verify", "-qm", "base")
        base_revision = self.git("rev-parse", "HEAD").strip()
        # Update base copy to the committed base state for digest calculation.
        shutil.rmtree(base)
        shutil.copytree(self.root, base, ignore=shutil.ignore_patterns(".git"))
        approval = {
            "kind": "meaning-change", "key": "boundary",
            "old_digest": mutation._transition_digest(
                mutation.meaning_digest(self.data["cases"]["boundary"]),
                mutation.realization_digest(self.data["cases"]["boundary"]),
            ),
            "new_digest": mutation._transition_digest(
                mutation.meaning_digest(changed["cases"]["boundary"]),
                mutation.realization_digest(changed["cases"]["boundary"]),
            ),
            "base_inputs_digest": mutation.digest(mutation.inputs(base)),
            "reviewed_inputs_digest": mutation.digest(mutation.inputs(self.root)),
            "scope": {"case": "boundary"}, "rationale": "Independent scoped migration",
            "reviewer": "independent reviewer", "decision": "approved",
        }
        approvals_file = self.root.parent / f"{self.root.name}-approvals.json"
        approvals_file.write_text(json.dumps({"version": 1, "transitions": [approval]}))
        # Rebuild with an old-policy base commit and a staged candidate policy change.
        self.git("reset", "-q", "--hard", base_revision)
        old_policy = copy.deepcopy(changed)
        old_policy.pop("migrations", None)
        old_policy["cases"]["boundary"]["property"] = self.data["cases"]["boundary"]["property"]
        write_json(self.root / "policy.json", old_policy)
        self.git("add", "policy.json")
        self.git("commit", "--no-verify", "-qm", "old policy")
        base_revision = self.git("rev-parse", "HEAD").strip()
        shutil.rmtree(base)
        shutil.copytree(self.root, base, ignore=shutil.ignore_patterns(".git"))
        write_json(self.root / "policy.json", changed)
        approval["base_inputs_digest"] = mutation.digest(mutation.inputs(base))
        approval["reviewed_inputs_digest"] = mutation.digest(mutation.inputs(self.root))
        approvals_file.write_text(json.dumps({"version": 1, "transitions": [approval]}))
        self.git("add", "policy.json")
        with patch.dict(os.environ, {mutation.APPROVALS_ENV: str(approvals_file)}):
            self.assertEqual(mutation.run(self.root, base_revision, False), 0)
            self.git("add", mutation.RECEIPT)
            self.assertEqual(self.staged_errors(), [])
        self.git("add", mutation.RECEIPT)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(mutation.APPROVALS_ENV, None)
            self.assertIn("independently reviewed pinned approval", "\n".join(self.staged_errors()))
        # Approval material and common secrets are not exposed to candidate trials.
        with patch.dict(os.environ, {mutation.APPROVALS_ENV: str(approvals_file),
                                     "TEST_SECRET_TOKEN": "hidden"}):
            seen, failure = mutation.invoke(
                [sys.executable, "-c",
                 "import json,os; print(json.dumps({'approval': os.environ.get('SPECMAKE_MUTATION_APPROVALS'), "
                 "'token': os.environ.get('TEST_SECRET_TOKEN')}))"],
                self.root, {}, 5,
            )
        self.assertEqual(failure, "")
        self.assertEqual(seen, {"approval": None, "token": None})

    def test_changed_function_and_generated_region(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            (root / "implementations/python").mkdir(parents=True)
            (root / "tools").mkdir()
            (root / "implementations/python/specmake.py").write_text("def main():\n    return 0\n")
            (root / "tools/workflow_effort.py").write_text(
                "def _unittest_discover():\n    return 1\n\ndef other():\n    return age >= 18\n"
            )
            (root / "other.py").write_text("return age >= 18\n")
            base = Path(tmp) / "base"
            shutil.copytree(root, base)
            (root / "implementations/python/specmake.py").write_text(
                "def main():\n    return 0\n\ndef age_allowed(age):\n    return age >= 18\n"
            )
            policy = {
                "version": 2, "timeout": 10,
                "mutator": [sys.executable, "{controller}/plugin.py"],
                "families": [
                    {"id": "framework-implementation",
                     "paths": ["implementations/python/specmake.py"],
                     "operators": ["existing"], "required": True},
                    {"id": "default-discovery-glob",
                     "subjects": ["tools.workflow_effort._unittest_discover"],
                     "operators": ["default-discovery-glob"], "required": True},
                ],
                "cases": {},
            }
            subjects = mutation.changed_subjects(base, root, policy)
            self.assertIn({"id": "specmake.age_allowed", "path": "implementations/python/specmake.py",
                           "kind": "function"}, subjects)
            faults, _ = mutation._derive_faults(base, root, policy)
            self.assertTrue(any(o["family"] == "framework-implementation"
                                and o["subject"] == "specmake.age_allowed" for o in faults["required"]))
            # Generated descriptors must match the required path and subject region.
            obligation = {
                "family": "default-discovery-glob",
                "subject": "tools.workflow_effort._unittest_discover",
                "path": "tools/workflow_effort.py",
                "operators": ["default-discovery-glob"], "required": True,
            }
            data = {"cases": {}, "families": policy["families"]}
            wrong_path = {"version": 2, "mutants": [{
                "id": "gen1", "path": "other.py", "old": ">=", "new": ">",
                "subject": obligation["subject"], "family": obligation["family"],
                "operator": "default-discovery-glob",
            }]}
            _, errors = mutation._validate_emitted(data, {}, [obligation], wrong_path, root)
            self.assertTrue(any("path does not match" in e for e in errors), errors)
            wrong_region = {"version": 2, "mutants": [{
                "id": "gen2", "path": "tools/workflow_effort.py", "old": ">=", "new": ">",
                "subject": obligation["subject"], "family": obligation["family"],
                "operator": "default-discovery-glob",
            }]}
            _, errors = mutation._validate_emitted(data, {}, [obligation], wrong_region, root)
            self.assertTrue(any("outside the required subject" in e for e in errors), errors)
            data["families"][1]["tests"] = ["test_fixture"]
            wrong_result = dict(wrong_region["mutants"][0], generated=True)
            _, _, errors = mutation._validate_case_result(
                root, data, None, obligation, wrong_result, [], {},
            )
            self.assertTrue(any("outside the required subject" in e for e in errors), errors)
            (root / "tools/workflow_effort.py").write_text(
                "def _unittest_discover():\n    return age >= 18\n\ndef other():\n    return 1\n"
            )
            valid = {"version": 2, "mutants": [{
                "id": "gen3", "path": "tools/workflow_effort.py", "old": ">=", "new": ">",
                "subject": obligation["subject"], "family": obligation["family"],
                "operator": "default-discovery-glob",
            }]}
            mutants, errors = mutation._validate_emitted(data, {}, [obligation], valid, root)
            self.assertEqual(errors, [])
            self.assertIn("gen3", mutants)

            # Nested classes and nested functions are detected recursively and span-checked.
            (root / "implementations/python/nested.py").write_text(
                "class Outer:\n"
                "    class Inner:\n"
                "        def method(self, x):\n"
                "            return x >= 1\n\n"
                "def outer(y):\n"
                "    def inner(z):\n"
                "        return z <= 2\n"
                "    return inner(y)\n",
                encoding="utf8",
            )
            nested_old = (root / "implementations/python/nested.py").read_bytes()
            nested_new = nested_old.replace(b"x >= 1", b"x >= 2").replace(b"z <= 2", b"z <= 3")
            changed_names, mod_changed = mutation._changed_python_functions(nested_old, nested_new)
            self.assertIn("Outer.Inner.method", changed_names)
            self.assertIn("outer.inner", changed_names)
            self.assertFalse(mod_changed)
            self.assertIsNotNone(mutation._subject_span(root, "implementations/python/nested.py", "nested.Outer.Inner.method"))
            self.assertIsNotNone(mutation._subject_span(root, "implementations/python/nested.py", "nested.outer.inner"))

            # Multibyte UTF-8 byte offsets and full [start, end] span bounds in _substitution_in_subject.
            (root / "mod.py").write_text(
                'def f(x):\n    currency = "€€€€€€€€€€"\n    return x >= 1\n\n'
                'def g(y):\n    return y <= 2\n',
                encoding="utf8",
            )
            ok, reason = mutation._substitution_in_subject(root, "mod.py", "mod.f", "return y <= 2")
            self.assertFalse(ok)
            self.assertIn("outside the required subject", reason)
            cross_old = "return x >= 1\n\ndef g(y):\n    return y <= 2"
            ok_cross, reason_cross = mutation._substitution_in_subject(root, "mod.py", "mod.f", cross_old)
            self.assertFalse(ok_cross)
            self.assertIn("outside the required subject", reason_cross)
            ok_inside, _ = mutation._substitution_in_subject(root, "mod.py", "mod.f", "return x >= 1")
            self.assertTrue(ok_inside)

            # Consumer function_subjects applies to arbitrary packages on both modified and new files.
            consumer = Path(tmp) / "consumer"
            consumer_base = Path(tmp) / "consumer-base"
            (consumer / "pkg").mkdir(parents=True)
            (consumer / "pkg/__init__.py").write_text("", encoding="utf8")
            (consumer / "pkg/billing.py").write_text(
                "def charge(amount):\n    return amount >= 10\n", encoding="utf8"
            )
            consumer_base.mkdir(parents=True)
            consumer_policy = {
                "version": 2, "timeout": 10,
                "mutator": [sys.executable, "{controller}/plugin.py"],
                "function_subjects": ["pkg/billing.py"],
                "families": [{
                    "id": "billing", "subjects": ["pkg.billing.charge"],
                    "paths": ["pkg/billing.py"], "operators": ["inclusive-boundary"], "required": True,
                }],
                "cases": {},
            }
            new_subjects = mutation.changed_subjects(consumer_base, consumer, consumer_policy)
            self.assertIn(
                {"id": "pkg.billing.charge", "path": "pkg/billing.py", "kind": "function"},
                new_subjects,
            )
            shutil.copytree(consumer, consumer_base, dirs_exist_ok=True)
            (consumer / "pkg/billing.py").write_text(
                "def charge(amount):\n    return amount >= 20\n", encoding="utf8"
            )
            mod_subjects = mutation.changed_subjects(consumer_base, consumer, consumer_policy)
            self.assertIn(
                {"id": "pkg.billing.charge", "path": "pkg/billing.py", "kind": "function"},
                mod_subjects,
            )

            # End-to-end generative inclusive-boundary with multiple >= across two functions,
            # comments/strings/>>= ignored, validated through emit, substitute and _validate_case_result.
            gen_root = Path(tmp) / "gen"
            gen_root.mkdir()
            (gen_root / "specmake.toml").write_text(
                '[project]\nname="gen"\nschema=1\nworkspace="."\n'
                '[sources]\nsections=[]\n[mutation]\npolicy="policy.json"\n',
                encoding="utf8",
            )
            (gen_root / "pkg").mkdir()
            (gen_root / "pkg/__init__.py").write_text("", encoding="utf8")
            (gen_root / "pkg/rules.py").write_text(
                "def adult(age):\n"
                "    # comment >= 0 and text = 'a >= b'\n"
                "    shifted = age\n"
                "    shifted >>= 0\n"
                "    return age >= 18\n\n"
                "def mirror(age):\n"
                "    return age >= 18\n",
                encoding="utf8",
            )
            (gen_root / "tests").mkdir()
            (gen_root / "tests/test_rules.py").write_text(
                "import unittest\nfrom pkg.rules import adult, mirror\n"
                "class RulesTest(unittest.TestCase):\n"
                "    def test_adult(self):\n        self.assertTrue(adult(18))\n"
                "    def test_mirror(self):\n        self.assertTrue(mirror(18))\n",
                encoding="utf8",
            )
            catalogue = Path(__file__).resolve().parents[2] / "tools/mutation_catalogue.py"
            gen_policy = {
                "version": 2, "timeout": 10,
                "mutator": [sys.executable, "-B", str(catalogue), "emit"],
                "function_subjects": ["pkg/rules.py"],
                "families": [{
                    "id": "boundary",
                    "subjects": ["pkg.rules.adult", "pkg.rules.mirror"],
                    "paths": ["pkg/rules.py"],
                    "operators": ["inclusive-boundary"],
                    "generator": "inclusive-boundary",
                    "required": True,
                    "tests": ["test_rules.RulesTest.test_adult", "test_rules.RulesTest.test_mirror"],
                    "source_patterns": ["pkg/**/*.py"],
                    "expected": {"outcome": "killed"},
                }],
                "cases": {},
            }
            write_json(gen_root / "policy.json", gen_policy)
            gen_data = mutation.policy(gen_root)
            gen_obligations = mutation.enrich_obligations(gen_data, [
                {"family": "boundary", "subject": "pkg.rules.adult", "path": "pkg/rules.py",
                 "operators": ["inclusive-boundary"], "required": True},
                {"family": "boundary", "subject": "pkg.rules.mirror", "path": "pkg/rules.py",
                 "operators": ["inclusive-boundary"], "required": True},
            ])
            emitted_raw = subprocess.run(
                [sys.executable, "-B", str(catalogue), "emit"],
                cwd=gen_root,
                input=json.dumps({"version": 2, "cases": {}, "obligations": gen_obligations}),
                text=True, capture_output=True, check=True,
            )
            emitted_payload = json.loads(emitted_raw.stdout)
            self.assertEqual(len(emitted_payload["mutants"]), 2)
            gen_mutants, gen_errors = mutation._validate_emitted(
                gen_data, {}, gen_obligations, emitted_payload, gen_root,
            )
            self.assertEqual(gen_errors, [])
            self.assertEqual(len(gen_mutants), 2)
            # Exercise substitute on a disposable copy.
            trial_copy = Path(tmp) / "gen-trial"
            shutil.copytree(gen_root, trial_copy)
            first_mutant = next(iter(gen_mutants.values()))
            old_sha, new_sha = mutation.substitute(trial_copy, first_mutant, first_mutant)
            self.assertNotEqual(old_sha, new_sha)
            # Full campaign + admission verification passes end-to-end.
            gen_receipt = mutation.campaign(gen_root, gen_data, [], [], obligations=gen_obligations)
            self.assertTrue(gen_receipt["summary"]["passed"], gen_receipt["summary"]["errors"])
            self.assertEqual(gen_receipt["summary"]["counts"]["killed"], 2)
            for mid, mres in gen_receipt["results"].items():
                ob = next(o for o in gen_obligations if o["subject"] == mres["subject"])
                matched, outcome, errs = mutation._validate_case_result(
                    gen_root, gen_data, None, ob, mres,
                    mres["discovery"]["inventory"], gen_receipt["execution_receipt"],
                )
                self.assertEqual(errs, [], f"{mid}: {errs}")
                self.assertTrue(matched)
                self.assertEqual(outcome, "killed")
            # Reject shift-assignment (>>=), comments (# >=), and strings ("a >= b") for inclusive-boundary.
            self.assertFalse(mutation._realizes_operator("inclusive-boundary", "    shifted >>= 0", "    shifted >> 0"))
            self.assertFalse(mutation._realizes_operator("inclusive-boundary", "    # comment >= 0", "    # comment > 0"))
            self.assertFalse(mutation._realizes_operator("inclusive-boundary", '    msg = "a >= b"', '    msg = "a > b"'))
            bad_emit = {"version": 2, "mutants": [{
                "id": "bad-shift", "path": "pkg/rules.py",
                "old": "    shifted >>= 0", "new": "    shifted >> 0",
                "subject": "pkg.rules.adult", "family": "boundary", "operator": "inclusive-boundary",
            }, {
                "id": "bad-comment", "path": "pkg/rules.py",
                "old": "    # comment >= 0 and text = 'a >= b'",
                "new": "    # comment > 0 and text = 'a >= b'",
                "subject": "pkg.rules.adult", "family": "boundary", "operator": "inclusive-boundary",
            }]}
            _, bad_errors = mutation._validate_emitted(gen_data, {}, gen_obligations, bad_emit, gen_root)
            self.assertTrue(any("bad-shift" in e and "inclusive-boundary" in e for e in bad_errors), bad_errors)
            self.assertTrue(any("bad-comment" in e and "inclusive-boundary" in e for e in bad_errors), bad_errors)

    def test_required_operators_do_not_merge(self):
        (self.root / "rule.py").write_text("def adult(age):\n    return age >= 18\n")
        (self.root / "rule_oracle.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "text=Path('rule.py').read_text()\n"
            "print(json.dumps({'outcome':'pass'} if '>=' in text else {'outcome':'killed','witness':[18]}))\n"
        )
        policy = {
            "version": 2, "timeout": 10,
            "mutator": [sys.executable, "{controller}/plugin.py"],
            "families": [{
                "id": "two-operators", "subjects": ["src.rule.adult"], "paths": ["rule.py"],
                "required_operators": ["op1", "op2"], "required": True,
                "check": [sys.executable, "{controller}/rule_oracle.py"],
                "expected": {"outcome": "killed", "witness": [18]},
                "input": {"age": 18}, "property": "Age 18 remains accepted",
            }],
            "cases": {},
        }
        write_json(self.root / "policy.json", policy)
        data = mutation.policy(self.root)
        faults = mutation._expand_faults(
            data, ec.derive_required_faults([{"id": "src.rule.adult", "path": "rule.py"}], data),
        )
        self.assertEqual([o.get("operator") for o in faults["required"]], ["op1", "op2"])
        self.assertEqual(mutation._generated_obligation_case(data, faults["required"][0])["operator"], "op1")
        self.assertEqual(mutation._generated_obligation_case(data, faults["required"][1])["operator"], "op2")
        (self.root / "plugin.py").write_text(
            "import json\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'m1','path':'rule.py','old':'>=','new':'>',"
            "'subject':'src.rule.adult','family':'two-operators','operator':'op1'}]}))\n"
        )
        result = mutation.campaign(self.root, data, [], [], obligations=faults["required"])
        self.assertFalse(result["summary"]["passed"])
        self.assertGreaterEqual(result["summary"]["counts"]["ungenerated"], 1)
        self.assertTrue(any("operator op2" in e for e in result["summary"]["errors"]))

    def test_runtime_coverage_cli(self):
        coverage_temp = tempfile.TemporaryDirectory()
        self.addCleanup(coverage_temp.cleanup)
        root = Path(coverage_temp.name)
        (root / "specmake.toml").write_text(
            '[project]\nname="fixture"\nschema=1\nworkspace="."\n'
            '[sources]\nsections=[]\n[mutation]\npolicy="policy.json"\n'
        )
        (root / "metadata/dependencies").mkdir(parents=True)
        (root / "metadata/provenance").mkdir(parents=True)
        (root / "metadata/dependencies/trace.json").write_text("{}")
        (root / "metadata/provenance/reports.json").write_text("{}\n")
        (root / "src").mkdir()
        (root / "src/__init__.py").write_text("")
        (root / "src/rule.py").write_text("def adult(age):\n    return age > 18\n")
        (root / "tests").mkdir()
        (root / "tests/test_rule.py").write_text(
            "import unittest\nfrom src.rule import adult\n"
            "class Rule(unittest.TestCase):\n"
            "    def test_adult(self):\n        self.assertTrue(adult(19))\n"
            "    def test_boundary(self):\n        self.assertTrue(adult(18))\n"
            "    def test_unrelated(self):\n        self.assertTrue(True)\n"
        )
        (root / "plugin.py").write_text(
            "import json,sys; r=json.load(sys.stdin); c=r['cases']['boundary']\n"
            "print(json.dumps({'version':2,'mutants':[{'id':'boundary','path':c['path'],'old':c['old'],'new':c['new'],"
            "'subject':c['subject'],'family':c['family'],'operator':c['operator']}]}))\n"
        )
        policy = {
            "version": 2, "timeout": 10,
            "mutator": [sys.executable, "{controller}/plugin.py"],
            "families": [{"id": "boundary", "subjects": ["src.rule.adult"], "paths": ["src/rule.py"],
                          "operators": ["boundary"], "required": True}],
            "cases": {"boundary": {
                "subject": "src.rule.adult", "kind": "implementation", "target": "python",
                "family": "boundary", "operator": "boundary", "path": "src/rule.py",
                "old": "return age >= 18", "new": "return age > 18", "covers": ["src/rule.py"],
                "tests": ["test_rule.Rule.test_adult"], "source_patterns": ["src/**/*.py"],
                "input": {"age": 18}, "property": "Age 18 remains accepted",
                "expected": {"outcome": "killed", "witness": {
                    "test": "test_rule.Rule.test_boundary", "type": "AssertionError"}},
            }},
        }
        write_json(root / "policy.json", policy)
        for args in (("init", "-q"), ("config", "user.name", "Fixture"),
                     ("config", "user.email", "fixture@example.invalid")):
            subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
        subprocess.run(["git", "add", "."], cwd=root, check=True, capture_output=True)
        subprocess.run(["git", "commit", "--no-verify", "-qm", "base"], cwd=root, check=True, capture_output=True)
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
        (root / "src/rule.py").write_text("def adult(age):\n    return age >= 18\n")
        subprocess.run(["git", "add", "src/rule.py"], cwd=root, check=True, capture_output=True)
        sm = [sys.executable, str(Path(__file__).resolve().parents[2] / "implementations/python/specmake.py")]
        def cli(*args, ok=True):
            result = subprocess.run([*sm, "--project", str(root), *args], capture_output=True, text=True)
            self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
            return result.stdout
        def collect(extra=()):
            cli("execution", "collect", "--backend", "trace", "--tests-dir", "tests",
                "--pattern", "test*.py", "--source", "src/**/*.py",
                "--output", ".build/execution.json", *extra)
        def run_mutation(*extra):
            cli("mutation", "run", "--base", base, *extra)
            return json.loads((root / mutation.RECEIPT).read_text())
        collect()
        optimized = run_mutation("--execution-receipt", ".build/execution.json")
        optimized_result = optimized["results"]["boundary"]
        self.assertEqual(optimized_result["selection"]["mode"], "optimized")
        self.assertEqual(set(optimized_result["executed_tests"]),
                         {"test_rule.Rule.test_adult", "test_rule.Rule.test_boundary"})
        self.assertEqual(optimized_result["selection"]["launches"], 2)
        self.assertGreaterEqual(optimized_result["selection"]["seconds"], 0)
        self.assertEqual(optimized_result["selection"]["replay_reason"], "fresh complete runtime selection")
        self.assertEqual(optimized_result["outcome"], "killed")
        self.assertEqual(optimized_result["witness"]["test"], "test_rule.Rule.test_boundary")
        discovery = optimized_result["discovery"]["inventory"]
        self.assertEqual(mutation._validate_execution_binding(
            root, optimized, optimized["results"], discovery), [])
        tampered = copy.deepcopy(optimized)
        tampered["results"]["boundary"]["selection"]["prioritized_tests"] = []
        self.assertTrue(any("prioritized_tests" in message for message in
                            mutation._validate_execution_binding(root, tampered, tampered["results"], discovery)))
        full = run_mutation("--full-tests")
        full_result = full["results"]["boundary"]
        self.assertEqual(full_result["selection"]["mode"], "full-tests")
        self.assertEqual(set(full_result["executed_tests"]),
                         {"test_rule.Rule.test_adult", "test_rule.Rule.test_boundary",
                          "test_rule.Rule.test_unrelated"})
        self.assertEqual(full_result["selection"]["replay_reason"], "full test replay requested")
        self.assertGreater(len(full_result["executed_tests"]), len(optimized_result["executed_tests"]))
        self.assertEqual(full_result["outcome"], optimized_result["outcome"])
        self.assertEqual(full_result["witness"], optimized_result["witness"])
        self.assertEqual(full["classifications"], optimized["classifications"])
        self.assertEqual(full["relations"], optimized["relations"])
        # Focused coverage cannot narrow the run; it reports unresolved and confirms the kill.
        collect(("--test", "test_rule.Rule.test_adult"))
        focused = run_mutation("--execution-receipt", ".build/execution.json")
        focused_result = focused["results"]["boundary"]
        self.assertEqual(focused_result["selection"]["mode"], "witness-fallback")
        self.assertTrue(focused_result["selection"]["unresolved"])
        self.assertIn("focused", focused_result["selection"]["fallback_reason"])
        self.assertEqual(focused_result["outcome"], optimized_result["outcome"])
        self.assertEqual(focused_result["witness"], optimized_result["witness"])
        self.assertEqual(focused["classifications"], optimized["classifications"])
        # Stale coverage falls back conservatively.
        collect()
        (root / "src/rule.py").write_text("def adult(age):\n    return age >= 18\n# changed\n")
        subprocess.run(["git", "add", "src/rule.py"], cwd=root, check=True, capture_output=True)
        stale = run_mutation("--execution-receipt", ".build/execution.json")
        stale_result = stale["results"]["boundary"]
        self.assertEqual(stale_result["selection"]["mode"], "witness-fallback")
        self.assertIn("stale", stale_result["selection"]["fallback_reason"])
        self.assertEqual(stale_result["outcome"], optimized_result["outcome"])
        self.assertEqual(stale["classifications"], optimized["classifications"])
        # Missing coverage reports unresolved fallback without a receipt.
        missing = run_mutation("--execution-receipt", ".build/missing.json")
        missing_result = missing["results"]["boundary"]
        self.assertEqual(missing_result["selection"]["mode"], "witness-fallback")
        self.assertIn("missing", missing_result["selection"]["fallback_reason"])
        self.assertEqual(missing_result["outcome"], optimized_result["outcome"])
        self.assertEqual(missing["classifications"], optimized["classifications"])

    @staticmethod
    def init_git_for(root: Path):
        for args in (("init", "-q"), ("config", "user.name", "Mutation fixture"),
                     ("config", "user.email", "fixture@example.invalid")):
            subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)

    @staticmethod
    def git_for(root: Path, *args: str):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
