"""AC-80. Early failure feedback ordering, fixtures and diagnostic controls."""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

from implementations.python import early_feedback, evidence_guidance

ROOT = Path(__file__).resolve().parents[2]


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _module_source(
    name: str,
    classes: list[tuple[str, list[str], bool]],
    *,
    fail: set[str] | None = None,
    error: set[str] | None = None,
    skip: set[str] | None = None,
    module_error: bool = False,
    mutate: str | None = None,
) -> str:
    fail = fail or set()
    error = error or set()
    skip = skip or set()
    lines = [
        "import os",
        "import pathlib",
        "import unittest",
        "",
        "def _log(kind, name):",
        "    path = pathlib.Path(os.environ.get('FEEDBACK_EVENT_LOG', '.build/events.log'))",
        "    path.parent.mkdir(parents=True, exist_ok=True)",
        "    with path.open('a', encoding='utf-8') as handle:",
        "        handle.write(f'{kind}:{name}\\n')",
        "",
    ]
    if module_error:
        lines += ["def setUpModule():", "    raise RuntimeError('module setup boom')", ""]
    else:
        lines += [
            "def setUpModule():",
            "    _log('module_setup', __name__)",
            "",
            "def tearDownModule():",
            "    _log('module_teardown', __name__)",
            "",
        ]
    for class_name, tests, class_error in classes:
        lines.append(f"class {class_name}(unittest.TestCase):")
        if class_error:
            lines += [
                "    @classmethod",
                "    def setUpClass(cls):",
                "        raise RuntimeError('class setup boom')",
            ]
        else:
            lines += [
                "    @classmethod",
                "    def setUpClass(cls):",
                "        _log('class_setup', f'{__name__}.{cls.__name__}')",
                "    @classmethod",
                "    def tearDownClass(cls):",
                "        _log('class_teardown', f'{__name__}.{cls.__name__}')",
                "    def setUp(self):",
                "        _log('test_setup', self.id())",
                "    def tearDown(self):",
                "        _log('test_teardown', self.id())",
            ]
        for test in tests:
            lines.append(f"    def {test}(self):")
            if test in error:
                lines += ["        _log('test', self.id())", "        raise RuntimeError('seeded error')"]
            elif test in fail:
                lines += ["        _log('test', self.id())", "        self.assertEqual(1, 2)"]
            elif test in skip:
                lines += ["        _log('test', self.id())", "        self.skipTest('seeded skip')"]
            elif test == mutate:
                lines += [
                    "        _log('test', self.id())",
                    "        pathlib.Path('metadata/evidence-sentinel.txt').write_text('mutated\\n', encoding='utf-8')",
                ]
            else:
                lines += ["        _log('test', self.id())", "        self.assertTrue(True)"]
        lines.append("")
    return "\n".join(lines)


