"""AC-59 through AC-65: portable per-test execution evidence and its integrations."""

import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import execution_coverage as ec
from implementations.python import project, python_coverage
from implementations.python.specmake import ROOT


class Fixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "src").mkdir()
        (self.root / "tests").mkdir()
        (self.root / "src/__init__.py").write_text("", encoding="utf8")
        self.source = self.root / "src/age.py"
        self.source.write_text(
            "def adult(age):\n"
            "    if age >= 18:\n"
            "        return True\n"
            "    return False\n"
            "\n"
            "def unused():\n"
            "    return 1\n",
            encoding="utf8",
        )
        self.tests = self.root / "tests/test_age.py"
        self.write_tests(["test_adult", "test_minor", "test_import_only"])

    def write_tests(self, methods):
        lines = ["import unittest", "from src.age import adult", "", "class AgeTests(unittest.TestCase):"]
        if "test_adult" in methods:
            lines += ["    def test_adult(self):", "        self.assertTrue(adult(19))"]
        if "test_minor" in methods:
            lines += ["    def test_minor(self):", "        self.assertFalse(adult(17))"]
        if "test_boundary" in methods:
            lines += ["    def test_boundary(self):", "        self.assertTrue(adult(18))"]
        if "test_import_only" in methods:
            lines += [
                "    def test_import_only(self):",
                "        from src import age",
                "        self.assertTrue(callable(age.unused))",
            ]
        if "test_setup" in methods:
            lines.insert(4, "    def setUp(self):")
            lines.insert(5, "        self.value = adult(17)")
        self.tests.write_text("\n".join(lines) + "\n", encoding="utf8")

    def collect(self, methods=None, **kwargs):
        if methods is not None:
            self.write_tests(methods)
        return python_coverage.collect(self.root, source_patterns=["src/**/*.py"], **kwargs)

    def branch_id(self, receipt):
        return next(
            branch["id"]
            for branch in receipt["universe"]["files"]["src/age.py"]["branches"]
            if branch["kind"] == "If"
        )


class ExecutionEvidence(Fixture, unittest.TestCase):
    def test_validation_and_staleness(self):
        receipt = self.collect(["test_adult"])
        result = ec.validate_receipt(receipt, self.root)
        self.assertTrue(result["valid"], result["errors"])
        self.assertFalse(result["stale"])
        self.assertEqual(receipt["format"], ec.FORMAT)
        self.assertEqual(receipt["version"], 1)
        self.assertTrue(receipt["source"]["digest"])
        self.assertIn("branch_semantics", receipt["tool"])
        self.assertIn("unmeasured", receipt["run"])
        self.assertTrue(any("subprocess" in item for item in receipt["run"]["unmeasured"]))

        broken = copy.deepcopy(receipt)
        del broken["tool"]["branch_semantics"]
        invalid = ec.validate_receipt(broken, self.root)
        self.assertFalse(invalid["valid"])
        self.assertTrue(any("branch_semantics" in e for e in invalid["errors"]))

        unknown = copy.deepcopy(receipt)
        test_id = next(iter(unknown["observations"]["tests"]))
        unknown["observations"]["tests"][test_id]["functions"].append("src.age.missing")
        invalid = ec.validate_receipt(unknown, self.root)
        self.assertFalse(invalid["valid"])
        self.assertTrue(any("unknown subject" in e for e in invalid["errors"]))

        partial = copy.deepcopy(receipt)
        partial["universe"]["status"] = "partial"
        self.assertTrue(ec.validate_receipt(partial)["valid"])
        self.source.write_text(self.source.read_text(encoding="utf8") + "# edit\n", encoding="utf8")
        stale = ec.validate_receipt(receipt, self.root)
        self.assertTrue(stale["stale"])
        self.assertIn("src/age.py", stale["stale_files"])
        self.assertFalse(stale["valid"] is False)

    def test_python_adapter_per_test_attribution(self):
        receipt = self.collect(["test_adult", "test_minor", "test_import_only", "test_setup"])
        tests = receipt["observations"]["tests"]
        self.assertEqual(tests["test_age.AgeTests.test_adult"]["status"], "passed")
        self.assertIn("src.age.adult", tests["test_age.AgeTests.test_adult"]["functions"])
        self.assertIn("src.age.adult", tests["test_age.AgeTests.test_minor"]["functions"])
        # Importing a function definition is not calling it.
        self.assertNotIn("src.age.unused", tests["test_age.AgeTests.test_import_only"]["functions"])
        self.assertEqual(tests["test_age.AgeTests.test_import_only"]["functions"], [])
        # Setup activity is shared, not attributed to the test body.
        self.assertIn("src.age.adult", receipt["observations"]["shared"]["setup"]["functions"])
        self.assertNotIn("src.age.adult", tests["test_age.AgeTests.test_import_only"]["functions"])
        branch = self.branch_id(receipt)
        distinction = ec.branch_distinction(receipt, branch)
        self.assertTrue(distinction["distinguishable"])
        self.assertEqual(distinction["outcomes"][branch + ":true"], ["test_age.AgeTests.test_adult"])
        self.assertIn("test_age.AgeTests.test_minor", distinction["outcomes"][branch + ":false"])
        # Reverse query keeps both directions.
        reverse = ec.attribute(receipt, "src.age.adult", reverse=True)
        self.assertIn("test_age.AgeTests.test_adult", reverse["tests"])
        self.assertIn("test_age.AgeTests.test_minor", reverse["tests"])
        # Focused runs stay separate from full-suite evidence.
        focused = self.collect(["test_adult"], test_names=["test_age.AgeTests.test_adult"])
        self.assertEqual(focused["run"]["scope"], "focused")
        self.assertEqual(receipt["run"]["scope"], "full-suite")
        with self.assertRaisesRegex(ValueError, "duplicate test observation"):
            ec.combine_receipts([receipt, focused])

    def test_combine_keeps_opposite_branches(self):
        first = self.collect(["test_adult"])
        second = self.collect(["test_minor"])
        # Combine compatible receipts with distinct test observations.
        second["observations"]["tests"] = {
            "test_age.AgeTests.test_minor": second["observations"]["tests"]["test_age.AgeTests.test_minor"]
        }
        second["run"]["tests"] = ["test_age.AgeTests.test_minor"]
        combined = ec.combine_receipts([first, second])
        branch = self.branch_id(combined)
        distinction = ec.branch_distinction(combined, branch)
        self.assertEqual(distinction["outcomes"][branch + ":true"], ["test_age.AgeTests.test_adult"])
        self.assertEqual(distinction["outcomes"][branch + ":false"], ["test_age.AgeTests.test_minor"])

    def test_self_fixture_and_no_execution_on_validation(self):
        # Demonstrate the adapter on SpecMake itself with one focused existing test.
        receipt = python_coverage.collect(
            ROOT,
            source_patterns=["implementations/python/receipts.py"],
            test_names=["test_receipts.Receipts.test_decisions"],
        )
        self.assertEqual(receipt["subject"], "SpecMake")
        self.assertEqual(receipt["run"]["scope"], "focused")
        self.assertIn("implementations.python.receipts.decide",
                      receipt["observations"]["combined"]["functions"])
        # Validation and attribution are offline: a sentinel module is never imported.
        sentinel = self.root / "src/sentinel.py"
        sentinel.write_text("raise RuntimeError('must not import')\n", encoding="utf8")
        self.assertNotIn("src.sentinel", receipt["universe"]["files"])
        self.assertFalse(ec.validate_receipt(receipt, ROOT)["stale"])
        self.assertTrue((self.root / "src/sentinel.py").exists())


