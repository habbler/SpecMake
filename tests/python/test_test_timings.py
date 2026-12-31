"""AC-76. Per-test timing output, disposable JSON and failure controls."""

from __future__ import annotations

import io
import itertools
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from implementations.python import test_timings
from tools import record_checks

ROOT = Path(__file__).resolve().parents[2]


def _passing_class():
    class Passing(unittest.TestCase):
        def test_one(self) -> None:
            self.assertTrue(True)

    return Passing


def _outcomes_class():
    class Outcomes(unittest.TestCase):
        def test_pass(self) -> None:
            self.assertTrue(True)

        def test_fail(self) -> None:
            self.assertEqual(1, 2)

        def test_error(self) -> None:
            raise RuntimeError("boom")

        @unittest.skip("skip reason")
        def test_skip(self) -> None:
            self.assertTrue(True)

    return Outcomes


def _subtest_class():
    class SubtestFailure(unittest.TestCase):
        def test_subtests(self) -> None:
            for value in (1, 2):
                with self.subTest(value=value):
                    self.assertEqual(value, 1)

    return SubtestFailure


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _timing_project(test: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    root = Path(tmp.name)
    (root / "specs").mkdir()
    (root / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FM-01 Existing\nBase.\n\n## AC-01 Existing\nBase.\n",
        encoding="utf-8",
    )
    (root / "specmake.toml").write_text(
        '[project]\nname = "TimingFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n',
        encoding="utf-8",
    )
    _write_json(root / "metadata/dependencies/trace.json", {
        "FM-01": ["FR-01"],
        "AC-01": ["FM-01"],
    })
    _write_json(root / "metadata/development.json", {
        "evidence_inputs": ["tests/python/*.py"],
        "requirements": {"FR-01": ["implemented", "Timing fixture.", ["AC-01"]]},
        "milestones": [],
    })
    _write_json(root / "metadata/semantic.json", {
        "version": "1",
        "nodes": {
            "TEST-01": {
                "kind": "Test",
                "regions": [{
                    "path": "tests/python/test_case.py",
                    "role": "declaration",
                    "ordinal": 0,
                    "text": "def test_base(",
                    "prefix": "\n    ",
                }],
            },
            "FR-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
            "FM-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
            "AC-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        },
        "edges": [{
            "id": "test-base-FR-01",
            "source": "TEST-01",
            "target": "FR-01",
            "relation": "verifies",
            "property": "whole@1",
            "context": {"target": "python"},
            "standing": "accepted",
            "origin": "authored",
            "basis": {"case": "AC-01"},
        }],
    })
    (root / "tests/python").mkdir(parents=True)
    (root / "tests/python/test_case.py").write_text(
        "import unittest\n\nclass Cases(unittest.TestCase):\n"
        "    def test_base(self) -> None:\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    receipt = root / "metadata/provenance/tests.json"
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_bytes(b'{"result":"sentinel"}')
    return root


def _run_cli(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(ROOT / "implementations/python/specmake.py"),
         "--project", str(root), "test", "FR-01"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def _setup_error_class():
    class SetupError(unittest.TestCase):
        @classmethod
        def setUpClass(cls) -> None:
            raise RuntimeError("setup boom")

        def test_ok(self) -> None:
            self.assertTrue(True)

    return SetupError


def _subtests_class():
    class Subtests(unittest.TestCase):
        def test_mix(self) -> None:
            self.assertEqual(1, 1)
            with self.subTest(kind="skip"):
                self.skipTest("why")
            with self.subTest(kind="fail"):
                self.assertEqual(1, 2)
            with self.subTest(kind="error"):
                raise RuntimeError("sub error")

    return Subtests


def _multi_fail_class():
    class MultiFail(unittest.TestCase):
        def test_multi(self) -> None:
            for index in (1, 2, 3):
                with self.subTest(index=index):
                    self.assertEqual(index, 0)

    return MultiFail


def _delayed_subtest_class():
    class DelayedSubtest(unittest.TestCase):
        def test_delayed(self) -> None:
            with self.subTest(phase="fail"):
                self.assertEqual(1, 2)
            with self.subTest(phase="skip"):
                self.skipTest("later skip")

    return DelayedSubtest


def _outcome_sticky_class():
    class OutcomeSticky(unittest.TestCase):
        def test_fail_then_skip_pass(self) -> None:
            with self.subTest(phase="fail"):
                self.assertEqual(1, 2)
            with self.subTest(phase="skip"):
                self.skipTest("later skip")
            with self.subTest(phase="pass"):
                self.assertTrue(True)

        def test_error_then_fail_skip(self) -> None:
            with self.subTest(phase="error"):
                raise RuntimeError("boom")
            with self.subTest(phase="fail"):
                self.assertEqual(1, 2)
            with self.subTest(phase="skip"):
                self.skipTest("later skip")

    return OutcomeSticky


def _duplicate_suite():
    class First(unittest.TestCase):
        def id(self) -> str:
            return "duplicate.Cases.test_same"

        def test_same(self) -> None:
            self.fail("first attempt")

    class Second(unittest.TestCase):
        def id(self) -> str:
            return "duplicate.Cases.test_same"

        def test_same(self) -> None:
            self.assertTrue(True)

    suite = unittest.TestSuite()
    suite.addTest(First("test_same"))
    suite.addTest(Second("test_same"))
    return suite


def _normalize_output(text: str) -> str:
    return re.sub(r"in \d+\.\d{3}s", "in 0.000s", text)


def _run_comparable(make_suite, verbosity: int, *, timed: bool):
    stream = io.StringIO()
    patches = []
    if timed:
        clock = types.SimpleNamespace(
            perf_counter=mock.Mock(side_effect=itertools.count(0.0, 0.5))
        )
        patches.append(mock.patch.object(test_timings, "time", clock))
        patches.append(mock.patch.object(test_timings, "_cpu_usage", return_value=(0.0, 0.0)))
        resultclass = test_timings.TimedTextTestResult
    else:
        resultclass = None
    for patch in patches:
        patch.start()
    try:
        result = unittest.TextTestRunner(
            stream=stream, verbosity=verbosity, resultclass=resultclass
        ).run(make_suite())
    finally:
        for patch in reversed(patches):
            patch.stop()
    return stream.getvalue(), result


def _assert_matches_standard(
    test: unittest.TestCase,
    make_suite,
    *,
    expect_suffix: bool,
    allow_parent_duration: bool = False,
) -> tuple[str, object]:
    parent_line = re.compile(
        r"^[^\n]* \.\.\. (?:ok|FAIL|ERROR|skipped '.*'|expected failure|unexpected success) "
        r"\[\d+\.\d{2}s\]\n",
        re.M,
    )
    for verbosity in (1, 2):
        standard_out, standard_result = _run_comparable(make_suite, verbosity, timed=False)
        timed_out, timed_result = _run_comparable(make_suite, verbosity, timed=True)
        normalized_standard = _normalize_output(standard_out)
        normalized_timed = _normalize_output(timed_out)
        if verbosity == 2 and expect_suffix:
            test.assertRegex(normalized_timed, r" \[\d+\.\d{2}s\]")
            if allow_parent_duration:
                parent = parent_line.search(normalized_timed)
                test.assertIsNotNone(parent)
                normalized_timed = parent_line.sub("", normalized_timed)
            stripped = re.sub(r" \[\d+\.\d{2}s\]", "", normalized_timed)
        else:
            test.assertNotRegex(normalized_timed, r" \[\d+\.\d{2}s\]")
            stripped = normalized_timed
        test.assertEqual(stripped, normalized_standard)
        test.assertEqual(timed_result.testsRun, standard_result.testsRun)
        test.assertEqual(timed_result.wasSuccessful(), standard_result.wasSuccessful())
        test.assertEqual(len(timed_result.failures), len(standard_result.failures))
        test.assertEqual(len(timed_result.errors), len(standard_result.errors))
        test.assertEqual(len(timed_result.skipped), len(standard_result.skipped))
        test.assertEqual(
            len(timed_result.expectedFailures), len(standard_result.expectedFailures)
        )
        test.assertEqual(
            len(timed_result.unexpectedSuccesses), len(standard_result.unexpectedSuccesses)
        )
    return timed_out, timed_result


def _run(test_class: type[unittest.TestCase], *, verbosity: int, stream: io.StringIO,
         perf: list[float] | None = None, cpu: list[tuple[float, float] | None] | None = None):
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(test_class)
    patches = []
    if perf is not None:
        clock = types.SimpleNamespace(perf_counter=mock.Mock(side_effect=perf))
        patches.append(mock.patch.object(test_timings, "time", clock))
    if cpu is not None:
        patches.append(mock.patch.object(test_timings, "_cpu_usage", side_effect=cpu))
    for patch in patches:
        patch.start()
    try:
        result = unittest.TextTestRunner(
            stream=stream, verbosity=verbosity, resultclass=test_timings.TimedTextTestResult
        ).run(suite)
    finally:
        for patch in reversed(patches):
            patch.stop()
    return result


class TimingTests(unittest.TestCase):
    def test_verbose_suffix_and_slowest_footer(self) -> None:
        stream = io.StringIO()
        result = _run(
            _passing_class(),
            verbosity=2,
            stream=stream,
            perf=[0.0, 2.5, 10.0, 10.5],
            cpu=[(1.0, 0.5), (1.4, 0.7)],
        )
        output = stream.getvalue()
        self.assertIn("test_one", output)
        self.assertIn("[2.50s]", output)
        footer = test_timings.slowest_lines(result.timings)
        self.assertEqual(footer[0], "Slowest 1 test:")
        self.assertRegex(footer[1], r"^  2\.50s  .*test_one$")
        with tempfile.TemporaryDirectory() as tmp:
            footer_stream = io.StringIO()
            path = test_timings.report_timings(
                Path(tmp), result.timings, scope="focused", stream=footer_stream
            )
            self.assertIsNotNone(path)
            self.assertIn("Slowest 1 test:", footer_stream.getvalue())
            self.assertRegex(footer_stream.getvalue(), r"  2\.50s  .*test_one")
        self.assertEqual(len(result.timings), 1)
        timing = result.timings[0]
        self.assertEqual(timing.wall_seconds, 2.5)
        self.assertAlmostEqual(timing.self_cpu_seconds, 0.4)
        self.assertAlmostEqual(timing.child_cpu_seconds, 0.2)
        self.assertEqual(timing.outcome, "passed")

    def test_dots_mode_and_outcomes(self) -> None:
        stream = io.StringIO()
        perf = []
        value = 0.0
        for _ in range(12):
            perf.extend([value, value + 0.5])
            value += 1.0
        result = _run(_outcomes_class(), verbosity=1, stream=stream, perf=perf, cpu=[(0.0, 0.0)] * 8)
        output = stream.getvalue()
        self.assertNotIn("[0.50s]", output)
        with tempfile.TemporaryDirectory() as tmp:
            footer_stream = io.StringIO()
            test_timings.report_timings(Path(tmp), result.timings, scope="focused", stream=footer_stream)
            self.assertIn("Slowest 4 tests:", footer_stream.getvalue())
            self.assertNotIn("[", footer_stream.getvalue().split("\n", 1)[0])
        outcomes = {timing.id.rsplit(".", 1)[-1]: timing.outcome for timing in result.timings}
        self.assertEqual(outcomes, {
            "test_pass": "passed",
            "test_fail": "failed",
            "test_error": "error",
            "test_skip": "skipped",
        })
        self.assertEqual(len(result.timings), 4)

        stream = io.StringIO()
        subtest = _run(_subtest_class(), verbosity=2, stream=stream, perf=[0.0, 0.25],
                       cpu=[None, None])
        self.assertEqual(len(subtest.timings), 1)
        self.assertIn("[0.25s]", stream.getvalue())
        self.assertIn(subtest.timings[0].outcome, ("failed", "error"))

    def test_payload_schema_and_module_aggregation(self) -> None:
        timings = [
            test_timings.TestTiming("test_b.Cases.test_b", "test_b", "passed", 2.0, 0.5, 0.1),
            test_timings.TestTiming("test_a.Cases.test_c", "test_a", "passed", 1.0, 0.25, None),
            test_timings.TestTiming("test_a.Cases.test_a", "test_a", "failed", 3.0, 0.75, 0.2),
        ]
        payload = test_timings.build_timing_payload(timings, scope="focused")
        self.assertEqual(set(payload), {
            "version", "scope", "runner", "tests", "modules", "unavailable_reason",
        })
        self.assertEqual(payload["version"], 1)
        self.assertEqual(payload["scope"], "focused")
        self.assertEqual(payload["runner"], "python-unittest")
        self.assertIsNone(payload["unavailable_reason"])
        tests = payload["tests"]
        self.assertEqual([item["id"] for item in tests], [
            "test_a.Cases.test_a", "test_a.Cases.test_c", "test_b.Cases.test_b",
        ])
        self.assertEqual(set(tests[0]), {
            "id", "module", "outcome", "wall_seconds", "self_cpu_seconds", "child_cpu_seconds",
        })
        modules = {item["module"]: item for item in payload["modules"]}
        self.assertEqual(set(modules["test_a"]), {
            "module", "tests", "wall_seconds", "self_cpu_seconds", "child_cpu_seconds",
        })
        self.assertEqual(modules["test_a"]["tests"], 2)
        self.assertEqual(modules["test_a"]["wall_seconds"], 4.0)
        self.assertAlmostEqual(modules["test_a"]["self_cpu_seconds"], 1.0)
        self.assertAlmostEqual(modules["test_a"]["child_cpu_seconds"], 0.2)
        self.assertEqual(modules["test_b"]["child_cpu_seconds"], 0.1)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = test_timings.write_timings(root, timings, scope="full")
            self.assertEqual(path, root / ".build/test-timings.json")
            written = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(written, test_timings.build_timing_payload(timings, scope="full"))

        empty = test_timings.build_timing_payload(
            [], scope="focused", runner="command", unavailable_reason="no per-test timings"
        )
        self.assertEqual(empty["tests"], [])
        self.assertEqual(empty["modules"], [])
        self.assertEqual(empty["unavailable_reason"], "no per-test timings")

    def test_cpu_unavailable_is_null(self) -> None:
        stream = io.StringIO()
        result = _run(_passing_class(), verbosity=2, stream=stream, perf=[0.0, 1.0], cpu=[None, None])
        timing = result.timings[0]
        self.assertIsNone(timing.self_cpu_seconds)
        self.assertIsNone(timing.child_cpu_seconds)
        payload = test_timings.build_timing_payload(result.timings, scope="focused")
        self.assertIsNone(payload["tests"][0]["self_cpu_seconds"])
        self.assertIsNone(payload["tests"][0]["child_cpu_seconds"])
        self.assertIsNone(payload["modules"][0]["self_cpu_seconds"])
        self.assertIsNone(payload["modules"][0]["child_cpu_seconds"])

        with mock.patch.object(test_timings, "resource", None):
            self.assertIsNone(test_timings._cpu_usage())

    def test_write_failure_warns_without_changing_outcome(self) -> None:
        stream = io.StringIO()
        result = _run(_passing_class(), verbosity=2, stream=stream, perf=[0.0, 1.0], cpu=[(0.0, 0.0)] * 2)
        warning_stream = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(test_timings, "write_timings", side_effect=OSError("read-only")):
                path = test_timings.report_timings(
                    Path(tmp), result.timings, scope="focused", stream=warning_stream
                )
        self.assertIsNone(path)
        self.assertIn("warning: could not write test timings: read-only", warning_stream.getvalue())
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(len(result.timings), 1)

    def test_focused_cli_writes_timings_and_keeps_receipt(self) -> None:
        root = _timing_project(self)
        receipt = root / "metadata/provenance/tests.json"
        before = receipt.read_bytes()
        run = _run_cli(root)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertRegex(output, r"\[\d+\.\d{2}s\]")
        self.assertIn("Slowest 1 test:", output)
        payload = json.loads((root / ".build/test-timings.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["scope"], "focused")
        self.assertEqual(payload["runner"], "python-unittest")
        self.assertEqual(len(payload["tests"]), 1)
        self.assertEqual(len(payload["modules"]), 1)
        self.assertEqual(payload["tests"][0]["module"], "test_case")
        self.assertEqual(payload["tests"][0]["outcome"], "passed")
        self.assertEqual(receipt.read_bytes(), before)

    def test_custom_command_writes_unavailable_record(self) -> None:
        root = _timing_project(self)
        with (root / "specmake.toml").open("a", encoding="utf-8") as handle:
            handle.write(
                '\n[test]\ntarget = "python"\n'
                'command = ["{python}", "-c", "print(\'custom\')"]\n'
            )
        stale = root / ".build/test-timings.json"
        _write_json(stale, {
            "version": 1,
            "scope": "focused",
            "runner": "python-unittest",
            "tests": [{"id": "stale.Cases.test_stale"}],
            "modules": [],
            "unavailable_reason": None,
        })
        run = _run_cli(root)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        payload = json.loads(stale.read_text(encoding="utf-8"))
        self.assertEqual(payload["scope"], "focused")
        self.assertEqual(payload["runner"], "command")
        self.assertEqual(payload["tests"], [])
        self.assertEqual(payload["modules"], [])
        self.assertTrue(payload["unavailable_reason"])
        self.assertIn("custom", run.stdout + run.stderr)

    def test_record_checks_result_collects_passed_and_timings(self) -> None:
        stream = io.StringIO()
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(_passing_class())
        checks = record_checks.Checks(stream, True, 2)
        suite.run(checks)
        self.assertTrue(checks.wasSuccessful())
        self.assertEqual(len(checks.passed), 1)
        self.assertTrue(checks.passed[0].endswith("test_one"))
        self.assertEqual(len(checks.timings), 1)
        self.assertEqual(checks.timings[0].outcome, "passed")

    def test_exact_output_single_pass_and_class_setup_error(self) -> None:
        def pass_suite():
            return unittest.defaultTestLoader.loadTestsFromTestCase(_passing_class())

        def setup_error_suite():
            return unittest.defaultTestLoader.loadTestsFromTestCase(_setup_error_class())

        _, pass_result = _assert_matches_standard(self, pass_suite, expect_suffix=True)
        self.assertEqual([timing.outcome for timing in pass_result.timings], ["passed"])
        _, setup_result = _assert_matches_standard(self, setup_error_suite, expect_suffix=False)
        self.assertEqual(setup_result.timings, [])
        self.assertEqual(len(setup_result.errors), 1)

    def test_exact_output_subtests_and_multiple_failures(self) -> None:
        def subtests_suite():
            return unittest.defaultTestLoader.loadTestsFromTestCase(_subtests_class())

        def multi_suite():
            return unittest.defaultTestLoader.loadTestsFromTestCase(_multi_fail_class())

        _, subtest_result = _assert_matches_standard(
            self, subtests_suite, expect_suffix=True, allow_parent_duration=True
        )
        self.assertEqual(len(subtest_result.timings), 1)
        self.assertEqual(subtest_result.timings[0].outcome, "error")

        _, multi_result = _assert_matches_standard(
            self, multi_suite, expect_suffix=True, allow_parent_duration=True
        )
        self.assertEqual(len(multi_result.timings), 1)
        self.assertEqual(multi_result.timings[0].outcome, "failed")
        self.assertEqual(len(multi_result.failures), 3)

        def sticky_suite():
            return unittest.defaultTestLoader.loadTestsFromTestCase(_outcome_sticky_class())

        _, sticky_result = _assert_matches_standard(
            self, sticky_suite, expect_suffix=True, allow_parent_duration=True
        )
        outcomes = {timing.id.rsplit(".", 1)[-1]: timing.outcome for timing in sticky_result.timings}
        self.assertEqual(outcomes, {
            "test_fail_then_skip_pass": "failed",
            "test_error_then_fail_skip": "error",
        })

        for verbosity in (1, 2):
            stream = io.StringIO()
            clock = types.SimpleNamespace(
                perf_counter=mock.Mock(side_effect=[0.0, 0.06])
            )
            with (
                mock.patch.object(test_timings, "time", clock),
                mock.patch.object(test_timings, "_cpu_usage", return_value=(0.0, 0.0)),
            ):
                delayed = unittest.TextTestRunner(
                    stream=stream,
                    verbosity=verbosity,
                    resultclass=test_timings.TimedTextTestResult,
                ).run(unittest.defaultTestLoader.loadTestsFromTestCase(_delayed_subtest_class()))
            self.assertEqual(len(delayed.timings), 1)
            self.assertAlmostEqual(delayed.timings[0].wall_seconds, 0.06)
            self.assertEqual(delayed.timings[0].outcome, "failed")
            if verbosity == 2:
                self.assertIn("... FAIL [0.06s]\n", stream.getvalue())
                self.assertNotIn("skipped 'later skip' [", stream.getvalue())

    def test_duplicate_id_attempts_reset_outcome_and_match_output(self) -> None:
        def duplicate_suite():
            return _duplicate_suite()

        _, result = _assert_matches_standard(self, duplicate_suite, expect_suffix=True)
        self.assertEqual([timing.outcome for timing in result.timings], ["failed", "passed"])
        self.assertEqual(result.testsRun, 2)


if __name__ == "__main__":
    unittest.main()