def _fixture(
    base: Path,
    kind: str,
    *,
    evidence_inputs: list[str] | None = None,
    include_identity: bool = False,
) -> Path:
    destination = base / kind
    destination.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(ROOT / "implementations", destination / "implementations", ignore=ignore)
    (destination / "tools").mkdir()
    shutil.copy2(ROOT / "tools/record_checks.py", destination / "tools/record_checks.py")
    (destination / "ontology").mkdir()
    shutil.copy2(ROOT / "ontology/semantic-index.json", destination / "ontology/semantic-index.json")
    (destination / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (destination / "specmake.toml").write_text(
        '[project]\nname = "FeedbackFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n',
        encoding="utf-8",
    )
    (destination / "specs").mkdir()
    (destination / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FR-02 Other\nOther.\n\n"
        "## FM-01 Existing\nBase.\n\n## FM-02 Other\nOther.\n\n"
        "## AC-01 Existing\nBase.\n\n## AC-02 Other\nOther.\n",
        encoding="utf-8",
    )
    _write_json(destination / "metadata/dependencies/trace.json", {
        "FM-01": ["FR-01"], "AC-01": ["FM-01"],
        "FR-02": ["FR-01"], "FM-02": ["FR-02"], "AC-02": ["FM-02"],
    })
    _write_json(destination / "metadata/development.json", {
        "evidence_inputs": evidence_inputs or [
            "tests/python/*.py", "metadata/*.json", "metadata/evidence-sentinel.txt", "specs/*.md",
        ],
        "requirements": {
            "FR-01": ["implemented", "Feedback fixture.", ["AC-01"]],
            "FR-02": ["implemented", "Other fixture scope.", ["AC-02"]],
        },
        "milestones": [],
    })
    _write_json(destination / "metadata/relevance.json", {
        "requirement": {"FR-01": None, "FR-02": None},
        "component": {"Runner": None},
        "process": {"Verify": None},
        "contexts": {
            "verify": {"requirement": "FR-01", "component": "Runner", "process": "Verify"},
            "other": {"requirement": "FR-02", "component": "Runner", "process": "Verify"},
        },
        "flows": [],
        "steps": [],
    })
    (destination / "scope.json").write_text(
        json.dumps({"scope": [{"requirement": "FR-01"}]}), encoding="utf-8"
    )
    (destination / "unlinked-scope.json").write_text(
        json.dumps({"scope": [{"requirement": "FR-02"}]}), encoding="utf-8"
    )
    (destination / "metadata/evidence-sentinel.txt").write_text("original\n", encoding="utf-8")
    if include_identity:
        _write_json(destination / "metadata/identity-reservations.json", {
            "version": 1, "project": "FeedbackFixture", "allocations": [],
        })
    (destination / "metadata/provenance").mkdir(parents=True)
    (destination / "metadata/provenance/tests.json").write_bytes(b'{"result":"sentinel"}')
    tests = destination / "tests/python"
    tests.mkdir(parents=True)
    has_beta = False
    if kind not in ("zero_tests", "nested_load_tests", "package_load_tests"):
        (tests / "test_alpha.py").write_text(_module_source("test_alpha", [
            ("AlphaOne", ["test_alpha_one", "test_alpha_two"] + (
                ["test_alpha_skip"] if kind == "failing" else []
            ), False),
            ("AlphaTwo", ["test_alpha_three"], False),
        ], skip={"test_alpha_skip"} if kind == "failing" else set()), encoding="utf-8")
    if kind in ("passing", "failing", "fixture_error", "ledger"):
        has_beta = True
        (tests / "test_beta.py").write_text(_module_source("test_beta", [
            ("BetaAffected", ["test_beta_affected"], False),
            ("BetaRemaining", ["test_beta_remaining"], False),
        ]), encoding="utf-8")
    if kind in ("passing", "failing", "ledger"):
        (tests / "test_delta_slow.py").write_text(_module_source("test_delta_slow", [
            ("SlowGroup", ["test_delta_slow"], False),
        ]), encoding="utf-8")
        (tests / "test_epsilon_fast.py").write_text(_module_source("test_epsilon_fast", [
            ("FastGroup", ["test_epsilon_fast"], False),
        ]), encoding="utf-8")
        if kind == "failing":
            (tests / "test_zeta_fail.py").write_text(_module_source("test_zeta_fail", [
                ("ZetaError", ["test_zeta_error"], False),
                ("ZetaFail", ["test_zeta_pass", "test_zeta_fail"], False),
            ], fail={"test_zeta_fail"}, error={"test_zeta_error"}), encoding="utf-8")
        else:
            (tests / "test_zeta_fail.py").write_text(_module_source("test_zeta_fail", [
                ("ZetaPass", ["test_zeta_pass"], False),
            ]), encoding="utf-8")
    if kind == "fixture_error":
        (tests / "test_broken.py").write_text(_module_source("test_broken", [
            ("BrokenModule", ["test_broken_module"], False),
        ], module_error=True), encoding="utf-8")
        (tests / "test_class_broken.py").write_text(_module_source("test_class_broken", [
            ("BrokenClass", ["test_broken_class"], True),
        ]), encoding="utf-8")
    if kind == "nested_load_tests":
        package = tests / "pkg"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "test_nested.py").write_text(
            "import unittest\n\nclass NestedCase(unittest.TestCase):\n"
            "    def test_nested(self):\n        self.assertTrue(True)\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return loader.loadTestsFromTestCase(NestedCase)\n",
            encoding="utf-8",
        )
    if kind == "package_load_tests":
        package = tests / "pkg"
        package.mkdir()
        (package / "__init__.py").write_text(
            "import unittest\n\nclass PackageCase(unittest.TestCase):\n"
            "    def test_package(self):\n        self.assertTrue(True)\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return loader.loadTestsFromTestCase(PackageCase)\n",
            encoding="utf-8",
        )
    if kind == "load_tests":
        (tests / "test_custom.py").write_text(
            "import unittest\n\nclass CustomCase(unittest.TestCase):\n"
            "    def test_custom(self):\n        self.assertTrue(True)\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return loader.loadTestsFromTestCase(CustomCase)\n",
            encoding="utf-8",
        )
    if kind == "custom_suite":
        (tests / "test_custom_suite.py").write_text(
            "import unittest\n\nclass CustomCase(unittest.TestCase):\n"
            "    def test_custom(self):\n        self.assertTrue(True)\n\n"
            "class CustomSuite(unittest.TestSuite):\n    pass\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return CustomSuite([CustomCase('test_custom')])\n",
            encoding="utf-8",
        )
    if kind == "duplicate_ids":
        (tests / "test_duplicate.py").write_text(
            "import unittest\n\nclass DuplicateCase(unittest.TestCase):\n"
            "    def test_one(self):\n        self.assertTrue(True)\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return unittest.TestSuite([DuplicateCase('test_one'), DuplicateCase('test_one')])\n",
            encoding="utf-8",
        )
    if kind == "mutation":
        (tests / "test_mutate.py").write_text(_module_source("test_mutate", [
            ("MutateCase", ["test_mutate"], False),
        ], mutate="test_mutate"), encoding="utf-8")
    if kind == "ledger":
        (tests / "test_ledger.py").write_text(
            "import json\nimport os\nimport pathlib\nimport unittest\n\n"
            "class LedgerCase(unittest.TestCase):\n"
            "    def test_ledger_identity_reservations(self):\n"
            "        path = pathlib.Path(os.environ.get('FEEDBACK_EVENT_LOG', '.build/events.log'))\n"
            "        path.parent.mkdir(parents=True, exist_ok=True)\n"
            "        with path.open('a', encoding='utf-8') as handle:\n"
            "            handle.write(f'test:{self.id()}\\n')\n"
            "        data = json.loads(pathlib.Path('metadata/identity-reservations.json').read_text('utf8'))\n"
            "        self.assertEqual(data['version'], 1)\n",
            encoding="utf-8",
        )
    semantic_nodes: dict[str, object] = {
        "FR-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "FR-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
        "FM-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "FM-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
        "AC-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "AC-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
    }
    edges: list[dict[str, object]] = []
    if has_beta:
        semantic_nodes["TEST-01"] = {
            "kind": "Test",
            "regions": [{
                "path": "tests/python/test_beta.py", "role": "declaration", "ordinal": 0,
                "text": "def test_beta_affected(", "prefix": "\n    ",
            }],
        }
        edges.append({
            "id": "test-beta-FR-01", "source": "TEST-01", "target": "FR-01",
            "relation": "verifies", "property": "whole@1", "context": {"target": "python"},
            "standing": "accepted", "origin": "authored", "basis": {"case": "AC-01"},
        })
    _write_json(destination / "metadata/semantic.json", {
        "version": "1", "nodes": semantic_nodes, "edges": edges,
    })
    _git(destination, "init", "-q")
    _git(destination, "config", "user.name", "Feedback Fixture")
    _git(destination, "config", "user.email", "fixture@example.invalid")
    _git(destination, "add", ".")
    _git(destination, "commit", "-qm", "feedback fixture")
    return destination