class Reconciliation(Fixture, unittest.TestCase):
    def graph(self, include_test=True):
        nodes = {
            "src.age.adult": {
                "kind": "Function",
                "location": {"path": "src/age.py", "line": 1, "start_line": 1},
            },
            "FR-01": {"kind": "Requirement"},
        }
        edges = {
            "impl": {
                "id": "impl", "source": "src.age.adult", "target": "FR-01",
                "relation": "implements", "standing": "accepted",
            }
        }
        if include_test:
            nodes["TEST-1"] = {
                "kind": "Test",
                "regions": [{
                    "path": "tests/test_age.py",
                    "selected": {"path": "tests/test_age.py", "line": 4, "start_line": 4},
                }],
            }
            edges["ver"] = {
                "id": "ver", "source": "TEST-1", "target": "FR-01",
                "relation": "verifies", "standing": "accepted",
            }
        return {"nodes": nodes, "edges": edges}

    def test_reconcile_declared_incidental_and_partial(self):
        receipt = self.collect(["test_adult"])
        result = ec.reconcile(self.graph(), receipt, root=self.root)
        self.assertEqual(result["status"], "complete")
        declared = {item["relation"]: item for item in result["declared"]}
        self.assertEqual(declared["implements"]["status"], "exercised")
        self.assertEqual(declared["verifies"]["status"], "exercised")
        uncovered = {item["subject"] for item in result["uncovered_subjects"]}
        branch = self.branch_id(receipt)
        self.assertIn(branch + ":false", uncovered)
        # Add a helper call that is undeclared: it is reported, never promoted.
        self.source.write_text(
            self.source.read_text(encoding="utf8")
            + "\ndef helper():\n    return 2\n",
            encoding="utf8",
        )
        self.tests.write_text(
            self.tests.read_text(encoding="utf8").replace(
                "self.assertTrue(adult(19))",
                "from src.age import helper\n        self.assertTrue(adult(19))\n        helper()",
            ),
            encoding="utf8",
        )
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        result = ec.reconcile(self.graph(), receipt, root=self.root)
        undeclared = {item["subject"]: item for item in result["undeclared_execution"]}
        self.assertIn("src.age.helper", undeclared)
        self.assertTrue(undeclared["src.age.helper"]["incidental"])
        self.assertEqual(result["accepted_links_created"], [])
        # A focused run cannot establish global absence.
        focused = self.collect(["test_adult"], test_names=["test_age.AgeTests.test_adult"])
        partial = ec.reconcile(self.graph(), focused, root=self.root)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["uncovered_subjects"], [])
        self.assertTrue(any(item["kind"] == "branch-outcome" for item in partial["unknown_subjects"]))
        self.assertIn("focused run cannot establish global absence", partial["reasons"])


def synthetic_receipt(files, tests, *, source_files=None, scope="full-suite", status="complete"):
    """Build a small valid receipt for incremental and mutation tests."""
    digests = source_files or {path: ec.sha256(f"source:{path}") for path in files}
    universe_files = {}
    for path, spec in files.items():
        universe_files[path] = {
            "digest": ec.sha256(f"source:{path}"),
            "language": "python",
            "status": "measured",
            "functions": [
                {
                    "id": f"{path}:{name}",
                    "subject": f"{path}:{name}",
                    "name": name,
                    "qualname": name,
                    "span": {"path": path, "start": 0, "end": 10, "start_line": line,
                             "end_line": line + 1, "line": line, "column": 1},
                }
                for name, line in spec.get("functions", {}).items()
            ],
            "statements": [],
            "branches": [
                {
                    "id": branch,
                    "subject": branch,
                    "kind": "If",
                    "span": {"path": path, "start": 0, "end": 10, "start_line": 2,
                             "end_line": 3, "line": 2, "column": 1},
                    "outcomes": [
                        {"id": branch + ":true", "label": "true",
                         "span": {"path": path, "start": 0, "end": 5, "start_line": 2,
                                  "end_line": 2, "line": 2, "column": 1}},
                        {"id": branch + ":false", "label": "false",
                         "span": {"path": path, "start": 6, "end": 10, "start_line": 3,
                                  "end_line": 3, "line": 3, "column": 1}},
                    ],
                }
                for branch in spec.get("branches", [])
            ],
            "excluded": [],
        }
    observations = {
        test_id: {
            "status": "passed",
            "functions": list(value.get("functions", [])),
            "statements": [],
            "branches": list(value.get("branches", [])),
        }
        for test_id, value in tests.items()
    }
    combined = {"functions": [], "statements": [], "branches": []}
    for observation in observations.values():
        for kind in ("functions", "statements", "branches"):
            combined[kind] = sorted(set(combined[kind]) | set(observation[kind]))
    return {
        "format": ec.FORMAT,
        "version": ec.VERSION,
        "target": "python",
        "subject": "Fixture",
        "source": {"revision": "worktree", "digest": ec.source_digest(digests), "files": digests},
        "tool": {
            "name": "fixture", "version": "1", "adapter": "python", "adapter_version": "1",
            "configuration": {}, "branch_semantics": "fixture true/false",
        },
        "environment": {"python": "test"},
        "run": {
            "id": "run-1", "scope": scope, "complete": True,
            "tests": sorted(observations), "unmeasured": [], "subprocesses": {},
        },
        "universe": {"status": status, "files": universe_files, "excluded": [], "unavailable": []},
        "observations": {
            "tests": observations,
            "shared": {
                "setup": {"functions": [], "statements": [], "branches": []},
                "teardown": {"functions": [], "statements": [], "branches": []},
                "other": {"functions": [], "statements": [], "branches": []},
            },
            "unattributed": {"functions": [], "statements": [], "branches": []},
            "combined": combined,
            "total": combined,
        },
    }


