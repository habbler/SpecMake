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


def _execution_record(tests, statuses=None, failures=None, test_digests=None, source_digest=None):
    statuses = statuses or {}
    failures = failures or {}
    results = {}
    for test in tests:
        status = statuses.get(test, "passed")
        entry = {"status": status}
        if status in ("failed", "error"):
            entry["failure"] = failures.get(test, {
                "kind": "failure", "type": "AssertionError",
                "message": "False is not true", "assertion": True,
            })
        results[test] = entry
    return {
        "run_complete": True, "selected": list(tests), "started": list(tests),
        "completed": list(tests), "results": results,
        "test_digests": dict(test_digests or {}),
        "source_digest": source_digest,
    }


def _evidence_digests(receipt, mutant):
    path = mutant.get("path", "src/age.py")
    original = receipt["source"]["digest"]
    mutant_digest = "1" * 64 if original != "1" * 64 else "2" * 64
    file_original = receipt["source"]["files"].get(path, "3" * 64)
    file_mutant = "4" * 64 if file_original != "4" * 64 else "5" * 64
    return {
        "original": original, "mutant": mutant_digest,
        "file_original": file_original, "file_mutant": file_mutant,
    }


def _descriptor(mutant):
    return {
        "id": str(mutant.get("id")),
        "path": mutant.get("path", "src/age.py"),
        "old": mutant.get("old", "age >= 18"),
        "new": mutant.get("new", "age > 18"),
        "subject": mutant.get("subject"),
        "family": mutant.get("family"),
    }


def _survived_evidence(receipt, mutant, tests):
    test_digests = dict(receipt["run"].get("test_digests", {})) or {"tests/test_age.py": "a" * 64}
    digests = _evidence_digests(receipt, mutant)
    control = _execution_record(tests, test_digests=test_digests,
                                source_digest=digests["original"])
    mutant_record = _execution_record(tests, test_digests=test_digests,
                                      source_digest=digests["mutant"])
    discovery = {"complete": True, "inventory": list(tests)}
    confirmation = {
        "completed": True, "inventory": list(tests), "selected_tests": list(tests),
        "executed_tests": list(tests), "outcome": "survived", "run_complete": True,
        "source_digest": receipt["source"]["digest"], "test_digests": test_digests,
        "control": control, "mutant": mutant_record, "witness": None, "reason": "replay",
        "discovery": discovery,
    }
    return {
        "descriptor": _descriptor(mutant), "outcome": "survived", "confirmed": True,
        "confirmation_pending": False, "confirmation": confirmation,
        "source_digests": digests, "test_digests": test_digests,
        "control": control, "mutant": mutant_record, "witness": None,
        "selected_tests": list(tests), "executed_tests": list(tests),
        "discovery": discovery,
    }