def _run(fixture: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["FEEDBACK_EVENT_LOG"] = str(fixture / ".build/events.log")
    return subprocess.run(
        [sys.executable, "-B", str(fixture / "tools/record_checks.py"), *args],
        cwd=fixture, env=env, capture_output=True, text=True, check=False,
    )


def _focused(fixture: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["FEEDBACK_EVENT_LOG"] = str(fixture / ".build/events.log")
    return subprocess.run(
        [sys.executable, "-B", str(fixture / "implementations/python/specmake.py"),
         "--project", str(fixture), "test", "FR-01"],
        cwd=fixture, env=env, capture_output=True, text=True, check=False,
    )


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _record(fixture: Path, name: str) -> dict:
    return _json(fixture / ".build" / name)


def _receipt(fixture: Path) -> bytes:
    return (fixture / "metadata/provenance/tests.json").read_bytes()


def _events(fixture: Path) -> list[str]:
    path = fixture / ".build/events.log"
    return path.read_text(encoding="utf-8").splitlines() if path.is_file() else []


def _clear_events(fixture: Path) -> None:
    (fixture / ".build/events.log").unlink(missing_ok=True)


def _write_focused_timings(fixture: Path) -> None:
    _write_json(fixture / ".build/test-timings.json", {
        "version": 1, "scope": "focused", "runner": "python-unittest",
        "tests": [
            {
                "id": "test_delta_slow.SlowGroup.test_delta_slow", "module": "test_delta_slow",
                "outcome": "passed", "wall_seconds": 0.9,
                "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
            },
            {
                "id": "test_epsilon_fast.FastGroup.test_epsilon_fast", "module": "test_epsilon_fast",
                "outcome": "passed", "wall_seconds": 0.1,
                "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
            },
        ],
        "modules": [], "unavailable_reason": None,
    })


def _event_summary(events: list[str]) -> dict[str, object]:
    counts: dict[str, int] = {}
    class_tests: dict[str, list[str]] = {}
    module_setups: list[str] = []
    for line in events:
        kind, _, name = line.partition(":")
        counts[f"{kind}:{name}"] = counts.get(f"{kind}:{name}", 0) + 1
        if kind == "module_setup":
            module_setups.append(name)
        elif kind == "test":
            class_tests.setdefault(name.rsplit(".", 1)[0], []).append(name)
    return {"counts": counts, "class_tests": class_tests, "module_setups": module_setups}


def _plan_order(diagnostic: dict) -> list[dict[str, object]]:
    return diagnostic["planned_order"]


class FeedbackTests(unittest.TestCase):
    def test_reference_and_prioritized_complete_inventory_and_fixture_counts(self) -> None:
        """TEST-425 / AC-80: Complete ordered runs preserve inventory, fixtures and receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _fixture(Path(tmp), "passing")
            reference = _run(fixture, [])
            ref_receipt = _receipt(fixture)
            ref_record = _record(fixture, "test-feedback.json")
            ref_events = _events(fixture)
            _clear_events(fixture)
            ordered = _run(fixture, ["--ordered"])
            ord_receipt = _receipt(fixture)
            ord_record = _record(fixture, "test-feedback.json")
            ord_events = _events(fixture)
            self.assertEqual(reference.returncode, 0, reference.stdout + reference.stderr)
            self.assertEqual(ordered.returncode, 0, ordered.stdout + ordered.stderr)
            self.assertEqual(ref_receipt, ord_receipt)
            self.assertEqual(_json(fixture / "metadata/provenance/tests.json")["result"], "passed")
            self.assertEqual(ref_record["inventory"], ord_record["inventory"])
            self.assertEqual(ref_record["inventory"], sorted(ref_record["inventory"]))
            self.assertEqual(ref_record["hint_sources"].keys(), {"prior_failures", "affected", "durations"})
            self.assertEqual(ord_record["mode"], "ordered")
            self.assertIsNone(ord_record["fallback_reason"])
            self.assertEqual(_event_summary(ref_events)["counts"], _event_summary(ord_events)["counts"])
            self.assertEqual(_event_summary(ref_events)["class_tests"], _event_summary(ord_events)["class_tests"])
            plan = early_feedback.Plan(
                inventory=["test_a.Case.test_one"],
                planned_order=[{"module": "test_a", "class": "test_a.Case",
                                "tests": ["test_a.Case.test_one"]}],
                ordered_groups=None, fallback_reason=None, hint_sources={},
                reference_fallback=True, revision="r", interpreter="py", configuration="cfg",
            )

            def result(*, executed=None, passed=None, failed=None, errored=None,
                       success=True, tests_run=1):
                return types.SimpleNamespace(
                    executed=executed if executed is not None else ["test_a.Case.test_one"],
                    passed=passed if passed is not None else ["test_a.Case.test_one"],
                    failed_ids=failed or [],
                    errored_ids=errored or [],
                    skipped=[], expectedFailures=[], unexpectedSuccesses=[],
                    timings=[types.SimpleNamespace(id="test_a.Case.test_one")],
                    testsRun=tests_run,
                    wasSuccessful=lambda: success,
                )

            self.assertEqual(early_feedback.validate_complete(plan, result()), [])
            self.assertTrue(early_feedback.validate_complete(plan, result(executed=[])))
            self.assertTrue(early_feedback.validate_complete(plan, result(passed=["extra.Case.test"])))
            self.assertTrue(early_feedback.validate_complete(
                plan, result(failed=["test_a.Case.test_one"], success=True)
            ))
            missing_plan = early_feedback.Plan(
                inventory=["test_a.Case.test_one"], planned_order=[],
                ordered_groups=None, fallback_reason=None, hint_sources={},
                reference_fallback=True, revision="r", interpreter="py", configuration="cfg",
            )
            self.assertTrue(early_feedback.validate_complete(missing_plan, result()))

    def test_plan_priorities_duration_ties_native_order_and_metadata(self) -> None:
        """TEST-426 / AC-80: Deterministic plan orders prior failures, linked selection, durations and ties."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _fixture(Path(tmp), "failing")
            self.assertEqual(_run(fixture, []).returncode, 1)
            self.assertEqual(_focused(fixture).returncode, 0)
            _write_focused_timings(fixture)
            _clear_events(fixture)
            history = (fixture / ".build/test-feedback.json").read_bytes()
            receipt = _receipt(fixture)
            plan = _run(fixture, ["--ordered", "--plan", "--change", "scope.json"])
            self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
            self.assertEqual(_events(fixture), [])
            self.assertEqual((fixture / ".build/test-feedback.json").read_bytes(), history)
            self.assertEqual(_receipt(fixture), receipt)
            diagnostic = _record(fixture, "test-feedback-diagnostic.json")
            expected = [
                {"module": "test_zeta_fail", "class": "test_zeta_fail.ZetaError",
                 "tests": ["test_zeta_fail.ZetaError.test_zeta_error"]},
                {"module": "test_zeta_fail", "class": "test_zeta_fail.ZetaFail",
                 "tests": ["test_zeta_fail.ZetaFail.test_zeta_fail", "test_zeta_fail.ZetaFail.test_zeta_pass"]},
                {"module": "test_beta", "class": "test_beta.BetaAffected",
                 "tests": ["test_beta.BetaAffected.test_beta_affected"]},
                {"module": "test_beta", "class": "test_beta.BetaRemaining",
                 "tests": ["test_beta.BetaRemaining.test_beta_remaining"]},
                {"module": "test_epsilon_fast", "class": "test_epsilon_fast.FastGroup",
                 "tests": ["test_epsilon_fast.FastGroup.test_epsilon_fast"]},
                {"module": "test_delta_slow", "class": "test_delta_slow.SlowGroup",
                 "tests": ["test_delta_slow.SlowGroup.test_delta_slow"]},
                {"module": "test_alpha", "class": "test_alpha.AlphaOne",
                 "tests": ["test_alpha.AlphaOne.test_alpha_one", "test_alpha.AlphaOne.test_alpha_skip",
                           "test_alpha.AlphaOne.test_alpha_two"]},
                {"module": "test_alpha", "class": "test_alpha.AlphaTwo",
                 "tests": ["test_alpha.AlphaTwo.test_alpha_three"]},
            ]
            self.assertEqual(_plan_order(diagnostic), expected)
            self.assertEqual(diagnostic["executed"], [])
            self.assertEqual(diagnostic["unstarted"], diagnostic["inventory"])
            self.assertIsNone(diagnostic["first_failure_seconds"])
            self.assertIsNone(diagnostic["fallback_reason"])
            self.assertEqual(diagnostic["revision"], _git(fixture, "rev-parse", "HEAD"))
            self.assertEqual(diagnostic["interpreter"], sys.executable)
            self.assertTrue(diagnostic["configuration"])
            self.assertEqual(diagnostic["hint_sources"]["prior_failures"]["status"], "used")
            self.assertEqual(diagnostic["hint_sources"]["affected"]["status"], "used")
            self.assertEqual(diagnostic["hint_sources"]["durations"]["status"], "used")
            # Equal durations and unknown durations keep stable discovery order.
            _write_focused_timings(fixture)
            timing = _json(fixture / ".build/test-timings.json")
            timing["tests"][0]["wall_seconds"] = 0.1
            timing["tests"][1]["wall_seconds"] = 0.1
            _write_json(fixture / ".build/test-timings.json", timing)
            self.assertEqual(_run(fixture, ["--ordered", "--plan", "--change", "scope.json"]).returncode, 0)
            tie = _record(fixture, "test-feedback-diagnostic.json")
            modules = [g["module"] for g in tie["planned_order"]]
            self.assertLess(modules.index("test_delta_slow"), modules.index("test_epsilon_fast"))
            # Exact preview: complete execution order must match the deterministic plan.
            planned_tests = [test for group in tie["planned_order"] for test in group["tests"]]
            _clear_events(fixture)
            complete = _run(fixture, ["--ordered", "--change", "scope.json"])
            self.assertEqual(complete.returncode, 1)
            executed_tests = [
                line.partition(":")[2] for line in _events(fixture) if line.startswith("test:")
            ]
            self.assertEqual(executed_tests, planned_tests)

    def test_unknown_malformed_timing_and_stale_selection_fallbacks(self) -> None:
        """TEST-427 / AC-80: Unknown/malformed timing and stale/unlinked selection fall back safely."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _fixture(Path(tmp), "failing")
            self.assertEqual(_run(fixture, []).returncode, 1)
            _clear_events(fixture)
            reference_receipt = _receipt(fixture)
            reference_inventory = _record(fixture, "test-feedback.json")["inventory"]
            _write_focused_timings(fixture)
            (fixture / ".build/test-timings.json").write_text("{bad-json", encoding="utf-8")
            malformed = _run(fixture, ["--ordered", "--plan"])
            self.assertEqual(malformed.returncode, 0)
            malformed_diag = _record(fixture, "test-feedback-diagnostic.json")
            self.assertEqual(malformed_diag["hint_sources"]["durations"]["status"], "ignored")
            self.assertTrue(malformed_diag["hint_sources"]["durations"]["reason"])
            self.assertTrue(malformed_diag["fallback_reason"])
            self.assertEqual(
                [test for group in malformed_diag["planned_order"] for test in group["tests"]],
                reference_inventory,
            )
            _write_json(fixture / ".build/test-timings.json", {
                "version": 1, "scope": "focused", "runner": "python-unittest",
                "tests": [{
                    "id": "unknown.module.Class.test_missing", "module": "unknown.module",
                    "outcome": "passed", "wall_seconds": 0.1,
                    "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
                }],
                "modules": [], "unavailable_reason": None,
            })
            unknown = _run(fixture, ["--ordered"])
            self.assertEqual(unknown.returncode, 1)
            unknown_record = _record(fixture, "test-feedback.json")
            self.assertEqual(unknown_record["hint_sources"]["durations"]["status"], "ignored")
            self.assertEqual(unknown_record["inventory"], reference_inventory)
            self.assertEqual(_receipt(fixture), reference_receipt)
            stale = _run(fixture, ["--ordered", "--plan", "--change", "missing-scope.json"])
            self.assertEqual(stale.returncode, 0)
            stale_diag = _record(fixture, "test-feedback-diagnostic.json")
            self.assertEqual(stale_diag["hint_sources"]["affected"]["status"], "ignored")
            self.assertTrue(stale_diag["hint_sources"]["affected"]["reason"])
            self.assertTrue(stale_diag["fallback_reason"])
            _write_focused_timings(fixture)
            unlinked = _run(fixture, ["--ordered", "--change", "unlinked-scope.json"])
            self.assertEqual(unlinked.returncode, 1)
            unlinked_record = _record(fixture, "test-feedback.json")
            self.assertEqual(unlinked_record["hint_sources"]["affected"]["status"], "ignored")
            self.assertTrue(unlinked_record["hint_sources"]["affected"]["reason"])
            self.assertTrue(unlinked_record["fallback_reason"])
            self.assertEqual(unlinked_record["inventory"], reference_inventory)
            self.assertEqual(_receipt(fixture), reference_receipt)
            # Complete history schema and staleness checks ignore malformed or stale records.
            valid_history = _record(fixture, "test-feedback.json")
            variants = []
            missing_inventory = dict(valid_history)
            missing_inventory.pop("inventory")
            variants.append(missing_inventory)
            wrong_inventory = dict(valid_history, inventory=["other.test"])
            variants.append(wrong_inventory)
            wrong_interpreter = dict(valid_history, interpreter="other-python")
            variants.append(wrong_interpreter)
            wrong_configuration = dict(valid_history, configuration="{}")
            variants.append(wrong_configuration)
            stale_revision = dict(valid_history, revision="deadbeef")
            variants.append(stale_revision)
            bad_hints = dict(valid_history, hint_sources={"prior_failures": {}})
            variants.append(bad_hints)
            for variant in variants:
                _write_json(fixture / ".build/test-feedback.json", variant)
                plan = _run(fixture, ["--ordered", "--plan"])
                self.assertEqual(plan.returncode, 0)
                diagnostic = _record(fixture, "test-feedback-diagnostic.json")
                self.assertEqual(diagnostic["hint_sources"]["prior_failures"]["status"], "ignored")
                self.assertTrue(diagnostic["hint_sources"]["prior_failures"]["reason"])
                self.assertEqual(diagnostic["inventory"], reference_inventory)
            _write_json(fixture / ".build/test-feedback.json", valid_history)

    def test_custom_suite_load_tests_duplicate_and_zero_fallbacks(self) -> None:
        """TEST-428 / AC-80: Non-standard suites fall back to reference order with a reason."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for kind in ("load_tests", "nested_load_tests", "package_load_tests",
                         "custom_suite", "duplicate_ids", "zero_tests"):
                with self.subTest(kind=kind):
                    fixture = _fixture(base, kind)
                    reference = _run(fixture, [])
                    ref_receipt = _receipt(fixture)
                    ref_events = _events(fixture)
                    _clear_events(fixture)
                    ordered = _run(fixture, ["--ordered"])
                    self.assertEqual(ordered.returncode, reference.returncode)
                    self.assertEqual(_receipt(fixture), ref_receipt)
                    self.assertEqual(_events(fixture), ref_events)
                    record = _record(fixture, "test-feedback.json")
                    self.assertTrue(record["fallback_reason"])
                    if "load_tests" in kind:
                        self.assertIn("load_tests", record["fallback_reason"])
                    self.assertEqual(record["inventory"], sorted(record["inventory"]))
                    _clear_events(fixture)
                    plan = _run(fixture, ["--ordered", "--plan"])
                    self.assertEqual(plan.returncode, 0)
                    diagnostic = _record(fixture, "test-feedback-diagnostic.json")
                    self.assertTrue(diagnostic["fallback_reason"])
                    self.assertEqual(diagnostic["executed"], [])
                    flattened = [test for group in diagnostic["planned_order"] for test in group["tests"]]
                    self.assertEqual(sorted(flattened), sorted(record["inventory"]))
                    self.assertEqual(len(flattened), len(record["inventory"]))

    def test_skipped_failed_errored_and_fixture_error_outcomes(self) -> None:
        """TEST-429 / AC-80: Negative outcomes and fixture errors stay canonical in ordered mode."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for kind in ("failing", "fixture_error"):
                with self.subTest(kind=kind):
                    fixture = _fixture(base, kind)
                    reference = _run(fixture, [])
                    ref_receipt = _receipt(fixture)
                    ref_record = _record(fixture, "test-feedback.json")
                    ref_events = _events(fixture)
                    _clear_events(fixture)
                    ordered = _run(fixture, ["--ordered"])
                    self.assertEqual(ordered.returncode, reference.returncode)
                    self.assertEqual(_receipt(fixture), ref_receipt)
                    record = _record(fixture, "test-feedback.json")
                    self.assertEqual(record["inventory"], ref_record["inventory"])
                    self.assertEqual(record["failed"], ref_record["failed"])
                    self.assertEqual(record["errored"], ref_record["errored"])
                    self.assertEqual(record["failed"], sorted(record["failed"]))
                    self.assertEqual(record["errored"], sorted(record["errored"]))
                    self.assertEqual(_event_summary(ref_events)["counts"], _event_summary(_events(fixture))["counts"])
                    self.assertEqual(_event_summary(ref_events)["class_tests"],
                                     _event_summary(_events(fixture))["class_tests"])
                    if kind == "failing":
                        self.assertIn("test_zeta_fail.ZetaFail.test_zeta_fail", record["failed"])
                        self.assertIn("test_zeta_fail.ZetaError.test_zeta_error", record["errored"])
                        self.assertIsNone(record["fallback_reason"])
                    else:
                        self.assertIsNone(record["fallback_reason"])

    def test_failfast_records_first_failure_and_never_writes_receipt(self) -> None:
        """TEST-430 / AC-80: Diagnostic fail-fast stops after first failure and preserves receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _fixture(Path(tmp), "failing")
            self.assertEqual(_run(fixture, []).returncode, 1)
            _write_focused_timings(fixture)
            receipt = _receipt(fixture)
            history = (fixture / ".build/test-feedback.json").read_bytes()
            _clear_events(fixture)
            run = _run(fixture, ["--ordered", "--failfast", "--change", "scope.json"])
            self.assertEqual(run.returncode, 1)
            diagnostic = _record(fixture, "test-feedback-diagnostic.json")
            first = "test_zeta_fail.ZetaError.test_zeta_error"
            self.assertEqual(diagnostic["mode"], "failfast")
            self.assertEqual(diagnostic["executed"], [first])
            self.assertEqual(
                diagnostic["unstarted"],
                sorted(test for test in diagnostic["inventory"] if test != first),
            )
            self.assertGreaterEqual(diagnostic["first_failure_seconds"], 0)
            self.assertEqual(
                [line for line in _events(fixture) if line.startswith("test:")],
                [f"test:{first}"],
            )
            self.assertEqual(_receipt(fixture), receipt)
            self.assertEqual((fixture / ".build/test-feedback.json").read_bytes(), history)
            self.assertEqual(
                _plan_order(diagnostic)[0]["tests"],
                ["test_zeta_fail.ZetaError.test_zeta_error"],
            )
            invalid = _run(fixture, ["--failfast"])
            self.assertNotEqual(invalid.returncode, 0)
            self.assertEqual(_receipt(fixture), receipt)

    def test_prior_failures_survive_focused_timing_overwrite(self) -> None:
        """TEST-431 / AC-80: Focused timing writes never erase prior failure feedback."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _fixture(Path(tmp), "failing")
            self.assertEqual(_run(fixture, []).returncode, 1)
            history = (fixture / ".build/test-feedback.json").read_bytes()
            self.assertIn(b"test_zeta_fail.ZetaFail.test_zeta_fail", history)
            focused = _focused(fixture)
            self.assertEqual(focused.returncode, 0, focused.stdout + focused.stderr)
            self.assertEqual((fixture / ".build/test-feedback.json").read_bytes(), history)
            self.assertTrue((fixture / ".build/test-timings.json").is_file())
            _clear_events(fixture)
            ordered = _run(fixture, ["--ordered"])
            self.assertEqual(ordered.returncode, 1)
            summary = _event_summary(_events(fixture))
            self.assertEqual(summary["module_setups"][0], "test_zeta_fail")

    def test_input_mutation_discards_prioritized_receipt(self) -> None:
        """TEST-432 / AC-80: Mutating a declared evidence input discards the prioritized receipt."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _fixture(Path(tmp), "mutation")
            before = _receipt(fixture)
            history_path = fixture / ".build/test-feedback.json"
            self.assertFalse(history_path.exists())
            run = _run(fixture, ["--ordered"])
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("discard", (run.stdout + run.stderr).lower())
            self.assertEqual(_receipt(fixture), before)
            self.assertFalse(history_path.exists())

    def test_unbound_ledger_input_cannot_skip_test_or_credit_reuse(self) -> None:
        """TEST-433 / AC-80: Unbound live inputs never drop tests or establish receipt reuse."""
        with tempfile.TemporaryDirectory() as tmp:
            fixture = _fixture(
                Path(tmp),
                "ledger",
                evidence_inputs=["tests/python/*.py", "metadata/evidence-sentinel.txt", "specs/*.md"],
                include_identity=True,
            )
            reference = _run(fixture, [])
            self.assertEqual(reference.returncode, 0, reference.stdout + reference.stderr)
            ref_receipt = _json(fixture / "metadata/provenance/tests.json")
            ledger = "test_ledger.LedgerCase.test_ledger_identity_reservations"
            self.assertIn(ledger, ref_receipt["passed"])
            self.assertIn(ledger, _record(fixture, "test-feedback.json")["inventory"])
            # The live ledger is outside the declared evidence boundary; changing it must not
            # remove the test, skip execution, or let a fingerprint match substitute for a run.
            _write_json(fixture / "metadata/identity-reservations.json", {
                "version": 1, "project": "FeedbackFixture",
                "allocations": [{"issue": 47, "ids": ["FR-79"], "status": "active"}],
            })
            _clear_events(fixture)
            ordered = _run(fixture, ["--ordered"])
            self.assertEqual(ordered.returncode, 0, ordered.stdout + ordered.stderr)
            ordered_receipt = _json(fixture / "metadata/provenance/tests.json")
            self.assertIn(ledger, ordered_receipt["passed"])
            self.assertEqual(ordered_receipt["passed"], ref_receipt["passed"])
            self.assertEqual(ordered_receipt["inputs"], ref_receipt["inputs"])
            self.assertIn(ledger, [line.partition(":")[2] for line in _events(fixture) if line.startswith("test:")])
            self.assertIn(ledger, _record(fixture, "test-feedback.json")["inventory"])
            self.assertFalse((fixture / ".build/test-feedback-diagnostic.json").exists())
            claims = _json(ROOT / "metadata/claims.json")
            claim = next(item for item in claims["claims"] if item["id"] == "CLM-80-FEEDBACK")
            bindings = evidence_guidance.observation_binding_specs(claim["observations"][0])
            identities = {
                (item["role"], item["path"], item["kind"], item["id"]) for item in bindings
            }
            self.assertIn(
                ("input", "implementations/python/early_feedback.py", "file", ""), identities
            )
            self.assertIn(
                ("input", "implementations/python/focused.py", "function", "focused.select_brief"),
                identities,
            )
            self.assertIn(
                ("input", "implementations/python/focused.py", "function", "focused.match_tests"),
                identities,
            )
            self.assertIn(("input", "ontology/semantic-index.json", "file", ""), identities)
            for binding in bindings:
                with tempfile.TemporaryDirectory() as tmp:
                    snapshot = Path(tmp)
                    source = ROOT / binding["path"]
                    target = snapshot / binding["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    before = evidence_guidance.binding_digest(snapshot, binding)
                    self.assertIsNotNone(before, binding)
                    if binding["kind"] == "file":
                        target.write_bytes(target.read_bytes() + b"\n")
                    elif binding["kind"] == "clause":
                        target.write_text(target.read_text("utf-8") + "\nperturbation\n", "utf-8")
                    else:
                        tree = ast.parse(target.read_text("utf-8"))
                        name = binding["id"].split(".")[-1]
                        found = False
                        for node in ast.walk(tree):
                            if (
                                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                                and node.name == name
                            ):
                                node.body.insert(0, ast.Pass())
                                found = True
                                break
                        self.assertTrue(found, binding)
                        target.write_text(ast.unparse(tree) + "\n", "utf-8")
                    after = evidence_guidance.binding_digest(snapshot, binding)
                    self.assertNotEqual(before, after, binding)


if __name__ == "__main__":
    unittest.main()