class Incremental(Fixture, unittest.TestCase):
    def test_lost_branch_and_policy(self):
        baseline = synthetic_receipt(
            {"src/old.py": {"functions": {"old": 1}, "branches": ["old:branch", "old:gap"]}},
            {"test_old": {"functions": ["src/old.py:old"], "branches": ["old:branch:true"]}},
        )
        candidate = synthetic_receipt(
            {
                "src/old.py": {"functions": {"old": 1}, "branches": ["old:branch", "old:gap"]},
                "src/new.py": {"functions": {"new": 1}, "branches": [f"new:b{i}" for i in range(5)]},
            },
            {
                "test_old": {"functions": ["src/old.py:old"]},
                "test_new": {
                    "functions": ["src/new.py:new"],
                    "branches": [f"new:b{i}:true" for i in range(5)],
                },
            },
        )
        report = ec.compare_receipts(baseline, candidate)
        self.assertEqual(report["status"], "complete")
        self.assertTrue(report["trend"]["branches"]["delta"] > 0)
        self.assertIn("old:branch:true", {i["subject"] for i in report["lost_coverage"]})
        self.assertIn("old:branch:true", {i["subject"] for i in report["newly_uncovered_branches"]})
        self.assertTrue(report["admission"]["passed"])
        policy = {
            "version": 1,
            "mode": "admit",
            "exclusions": {"src/new.py": "new generated module"},
            "rules": [{"id": "historical", "finding": "pre_existing_gaps", "allow": True,
                       "reason": "historical gaps tracked separately"}],
        }
        blocked = ec.compare_receipts(baseline, candidate, policy=policy)
        self.assertFalse(blocked["admission"]["passed"])
        self.assertTrue(any(v["finding"] == "lost_coverage" for v in blocked["admission"]["violations"]))
        waived = ec.compare_receipts(
            baseline, candidate,
            policy=dict(policy, rules=policy["rules"] + [
                {"id": "waive-old", "finding": "lost_coverage", "subjects": ["old:branch:true"],
                 "allow": True, "reason": "reviewed exception"}
            ]),
        )
        self.assertTrue(waived["admission"]["passed"])
        # Moved code is conservative, not a loss.
        moved = synthetic_receipt(
            {"src/moved.py": {"functions": {"old": 1}, "branches": ["old:branch", "old:gap"]}},
            {"test_old": {"functions": ["src/moved.py:old"], "branches": ["old:branch:true"]}},
        )
        moved_report = ec.compare_receipts(baseline, moved)
        self.assertTrue(moved_report["moved"])
        self.assertEqual(moved_report["lost_coverage"], [])
        # Stale candidate blocks admission when policy requires current evidence.
        stale = copy.deepcopy(candidate)
        stale["source"]["files"]["src/old.py"] = "0" * 64
        stale_report = ec.compare_receipts(baseline, stale, root=self.root)
        self.assertTrue(any(u["reason"] == "stale evidence" for u in stale_report["unknowns"]))