def _killed_evidence(receipt, mutant, tests, witness_test):
    failure = {
        "kind": "failure", "type": "AssertionError",
        "message": "False is not true", "assertion": True,
    }
    witness = {
        "test": witness_test, "control_status": "passed",
        "mutant_status": "failed", "failure": failure,
    }
    test_digests = dict(receipt["run"].get("test_digests", {})) or {"tests/test_age.py": "a" * 64}
    digests = _evidence_digests(receipt, mutant)
    control = _execution_record(tests, test_digests=test_digests,
                                source_digest=digests["original"])
    mutant_record = _execution_record(tests, {witness_test: "failed"},
                                      {witness_test: failure}, test_digests,
                                      source_digest=digests["mutant"])
    return {
        "descriptor": _descriptor(mutant), "outcome": "killed", "witness": witness,
        "source_digests": digests, "test_digests": test_digests,
        "control": control, "mutant": mutant_record,
        "selected_tests": list(tests), "executed_tests": list(tests),
        "discovery": {"complete": True, "inventory": list(tests)},
    }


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

        # Nested trace collection preserves outer tracing, delegates active frames,
        # and restores sys.modules even when the inner root has implementations/python.
        outer_root = self.root / "nested_outer"
        inner_root = self.root / "nested_inner"
        (outer_root / "outer_pkg").mkdir(parents=True)
        (outer_root / "tests").mkdir(parents=True)
        (outer_root / "outer_pkg/__init__.py").write_text("", encoding="utf8")
        (outer_root / "outer_pkg/ops.py").write_text(
            "def alpha():\n"
            "    return 1\n"
            "\n"
            "def during_inner():\n"
            "    return 2\n"
            "\n"
            "def during_after_inner():\n"
            "    return 3\n"
            "\n"
            "def zeta():\n"
            "    return 4\n",
            encoding="utf8",
        )
        (inner_root / "implementations/python").mkdir(parents=True)
        (inner_root / "tests").mkdir(parents=True)
        (inner_root / "implementations/python/__init__.py").write_text("", encoding="utf8")
        (inner_root / "implementations/python/inner_mod.py").write_text(
            "def inner_fn():\n"
            "    return 42\n",
            encoding="utf8",
        )
        (inner_root / "tests/test_inner.py").write_text(
            "import unittest\n"
            "from implementations.python.inner_mod import inner_fn\n"
            "from outer_pkg.ops import during_inner\n"
            "\n"
            "class InnerTests(unittest.TestCase):\n"
            "    def test_inner(self):\n"
            "        self.assertEqual(inner_fn(), 42)\n"
            "        self.assertEqual(during_inner(), 2)\n",
            encoding="utf8",
        )
        (outer_root / "tests/test_1_nested.py").write_text(
            "from pathlib import Path\n"
            "import sys\n"
            "import unittest\n"
            "from implementations.python import python_coverage\n"
            "from outer_pkg.ops import alpha, during_after_inner\n"
            "\n"
            "class NestedTests(unittest.TestCase):\n"
            "    def test_nested(self):\n"
            "        self.assertEqual(alpha(), 1)\n"
            f"        inner_receipt = python_coverage.collect(\n"
            f"            Path({str(inner_root)!r}),\n"
            "            source_patterns=['implementations/python/**/*.py'],\n"
            "            backend='trace',\n"
            "        )\n"
            "        self.assertIn(\n"
            "            'implementations.python.inner_mod.inner_fn',\n"
            "            inner_receipt['observations']['tests']['test_inner.InnerTests.test_inner']['functions'],\n"
            "        )\n"
            "        self.assertIs(sys.modules.get('implementations.python.python_coverage'), python_coverage)\n"
            "        self.assertEqual(during_after_inner(), 3)\n",
            encoding="utf8",
        )
        (outer_root / "tests/test_2_after.py").write_text(
            "import unittest\n"
            "from outer_pkg.ops import zeta\n"
            "\n"
            "class AfterTests(unittest.TestCase):\n"
            "    def test_after(self):\n"
            "        self.assertEqual(zeta(), 4)\n",
            encoding="utf8",
        )
        outer_receipt = python_coverage.collect(
            outer_root,
            source_patterns=["outer_pkg/**/*.py"],
            backend="trace",
        )
        self.assertIs(sys.modules.get("implementations.python.python_coverage"), python_coverage)
        outer_tests = outer_receipt["observations"]["tests"]
        nested_obs = outer_tests["test_1_nested.NestedTests.test_nested"]
        after_obs = outer_tests["test_2_after.AfterTests.test_after"]
        self.assertEqual(nested_obs["status"], "passed")
        self.assertEqual(after_obs["status"], "passed")
        self.assertIn("outer_pkg.ops.alpha", nested_obs["functions"])
        self.assertIn("outer_pkg.ops.during_inner", nested_obs["functions"])
        self.assertIn("outer_pkg.ops.during_after_inner", nested_obs["functions"])
        self.assertTrue(nested_obs["statements"])
        self.assertIn("outer_pkg.ops.zeta", after_obs["functions"])
        self.assertTrue(after_obs["statements"])

        # Symlinked project root normalizes cleanly for trace attribution.
        real_root = self.root / "sym_real"
        link_root = self.root / "sym_link"
        (real_root / "src").mkdir(parents=True)
        (real_root / "tests").mkdir(parents=True)
        (real_root / "src/__init__.py").write_text("", encoding="utf8")
        (real_root / "src/sym_mod.py").write_text(
            "def inc(value):\n"
            "    return value + 1\n",
            encoding="utf8",
        )
        (real_root / "tests/test_sym.py").write_text(
            "import unittest\n"
            "from src.sym_mod import inc\n"
            "\n"
            "class SymTests(unittest.TestCase):\n"
            "    def test_inc(self):\n"
            "        self.assertEqual(inc(1), 2)\n",
            encoding="utf8",
        )
        link_root.symlink_to(real_root, target_is_directory=True)
        sym_receipt = python_coverage.collect(
            link_root,
            source_patterns=["src/**/*.py"],
            backend="trace",
        )
        sym_obs = sym_receipt["observations"]["tests"]["test_sym.SymTests.test_inc"]
        self.assertEqual(sym_obs["status"], "passed")
        self.assertIn("src.sym_mod.inc", sym_obs["functions"])
        self.assertTrue(sym_obs["statements"])
        sym_validation = ec.validate_receipt(sym_receipt, real_root)
        self.assertTrue(sym_validation["valid"], sym_validation["errors"])
        self.assertFalse(sym_validation["stale"])

    def test_combine_keeps_opposite_branches(self):
        first = self.collect(["test_adult"])
        second = self.collect(["test_minor"])
        # Combine compatible receipts with distinct test observations.
        second["observations"]["tests"] = {
            "test_age.AgeTests.test_minor": second["observations"]["tests"]["test_age.AgeTests.test_minor"]
        }
        second["run"]["tests"] = ["test_age.AgeTests.test_minor"]
        second["run"]["selected"] = ["test_age.AgeTests.test_minor"]
        second["run"]["started"] = ["test_age.AgeTests.test_minor"]
        second["run"]["completed"] = ["test_age.AgeTests.test_minor"]
        second["run"]["totals"] = {
            "selected": 1, "started": 1, "completed": 1, "tests_run": 1,
            "outcomes": {"passed": 1},
        }
        second["run"]["test_digests"] = {}
        combined = ec.combine_receipts([first, second])
        branch = self.branch_id(combined)
        distinction = ec.branch_distinction(combined, branch)
        self.assertEqual(distinction["outcomes"][branch + ":true"], ["test_age.AgeTests.test_adult"])
        self.assertEqual(distinction["outcomes"][branch + ":false"], ["test_age.AgeTests.test_minor"])

    def test_failure_location(self):
        test_file = self.root / "tests/test_fail.py"
        test_file.write_text(
            "import unittest\n"
            "from src.age import adult\n"
            "class FailTests(unittest.TestCase):\n"
            "    def test_failure(self):\n"
            "        adult(18)\n"
            "        value = 1\n"
            "        self.assertEqual(value, 1)\n"
            "        self.assertEqual(value, 2)\n",
            encoding="utf8",
        )
        receipt = python_coverage.collect(self.root, test_names=["test_fail.FailTests.test_failure"],
                                          source_patterns=["src/**/*.py"])
        self.assertGreater(ec._coverage_counts(receipt)["statements"]["covered"], 0)
        failure = receipt["observations"]["tests"]["test_fail.FailTests.test_failure"]["failure"]
        self.assertIn("location", failure)
        self.assertEqual(failure["location"]["path"], "tests/test_fail.py")
        self.assertEqual(failure["location"]["line"], 8)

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
        flag_only = ec.classify_mutation(mutant, {"outcome": "survived"}, full_replay=True)
        confirmation = _survived_evidence(r1, mutant, list(r1["run"]["tests"]))
        full1 = ec.classify_mutation(mutant, confirmation, full_replay=True)
        self.assertEqual(opt1["outcome"], "pending")
        self.assertEqual(flag_only["outcome"], "pending")
        self.assertEqual(full1["outcome"], "survived")
        self.assertTrue(full1["confirmed"])
        self.assertIn("uncovered", ec.mutation_summary([full1])["counts"])
        # 2. Add age 17: both outcomes execute, but the boundary mutant survives.
        r2 = self.collect(["test_adult", "test_minor"])
        self.assertTrue(ec.branch_distinction(r2, self.branch_id(r2))["distinguishable"])
        r2_tests = list(r2["run"]["tests"])
        full2 = ec.classify_mutation(
            mutant, _survived_evidence(r2, mutant, r2_tests), full_replay=True
        )
        self.assertEqual(full2["outcome"], "survived")
        # 3. Add age 18 assertion: detection is attributed to that test and outcome.
        r3 = self.collect(["test_adult", "test_minor", "test_boundary"])
        witness = {"test": "test_age.AgeTests.test_boundary",
                   "subject": "src.age.adult", "branch": self.branch_id(r3)}
        killed = ec.classify_mutation(
            mutant, _killed_evidence(r3, mutant, list(r3["run"]["tests"]),
                                     "test_age.AgeTests.test_boundary"),
            full_replay=True,
        )
        self.assertEqual(killed["outcome"], "killed")
        self.assertEqual(killed["witness"]["test"], "test_age.AgeTests.test_boundary")
        relations = ec.mutation_relations(r3, [killed])
        self.assertTrue(any(e["relation"] == "mutates" and e["target"] == "src.age.adult" for e in relations))
        self.assertTrue(any(e["relation"] == "detects" and e["source"] == "test_age.AgeTests.test_boundary"
                            for e in relations))
        # Optimized and full campaigns agree on the kill.
        optimized = ec.classify_mutation(
            mutant, _killed_evidence(r3, mutant, list(r3["run"]["tests"]),
                                     "test_age.AgeTests.test_boundary"),
            full_replay=True,
        )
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
        r4_tests = list(r4["run"]["tests"])
        regressed = ec.classify_mutation(
            mutant, _survived_evidence(r4, mutant, r4_tests), full_replay=True
        )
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

    def test_non_dynamic_outcomes(self):
        for outcome in ("static", "formal", "propagation", "preserved"):
            mutant = {"id": outcome, "subject": "src.age.adult", "family": outcome}
            classified = ec.classify_mutation(mutant, {"outcome": outcome, "confirmed": True})
            self.assertEqual(classified["outcome"], outcome)
            self.assertFalse(classified["runnable"])
        summary = ec.mutation_summary([
            {"outcome": "static"}, {"outcome": "formal"},
            {"outcome": "propagation"}, {"outcome": "preserved"},
        ])
        self.assertEqual(summary["denominator"], 0)
        self.assertIsNone(summary["dynamic_score"])
        for outcome in ("static", "formal", "propagation", "preserved"):
            self.assertEqual(summary["counts"][outcome], 1)

    def test_report_views_and_disclosure(self):
        """Synthetic renderer fixture: mutation outcomes are supplied, not executed."""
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
        self.assertEqual(python_coverage.discover(self.root)["tests"], complete_ids)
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
        # A cached namespace package from an earlier discovery must not hide tests.
        namespace = type(sys)("tests.python")
        namespace.__path__ = []
        sys.modules["tests.python"] = namespace
        python_coverage._clear_project_modules(self.root)
        self.assertNotIn("tests.python", sys.modules)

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
        tests = list(receipt["run"]["tests"])
        observation = _survived_evidence(receipt, mutants[0], tests)
        report = ec.mutation_report(receipt, required, mutants, {"m1": observation},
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
            "import unittest\nfrom src.age import unused\nclass U(unittest.TestCase):\n"
            "    def test_unrelated(self): self.assertEqual(unused(), 1)\n",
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
            # A historical requirement ID or shortened function name still locates
            # the changed function by its unique, pristine substitution.
            for historical_subject in ("FR-57", "age.adult", "src/age.py"):
                plan = ec.prioritize_tests(receipt, dict(mutant, subject=historical_subject),
                                           root=self.root)
                self.assertFalse(plan["widen"])
                self.assertIn("src.age.adult", plan["relevant_subjects"])
                self.assertNotIn("test_unrelated.U.test_unrelated", plan["tests"])
                self.assertIn("test_age.AgeTests.test_adult", plan["tests"])
            for ambiguous in ("missing", "return", "def adult(age):"):
                unresolved = ec.prioritize_tests(receipt, dict(mutant, subject="FR-57", old=ambiguous),
                                                 root=self.root)
                self.assertIn("test_unrelated.U.test_unrelated", unresolved["tests"])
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
            if expected == "survived":
                self.assertNotIn("test_unrelated.U.test_unrelated",
                                 opt_result["initial"]["executed_tests"])
                self.assertIn("test_unrelated.U.test_unrelated",
                              opt_result["confirmation"]["executed_tests"])
                self.assertIn("test_unrelated.U.test_unrelated",
                              opt_result["executed_tests"])
            else:
                self.assertNotIn("test_unrelated.U.test_unrelated", opt_result["executed_tests"])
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
                self.assertEqual(optimized["report"]["classifications"][0]["outcome"], "killed")
                self.assertTrue(optimized["report"]["classifications"][0]["confirmed"])
                self.assertEqual(optimized["report"]["summary"]["denominator"],
                                 full["report"]["summary"]["denominator"])
                opt_detects = [e for e in optimized["report"]["relations"] if e["relation"] == "detects"]
                full_detects = [e for e in full["report"]["relations"] if e["relation"] == "detects"]
                self.assertEqual(len(opt_detects), 1)
                self.assertEqual(opt_detects[0]["source"], witness_test)
                self.assertEqual(
                    [(e["relation"], e["source"], e["target"]) for e in optimized["report"]["relations"]],
                    [(e["relation"], e["source"], e["target"]) for e in full["report"]["relations"]],
                )
                # JSON round trip through a fresh CLI process.
                project.initialize(self.root, True)
                (self.root / "receipt.json").write_text(json.dumps(receipt), encoding="utf8")
                (self.root / "mutants.json").write_text(json.dumps([mutant]), encoding="utf8")
                (self.root / "observations.json").write_text(
                    json.dumps(optimized["observations"]), encoding="utf8"
                )
                (self.root / "policy.json").write_text(json.dumps({
                    "version": 1,
                    "families": [{"id": "inclusive-boundary", "subjects": ["src.age.adult"]}],
                }), encoding="utf8")
                cli = [sys.executable, str(ROOT / "implementations/python/specmake.py"),
                       "--project", str(self.root)]
                cli_report = json.loads(subprocess.run(
                    cli + ["execution", "report", "receipt.json", "--mutation-policy", "policy.json",
                           "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                           "--mutation-observations", "observations.json"],
                    capture_output=True, text=True, check=True,
                ).stdout)
                self.assertEqual(cli_report["mutation"]["classifications"][0]["outcome"], "killed")
                self.assertTrue(cli_report["mutation"]["classifications"][0]["confirmed"])
                self.assertEqual(cli_report["mutation"]["summary"]["denominator"],
                                 full["report"]["summary"]["denominator"])
                cli_detects = [e for e in cli_report["mutation"]["relations"]
                               if e["relation"] == "detects"]
                self.assertEqual([(e["relation"], e["source"], e["target"]) for e in cli_detects],
                                 [(e["relation"], e["source"], e["target"]) for e in full_detects])
                self.assertEqual(full_detects[0]["source"], witness_test)
                # Witness outside the selected inventory is rejected.
                bad_obs = copy.deepcopy(optimized["observations"])
                bad_obs["age-boundary"]["witness"]["test"] = "test_unrelated.U.test_unrelated"
                bad_report = ec.mutation_report(
                    receipt, required["required"], [mutant], bad_obs, root=self.root
                )
                self.assertEqual(bad_report["classifications"][0]["outcome"], "unverified")
                self.assertEqual(bad_report["summary"]["counts"]["killed"], 0)
                self.assertFalse(any(e["relation"] == "detects" for e in bad_report["relations"]))
            else:
                self.assertEqual(opt_result["initial"]["outcome"], "survived")
                self.assertEqual(opt_result["confirmation"]["outcome"], "survived")
                self.assertEqual(full_result["outcome"], "survived")
        # Shared setup execution cannot be attributed to an individual test.
        write_age_tests(True)
        self.tests.write_text(self.tests.read_text(encoding="utf8").replace(
            "class AgeTests(unittest.TestCase):",
            "class AgeTests(unittest.TestCase):\n    @classmethod\n"
            "    def setUpClass(cls): adult(18)",
        ), encoding="utf8")
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        plan = ec.prioritize_tests(receipt, dict(mutant, subject="FR-57"), root=self.root)
        self.assertTrue(plan["widen"])
        self.assertIn("test_unrelated.U.test_unrelated", plan["tests"])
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
        """Synthetic CLI renderer fixture: supplied outcomes test rendering/redaction only."""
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
        no_hits["run"]["selected"] = []
        no_hits["run"]["started"] = []
        no_hits["run"]["completed"] = []
        no_hits["run"]["fixture_errors"] = []
        no_hits["run"]["complete"] = True
        no_hits["run"]["scope"] = "focused"
        no_hits["run"]["totals"] = {
            "selected": 0, "started": 0, "completed": 0, "tests_run": 0, "outcomes": {},
        }
        no_hits["run"]["test_digests"] = {}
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
        self.assertEqual(full["mutation"]["classifications"][0]["outcome"], "unverified")
        self.assertEqual(full["mutation"]["summary"]["confirmed_survivors"], 0)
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


class RoundTwo(Fixture, unittest.TestCase):
    def test_fixture_errors_subtests_and_run_totals(self):
        # Broken setUpClass: zero started tests, visible fixture error, no pass.
        (self.root / "tests/test_age.py").unlink()
        broken = self.root / "tests/test_broken.py"
        broken.write_text(
            "import unittest\nclass Broken(unittest.TestCase):\n"
            "    @classmethod\n    def setUpClass(cls):\n"
            "        raise RuntimeError('fixture setup boom')\n"
            "    def test_one(self): self.assertTrue(True)\n",
            encoding="utf8",
        )
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        self.assertEqual(receipt["run"]["selected"], ["test_broken.Broken.test_one"])
        self.assertEqual(receipt["run"]["started"], [])
        self.assertEqual(receipt["run"]["completed"], [])
        self.assertFalse(receipt["run"]["complete"])
        self.assertEqual(len(receipt["run"]["fixture_errors"]), 1)
        self.assertIn("fixture setup boom", receipt["run"]["fixture_errors"][0]["message"])
        self.assertTrue(receipt["run"]["fixture_errors"][0]["id"].startswith("setUpClass"))
        self.assertEqual(receipt["run"]["totals"]["started"], 0)
        self.assertEqual(receipt["run"]["totals"]["tests_run"], 0)
        self.assertEqual(receipt["observations"]["tests"]["test_broken.Broken.test_one"]["status"], "not-started")
        self.assertFalse(any(o["status"] == "passed" for o in receipt["observations"]["tests"].values()))
        self.assertTrue(ec.validate_receipt(receipt, self.root)["valid"])
        graph = {"nodes": {"src.age.adult": {"kind": "Function"}, "FR-01": {"kind": "Requirement"}},
                 "edges": {"impl": {"id": "impl", "source": "src.age.adult", "target": "FR-01",
                                     "relation": "implements", "standing": "accepted"}}}
        rec = ec.reconcile(graph, receipt, root=self.root)
        self.assertEqual(rec["status"], "partial")
        self.assertEqual(rec["uncovered_subjects"], [])
        self.assertTrue(rec["unknown_subjects"])
        mutant = {"id": "m1", "subject": "src.age.adult", "path": "src/age.py",
                  "old": "age >= 18", "new": "age > 18"}
        result = ec.run_mutant(self.root, mutant, tests=receipt["run"]["tests"],
                               source_patterns=["src/**/*.py"])
        self.assertEqual(result["outcome"], "unknown")
        self.assertIn("control run incomplete or fixture error", result["reason"])
        self.assertFalse(result["control"]["run_complete"])
        self.assertTrue(result["control"]["fixture_errors"])
        # Passing class alongside broken class preserves partial results but no global absence.
        (self.root / "tests/test_good.py").write_text(
            "import unittest\nfrom src.age import adult\nclass Good(unittest.TestCase):\n"
            "    def test_good(self): self.assertTrue(adult(19))\n",
            encoding="utf8",
        )
        partial = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        self.assertFalse(partial["run"]["complete"])
        self.assertEqual(partial["run"]["started"], ["test_good.Good.test_good"])
        self.assertEqual(partial["run"]["completed"], ["test_good.Good.test_good"])
        self.assertEqual(partial["observations"]["tests"]["test_good.Good.test_good"]["status"], "passed")
        self.assertEqual(partial["observations"]["tests"]["test_broken.Broken.test_one"]["status"], "not-started")
        self.assertEqual(len(partial["run"]["fixture_errors"]), 1)
        partial_rec = ec.reconcile(graph, partial, root=self.root)
        self.assertEqual(partial_rec["status"], "partial")
        self.assertEqual(partial_rec["uncovered_subjects"], [])
        self.assertTrue(partial_rec["unknown_subjects"])
        # Subtest failure identifies parent test and failing subtest; later success cannot erase it.
        broken.unlink()
        (self.root / "tests/test_good.py").unlink()
        (self.root / "tests/test_sub.py").write_text(
            "import unittest\nfrom src.age import adult\nclass Sub(unittest.TestCase):\n"
            "    def test_boundary_subtests(self):\n"
            "        with self.subTest(age=18):\n"
            "            self.assertTrue(adult(18))\n"
            "        with self.subTest(age=19):\n"
            "            self.assertTrue(adult(19))\n",
            encoding="utf8",
        )
        control = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        self.assertEqual(control["observations"]["tests"]["test_sub.Sub.test_boundary_subtests"]["status"], "passed")
        mutated = ec.run_mutant(self.root, mutant,
                                tests=["test_sub.Sub.test_boundary_subtests"],
                                source_patterns=["src/**/*.py"])
        self.assertEqual(mutated["outcome"], "killed")
        self.assertEqual(mutated["witness"]["test"], "test_sub.Sub.test_boundary_subtests")
        self.assertTrue(mutated["witness"]["failure"]["assertion"])
        self.assertIn("age=18", mutated["witness"]["failure"]["subtest"])
        self.assertEqual(mutated["mutant"]["results"]["test_sub.Sub.test_boundary_subtests"]["status"], "failed")
        # Runner totals must reconcile with recorded outcomes.
        inconsistent = copy.deepcopy(control)
        inconsistent["run"]["totals"]["started"] = 99
        self.assertFalse(ec.validate_receipt(inconsistent, self.root)["valid"])

    def test_confirmation_per_mutant_and_pending_status(self):
        receipt = self.collect(["test_adult", "test_minor"])
        full_tests = list(receipt["run"]["tests"])
        mutant = {"id": "m1", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        required = [{"family": "boundary", "subject": "src.age.adult"}]
        ok = {"configured": {}, "used": {}, "tests": full_tests, "error": None}
        error = {"configured": {}, "used": {}, "tests": [],
                 "error": "discovery unavailable: confirmation failed"}
        # Initial discovery/execution succeeds; confirmation discovery fails.
        with patch("implementations.python.python_coverage.discover", side_effect=[ok, error]):
            campaign = ec.run_mutation_campaign(
                self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
                source_patterns=["src/**/*.py"],
            )
        result = campaign["results"][0]
        self.assertEqual(result["outcome"], "survived")
        self.assertTrue(result["confirmation_pending"])
        self.assertFalse(result["confirmed"])
        classification = campaign["report"]["classifications"][0]
        self.assertEqual(classification["outcome"], "pending")
        self.assertEqual(classification["apparent_outcome"], "survived")
        self.assertFalse(classification["confirmed"])
        self.assertTrue(classification["confirmation_pending"])
        summary = campaign["report"]["summary"]
        self.assertEqual(summary["confirmed_survivors"], 0)
        self.assertEqual(summary["counts"]["survived"], 0)
        self.assertEqual(summary["counts"]["pending"], 1)
        self.assertEqual(summary["confirmation_pending"], 1)
        self.assertIsNone(summary["dynamic_score"])
        self.assertIn("\"confirmation_pending\": true", json.dumps(campaign["report"]))
        self.assertIn("pending", ec.render_text(campaign["report"]))
        # Two mutants: only one completes replay.
        m2 = dict(mutant, id="m2")
        with patch("implementations.python.python_coverage.discover",
                   side_effect=[ok, ok, ok, error]):
            two = ec.run_mutation_campaign(
                self.root, required, [mutant, m2], receipt, full=False, confirm_survivors=True,
                source_patterns=["src/**/*.py"],
            )
        outcomes = {item["id"]: (item["outcome"], item["confirmed"], item["confirmation_pending"])
                    for item in two["report"]["classifications"]}
        self.assertEqual(outcomes["m1"], ("survived", True, False))
        self.assertEqual(outcomes["m2"], ("pending", False, True))
        self.assertEqual(two["report"]["summary"]["confirmed_survivors"], 1)
        self.assertEqual(two["report"]["summary"]["confirmation_pending"], 1)
        # Empty replay cannot confirm survival.
        empty = {"configured": {}, "used": {}, "tests": [], "error": None}
        with patch("implementations.python.python_coverage.discover", side_effect=[ok, empty]):
            empty_campaign = ec.run_mutation_campaign(
                self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
                source_patterns=["src/**/*.py"],
            )
        self.assertEqual(empty_campaign["report"]["classifications"][0]["outcome"], "pending")
        self.assertEqual(empty_campaign["report"]["summary"]["confirmed_survivors"], 0)
        # Full campaign with unavailable discovery keeps runnable uncovered obligation visible and pending.
        with patch("implementations.python.python_coverage.discover", return_value=error):
            full_campaign = ec.run_mutation_campaign(
                self.root, required, [mutant], receipt, full=True,
                source_patterns=["src/**/*.py"],
            )
        pending_full = full_campaign["report"]["classifications"][0]
        self.assertEqual(pending_full["outcome"], "pending")
        self.assertEqual(pending_full["apparent_outcome"], "uncovered")
        self.assertTrue(pending_full["runnable"])
        self.assertEqual(full_campaign["report"]["summary"]["pending_uncovered_obligations"], 1)
        self.assertEqual(full_campaign["report"]["summary"]["confirmed_survivors"], 0)

    def test_real_campaign_cli_and_mismatch_rejection(self):
        project.initialize(self.root, True)
        with (self.root / "specmake.toml").open("a", encoding="utf8") as out:
            out.write('\n[coverage]\nsource = ["src/**/*.py"]\ntests = "tests"\npattern = "test*.py"\n')
        self.source.write_text(
            "def adult(age):\n    if age >= 18:\n        return True\n    return False\n",
            encoding="utf8",
        )

        def write_tests(mode):
            lines = [
                "import unittest", "from src.age import adult", "",
                "class AgeTests(unittest.TestCase):",
                "    def test_adult(self): self.assertTrue(adult(19))",
                "    def test_minor(self): self.assertFalse(adult(17))",
            ]
            if mode == "boundary":
                lines += ["    def test_boundary(self): self.assertTrue(adult(18))"]
            elif mode == "execute_only":
                lines += ["    def test_boundary(self): adult(18)"]
            self.tests.write_text("\n".join(lines) + "\n", encoding="utf8")

        mutant = {"id": "age-boundary", "family": "inclusive-boundary",
                  "subject": "src.age.adult", "path": "src/age.py",
                  "old": "age >= 18", "new": "age > 18"}
        policy = {"version": 1, "families": [{
            "id": "inclusive-boundary", "subjects": ["src.age.adult"],
            "operators": ["inclusive-boundary"],
        }]}
        policy_path = self.root / "policy.json"
        policy_path.write_text(json.dumps(policy), encoding="utf8")
        mutants_path = self.root / "mutants.json"
        mutants_path.write_text(json.dumps([mutant]), encoding="utf8")
        cli = [sys.executable, str(ROOT / "implementations/python/specmake.py"), "--project", str(self.root)]
        results: dict[str, dict] = {}
        for mode, expected_outcome in (
            ("both", "survived"), ("boundary", "killed"), ("execute_only", "survived")
        ):
            write_tests(mode)
            receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
            if mode == "both":
                self.assertEqual(ec._coverage_counts(receipt)["branches"]["covered"], 2)
            required = ec.derive_required_faults(["src.age.adult"], policy)["required"]
            campaign = ec.run_mutation_campaign(
                self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
                source_patterns=["src/**/*.py"],
            )
            runner_report = campaign["report"]
            runner_class = runner_report["classifications"][0]
            self.assertEqual(runner_class["outcome"], expected_outcome)
            if expected_outcome == "survived":
                self.assertTrue(runner_class["confirmed"])
                self.assertTrue(campaign["results"][0]["confirmation"]["completed"])
            else:
                self.assertEqual(runner_class["witness"]["test"], "test_age.AgeTests.test_boundary")
                self.assertTrue(runner_class["witness"]["failure"]["assertion"])
            saved = campaign["observations"]["age-boundary"]
            self.assertEqual(saved["outcome"], runner_class["outcome"])
            self.assertEqual(saved["confirmation_pending"], runner_class["confirmation_pending"])
            self.assertEqual(saved["confirmed"], runner_class["confirmed"])
            if expected_outcome == "survived":
                self.assertEqual(
                    saved["confirmation"]["completed"],
                    campaign["results"][0]["confirmation"]["completed"],
                )
            receipt_path = self.root / "receipt.json"
            receipt_path.write_text(json.dumps(receipt), encoding="utf8")
            observations_path = self.root / "observations.json"
            observations_path.write_text(json.dumps(campaign["observations"]), encoding="utf8")
            report_args = [
                "execution", "report", "receipt.json", "--mutation-policy", "policy.json",
                "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                "--mutation-observations", "observations.json",
            ]
            cli_json = json.loads(subprocess.run(
                cli + report_args, capture_output=True, text=True, check=True
            ).stdout)
            cli_class = cli_json["mutation"]["classifications"][0]
            self.assertEqual(cli_class["outcome"], runner_class["outcome"])
            self.assertEqual(cli_class["confirmed"], runner_class["confirmed"])
            self.assertEqual(cli_class["witness"], runner_class["witness"])
            self.assertEqual(cli_json["mutation"]["summary"], runner_report["summary"])
            self.assertEqual(cli_json["provenance"]["run"]["scope"], receipt["run"]["scope"])
            cli_text = subprocess.run(
                cli + report_args + ["--text"], capture_output=True, text=True, check=True
            ).stdout
            self.assertIn(expected_outcome, cli_text)
            public_json = json.loads(subprocess.run(
                cli + report_args + ["--public"], capture_output=True, text=True, check=True
            ).stdout)
            public_class = public_json["mutation"]["classifications"][0]
            self.assertEqual(public_class["outcome"], expected_outcome)
            self.assertEqual(public_class["confirmed"], runner_class["confirmed"])
            if expected_outcome == "killed":
                self.assertEqual(public_class["witness"]["test"], runner_class["witness"]["test"])
                self.assertTrue(public_class["witness"]["failure"]["assertion"])
                self.assertTrue(public_class["witness"]["failure"]["redacted"])
                self.assertNotIn("False is not true", json.dumps(public_json))
            else:
                self.assertIsNone(public_class["witness"])
            self.assertEqual(public_json["mutation"]["summary"], runner_report["summary"])
            public_text = subprocess.run(
                cli + report_args + ["--public", "--text"], capture_output=True, text=True, check=True
            ).stdout
            self.assertIn(expected_outcome, public_text)
            if expected_outcome == "killed":
                self.assertIn("test_age.AgeTests.test_boundary", public_text)
            public_html = subprocess.run(
                cli + report_args + ["--public", "--html"], capture_output=True, text=True, check=True
            ).stdout
            self.assertIn(expected_outcome, public_html)
            results[mode] = {"receipt": receipt, "observations": campaign["observations"],
                             "runner": runner_report, "cli": cli_json, "public": public_json}
        self.assertEqual(
            ec._coverage_counts(results["boundary"]["receipt"])["branches"],
            ec._coverage_counts(results["execute_only"]["receipt"])["branches"],
        )
        # Reuse the old kill after removing only the assertion: mismatch is unverified.
        boundary_obs = self.root / "old-kill.json"
        boundary_obs.write_text(json.dumps(results["boundary"]["observations"]), encoding="utf8")
        new_receipt_path = self.root / "execute-receipt.json"
        new_receipt_path.write_text(json.dumps(results["execute_only"]["receipt"]), encoding="utf8")
        reused = json.loads(subprocess.run(
            cli + ["execution", "report", "execute-receipt.json", "--mutation-policy", "policy.json",
                   "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                   "--mutation-observations", "old-kill.json"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertEqual(reused["mutation"]["classifications"][0]["outcome"], "unverified")
        self.assertEqual(reused["mutation"]["summary"]["counts"]["unverified"], 1)
        self.assertEqual(reused["mutation"]["summary"]["confirmed_survivors"], 0)
        # Absent witness ID is unverified.
        write_tests("boundary")
        absent = copy.deepcopy(results["boundary"]["observations"])
        absent["age-boundary"]["witness"]["test"] = "test_age.AgeTests.absent"
        absent_path = self.root / "absent-witness.json"
        absent_path.write_text(json.dumps(absent), encoding="utf8")
        boundary_receipt_path = self.root / "boundary-receipt.json"
        boundary_receipt_path.write_text(json.dumps(results["boundary"]["receipt"]), encoding="utf8")
        absent_report = json.loads(subprocess.run(
            cli + ["execution", "report", "boundary-receipt.json", "--mutation-policy", "policy.json",
                   "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                   "--mutation-observations", "absent-witness.json"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertEqual(absent_report["mutation"]["classifications"][0]["outcome"], "unverified")
        self.assertIn("absent", absent_report["mutation"]["classifications"][0]["reason"])
        # A bare --full-replay flag without replay evidence cannot confirm a survivor.
        write_tests("both")
        bare = {"age-boundary": {
            "outcome": "survived",
            "source_digests": {"original": results["both"]["receipt"]["source"]["digest"]},
            "test_digests": results["both"]["receipt"]["run"]["test_digests"],
        }}
        bare_path = self.root / "bare-survivor.json"
        bare_path.write_text(json.dumps(bare), encoding="utf8")
        both_receipt_path = self.root / "both-receipt.json"
        both_receipt_path.write_text(json.dumps(results["both"]["receipt"]), encoding="utf8")
        bare_report = json.loads(subprocess.run(
            cli + ["execution", "report", "both-receipt.json", "--mutation-policy", "policy.json",
                   "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                   "--mutation-observations", "bare-survivor.json", "--full-replay"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertEqual(bare_report["mutation"]["classifications"][0]["outcome"], "pending")
        self.assertFalse(bare_report["mutation"]["classifications"][0]["confirmed"])
        self.assertEqual(bare_report["mutation"]["summary"]["confirmed_survivors"], 0)

    def test_planning_and_reporting_read_only(self):
        project.initialize(self.root, True)
        with (self.root / "specmake.toml").open("a", encoding="utf8") as out:
            out.write('\n[coverage]\nsource = ["src/**/*.py"]\ntests = "tests"\npattern = "test*.py"\n')
        marker = self.root / "import-marker.txt"
        self.tests.write_text(
            "import unittest\nfrom pathlib import Path\n"
            f"Path({str(marker)!r}).write_text('imported')\n"
            "from src.age import adult\nclass AgeTests(unittest.TestCase):\n"
            "    def test_adult(self): self.assertTrue(adult(19))\n"
            "    def test_minor(self): self.assertFalse(adult(17))\n",
            encoding="utf8",
        )
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        self.assertTrue(marker.exists())
        marker.unlink()
        policy = {"version": 1, "families": [{
            "id": "inclusive-boundary", "subjects": ["src.age.adult"],
            "operators": ["inclusive-boundary"],
        }]}
        (self.root / "policy.json").write_text(json.dumps(policy), encoding="utf8")
        (self.root / "receipt.json").write_text(json.dumps(receipt), encoding="utf8")
        (self.root / "baseline.json").write_text(json.dumps(receipt), encoding="utf8")
        cli = [sys.executable, str(ROOT / "implementations/python/specmake.py"), "--project", str(self.root)]
        planned = json.loads(subprocess.run(
            cli + ["execution", "mutation-plan", "receipt.json", "policy.json",
                   "--changed-subject", "src.age.adult"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertFalse(marker.exists(), "mutation-plan imported project code")
        self.assertTrue(planned["prioritization"])
        self.assertIn("test_age.AgeTests.test_adult", planned["prioritization"][0]["tests"])
        reported = json.loads(subprocess.run(
            cli + ["execution", "report", "receipt.json", "--baseline", "baseline.json",
                   "--mutation-policy", "policy.json", "--changed-subject", "src.age.adult",
                   "--public"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertFalse(marker.exists(), "report imported project code")
        self.assertTrue(reported["public"])
        self.assertIn("prioritization", reported["mutation"])
        # Stale evidence explains fresh discovery is needed in explicit execution.
        self.source.write_text(
            self.source.read_text(encoding="utf8") + "# changed\n", encoding="utf8"
        )
        stale = json.loads(subprocess.run(
            cli + ["execution", "mutation-plan", "receipt.json", "policy.json",
                   "--changed-subject", "src.age.adult"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertFalse(marker.exists())
        plan = stale["prioritization"][0]
        self.assertTrue(plan["widen"])
        self.assertTrue(plan["fresh_discovery_required"])
        self.assertIn("fresh discovery required in explicit trusted execution", plan["widen_reasons"])
        # Explicit execution still discovers newly added tests and executes them.
        (self.root / "tests/test_new.py").write_text(
            "import unittest\nclass New(unittest.TestCase):\n"
            "    def test_new(self): self.assertTrue(True)\n",
            encoding="utf8",
        )
        mutant = {"id": "age-boundary", "family": "inclusive-boundary",
                  "subject": "src.age.adult", "path": "src/age.py",
                  "old": "age >= 18", "new": "age > 18"}
        campaign = ec.run_mutation_campaign(
            self.root, [{"family": "inclusive-boundary", "subject": "src.age.adult"}],
            [mutant], receipt, full=False, confirm_survivors=False,
            source_patterns=["src/**/*.py"],
        )
        executed = campaign["results"][0]["executed_tests"]
        self.assertIn("test_new.New.test_new", executed)
        if marker.exists():
            marker.unlink()

    def test_public_projection_allowlist_redaction(self):
        receipt = self.collect(["test_adult"])
        test_id = next(iter(receipt["observations"]["tests"]))
        markers = [
            "MARKER_CONFIGURED", "MARKER_USED", "MARKER_DISCOVERY", "MARKER_UNMEASURED",
            "MARKER_UNAVAILABLE", "MARKER_FAILURE", "MARKER_FAILURE_EXT", "MARKER_TOP",
            "MARKER_TEST_NESTED", "MARKER_WITNESS_MESSAGE", "MARKER_WITNESS_EXT",
            "MARKER_TOP_REPORT", "MARKER_NESTED_REPORT", "MARKER_LOCATION_PATH",
        ]
        receipt["run"]["discovery"]["configured"]["tests_dir"] = markers[0]
        receipt["run"]["discovery"]["used"]["tests_dir"] = markers[1]
        receipt["run"]["discovery"]["error"] = markers[2]
        receipt["run"]["unmeasured"].append(markers[3])
        receipt["universe"]["unavailable"].append(markers[4])
        receipt["observations"]["tests"][test_id]["failure"] = {
            "kind": "failure", "type": "AssertionError", "message": markers[5],
            "assertion": True, "extension": markers[6],
        }
        receipt["observations"]["tests"][test_id]["location"]["path"] = markers[13]
        receipt["observations"]["tests"][test_id]["unrecognized"] = markers[8]
        receipt["unrecognized"] = markers[7]
        mutant = {"id": "m1", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        observation = {
            "outcome": "killed",
            "witness": {
                "test": test_id, "control_status": "passed", "mutant_status": "failed",
                "failure": {"kind": "failure", "type": "AssertionError",
                            "message": markers[9], "assertion": True},
                "extension": markers[10],
            },
        }
        report_data = ec.report(
            self.root, receipt, required_faults=[{"family": "boundary", "subject": "src.age.adult"}],
            mutants=[mutant], mutation_observations={"m1": observation}, full_replay=True,
        )
        report_data["unrecognized"] = markers[11]
        report_data["mutation"]["unrecognized"] = markers[12]
        private_text = json.dumps(report_data)
        for marker in markers:
            self.assertIn(marker, private_text)
        public = ec.public_report(report_data)
        public_text = ec.render_text(public)
        public_html = ec.render_public_html(report_data)
        for output in (json.dumps(public), public_text, public_html):
            for marker in markers:
                self.assertNotIn(marker, output)
        self.assertTrue(public["public"])
        self.assertEqual(public["target"], "python")
        self.assertEqual(public["subject"], receipt["subject"])
        self.assertTrue(public["subject"])
        self.assertIn(test_id, public["observed"]["tests"])
        self.assertIn("src.age.adult", public["observed"]["functions"])
        self.assertEqual(public["mutation"]["classifications"][0]["outcome"], "unverified")
        self.assertEqual(public["mutation"]["classifications"][0]["witness"]["test"], test_id)
        self.assertTrue(public["mutation"]["classifications"][0]["witness"]["failure"]["assertion"])
        self.assertTrue(public["mutation"]["classifications"][0]["witness"]["failure"]["redacted"])
        self.assertNotIn("unrecognized", public)
        self.assertNotIn("unrecognized", public["mutation"])
        self.assertIn("Counts", public_html)
        self.assertIn("Observed execution", public_html)
        self.assertIn("Mutation obligations and detection", public_html)


class RoundThree(Fixture, unittest.TestCase):
    def test_kill_evidence_requires_recorded_results_and_binding(self):
        self.write_tests(["test_adult", "test_minor", "test_boundary"])
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        mutant = {"id": "age-boundary", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        required = [{"family": "boundary", "subject": "src.age.adult"}]
        campaign = ec.run_mutation_campaign(
            self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        valid = campaign["observations"]["age-boundary"]
        self.assertEqual(campaign["report"]["classifications"][0]["outcome"], "killed")
        self.assertTrue(any(e["relation"] == "detects" for e in campaign["report"]["relations"]))

        def evaluate(observation, mutants=None, root=self.root):
            return ec.mutation_report(
                receipt, required, mutants or [mutant], {"age-boundary": observation},
                full_replay=False, root=root,
            )

        # Witness changed to another existing passing test.
        bad = copy.deepcopy(valid)
        bad["witness"]["test"] = "test_age.AgeTests.test_adult"
        report = evaluate(bad)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["counts"]["killed"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))
        # Mutant result changed to passed.
        bad = copy.deepcopy(valid)
        bad["mutant"]["results"]["test_age.AgeTests.test_boundary"]["status"] = "passed"
        bad["mutant"]["results"]["test_age.AgeTests.test_boundary"].pop("failure", None)
        report = evaluate(bad)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["counts"]["killed"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))
        # Results removed.
        bad = copy.deepcopy(valid)
        bad["control"].pop("results", None)
        bad["mutant"].pop("results", None)
        report = evaluate(bad)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["counts"]["killed"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))
        # Missing digests.
        bad = copy.deepcopy(valid)
        bad.pop("source_digests", None)
        report = evaluate(bad)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        bad = copy.deepcopy(valid)
        bad.pop("test_digests", None)
        report = evaluate(bad)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        # Same mutant ID reused for a different substitution.
        different = dict(mutant, old="age > 17", new="age > 18")
        report = evaluate(valid, mutants=[different])
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["counts"]["killed"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))
        # Real evidence still produces a confirmed kill and detects edge.
        good = evaluate(valid)
        self.assertEqual(good["classifications"][0]["outcome"], "killed")
        self.assertTrue(good["classifications"][0]["confirmed"])
        self.assertEqual(len([e for e in good["relations"] if e["relation"] == "detects"]), 1)

    def test_confirmation_inventory_and_fresh_widening_kill(self):
        project.initialize(self.root, True)
        with (self.root / "specmake.toml").open("a", encoding="utf8") as out:
            out.write('\n[coverage]\nsource = ["src/**/*.py"]\ntests = "tests"\npattern = "test*.py"\n')
        self.write_tests(["test_adult", "test_minor"])
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        mutant = {"id": "age-boundary", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        required = [{"family": "boundary", "subject": "src.age.adult"}]
        campaign = ec.run_mutation_campaign(
            self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        valid = campaign["observations"]["age-boundary"]
        self.assertEqual(campaign["report"]["classifications"][0]["outcome"], "survived")
        self.assertEqual(campaign["report"]["summary"]["confirmed_survivors"], 1)

        def evaluate(observation):
            return ec.mutation_report(
                receipt, required, [mutant], {"age-boundary": observation},
                full_replay=False, root=self.root,
            )

        # Remove the same test from inventory and executed_tests, leaving file digests intact.
        bad = copy.deepcopy(valid)
        victim = bad["confirmation"]["inventory"].pop()
        bad["confirmation"]["executed_tests"].remove(victim)
        report = evaluate(bad)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["confirmed_survivors"], 0)
        # Missing run_complete in confirmation or execution records.
        for mutate in (
            lambda o: o["confirmation"].pop("run_complete", None),
            lambda o: o["confirmation"]["control"].pop("run_complete", None),
            lambda o: o["confirmation"]["mutant"].pop("run_complete", None),
        ):
            bad = copy.deepcopy(valid)
            mutate(bad)
            report = evaluate(bad)
            self.assertNotIn(report["classifications"][0]["outcome"], ("survived",))
            self.assertEqual(report["summary"]["confirmed_survivors"], 0)
        # Saved per-test result inconsistent with the survived outcome.
        bad = copy.deepcopy(valid)
        some_test = next(iter(bad["confirmation"]["mutant"]["results"]))
        bad["confirmation"]["mutant"]["results"][some_test] = {
            "status": "failed",
            "failure": {"kind": "failure", "type": "AssertionError",
                        "message": "inconsistent", "assertion": True},
        }
        report = evaluate(bad)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["confirmed_survivors"], 0)
        # A newly discovered test kills the mutant after widening; final replay records win.
        (self.root / "tests/test_new.py").write_text(
            "import unittest\nfrom src.age import adult\nclass New(unittest.TestCase):\n"
            "    def test_kills(self): self.assertTrue(adult(18))\n",
            encoding="utf8",
        )
        old_discovery = {"configured": {}, "used": {}, "tests": list(receipt["run"]["tests"]),
                         "error": None}
        new_discovery = {"configured": {}, "used": {},
                         "tests": list(receipt["run"]["tests"]) + ["test_new.New.test_kills"],
                         "error": None}
        with patch("implementations.python.python_coverage.discover",
                   side_effect=[old_discovery, new_discovery]):
            widened = ec.run_mutation_campaign(
                self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
                source_patterns=["src/**/*.py"],
            )
        result = widened["results"][0]
        self.assertEqual(result["outcome"], "killed")
        self.assertEqual(result["initial"]["outcome"], "survived")
        self.assertEqual(result["initial"]["executed_tests"], list(receipt["run"]["tests"]))
        self.assertEqual(result["witness"]["test"], "test_new.New.test_kills")
        self.assertEqual(result["control"]["selected"],
                         list(receipt["run"]["tests"]) + ["test_new.New.test_kills"])
        classification = widened["report"]["classifications"][0]
        self.assertEqual(classification["outcome"], "killed")
        self.assertTrue(classification["confirmed"])
        self.assertEqual(classification["witness"]["test"], "test_new.New.test_kills")
        self.assertTrue(any(e["relation"] == "detects" and e["source"] == "test_new.New.test_kills"
                            for e in widened["report"]["relations"]))
        # Offline CLI validation accepts the fresh control and preserves original focused receipt.
        receipt_path = self.root / "receipt.json"
        receipt_path.write_text(json.dumps(receipt), encoding="utf8")
        mutants_path = self.root / "mutants.json"
        mutants_path.write_text(json.dumps([mutant]), encoding="utf8")
        policy_path = self.root / "policy.json"
        policy_path.write_text(json.dumps({"version": 1, "families": [{
            "id": "boundary", "subjects": ["src.age.adult"]}]}), encoding="utf8")
        observations_path = self.root / "observations.json"
        observations_path.write_text(json.dumps(widened["observations"]), encoding="utf8")
        cli = [sys.executable, str(ROOT / "implementations/python/specmake.py"),
               "--project", str(self.root)]
        cli_report = json.loads(subprocess.run(
            cli + ["execution", "report", "receipt.json", "--mutation-policy", "policy.json",
                   "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                   "--mutation-observations", "observations.json"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertEqual(cli_report["mutation"]["classifications"][0]["outcome"], "killed")
        self.assertTrue(cli_report["mutation"]["classifications"][0]["confirmed"])

    def test_public_subtest_redaction(self):
        (self.root / "tests/test_age.py").write_text(
            "import unittest\nfrom src.age import adult\nclass Sub(unittest.TestCase):\n"
            "    def test_demo(self):\n"
            "        with self.subTest(customer='PRIVATE_SENTINEL'):\n"
            "            self.assertTrue(adult(18))\n"
            "        with self.subTest(customer='PUBLIC_OK'):\n"
            "            self.assertTrue(adult(19))\n",
            encoding="utf8",
        )
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        mutant = {"id": "age-boundary", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        result = ec.run_mutant(self.root, mutant, tests=["test_age.Sub.test_demo"],
                               source_patterns=["src/**/*.py"])
        self.assertEqual(result["outcome"], "killed")
        self.assertIn("PRIVATE_SENTINEL", result["witness"]["failure"]["subtest"])
        self.assertEqual(result["witness"]["failure"]["subtest_ordinal"], 1)
        report = ec.report(
            self.root, receipt, required_faults=[{"family": "boundary", "subject": "src.age.adult"}],
            mutants=[mutant], mutation_observations={"age-boundary": result},
        )
        private_text = json.dumps(report)
        self.assertIn("PRIVATE_SENTINEL", private_text)
        public = ec.public_report(report)
        public_text = ec.render_text(public)
        public_html = ec.render_public_html(report)
        for output in (json.dumps(public), public_text, public_html):
            self.assertNotIn("PRIVATE_SENTINEL", output)
            self.assertIn("test_age.Sub.test_demo", output)
        classification = public["mutation"]["classifications"][0]
        self.assertEqual(classification["outcome"], "killed")
        self.assertEqual(classification["witness"]["test"], "test_age.Sub.test_demo")
        self.assertTrue(classification["witness"]["failure"]["assertion"])
        self.assertTrue(classification["witness"]["failure"]["redacted"])
        self.assertEqual(classification["witness"]["failure"]["subtest_ordinal"], 1)
        self.assertNotIn("subtest", classification["witness"]["failure"])
        self.assertEqual(public["counts"], ec._coverage_counts(receipt))

    def test_relations_match_classifications(self):
        self.write_tests(["test_adult", "test_minor"])
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        mutant = {"id": "m1", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        required = [{"family": "boundary", "subject": "src.age.adult"}]
        campaign = ec.run_mutation_campaign(
            self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        observation = campaign["observations"]["m1"]
        obligations = [
            {"family": "boundary", "subject": "src.age.adult"},
            {"family": "boundary", "subject": "src.age.discount"},
            {"family": "negation", "subject": "src.age.adult"},
        ]
        report = ec.mutation_report(
            receipt, obligations, [mutant], {"m1": observation},
            full_replay=False, root=self.root,
        )
        self.assertEqual(
            [(c["family"], c["subject"], c["outcome"], c["generated"], c["missing_run"])
             for c in report["classifications"]],
            [("boundary", "src.age.adult", "survived", True, False),
             ("boundary", "src.age.discount", "ungenerated", False, False),
             ("negation", "src.age.adult", "ungenerated", False, False)],
        )
        mutates = [e for e in report["relations"] if e["relation"] == "mutates"]
        self.assertEqual([(e["source"], e["target"]) for e in mutates],
                         [("m1", "src.age.adult")])
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))
        self.assertEqual(report["classifications"][1]["obligation"], "no-mutant")
        # A generated mutant without a run is distinct from an obligation with no mutant.
        missing = ec.mutation_report(
            receipt, required, [mutant], {}, full_replay=False, root=self.root,
        )
        item = missing["classifications"][0]
        self.assertEqual(item["outcome"], "unknown")
        self.assertTrue(item["generated"])
        self.assertTrue(item["missing_run"])
        self.assertEqual(item["obligation"], "generated-missing-run")
        self.assertEqual(
            [(e["relation"], e["source"], e["target"]) for e in missing["relations"]],
            [("mutates", "m1", "src.age.adult")],
        )
        # Unverified kills do not create detects edges.
        bad = copy.deepcopy(observation)
        bad["outcome"] = "killed"
        bad["witness"] = {"test": "test_age.AgeTests.test_adult", "failure": {
            "kind": "failure", "type": "AssertionError",
            "message": "False", "assertion": True}}
        unverified = ec.mutation_report(
            receipt, required, [mutant], {"m1": bad}, full_replay=False, root=self.root,
        )
        self.assertEqual(unverified["classifications"][0]["outcome"], "unverified")
        self.assertFalse(any(e["relation"] == "detects" for e in unverified["relations"]))


class RoundFour(Fixture, unittest.TestCase):
    def test_widened_immediate_kill_report_and_cli(self):
        project.initialize(self.root, True)
        with (self.root / "specmake.toml").open("a", encoding="utf8") as out:
            out.write('\n[coverage]\nsource = ["src/**/*.py"]\ntests = "tests"\npattern = "test*.py"\n')
        self.write_tests(["test_adult", "test_minor"])
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        old_tests = list(receipt["run"]["tests"])
        old_digests = dict(receipt["run"]["test_digests"])
        (self.root / "tests/test_new.py").write_text(
            "import unittest\nfrom src.age import adult\nclass New(unittest.TestCase):\n"
            "    def test_kills(self): self.assertTrue(adult(18))\n",
            encoding="utf8",
        )
        mutant = {"id": "age-boundary", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        required = [{"family": "boundary", "subject": "src.age.adult"}]
        optimized = ec.run_mutation_campaign(
            self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        full = ec.run_mutation_campaign(
            self.root, required, [mutant], receipt, full=True, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        result = optimized["results"][0]
        self.assertEqual(result["outcome"], "killed")
        self.assertTrue(result["confirmed"])
        self.assertFalse(result["confirmation_pending"])
        self.assertEqual(result["witness"]["test"], "test_new.New.test_kills")
        self.assertTrue(result["discovery"]["complete"])
        self.assertIn("test_new.New.test_kills", result["discovery"]["inventory"])
        self.assertEqual(result["original_receipt"]["tests"], old_tests)
        self.assertEqual(result["original_receipt"]["test_digests"], old_digests)
        # Receipt file remains the old receipt; widened evidence binds the fresh control.
        self.assertEqual(receipt["run"]["tests"], old_tests)
        self.assertEqual(receipt["run"]["test_digests"], old_digests)
        opt_report = optimized["report"]
        full_report = full["report"]
        self.assertEqual(opt_report["classifications"][0]["outcome"], "killed")
        self.assertTrue(opt_report["classifications"][0]["confirmed"])
        self.assertEqual(opt_report["classifications"][0]["witness"]["test"], "test_new.New.test_kills")
        self.assertEqual(full_report["classifications"][0]["outcome"], "killed")
        self.assertEqual(full_report["classifications"][0]["witness"]["test"], "test_new.New.test_kills")
        self.assertEqual(opt_report["summary"]["counts"], full_report["summary"]["counts"])
        self.assertEqual(opt_report["summary"]["denominator"], full_report["summary"]["denominator"])
        self.assertEqual(
            [(e["relation"], e["source"], e["target"]) for e in opt_report["relations"]],
            [(e["relation"], e["source"], e["target"]) for e in full_report["relations"]],
        )
        self.assertTrue(any(e["relation"] == "detects" and e["source"] == "test_new.New.test_kills"
                            for e in opt_report["relations"]))
        # Fresh CLI process and public view agree with runner/saved evidence.
        (self.root / "receipt.json").write_text(json.dumps(receipt), encoding="utf8")
        (self.root / "policy.json").write_text(json.dumps({"version": 1, "families": [{
            "id": "boundary", "subjects": ["src.age.adult"]}]}), encoding="utf8")
        (self.root / "mutants.json").write_text(json.dumps([mutant]), encoding="utf8")
        (self.root / "observations.json").write_text(json.dumps(optimized["observations"]),
                                                      encoding="utf8")
        cli = [sys.executable, str(ROOT / "implementations/python/specmake.py"),
               "--project", str(self.root)]
        args = ["execution", "report", "receipt.json", "--mutation-policy", "policy.json",
                "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                "--mutation-observations", "observations.json"]
        cli_report = json.loads(subprocess.run(cli + args, capture_output=True, text=True,
                                               check=True).stdout)
        self.assertEqual(cli_report["mutation"]["classifications"][0]["outcome"], "killed")
        self.assertTrue(cli_report["mutation"]["classifications"][0]["confirmed"])
        self.assertEqual(cli_report["mutation"]["summary"], opt_report["summary"])
        self.assertTrue(any(e["relation"] == "detects" and e["source"] == "test_new.New.test_kills"
                            for e in cli_report["mutation"]["relations"]))
        public = json.loads(subprocess.run(cli + args + ["--public"], capture_output=True,
                                           text=True, check=True).stdout)
        self.assertEqual(public["mutation"]["classifications"][0]["outcome"], "killed")
        self.assertEqual(public["mutation"]["summary"], opt_report["summary"])
        self.assertIn("test_new.New.test_kills",
                      json.dumps(public["mutation"]["classifications"][0]["witness"]))
        # Negative control: editing an old assertion invalidates the fresh kill evidence.
        (self.root / "tests/test_age.py").write_text(
            "import unittest\nfrom src.age import adult\nclass T(unittest.TestCase):\n"
            "    def test_adult(self): self.assertTrue(adult(19))\n"
            "    def test_minor(self): self.assertFalse(adult(17))\n"
            "    # edited old test file\n",
            encoding="utf8",
        )
        edited = ec.run_mutation_campaign(
            self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        edited_report = edited["report"]
        self.assertEqual(edited_report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(edited_report["summary"]["counts"]["killed"], 0)
        self.assertEqual(edited_report["summary"]["confirmed_survivors"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in edited_report["relations"]))

    def test_invalid_and_inconclusive_not_pending(self):
        project.initialize(self.root, True)
        with (self.root / "specmake.toml").open("a", encoding="utf8") as out:
            out.write('\n[coverage]\nsource = ["src/**/*.py"]\ntests = "tests"\npattern = "test*.py"\n')
        self.write_tests(["test_adult", "test_minor"])
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        required = [{"family": "boundary", "subject": "src.age.adult"}]
        noop = {"id": "noop", "family": "boundary", "subject": "src.age.adult",
                "path": "src/age.py", "old": "age >= 18", "new": "age >= 18"}
        for full in (False, True):
            campaign = ec.run_mutation_campaign(
                self.root, required, [noop], receipt, full=full, confirm_survivors=True,
                source_patterns=["src/**/*.py"],
            )
            result = campaign["results"][0]
            self.assertEqual(result["outcome"], "invalid")
            self.assertFalse(result["confirmation_pending"])
            self.assertFalse(result["confirmed"])
            classification = campaign["report"]["classifications"][0]
            self.assertEqual(classification["outcome"], "invalid")
            summary = campaign["report"]["summary"]
            self.assertEqual(summary["counts"]["invalid"], 1)
            self.assertEqual(summary["counts"]["pending"], 0)
            self.assertEqual(summary["denominator"], 0)
            self.assertIsNone(summary["dynamic_score"])
        # CLI preserves invalid.
        (self.root / "receipt.json").write_text(json.dumps(receipt), encoding="utf8")
        (self.root / "policy.json").write_text(json.dumps({"version": 1, "families": [{
            "id": "boundary", "subjects": ["src.age.adult"]}]}), encoding="utf8")
        (self.root / "mutants.json").write_text(json.dumps([noop]), encoding="utf8")
        invalid_obs = ec.run_mutation_campaign(
            self.root, required, [noop], receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )["observations"]
        (self.root / "observations.json").write_text(json.dumps(invalid_obs), encoding="utf8")
        cli = [sys.executable, str(ROOT / "implementations/python/specmake.py"),
               "--project", str(self.root)]
        cli_invalid = json.loads(subprocess.run(
            cli + ["execution", "report", "receipt.json", "--mutation-policy", "policy.json",
                   "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                   "--mutation-observations", "observations.json"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertEqual(cli_invalid["mutation"]["classifications"][0]["outcome"], "invalid")
        self.assertEqual(cli_invalid["mutation"]["summary"]["counts"]["invalid"], 1)
        self.assertEqual(cli_invalid["mutation"]["summary"]["denominator"], 0)
        # Failed control remains unknown, not pending.
        self.tests.write_text(
            "import unittest\nfrom src.age import adult\nclass T(unittest.TestCase):\n"
            "    def test_adult(self): self.assertTrue(adult(17))\n"
            "    def test_minor(self): self.assertFalse(adult(17))\n",
            encoding="utf8",
        )
        failing_receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        mutant = {"id": "age-boundary", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        for full in (False, True):
            campaign = ec.run_mutation_campaign(
                self.root, required, [mutant], failing_receipt, full=full, confirm_survivors=True,
                source_patterns=["src/**/*.py"],
            )
            result = campaign["results"][0]
            self.assertEqual(result["outcome"], "unknown")
            self.assertFalse(result["confirmation_pending"])
            self.assertFalse(result["confirmed"])
            classification = campaign["report"]["classifications"][0]
            self.assertEqual(classification["outcome"], "unknown")
            summary = campaign["report"]["summary"]
            self.assertEqual(summary["counts"]["unknown"], 1)
            self.assertEqual(summary["counts"]["pending"], 0)
            self.assertEqual(summary["denominator"], 0)
            self.assertIsNone(summary["dynamic_score"])
        (self.root / "failing-receipt.json").write_text(json.dumps(failing_receipt), encoding="utf8")
        (self.root / "mutants.json").write_text(json.dumps([mutant]), encoding="utf8")
        unknown_obs = ec.run_mutation_campaign(
            self.root, required, [mutant], failing_receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )["observations"]
        (self.root / "observations.json").write_text(json.dumps(unknown_obs), encoding="utf8")
        cli_unknown = json.loads(subprocess.run(
            cli + ["execution", "report", "failing-receipt.json", "--mutation-policy", "policy.json",
                   "--changed-subject", "src.age.adult", "--mutants", "mutants.json",
                   "--mutation-observations", "observations.json"],
            capture_output=True, text=True, check=True,
        ).stdout)
        self.assertEqual(cli_unknown["mutation"]["classifications"][0]["outcome"], "unknown")
        self.assertEqual(cli_unknown["mutation"]["summary"]["counts"]["pending"], 0)
        self.assertEqual(cli_unknown["mutation"]["summary"]["denominator"], 0)

    def test_final_records_independent_evidence_and_contradictions(self):
        self.write_tests(["test_adult", "test_minor"])
        receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        mutant = {"id": "age-boundary", "family": "boundary", "subject": "src.age.adult",
                  "path": "src/age.py", "old": "age >= 18", "new": "age > 18"}
        required = [{"family": "boundary", "subject": "src.age.adult"}]
        survivor_campaign = ec.run_mutation_campaign(
            self.root, required, [mutant], receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        survivor = json.loads(json.dumps(survivor_campaign["observations"]["age-boundary"]))
        self.assertEqual(survivor_campaign["report"]["summary"]["confirmed_survivors"], 1)
        victim = "test_age.AgeTests.test_minor"
        # Remove one test consistently from every replay list and result map, leaving receipt discovery intact.
        for container in (survivor, survivor["confirmation"]):
            for key in ("inventory", "selected_tests", "executed_tests"):
                if isinstance(container.get(key), list) and victim in container[key]:
                    container[key].remove(victim)
        for record in (survivor.get("control"), survivor.get("mutant"),
                       survivor["confirmation"].get("control"),
                       survivor["confirmation"].get("mutant")):
            if isinstance(record, dict):
                for key in ("selected", "started", "completed"):
                    if isinstance(record.get(key), list) and victim in record[key]:
                        record[key].remove(victim)
                if isinstance(record.get("results"), dict):
                    record["results"].pop(victim, None)
        report = ec.mutation_report(receipt, required, [mutant],
                                    {"age-boundary": survivor}, root=self.root)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["confirmed_survivors"], 0)
        # Missing independent discovery authority when receipt discovery is incomplete.
        incomplete = copy.deepcopy(receipt)
        incomplete["run"]["discovery"] = {
            "configured": {"tests_dir": "tests", "pattern": "test*.py"},
            "used": {"tests_dir": "tests", "pattern": "test*.py"},
            "discovered": [], "selected": [], "omitted": [], "complete": False, "error": None,
        }
        valid_survivor = json.loads(json.dumps(survivor_campaign["observations"]["age-boundary"]))
        valid_survivor["confirmation"].pop("discovery", None)
        report = ec.mutation_report(incomplete, required, [mutant],
                                    {"age-boundary": valid_survivor}, root=self.root)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["confirmed_survivors"], 0)
        # Valid kill, then independent contradictions on serialized copies.
        self.write_tests(["test_adult", "test_minor", "test_boundary"])
        kill_receipt = python_coverage.collect(self.root, source_patterns=["src/**/*.py"])
        kill_campaign = ec.run_mutation_campaign(
            self.root, required, [mutant], kill_receipt, full=False, confirm_survivors=True,
            source_patterns=["src/**/*.py"],
        )
        valid = json.loads(json.dumps(kill_campaign["observations"]["age-boundary"]))
        good = ec.mutation_report(kill_receipt, required, [mutant],
                                  {"age-boundary": json.loads(json.dumps(valid))}, root=self.root)
        self.assertEqual(good["classifications"][0]["outcome"], "killed")
        self.assertTrue(any(e["relation"] == "detects" for e in good["relations"]))
        # Change recorded mutant source digest independently.
        bad = copy.deepcopy(valid)
        bad["source_digests"]["mutant"] = "f" * 64
        report = ec.mutation_report(kill_receipt, required, [mutant],
                                    {"age-boundary": bad}, root=self.root)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["counts"]["killed"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))
        # Change direct mutant record test digests.
        bad = copy.deepcopy(valid)
        bad["mutant"]["test_digests"] = {"tests/test_age.py": "e" * 64}
        report = ec.mutation_report(kill_receipt, required, [mutant],
                                    {"age-boundary": bad}, root=self.root)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["counts"]["killed"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))
        # Mark a different control test failed.
        bad = copy.deepcopy(valid)
        bad["control"]["results"]["test_age.AgeTests.test_adult"] = {
            "status": "failed",
            "failure": {"kind": "failure", "type": "AssertionError",
                        "message": "contradiction", "assertion": True},
        }
        report = ec.mutation_report(kill_receipt, required, [mutant],
                                    {"age-boundary": bad}, root=self.root)
        self.assertEqual(report["classifications"][0]["outcome"], "unverified")
        self.assertEqual(report["summary"]["counts"]["killed"], 0)
        self.assertFalse(any(e["relation"] == "detects" for e in report["relations"]))


if __name__ == "__main__":
    unittest.main()
