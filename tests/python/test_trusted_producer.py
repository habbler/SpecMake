"""Independent producer scenario and frozen-baseline controls for FR-72."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from implementations.python import readiness, specmake
from tools import readiness_evidence as evaluator

ROOT = Path(__file__).resolve().parents[2]
OLD_CLAIMS = (
    "CLM-58-BOUNDARY",
    "CLM-73-COVERAGE",
    "CLM-73-CONTROLS",
    "CLM-73-ADMISSION",
    "CLM-73-LEGACY",
    "CLM-74-ADDITIONS",
    "CLM-75-SNAPSHOT",
    "CLM-75-GROWTH",
)
NEW_CLAIMS = (
    "CLM-76-TIMINGS",
    "CLM-77-IDENTITY",
    "CLM-78-MEASUREMENT",
    "CLM-79-TYPING",
)


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _fake_identity_runner(project: Path, *, wrong_owner_accepted: bool = False,
                          crash_wrong: bool = False, stale_accepted: bool = False,
                          collision_exit: int = 0,
                          wrong_diagnostic: str = "FR-02 is reserved for issue [50], not requested issue 51"):
    def run(_snapshot: Path, _project: Path, args: list[str]) -> tuple[int, dict | None, str]:
        if args[:2] == ["identities", "collisions"]:
            pair = args[2:]
            if pair == ["left", "descendant"]:
                return 0, {
                    "complete": True, "known": [], "unknown": [],
                    "inherited": [{"id": "FR-01", "status": "inherited_edit"}], "clean": True,
                }, ""
            if pair == ["moved", "edited"]:
                return 0, {
                    "complete": True, "known": [], "unknown": [],
                    "inherited": [{"id": "FR-00", "status": "inherited_move"}], "clean": True,
                }, ""
            if pair == ["edited", "reuse"]:
                return 0, {
                    "complete": True, "known": [], "unknown": ["FR-00"],
                    "inherited": [], "clean": False,
                }, ""
            return collision_exit, {
                "complete": True, "known": ["FR-01"], "unknown": [],
                "inherited": [], "clean": False,
            }, ""
        if args[:2] == ["identities", "reserve"]:
            values: dict[str, object] = {}
            index = 2
            while index < len(args):
                if args[index] == "--ids":
                    values["ids"] = args[index + 1:]
                    break
                values[args[index]] = args[index + 1]
                index += 2
            ref = str(values["--authority-ref"])
            expect = str(values["--expect"])
            issue = int(str(values["--issue"]))
            ids = [str(item) for item in values["ids"]] if isinstance(values["ids"], list) else []
            actual = _git(project, "rev-parse", "--verify", f"{ref}^{{commit}}")
            if actual != expect:
                if stale_accepted:
                    return 0, {
                        "ok": True, "available": [], "consumed": [],
                        "ledger": {"version": 1, "project": "IdentityFixture", "allocations": []},
                    }, ""
                return 1, {
                    "ok": False,
                    "diagnostics": [f"authority ref resolves to {actual}, expected {expect}"],
                }, ""
            shown = subprocess.run(
                ["git", "show", f"{actual}:metadata/identity-reservations.json"],
                cwd=project, text=True, capture_output=True, check=False,
            )
            existing = json.loads(shown.stdout) if shown.returncode == 0 else {
                "version": 1, "project": "IdentityFixture", "allocations": [],
            }
            proposed = {
                "version": 1, "project": "IdentityFixture",
                "allocations": [
                    *existing["allocations"],
                    {"issue": issue, "base": actual, "ids": sorted(ids), "status": "active"},
                ],
            }
            return 0, {
                "ok": True, "available": sorted(ids), "consumed": [], "ledger": proposed,
            }, ""
        if args[:2] == ["identities", "check"]:
            candidate = args[args.index("--candidate") + 1] if "--candidate" in args else ""
            if candidate == "candidate":
                return 0, {
                    "ok": True, "status": "complete", "new_ids": ["FR-03"],
                    "consumed": ["FR-03"], "remaining": [], "diagnostics": [],
                }, ""
            if crash_wrong:
                return 1, None, "simulated candidate crash"
            if wrong_owner_accepted:
                return 0, {
                    "ok": True, "status": "complete", "new_ids": ["FR-02"],
                    "consumed": ["FR-02"], "remaining": [], "diagnostics": [],
                }, ""
            return 1, {
                "ok": False, "status": "invalid",
                "diagnostics": [wrong_diagnostic],
            }, ""
        raise AssertionError(f"unexpected identity command {args}")
    return run


def _fake_timing_runner(*, delayed_outcome: str = "failed", custom_stale: bool = False,
                        custom_reason: bool = True, custom_zero_exit: int = 0,
                        custom_nonzero_exit: int = 7):
    def run(_snapshot: Path, project: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        target = project / ".build/test-timings.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        config = (project / "specmake.toml").read_text(encoding="utf-8")
        source = (project / "tests/python/test_case.py").read_text(encoding="utf-8")
        if "[test]" in config:
            if not custom_stale:
                _write_json(target, {
                    "version": 1, "scope": "focused", "runner": "command",
                    "tests": [], "modules": [],
                    "unavailable_reason": (
                        "configured test command does not expose per-test timings"
                        if custom_reason else None
                    ),
                })
            match = re.search(r"sys\.exit\((\d+)\)", config)
            configured = int(match.group(1)) if match else 7
            code = custom_zero_exit if configured == 0 else custom_nonzero_exit
            return subprocess.CompletedProcess(args, code, "Diagnostic run only.\ncustom\n", "")
        if "test_delayed" in source:
            _write_json(target, {
                "version": 1, "scope": "focused", "runner": "python-unittest",
                "tests": [{
                    "id": "test_case.Cases.test_delayed", "module": "test_case",
                    "outcome": delayed_outcome, "wall_seconds": 0.05,
                    "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
                }],
                "modules": [{
                    "module": "test_case", "tests": 1, "wall_seconds": 0.05,
                    "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
                }],
                "unavailable_reason": None,
            })
            output = (
                "test_delayed (test_case.Cases.test_delayed) ... FAIL [0.05s]\n"
                "FAIL: test_delayed (test_case.Cases.test_delayed)\n"
                "AssertionError: 1 != 2\nFAILED (failures=1)\n"
                "Slowest 1 test:\n  0.05s  test_case.Cases.test_delayed\n"
            )
            return subprocess.CompletedProcess(args, 1, output, "")
        _write_json(target, {
            "version": 1, "scope": "focused", "runner": "python-unittest",
            "tests": [{
                "id": "test_case.Cases.test_base", "module": "test_case",
                "outcome": "passed", "wall_seconds": 0.25,
                "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
            }],
            "modules": [{
                "module": "test_case", "tests": 1, "wall_seconds": 0.25,
                "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
            }],
            "unavailable_reason": None,
        })
        output = (
            "test_base (test_case.Cases.test_base) ... ok [0.25s]\n"
            "Slowest 1 test:\n  0.25s  test_case.Cases.test_base\n"
        )
        return subprocess.CompletedProcess(args, 0, output, "")
    return run


def _fake_timing_api(*, mutate=None):
    def run(_root: Path, _script: Path, _cwd: Path) -> subprocess.CompletedProcess[str]:
        api = copy.deepcopy(
            evaluator.EXPECTED_OBSERVATIONS["CLM-76-TIMINGS"]["good"]["result"]["api"]
        )
        if mutate is not None:
            mutate(api)
        return subprocess.CompletedProcess(
            ["python"], 0, json.dumps(api, sort_keys=True), ""
        )
    return run


class TrustedProducerTests(unittest.TestCase):
    def test_existing_frozen_expectations_preserved(self) -> None:
        """TEST-406 / AC-73: Existing eight scenario expectations and case digests stay fixed."""
        self.assertTrue(set(OLD_CLAIMS) <= set(evaluator.SCENARIOS))
        payload = {
            "obs": {key: evaluator.EXPECTED_OBSERVATIONS[key] for key in OLD_CLAIMS},
            "results": {key: evaluator.EXPECTED_CLAIM_RESULTS[key] for key in OLD_CLAIMS},
            "reasons": {key: evaluator.EXPECTED_FAULTY_REASONS[key] for key in OLD_CLAIMS},
            "cases": {
                key: evaluator.EXPECTED_CASE_DIGESTS[key]
                for key in ("AC-58", "AC-73", "AC-74", "AC-75")
            },
        }
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        self.assertEqual(
            digest,
            "42e1db0b3a539800d95fc4b3f8ff9557a146935a67fdef300fba39e239f5bb17",
        )

    def test_future_scenario_expectations_and_case_digests_frozen(self) -> None:
        """TEST-407 / AC-73: AC-76, AC-77, AC-78 and AC-79 scenarios and case digests are independently frozen."""
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-76"],
            "e95eacc8c560a24cc4163d09c25519e17a2d9be33ffefb2192f22e59593d856b",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-77"],
            "700819db8fa2e5c564726b48755c9eab58c41f35fb4ae808077950db81aba80e",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-78"],
            "5d224b72d9211513b0b363546dced59b36f6ac71371698c1bdeec21435251377",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-79"],
            "bf737da242a9112c24da44225908ffa9e98a41ca87a7c14aa92c2d680a95cb56",
        )
        for claim_id in NEW_CLAIMS:
            self.assertIn(claim_id, evaluator.SCENARIOS)
            self.assertIn(claim_id, evaluator.EXPECTED_OBSERVATIONS)
            self.assertIn(claim_id, evaluator.EXPECTED_CLAIM_RESULTS)
            self.assertIn(claim_id, evaluator.EXPECTED_FAULTY_REASONS)
            observation = evaluator.EXPECTED_OBSERVATIONS[claim_id]
            self.assertEqual(observation["good"]["exit_code"], 0)
            self.assertNotEqual(observation["good"]["result"], observation["faulty"]["result"])
        self.assertEqual(
            evaluator.EXPECTED_FAULTY_REASONS["CLM-76-TIMINGS"],
            "custom test command has no per-test timing granularity",
        )
        self.assertEqual(
            evaluator.EXPECTED_FAULTY_REASONS["CLM-77-IDENTITY"],
            "FR-02 is reserved for issue [50], not requested issue 51",
        )
        identity = evaluator.EXPECTED_CLAIM_RESULTS["CLM-77-IDENTITY"]
        self.assertEqual(identity["reservation"]["initial_consumed"], [])
        self.assertEqual(identity["reservation"]["initial_available"], ["FR-02"])
        self.assertEqual(
            identity["collisions"]["inherited_move"]["inherited"], ["inherited_move"]
        )
        self.assertEqual(identity["collisions"]["uncertain_reuse"]["unknown"], ["FR-00"])
        timing = evaluator.EXPECTED_CLAIM_RESULTS["CLM-76-TIMINGS"]
        self.assertEqual(timing["passing"]["status_lines"], 1)
        self.assertTrue(timing["api"]["duplicate_verbose"]["matches_standard"])
        self.assertEqual(timing["api"]["duplicate_verbose"]["status_lines"], 2)
        self.assertTrue(timing["api"]["setup_error"]["matches_standard"])
        self.assertTrue(timing["api"]["subtests_verbose"]["matches_standard"])
        self.assertTrue(timing["api"]["delayed"]["verbosity_1"]["full_parent_wall"])
        self.assertTrue(timing["api"]["delayed"]["verbosity_2"]["full_parent_wall"])
        faulty = evaluator.EXPECTED_OBSERVATIONS["CLM-76-TIMINGS"]["faulty"]["result"]
        self.assertEqual(faulty["zero_exit"]["exit_code"], 0)
        self.assertEqual(faulty["nonzero_exit"]["exit_code"], 7)
        measurement = {
            "good": {
                "exit_code": 0,
                "json_valid": True,
                "reason": "",
                "result": {
                    "repeated": {
                        "exit_code": 0,
                        "planner_calls": 10,
                        "consumer_visits": 100,
                        "internal_repeats": 9,
                        "approval_writes": 0,
                        "tracked_files_unchanged": True,
                    },
                    "shared": {
                        "exit_code": 0,
                        "planner_calls": 1,
                        "consumer_visits": 10,
                        "internal_repeats": 0,
                        "approval_writes": 0,
                        "tracked_files_unchanged": True,
                    },
                    "fixture_git_clean": True,
                    "compare": {
                        "exit_code": 0,
                        "intervention": "repeated_to_shared",
                        "approval_writes": 0,
                        "planner_calls": {
                            "base": 10, "candidate": 1, "reference": 10, "status": "improved",
                        },
                        "consumer_visits": {
                            "base": 100, "candidate": 10, "reference": 100, "status": "improved",
                        },
                        "internal_repeats": {
                            "base": 9, "candidate": 0, "reference": 9, "status": "improved",
                        },
                        "error_count": 0,
                    },
                },
            },
            "faulty": {
                "exit_code": 1,
                "json_valid": True,
                "reason": "tampered persisted summary and unavailable coverage were rejected as blocked",
                "result": {
                    "summary": {
                        "exit_code": 1, "blocked": True, "planner_status": "blocked",
                    },
                    "coverage": {"exit_code": 1, "blocked": True},
                    "rejected": True,
                },
            },
        }
        typing = {
            "good": {
                "exit_code": 0,
                "json_valid": True,
                "reason": "",
                "result": {
                    "cold": {
                        "exit_code": 0,
                        "setup_created": True,
                        "setup_reused": False,
                        "status_passed": True,
                        "targets_passed": True,
                        "fake_checker_marker": True,
                        "commands": ["venv", "pip", "checker"],
                        "pip_requirements": True,
                        "checker_entry": True,
                    },
                    "warm": {
                        "exit_code": 0,
                        "setup_created": False,
                        "setup_reused": True,
                        "status_passed": True,
                        "targets_passed": True,
                        "fake_checker_marker": True,
                        "commands": ["checker"],
                        "pip_requirements": False,
                        "checker_entry": True,
                    },
                    "checker_failure": {
                        "exit_code": 7,
                        "status_failed": True,
                        "status_passed": False,
                        "failed_target_reported": True,
                        "unrun_reported": True,
                        "targets_passed_line": False,
                        "fake_checker_marker": True,
                    },
                },
            },
            "faulty": {
                "exit_code": 2,
                "json_valid": True,
                "reason": "invalid explicit Python 3.12 path was rejected as setup blocked without fallback",
                "result": {
                    "setup_blocked": True,
                    "explicit_rejected": True,
                    "installer_runs": 0,
                    "checker_runs": 0,
                    "fail_closed": True,
                },
            },
        }
        self.assertEqual(evaluator.EXPECTED_OBSERVATIONS["CLM-78-MEASUREMENT"], measurement)
        self.assertEqual(evaluator.EXPECTED_CLAIM_RESULTS["CLM-78-MEASUREMENT"], measurement["good"]["result"])
        self.assertEqual(evaluator.EXPECTED_FAULTY_REASONS["CLM-78-MEASUREMENT"], measurement["faulty"]["reason"])
        self.assertEqual(evaluator.EXPECTED_OBSERVATIONS["CLM-79-TYPING"], typing)
        self.assertEqual(evaluator.EXPECTED_CLAIM_RESULTS["CLM-79-TYPING"], typing["good"]["result"])
        self.assertEqual(evaluator.EXPECTED_FAULTY_REASONS["CLM-79-TYPING"], typing["faulty"]["reason"])

    def test_new_observations_reject_wrong_result_or_reason(self) -> None:
        """TEST-408 / AC-73: Producer validation rejects altered result or faulty reason."""
        for claim_id in NEW_CLAIMS:
            expected = evaluator.EXPECTED_OBSERVATIONS[claim_id]
            evaluator._validate_observations(claim_id, copy.deepcopy(expected))
            wrong_result = copy.deepcopy(expected)
            if claim_id == "CLM-76-TIMINGS":
                wrong_result["good"]["result"]["passing"]["outcome"] = "failed"
            elif claim_id == "CLM-77-IDENTITY":
                wrong_result["good"]["result"]["collisions"]["distinct"]["known"] = []
            elif claim_id == "CLM-78-MEASUREMENT":
                wrong_result["good"]["result"]["shared"]["planner_calls"] = 2
            else:
                wrong_result["good"]["result"]["checker_failure"]["exit_code"] = 0
            with self.assertRaises(SystemExit):
                evaluator._validate_observations(claim_id, wrong_result)
            wrong_reason = copy.deepcopy(expected)
            wrong_reason["faulty"]["reason"] = "self-declared success"
            with self.assertRaises(SystemExit):
                evaluator._validate_observations(claim_id, wrong_reason)
            wrong_exit = copy.deepcopy(expected)
            wrong_exit["faulty"]["exit_code"] = 0
            with self.assertRaises(SystemExit):
                evaluator._validate_observations(claim_id, wrong_exit)

    def test_identity_scenario_good_and_faulty_fixtures(self) -> None:
        """TEST-409 / AC-73: Portable identity fixtures produce frozen good and wrong-owner controls."""
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "identity"
            # The scenario creates its own disposable project; point the fake at that project.
            calls: list[list[str]] = []
            original = evaluator._run_cli

            def run(snapshot: Path, proj: Path, args: list[str]):
                calls.append(args)
                return _fake_identity_runner(proj)(snapshot, proj, args)

            with mock.patch.object(evaluator, "_run_cli", side_effect=run):
                observed = evaluator._scenario_identity(project)
            self.assertEqual(observed, evaluator.EXPECTED_OBSERVATIONS["CLM-77-IDENTITY"])
            self.assertTrue(any(call[:2] == ["identities", "reserve"] for call in calls))
            self.assertTrue(any(call[:2] == ["identities", "check"] for call in calls))
            self.assertEqual(
                observed["faulty"]["reason"],
                "FR-02 is reserved for issue [50], not requested issue 51",
            )
            self.assertTrue(all(
                item["exit_code"] == 0
                for item in observed["good"]["result"]["collisions"].values()
            ))
            self.assertEqual(original, evaluator._run_cli)

    def test_identity_scenario_negative_controls_fail_closed(self) -> None:
        """TEST-410 / AC-73: Ownership, exit-status or stale-base faults fail validation."""
        cases = (
            {"wrong_owner_accepted": True},
            {"crash_wrong": True},
            {"stale_accepted": True},
            {"collision_exit": 1},
            {"wrong_diagnostic": "FR-02 is reserved for issue 50, not requested issue 51"},
        )
        for options in cases:
            with self.subTest(options=options), tempfile.TemporaryDirectory() as tmp:
                project = Path(tmp) / "identity"
                with mock.patch.object(
                    evaluator, "_run_cli",
                    side_effect=lambda snapshot, proj, args, opts=options: _fake_identity_runner(
                        proj, **opts
                    )(snapshot, proj, args),
                ):
                    observed = evaluator._scenario_identity(project)
                self.assertNotEqual(
                    observed, evaluator.EXPECTED_OBSERVATIONS["CLM-77-IDENTITY"]
                )
                with self.assertRaises(SystemExit):
                    evaluator._validate_observations("CLM-77-IDENTITY", observed)

    def test_timing_scenario_good_fixture_durable_observation(self) -> None:
        """TEST-411 / AC-73: Focused timing fixture freezes durable passing/failure facts."""
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(evaluator, "_run_process", side_effect=_fake_timing_runner()),
                mock.patch.object(evaluator, "_run_timing_api", side_effect=_fake_timing_api()),
            ):
                observed = evaluator._scenario_timings(Path(tmp) / "candidate")
            self.assertEqual(observed, evaluator.EXPECTED_OBSERVATIONS["CLM-76-TIMINGS"])
            result = observed["good"]["result"]
            self.assertEqual(result["passing"]["test_id"], "test_case.Cases.test_base")
            self.assertEqual(result["passing"]["status_lines"], 1)
            self.assertTrue(result["passing"]["receipt_preserved"])
            self.assertEqual(result["failure"]["outcome"], "failed")
            self.assertTrue(result["failure"]["later_skip_ignored"])
            self.assertEqual(result["api"]["duplicate_verbose"]["status_lines"], 2)
            self.assertTrue(result["api"]["setup_error"]["matches_standard"])
            self.assertTrue(result["api"]["subtests_verbose"]["matches_standard"])
            self.assertTrue(result["api"]["delayed"]["verbosity_1"]["full_parent_wall"])
            self.assertTrue(result["api"]["delayed"]["verbosity_2"]["full_parent_wall"])
            self.assertEqual(observed["faulty"]["result"]["zero_exit"]["exit_code"], 0)
            self.assertEqual(observed["faulty"]["result"]["nonzero_exit"]["exit_code"], 7)

    def test_timing_scenario_failure_and_unavailable_controls(self) -> None:
        """TEST-412 / AC-73: Timing, exit, duplicate and standard-output faults fail closed."""
        variants = (
            ({"delayed_outcome": "passed"}, None),
            ({"custom_stale": True}, None),
            ({"custom_reason": False}, None),
            ({"custom_zero_exit": 1}, None),
            ({"custom_nonzero_exit": 0}, None),
            ({}, lambda api: api["duplicate_verbose"].__setitem__("status_lines", 3)),
            ({}, lambda api: api["setup_error"].__setitem__("matches_standard", False)),
            ({}, lambda api: api["subtests_verbose"].__setitem__("matches_standard", False)),
            ({}, lambda api: api["delayed"]["verbosity_1"].__setitem__("full_parent_wall", False)),
            ({}, lambda api: api["subtests_verbose"]["outcomes"].__setitem__(
                "test_fail_then_skip_pass", "passed"
            )),
        )
        for options, mutate in variants:
            with self.subTest(options=options, mutate=mutate is not None), tempfile.TemporaryDirectory() as tmp:
                with (
                    mock.patch.object(
                        evaluator, "_run_process",
                        side_effect=_fake_timing_runner(**options),
                    ),
                    mock.patch.object(
                        evaluator, "_run_timing_api",
                        side_effect=_fake_timing_api(mutate=mutate),
                    ),
                ):
                    observed = evaluator._scenario_timings(Path(tmp) / "candidate")
                self.assertNotEqual(
                    observed, evaluator.EXPECTED_OBSERVATIONS["CLM-76-TIMINGS"]
                )
                with self.assertRaises(SystemExit):
                    evaluator._validate_observations("CLM-76-TIMINGS", observed)

    def test_producer_registry_and_candidate_expectation_enforcement(self) -> None:
        """TEST-413 / AC-73: Unknown scenarios fail closed and candidate expectations cannot drift."""
        with self.assertRaises(SystemExit):
            evaluator._internal_scenario("CLM-UNKNOWN", ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            snapshot = Path(tmp) / "snapshot"
            base_claim = {
                "id": "CLM-76-TIMINGS", "title": "Timings", "requirement": "FR-75",
                "case": "AC-76", "target": "python",
                "expected_outcome": {"exit_code": 0, "result": {"unmodified": True}},
                "faulty_control": {
                    "test": "test_test_timings.TimingTests.test_custom_command_writes_unavailable_record",
                    "intended_reason": "custom test command has no per-test timing granularity",
                },
                "observations": [{
                    "id": "OBS-76-TIMINGS", "kind": "control_comparison",
                    "producer": "readiness-runner", "evaluator_path": "tools/readiness_evidence.py",
                }],
            }
            _write_json(snapshot / "metadata/claims.json", {
                "version": 1,
                "producers": {"readiness-runner": {
                    "kind": "runner", "evaluator": "tools/readiness_evidence.py",
                }},
                "claims": [base_claim],
            })
            observations = {"CLM-76-TIMINGS": evaluator.EXPECTED_OBSERVATIONS["CLM-76-TIMINGS"]}
            with self.assertRaisesRegex(SystemExit, "candidate expectation differs"):
                evaluator._build_evidence(snapshot, observations)
            corrected = copy.deepcopy(base_claim)
            corrected["expected_outcome"] = {
                "exit_code": 0,
                "result": evaluator.EXPECTED_CLAIM_RESULTS["CLM-76-TIMINGS"],
            }
            corrected["faulty_control"]["intended_reason"] = "self-declared success"
            _write_json(snapshot / "metadata/claims.json", {
                "version": 1,
                "producers": {"readiness-runner": {
                    "kind": "runner", "evaluator": "tools/readiness_evidence.py",
                }},
                "claims": [corrected],
            })
            with self.assertRaisesRegex(SystemExit, "candidate faulty control differs"):
                evaluator._build_evidence(snapshot, observations)

    def test_protected_producer_change_ready_with_review_required(self) -> None:
        """TEST-414 / AC-73: Producer-only change stays evidence-ready and requires independent review."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "producer"
            (root / "specs").mkdir(parents=True)
            (root / "implementations/python").mkdir(parents=True)
            (root / "tools").mkdir()
            (root / "metadata/dependencies").mkdir(parents=True)
            (root / "specmake.toml").write_text(
                '[project]\nname = "SpecMake"\nschema = 1\nworkspace = "."\n\n'
                '[sources]\nsections = ["specs/*.md"]\n',
                encoding="utf-8",
            )
            (root / "specs/base.md").write_text("# Base\n", encoding="utf-8")
            _write_json(root / "metadata/development.json", {
                "evidence_inputs": [], "requirements": {}, "milestones": [],
            })
            _write_json(root / "metadata/dependencies/trace.json", {})
            (root / "implementations/python/readiness.py").write_text(
                'PROTECTED_VERIFIER_PATHS = ('
                '"implementations/python/readiness.py", "tools/readiness_evidence.py")\n',
                encoding="utf-8",
            )
            (root / "tools/readiness_evidence.py").write_text("# base producer\n", encoding="utf-8")
            _git(root, "init", "-q", "-b", "main")
            _git(root, "config", "user.name", "Test")
            _git(root, "config", "user.email", "test@example.invalid")
            _git(root, "add", ".")
            _git(root, "commit", "-qm", "base")
            base = _git(root, "rev-parse", "HEAD")
            (root / "tools/readiness_evidence.py").write_text("# candidate producer\n", encoding="utf-8")
            _git(root, "add", "tools/readiness_evidence.py")
            tree = _git(root, "write-tree")
            report = readiness.inspect_readiness(
                root, specmake.index, baseline=base, candidate_tree=tree
            )
            self.assertEqual(report["overall"], "ready")
            self.assertEqual(report["blocking_gaps"], [])
            self.assertTrue(report["review_required"]["required"])
            self.assertEqual(
                report["review_required"]["changed_paths"], ["tools/readiness_evidence.py"]
            )
            self.assertTrue(any(
                reason["kind"] == "protected_verifier_change"
                for reason in report["review_required"]["reasons"]
            ))
            self.assertFalse(any(
                "Readiness" in error
                for error in readiness.admission_errors(
                    root, root, repo=root, baseline=base, candidate_tree=tree,
                    index_fn=specmake.index,
                )
            ))

    def test_producer_observation_scope_follows_configured_claims(self) -> None:
        """TEST-415 / AC-73: Producer scenarios do not enroll future claims automatically."""
        config = {
            "producers": {"readiness-runner": {
                "kind": "runner", "evaluator": "tools/readiness_evidence.py",
            }},
            "claims": [{
                "id": "CLM-73-COVERAGE",
                "observations": [{
                    "id": "OBS-73-COVERAGE", "kind": "control_comparison",
                    "producer": "readiness-runner", "evaluator_path": "tools/readiness_evidence.py",
                }],
            }],
        }
        producer, owned, claims = evaluator._owned_producer_and_claims(config)
        self.assertEqual(producer, "readiness-runner")
        self.assertEqual(owned, {"readiness-runner"})
        self.assertEqual([claim["id"] for claim in claims], ["CLM-73-COVERAGE"])
        for future in NEW_CLAIMS:
            self.assertNotIn(future, [claim["id"] for claim in claims])
        with self.assertRaises(SystemExit):
            evaluator._validate_observations("CLM-77-IDENTITY", {})


if __name__ == "__main__":
    unittest.main()