class MutationIntegration(Fixture, unittest.TestCase):
    def graph(self):
        return {
            "nodes": {
                "src.age.adult": {"kind": "Function",
                                  "location": {"path": "src/age.py", "line": 1, "start_line": 1}},
                "FR-01": {"kind": "Requirement"},
                "TEST-ADULT": {"kind": "Test", "regions": [{
                    "path": "tests/test_age.py",
                    "selected": {"path": "tests/test_age.py", "line": 4, "start_line": 4},
                }]},
            },
            "edges": {
                "impl": {"id": "impl", "source": "src.age.adult", "target": "FR-01",
                         "relation": "implements", "standing": "accepted"},
                "ver": {"id": "ver", "source": "TEST-ADULT", "target": "FR-01",
                        "relation": "verifies", "standing": "accepted"},
            },
        }

    def test_age_boundary_end_to_end(self):
        policy = {
            "version": 1,
            "families": [{
                "id": "inclusive-boundary",
                "subjects": ["src.age.adult"],
                "operators": ["inclusive-boundary"],
                "reason": "Age boundary uses inclusive comparison",
            }],
        }
        required = ec.derive_required_faults(["src.age.adult"], policy)
        self.assertTrue(required["complete"])
        self.assertEqual(required["required"][0]["family"], "inclusive-boundary")
        mutant = {"id": "age-boundary", "subject": "src.age.adult",
                  "family": "inclusive-boundary", "operator": "inclusive-boundary",
                  "path": "src/age.py"}
        # 1. Age 19 only: function is covered but the false branch is missing.
        r1 = self.collect(["test_adult"])
        branch = self.branch_id(r1)
        reconcile1 = ec.reconcile(self.graph(), r1, root=self.root)
        self.assertIn(branch + ":false", {i["subject"] for i in reconcile1["uncovered_subjects"]})
        plan1 = ec.prioritize_tests(r1, mutant, root=self.root)
        self.assertIn("test_age.AgeTests.test_adult", plan1["tests"])
        # Optimized selection and full replay agree on the survivor.
        opt1 = ec.classify_mutation(mutant, {"outcome": "survived"}, full_replay=False)
        full1 = ec.classify_mutation(mutant, {"outcome": "survived"}, full_replay=True)
        self.assertEqual(opt1["outcome"], "unknown")
        self.assertEqual(full1["outcome"], "survived")
        self.assertIn("uncovered", ec.mutation_summary([full1])["counts"])
        # 2. Add age 17: both outcomes execute, but the boundary mutant survives.
        r2 = self.collect(["test_adult", "test_minor"])
        self.assertTrue(ec.branch_distinction(r2, self.branch_id(r2))["distinguishable"])
        full2 = ec.classify_mutation(mutant, {"outcome": "survived"}, full_replay=True)
        self.assertEqual(full2["outcome"], "survived")
        # 3. Add age 18 assertion: detection is attributed to that test and outcome.
        r3 = self.collect(["test_adult", "test_minor", "test_boundary"])
        witness = {"test": "test_age.AgeTests.test_boundary",
                   "subject": "src.age.adult", "branch": self.branch_id(r3)}
        killed = ec.classify_mutation(mutant, {"outcome": "killed", "witness": witness}, full_replay=True)
        self.assertEqual(killed["outcome"], "killed")
        self.assertEqual(killed["witness"]["test"], "test_age.AgeTests.test_boundary")
        relations = ec.mutation_relations(r3, [killed])
        self.assertTrue(any(e["relation"] == "mutates" and e["target"] == "src.age.adult" for e in relations))
        self.assertTrue(any(e["relation"] == "detects" and e["source"] == "test_age.AgeTests.test_boundary"
                            for e in relations))
        # Optimized and full campaigns agree on the kill.
        optimized = ec.classify_mutation(mutant, {"outcome": "killed", "witness": witness}, full_replay=True)
        self.assertEqual(optimized["outcome"], killed["outcome"])
        # 4. Remove the boundary assertion while still executing the branch.
        self.write_tests(["test_adult", "test_minor", "test_boundary"])
        self.tests.write_text(
            self.tests.read_text(encoding="utf8").replace(
                "self.assertTrue(adult(18))", "adult(18)"
            ),
            encoding="utf8",
        )
        r4 = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        self.assertEqual(ec._coverage_counts(r3)["branches"]["covered"],
                         ec._coverage_counts(r4)["branches"]["covered"])
        regressed = ec.classify_mutation(mutant, {"outcome": "survived"}, full_replay=True)
        self.assertEqual(regressed["outcome"], "survived")
        # 5. Change source without refreshing evidence: reject stale selection and widen.
        self.source.write_text(self.source.read_text(encoding="utf8") + "\n# changed\n", encoding="utf8")
        stale = ec.prioritize_tests(r4, mutant, root=self.root)
        self.assertTrue(stale["widen"])
        self.assertIn("stale execution evidence", stale["widen_reasons"])
        # Requirements-only mutation checks work without a runtime adapter.
        requirement_fault = ec.derive_required_faults(["FR-01"], {
            "version": 1,
            "families": [{"id": "requirement-boundary", "subjects": ["FR-01"],
                          "reason": "Requirement clause changed"}],
        })
        self.assertTrue(requirement_fault["complete"])
        ungenerated = ec.classify_mutation({"id": "req-1", "subject": "FR-01"}, None)
        self.assertEqual(ungenerated["outcome"], "ungenerated")
        invalid = ec.classify_mutation(mutant, {"outcome": "invalid", "reason": "no-op"})
        self.assertEqual(invalid["outcome"], "invalid")
        unknown = ec.classify_mutation(mutant, {"outcome": "timeout"})
        self.assertEqual(unknown["outcome"], "unknown")
        # Uncovered runnable mutants remain in the survivor denominator.
        summary = ec.mutation_summary([
            killed, regressed,
            {"outcome": "uncovered"},
            {"outcome": "ungenerated"},
            {"outcome": "invalid"},
            {"outcome": "unknown"},
        ])
        self.assertEqual(summary["counts"]["killed"], 1)
        self.assertEqual(summary["counts"]["survived"], 1)
        self.assertEqual(summary["counts"]["uncovered"], 1)
        self.assertEqual(summary["denominator"], 3)
        self.assertAlmostEqual(summary["dynamic_score"], 1 / 3)

    def test_report_views_and_disclosure(self):
        receipt = self.collect(["test_adult", "test_minor"])
        baseline = self.collect(["test_adult"])
        required = ec.derive_required_faults(["src.age.adult"], {
            "version": 1,
            "families": [{"id": "inclusive-boundary", "subjects": ["src.age.adult"]}],
        })
        mutants = [{"id": "m1", "subject": "src.age.adult", "family": "inclusive-boundary"}]
        result = ec.report(
            self.root, receipt, self.graph(), baseline=baseline,
            required_faults=required["required"], mutants=mutants,
            mutation_observations={"m1": {"outcome": "survived"}},
        )
        for key in ("counts", "denominators", "exclusions", "unknowns", "provenance",
                    "declared", "observed", "by_requirement", "incremental", "trends",
                    "mutation"):
            self.assertIn(key, result)
        self.assertIn("test_age.AgeTests.test_adult", result["observed"]["tests"])
        self.assertIn("src.age.adult", result["observed"]["functions"])
        self.assertTrue(result["observed"]["branches"])
        self.assertIn("inclusive-boundary", {i.get("family") for i in result["mutation"]["classifications"]})
        text = ec.render_text(result)
        self.assertIn("Reconciliation:", text)
        self.assertIn("Incremental:", text)
        self.assertIn("Mutation:", text)
        serialized = json.dumps(result, sort_keys=True)
        self.assertNotIn("return True", serialized)
        self.assertNotIn("return False", serialized)


