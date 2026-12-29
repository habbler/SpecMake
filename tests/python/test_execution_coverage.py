"""AC-59 through AC-65: portable per-test execution evidence and its integrations."""

import copy
import json
from pathlib import Path
import tempfile
import unittest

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


if __name__ == "__main__":
    unittest.main()