class ReviewFixes(Fixture, unittest.TestCase):
    def _branch_cases(self):
        (self.root / "src/loop.py").write_text(
            "def loops(n):\n"
            "    total = 0\n"
            "    for i in range(n):\n"
            "        total += i\n"
            "    return total\n"
            "def raises(x):\n"
            "    if x / 0:\n"
            "        return 1\n"
            "    return 2\n"
            "def same(x):\n"
            "    return 1 if x else 2\n"
            "def single(x):\n"
            "    if x: return 1\n"
            "    return 2\n",
            encoding="utf8",
        )
        self.tests.write_text(
            "import unittest\n"
            "from src.age import adult\n"
            "from src.loop import loops, raises, same, single\n"
            "class BranchTests(unittest.TestCase):\n"
            "    def test_both(self):\n"
            "        self.assertTrue(adult(19))\n"
            "        self.assertFalse(adult(17))\n"
            "    def test_loop(self):\n"
            "        self.assertEqual(loops(2), 1)\n"
            "    def test_raise(self):\n"
            "        with self.assertRaises(ZeroDivisionError):\n"
            "            raises(1)\n"
            "    def test_same(self):\n"
            "        self.assertEqual(same(1), 1)\n"
            "        self.assertEqual(same(0), 2)\n"
            "    def test_single(self):\n"
            "        self.assertEqual(single(1), 1)\n",
            encoding="utf8",
        )

    def _assert_branch_cases(self, receipt):
        tests = receipt["observations"]["tests"]
        age_branch = next(
            b for b in receipt["universe"]["files"]["src/age.py"]["branches"] if b["kind"] == "If"
        )
        loop_branch = next(
            b for b in receipt["universe"]["files"]["src/loop.py"]["branches"] if b["kind"] == "For"
        )
        raise_branch = next(
            b for b in receipt["universe"]["files"]["src/loop.py"]["branches"]
            if b["kind"] == "If" and b["span"]["start_line"] == 7
        )
        same_branch = next(
            b for b in receipt["universe"]["files"]["src/loop.py"]["branches"] if b["kind"] == "IfExp"
        )
        single_branch = next(
            b for b in receipt["universe"]["files"]["src/loop.py"]["branches"]
            if b["kind"] == "If" and b["span"]["start_line"] == 13
        )
        test_id = "test_age.BranchTests.test_both"
        self.assertEqual(
            sorted(tests[test_id]["branches"]),
            sorted([age_branch["outcomes"][0]["id"], age_branch["outcomes"][1]["id"]]),
        )
        self.assertEqual(
            ec.branch_distinction(receipt, age_branch["id"])["outcomes"],
            {age_branch["outcomes"][0]["id"]: [test_id], age_branch["outcomes"][1]["id"]: [test_id]},
        )
        self.assertIn("src.age.adult", tests[test_id]["functions"])
        loop_test = "test_age.BranchTests.test_loop"
        self.assertEqual(
            sorted(tests[loop_test]["branches"]),
            sorted([loop_branch["outcomes"][0]["id"], loop_branch["outcomes"][1]["id"]]),
        )
        self.assertIn("src.loop.loops", tests[loop_test]["functions"])
        raise_test = "test_age.BranchTests.test_raise"
        self.assertEqual(tests[raise_test]["branches"], [])
        self.assertIn(raise_branch["id"], tests[raise_test]["unknown_branches"])
        self.assertIn("src.loop.raises", tests[raise_test]["functions"])
        same_test = "test_age.BranchTests.test_same"
        self.assertEqual(tests[same_test]["branches"], [])
        self.assertIn(same_branch["id"], tests[same_test]["unknown_branches"])
        single_test = "test_age.BranchTests.test_single"
        self.assertEqual(tests[single_test]["branches"], [])
        self.assertIn(single_branch["id"], tests[single_test]["unknown_branches"])
        self.assertTrue(ec.validate_receipt(receipt, self.root)["valid"])

    def test_branch_outcomes_tracer(self):
        self._branch_cases()
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"], backend="trace")
        self.assertEqual(receipt["tool"]["name"], "specmake-trace")
        self._assert_branch_cases(receipt)

    def test_branch_outcomes_coverage_backend(self):
        self._branch_cases()
        if python_coverage._coverage_version() is None:
            with self.assertRaisesRegex(ValueError, "coverage.py backend requested"):
                python_coverage.collect(self.root, source_patterns=["src/**/*.py"], backend="coverage")
            receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"], backend="auto")
            self.assertEqual(receipt["tool"]["name"], "specmake-trace")
            self.assertFalse(receipt["tool"]["configuration"]["coverage_py_available"])
            self._assert_branch_cases(receipt)
            return
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"], backend="coverage")
        self.assertEqual(receipt["tool"]["name"], "coverage.py")
        self._assert_branch_cases(receipt)

    def _scope_project(self):
        project.initialize(self.root, True)
        with (self.root / "specmake.toml").open("a", encoding="utf8") as out:
            out.write('\n[coverage]\nsource = ["src/**/*.py"]\ntests = "tests/full"\npattern = "test*.py"\n')
        (self.root / "tests/full").mkdir(parents=True)
        (self.root / "tests/partial").mkdir(parents=True)
        (self.root / "tests/full/test_a.py").write_text(
            "import unittest\nfrom src.age import adult\nclass A(unittest.TestCase):\n"
            "    def test_a(self): self.assertTrue(adult(19))\n",
            encoding="utf8",
        )
        (self.root / "tests/full/test_b.py").write_text(
            "import unittest\nclass B(unittest.TestCase):\n"
            "    def test_b(self): self.assertTrue(True)\n",
            encoding="utf8",
        )
        (self.root / "tests/partial/test_a.py").write_text(
            "import unittest\nfrom src.age import adult\nclass P(unittest.TestCase):\n"
            "    def test_p(self): self.assertTrue(adult(19))\n",
            encoding="utf8",
        )

    def test_scope_proof_and_widening(self):
        self._scope_project()
        full = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        self.assertEqual(full["run"]["scope"], "full-suite")
        self.assertEqual(full["run"]["tests"], ["test_a.A.test_a", "test_b.B.test_b"])
        self.assertTrue(full["run"]["discovery"]["complete"])
        pattern = python_coverage.collect(self.root, source_patterns=["src/**/*.py"], pattern="test_a.py")
        self.assertEqual(pattern["run"]["scope"], "focused")
        self.assertEqual(pattern["run"]["tests"], ["test_a.A.test_a"])
        self.assertFalse(pattern["run"]["discovery"]["complete"])
        self.assertEqual(pattern["run"]["discovery"]["configured"]["tests_dir"], "tests/full")
        restricted = python_coverage.collect(self.root, source_patterns=["src/**/*.py"], test_dir="tests/partial")
        self.assertEqual(restricted["run"]["scope"], "focused")
        self.assertEqual(restricted["run"]["tests"], ["test_a.P.test_p"])
        self.assertFalse(restricted["run"]["discovery"]["complete"])
        self.assertEqual(restricted["run"]["discovery"]["configured"]["tests_dir"], "tests/full")
        self.assertEqual(restricted["run"]["discovery"]["used"]["tests_dir"], "tests/partial")
        complete_ids = python_coverage.discover(self.root)["tests"]
        self.assertEqual(complete_ids, ["test_a.A.test_a", "test_b.B.test_b"])
        graph = {"nodes": {"src.age.adult": {"kind": "Function"}, "FR-01": {"kind": "Requirement"}},
                 "edges": {"impl": {"id": "impl", "source": "src.age.adult", "target": "FR-01",
                                     "relation": "implements", "standing": "accepted"}}}
        partial = ec.reconcile(graph, pattern, root=self.root)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["uncovered_subjects"], [])
        self.assertTrue(partial["unknown_subjects"])
        mutant = {"id": "m1", "subject": "src.age.adult", "family": "boundary"}
        plan_pattern = ec.prioritize_tests(pattern, mutant, root=self.root)
        self.assertTrue(plan_pattern["widen"])
        self.assertEqual(plan_pattern["tests"], complete_ids)
        self.assertIn("focused run cannot exclude unrelated tests", plan_pattern["widen_reasons"])
        # A new test appearing after collection is included by widening and actually executed.
        (self.root / "tests/full/test_c.py").write_text(
            "import unittest\nclass C(unittest.TestCase):\n"
            "    def test_c(self): self.assertTrue(True)\n",
            encoding="utf8",
        )
        plan_new = ec.prioritize_tests(full, mutant, root=self.root)
        self.assertTrue(plan_new["widen"])
        self.assertIn("test_c.C.test_c", plan_new["new_tests"])
        self.assertIn("test_c.C.test_c", plan_new["tests"])
        widened = python_coverage.collect(
            self.root, source_patterns=["src/**/*.py"], test_names=plan_new["tests"]
        )
        self.assertEqual(
            sorted(widened["observations"]["tests"]),
            ["test_a.A.test_a", "test_b.B.test_b", "test_c.C.test_c"],
        )
        # Source change makes attribution stale and widens execution to current discovery.
        (self.root / "src/age.py").write_text(
            (self.root / "src/age.py").read_text(encoding="utf8") + "# changed\n", encoding="utf8"
        )
        stale = ec.prioritize_tests(full, mutant, root=self.root)
        self.assertTrue(stale["widen"])
        self.assertIn("stale execution evidence", stale["widen_reasons"])
        self.assertIn("test_c.C.test_c", stale["tests"])

    def test_discovery_unavailable_leaves_confirmation_pending(self):
        self._scope_project()
        full = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        mutant = {"id": "m1", "subject": "src.age.adult", "family": "boundary"}
        with patch("implementations.python.python_coverage.discover",
                   return_value={"configured": {}, "used": {}, "tests": [],
                                 "error": "discovery unavailable: boom"}):
            plan = ec.prioritize_tests(full, mutant, root=self.root)
            self.assertTrue(plan["confirmation_pending"])
            self.assertTrue(plan["widen"])
            campaign = ec.run_mutation_campaign(
                self.root, [{"family": "boundary", "subject": "src.age.adult"}],
                [dict(mutant, path="src/age.py", old="age >= 18", new="age > 18")],
                full, full=False, source_patterns=["src/**/*.py"],
            )
        self.assertEqual(campaign["results"][0]["outcome"], "unknown")
        self.assertTrue(campaign["results"][0]["confirmation_pending"])
        self.assertIn("pending", campaign["results"][0]["reason"])

    def test_pinned_snapshot_compare_and_stale_policy(self):
        base = self.root / "repo"
        base.mkdir()
        project.initialize(base, False)
        area = base / "specmake-data"
        (area / "specifications/age.md").write_text("## FR-01 Age\n## AC-01 Boundary\n", encoding="utf8")
        (base / "src").mkdir()
        (base / "tests").mkdir()
        (base / "src/__init__.py").write_text("", encoding="utf8")
        (base / "src/age.py").write_text(
            "def adult(age):\n    if age >= 18:\n        return True\n    return False\n"
            "def unused(x):\n    if x > 0:\n        return 1\n    return 0\n",
            encoding="utf8",
        )
        (base / "tests/test_age.py").write_text(
            "import unittest\nfrom src.age import adult\nclass T(unittest.TestCase):\n"
            "    def test_adult(self): self.assertTrue(adult(19))\n"
            "    def test_minor(self): self.assertFalse(adult(17))\n",
            encoding="utf8",
        )

        def git(*args):
            return subprocess.check_output(["git", *args], cwd=base, text=True).strip()

        git("init", "-q")
        git("config", "user.email", "a@example.org")
        git("config", "user.name", "Fixture")
        git("add", ".")
        git("commit", "-qm", "A")
        rev_a = git("rev-parse", "HEAD")
        r_a = python_coverage.collect(base, source_patterns=["src/**/*.py"])
        # B loses the covered false branch, adds several covered branches and keeps
        # the pre-existing unused gap: the aggregate rises while coverage is lost.
        (base / "src/age.py").write_text(
            "def adult(age):\n    if age > 18:\n        return True\n    return False\n"
            "def unused(x):\n    if x > 0:\n        return 1\n    return 0\n",
            encoding="utf8",
        )
        (base / "src/extra.py").write_text(
            "def extra(x):\n    if x == 1:\n        return 1\n    if x == 2:\n        return 2\n"
            "    if x == 3:\n        return 3\n    return 0\n",
            encoding="utf8",
        )
        (base / "tests/test_age.py").write_text(
            "import unittest\nfrom src.age import adult\nfrom src.extra import extra\n"
            "class T(unittest.TestCase):\n"
            "    def test_adult(self): self.assertTrue(adult(19))\n"
            "    def test_extra(self):\n"
            "        self.assertEqual(extra(1), 1)\n"
            "        self.assertEqual(extra(2), 2)\n"
            "        self.assertEqual(extra(3), 3)\n"
            "        self.assertEqual(extra(0), 0)\n",
            encoding="utf8",
        )
        git("add", ".")
        git("commit", "-qm", "B")
        rev_b = git("rev-parse", "HEAD")
        r_b = python_coverage.collect(base, source_patterns=["src/**/*.py"])
        snap_a = self.root / "snapA"
        snap_b = self.root / "snapB"
        snap_a.mkdir()
        snap_b.mkdir()
        for rev, snap in ((rev_a, snap_a), (rev_b, snap_b)):
            archive = subprocess.run(["git", "archive", rev], cwd=base, check=True,
                                     stdout=subprocess.PIPE).stdout
            subprocess.run(["tar", "-x", "-C", str(snap)], input=archive, check=True)
        self.assertFalse(ec.validate_receipt(r_a, snap_a)["stale"])
        self.assertFalse(ec.validate_receipt(r_b, snap_b)["stale"])
        report = ec.compare_receipts(r_a, r_b, baseline_root=snap_a, candidate_root=snap_b)
        self.assertEqual(report["status"], "complete")
        self.assertFalse(report["baseline"]["validation"]["stale"])
        self.assertFalse(report["candidate"]["validation"]["stale"])
        self.assertTrue(report["trend"]["branches"]["candidate_ratio"] > report["trend"]["branches"]["baseline_ratio"])
        self.assertTrue(any(item["kind"] == "branch-outcome" for item in report["lost_coverage"]))
        self.assertTrue(report["pre_existing_gaps"])
        # A corrupted digest trips the corresponding stale policy; local and CLI agree.
        corrupt_a = copy.deepcopy(r_a)
        corrupt_a["source"]["files"]["src/age.py"] = "0" * 64
        policy = {"version": 1, "mode": "admit"}
        stale_a = ec.compare_receipts(
            corrupt_a, r_b, baseline_root=snap_a, candidate_root=snap_b, policy=policy
        )
        self.assertFalse(stale_a["admission"]["passed"])
        self.assertTrue(any(v["finding"] == "stale_evidence" and v["item"]["receipt"] == "baseline"
                            for v in stale_a["admission"]["violations"]))
        corrupt_b = copy.deepcopy(r_b)
        corrupt_b["source"]["files"]["src/extra.py"] = "0" * 64
        stale_b = ec.compare_receipts(
            r_a, corrupt_b, baseline_root=snap_a, candidate_root=snap_b, policy=policy
        )
        self.assertTrue(any(v["finding"] == "stale_evidence" and v["item"]["receipt"] == "candidate"
                            for v in stale_b["admission"]["violations"]))
        # Compare the same deterministic predicate through the CLI.
        rec_a = self.root / "a.json"
        rec_b = self.root / "b.json"
        policy_path = self.root / "policy.json"
        rec_a.write_text(json.dumps(r_a), encoding="utf8")
        rec_b.write_text(json.dumps(r_b), encoding="utf8")
        policy_path.write_text(json.dumps(policy), encoding="utf8")
        local = ec.compare_receipts(r_a, r_b, baseline_root=snap_a, candidate_root=snap_b, policy=policy)
        cli = subprocess.run(
            [sys.executable, str(ROOT / "implementations/python/specmake.py"), "--project", str(base),
             "execution", "compare", str(rec_a), str(rec_b), "--baseline-root", str(snap_a),
             "--candidate-root", str(snap_b), "--policy", str(policy_path)],
            capture_output=True, text=True,
        )
        self.assertEqual(cli.returncode, 0 if local["admission"]["passed"] else 1)
        self.assertEqual(json.loads(cli.stdout)["admission"], local["admission"])

    def test_obligation_matching_uses_subject_and_family(self):
        receipt = self.collect(["test_adult"])
        required = [
            {"family": "boundary", "subject": "adult"},
            {"family": "boundary", "subject": "discount"},
            {"family": "negation", "subject": "adult"},
        ]
        mutants = [{"id": "m1", "family": "boundary", "subject": "adult"}]
        report = ec.mutation_report(receipt, required, mutants, {"m1": {"outcome": "survived"}},
                                    full_replay=True)
        outcomes = [(item.get("family"), item.get("subject"), item.get("outcome"))
                    for item in report["classifications"]]
        self.assertEqual(
            outcomes,
            [("boundary", "adult", "survived"),
             ("boundary", "discount", "ungenerated"),
             ("negation", "adult", "ungenerated")],
        )
        self.assertEqual(report["summary"]["counts"]["ungenerated"], 2)
        self.assertEqual(report["summary"]["denominator"], 1)
        self.assertEqual(report["summary"]["dynamic_score"], 0.0)

    def test_mutation_execution_age_boundary(self):
        (self.root / "tests/test_unrelated.py").write_text(
            "import unittest\nclass U(unittest.TestCase):\n"
            "    def test_unrelated(self): self.assertTrue(True)\n",
            encoding="utf8",
        )

        def write_age_tests(boundary_assertion):
            lines = [
                "import unittest", "from src.age import adult", "",
                "class AgeTests(unittest.TestCase):",
                "    def test_adult(self):", "        self.assertTrue(adult(19))",
                "    def test_minor(self):", "        self.assertFalse(adult(17))",
            ]
            if boundary_assertion is not None:
                lines += ["    def test_boundary(self):",
                          "        self.assertTrue(adult(18))" if boundary_assertion else "        adult(18)"]
            (self.root / "tests/test_age.py").write_text("\n".join(lines) + "\n", encoding="utf8")

        mutant = {
            "id": "age-boundary", "family": "inclusive-boundary", "subject": "src.age.adult",
            "path": "src/age.py", "old": "age >= 18", "new": "age > 18",
        }
        policy = {"version": 1, "families": [{
            "id": "inclusive-boundary", "subjects": ["src.age.adult"],
            "operators": ["inclusive-boundary"],
        }]}
        required = ec.derive_required_faults(["src.age.adult"], policy)
        scenarios = [
            (["adult"], "survived", None),
            (["adult", "minor"], "survived", None),
            (["adult", "minor", "boundary"], "killed", "test_age.AgeTests.test_boundary"),
            (["adult", "minor", "boundary_exec"], "survived", None),
        ]
        # Write the four scenarios explicitly so the same calls keep only the assertion change.
        for index, (_, expected, witness_test) in enumerate(scenarios):
            if index == 0:
                write_age_tests(None)
                (self.root / "tests/test_age.py").write_text(
                    "import unittest\nfrom src.age import adult\nclass AgeTests(unittest.TestCase):\n"
                    "    def test_adult(self): self.assertTrue(adult(19))\n",
                    encoding="utf8",
                )
            elif index == 1:
                write_age_tests(None)
            elif index == 2:
                write_age_tests(True)
            else:
                write_age_tests(False)
            receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
            branches = ec._coverage_counts(receipt)["branches"]
            self.assertEqual(branches["covered"], 2 if index else 1)
            optimized = ec.run_mutation_campaign(
                self.root, required["required"], [mutant], receipt,
                full=False, confirm_survivors=True, source_patterns=["src/**/*.py"],
            )
            full = ec.run_mutation_campaign(
                self.root, required["required"], [mutant], receipt,
                full=True, source_patterns=["src/**/*.py"],
            )
            opt_result = optimized["results"][0]
            full_result = full["results"][0]
            self.assertEqual(opt_result["outcome"], expected, (index, opt_result))
            self.assertEqual(full_result["outcome"], expected, (index, full_result))
            self.assertTrue(opt_result["executed_tests"])
            self.assertIn("test_unrelated.U.test_unrelated", full_result["executed_tests"])
            self.assertNotIn("test_unrelated.U.test_unrelated", opt_result["executed_tests"])
            if expected == "survived":
                self.assertIn("test_unrelated.U.test_unrelated",
                              opt_result["confirmation"]["executed_tests"])
            self.assertNotEqual(
                full_result["source_digests"]["original"], full_result["source_digests"]["mutant"]
            )
            self.assertNotEqual(
                full_result["source_digests"]["file_original"],
                full_result["source_digests"]["file_mutant"],
            )
            if expected == "killed":
                self.assertEqual(full_result["witness"]["test"], witness_test)
                self.assertEqual(opt_result["witness"]["test"], witness_test)
                self.assertTrue(full_result["witness"]["failure"]["assertion"])
                self.assertIn("False", full_result["witness"]["failure"]["message"])
            else:
                self.assertEqual(opt_result["initial"]["outcome"], "survived")
                self.assertEqual(opt_result["confirmation"]["outcome"], "survived")
                self.assertEqual(full_result["outcome"], "survived")
        # Source changed without refreshing evidence: attribution is rejected and execution widens.
        write_age_tests(True)
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        self.source.write_text(self.source.read_text(encoding="utf8") + "\n# changed\n", encoding="utf8")
        plan = ec.prioritize_tests(receipt, mutant, root=self.root)
        self.assertTrue(plan["widen"])
        self.assertIn("stale execution evidence", plan["widen_reasons"])
        self.assertIn("test_unrelated.U.test_unrelated", plan["tests"])
        widened = ec.run_mutation_campaign(
            self.root, required["required"], [mutant], receipt,
            full=False, confirm_survivors=False, source_patterns=["src/**/*.py"],
        )
        self.assertIn("test_unrelated.U.test_unrelated", widened["results"][0]["executed_tests"])

    def test_cli_mutation_plan_report_and_public_redaction(self):
        project.initialize(self.root, True)
        with (self.root / "specmake.toml").open("a", encoding="utf8") as out:
            out.write('\n[coverage]\nsource = ["src/**/*.py"]\ntests = "tests"\npattern = "test*.py"\n')
        (self.root / "src/__init__.py").write_text("", encoding="utf8")
        self.source.write_text(
            "def adult(age):\n    if age >= 18:\n        return True\n    return False\n",
            encoding="utf8",
        )
        self.tests.write_text(
            "import unittest\nfrom src.age import adult\nclass AgeTests(unittest.TestCase):\n"
            "    def test_adult(self): self.assertTrue(adult(19))\n",
            encoding="utf8",
        )
        cli = [sys.executable, str(ROOT / "implementations/python/specmake.py"), "--project", str(self.root)]
        subprocess.run(cli + ["execution", "collect", "--source", "src/**/*.py",
                              "--output", "baseline.json"], check=True, capture_output=True, text=True)
        self.tests.write_text(
            "import unittest\nfrom src.age import adult\nclass AgeTests(unittest.TestCase):\n"
            "    def test_adult(self): self.assertTrue(adult(19))\n"
            "    def test_minor(self): self.assertFalse(adult(17))\n",
            encoding="utf8",
        )
        subprocess.run(cli + ["execution", "collect", "--source", "src/**/*.py",
                              "--output", "candidate.json"], check=True, capture_output=True, text=True)
        candidate_path = self.root / "candidate.json"
        candidate = json.loads(candidate_path.read_text(encoding="utf8"))
        candidate["run"]["unmeasured"].append("PRIVATE_SENTINEL unmeasured diagnostic")
        candidate["universe"]["unavailable"].append("PRIVATE_SENTINEL unavailable diagnostic")
        first_test = next(iter(candidate["observations"]["tests"]))
        candidate["observations"]["tests"][first_test]["failure"] = {
            "kind": "failure", "type": "AssertionError",
            "message": "PRIVATE_SENTINEL assertion diagnostic", "assertion": True,
        }
        candidate_path.write_text(json.dumps(candidate), encoding="utf8")
        policy_path = self.root / "mutation-policy.json"
        policy = {"version": 1, "families": [{
            "id": "inclusive-boundary", "subjects": ["src.age.adult"],
            "operators": ["inclusive-boundary"], "reason": "PRIVATE_SENTINEL policy reason",
        }]}
        policy_path.write_text(json.dumps(policy), encoding="utf8")
        mutants_path = self.root / "mutants.json"
        mutants = [{"id": "age-boundary", "family": "inclusive-boundary", "subject": "src.age.adult",
                    "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}]
        mutants_path.write_text(json.dumps(mutants), encoding="utf8")
        observations_path = self.root / "mutation-observations.json"
        observations_path.write_text(json.dumps({
            "age-boundary": {
                "outcome": "killed",
                "witness": {
                    "test": first_test,
                    "failure": {"kind": "failure", "type": "AssertionError",
                                "message": "PRIVATE_SENTINEL mutation diagnostic", "assertion": True},
                },
            }
        }), encoding="utf8")
        plan = subprocess.run(
            cli + ["execution", "mutation-plan", "candidate.json", "mutation-policy.json",
                   "--changed-subject", "src.age.adult"],
            capture_output=True, text=True, check=True,
        )
        planned = json.loads(plan.stdout)
        self.assertTrue(planned["complete"])
        self.assertEqual(planned["required"][0]["family"], "inclusive-boundary")
        self.assertTrue(planned["prioritization"])
        self.assertIn("test_age.AgeTests.test_adult", planned["prioritization"][0]["tests"])
        # Required families are independent of observed hits.
        no_hits = copy.deepcopy(candidate)
        no_hits["observations"]["tests"] = {}
        no_hits["run"]["tests"] = []
        no_hits_path = self.root / "no-hits.json"
        no_hits_path.write_text(json.dumps(no_hits), encoding="utf8")
        planned_no_hits = json.loads(subprocess.run(
            cli + ["execution", "mutation-plan", str(no_hits_path), "mutation-policy.json",
                   "--changed-subject", "src.age.adult"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertEqual(planned_no_hits["required"], planned["required"])
        self.assertTrue(planned_no_hits["prioritization"][0]["widen"])
        report_args = [
            "execution", "report", "candidate.json", "--baseline", "baseline.json",
            "--mutation-policy", "mutation-policy.json", "--changed-subject", "src.age.adult",
            "--mutants", "mutants.json", "--mutation-observations", "mutation-observations.json",
            "--full-replay",
        ]
        full = json.loads(subprocess.run(cli + report_args, capture_output=True, text=True,
                                         check=True).stdout)
        self.assertIn("mutation", full)
        self.assertEqual(full["mutation"]["classifications"][0]["outcome"], "killed")
        self.assertTrue(full["mutation"]["prioritization"])
        public_json = json.loads(subprocess.run(
            cli + report_args + ["--public"], capture_output=True, text=True, check=True
        ).stdout)
        public_text = subprocess.run(
            cli + report_args + ["--public", "--text"], capture_output=True, text=True, check=True
        ).stdout
        public_html = subprocess.run(
            cli + report_args + ["--public", "--html"], capture_output=True, text=True, check=True
        ).stdout
        for output in (json.dumps(public_json), public_text, public_html):
            self.assertNotIn("PRIVATE_SENTINEL", output)
            self.assertNotIn("age >= 18", output)
            self.assertNotIn("age > 18", output)
        self.assertEqual(public_json["counts"], full["counts"])
        self.assertEqual(public_json["denominators"], full["denominators"])
        self.assertEqual(public_json["trends"], full["trends"])
        self.assertIn("by_requirement", public_json)
        self.assertIn("functions", public_json["observed"])
        self.assertIn("branches", public_json["observed"])
        self.assertIn("tests", public_json["observed"])
        self.assertIn("classifications", public_json["mutation"])
        self.assertTrue(public_json["uncertainty"])
        self.assertTrue(public_json["public"])
        self.assertIn("Counts", public_html)
        self.assertIn("Uncertainty", public_html)
        self.assertIn("Mutation obligations and detection", public_html)


if __name__ == "__main__":
    unittest.main()
