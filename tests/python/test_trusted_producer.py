"""Independent producer scenario and frozen-baseline controls for FR-72."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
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
    "CLM-80-FEEDBACK",
    "CLM-81-EXEC",
    "CLM-82-SYNC",
    "CLM-83-BENCHMARK",
    "CLM-84-FINGERPRINT",
    "CLM-85-MAPPING",
    "CLM-86-PARALLEL",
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


def _fake_feedback_structure(kind: str) -> dict[str, dict[str, list[str]]]:
    # Native unittest discovery sorts method names within each class.
    alpha_one = ["test_alpha.AlphaOne.test_alpha_one", "test_alpha.AlphaOne.test_alpha_two"]
    if kind == "failing":
        alpha_one = [
            "test_alpha.AlphaOne.test_alpha_one",
            "test_alpha.AlphaOne.test_alpha_skip",
            "test_alpha.AlphaOne.test_alpha_two",
        ]
    modules: dict[str, dict[str, list[str]]] = {
        "test_alpha": {
            "test_alpha.AlphaOne": alpha_one,
            "test_alpha.AlphaTwo": ["test_alpha.AlphaTwo.test_alpha_three"],
        },
    }
    if kind in ("passing", "failing", "fixture_error"):
        modules["test_beta"] = {
            "test_beta.BetaAffected": ["test_beta.BetaAffected.test_beta_affected"],
            "test_beta.BetaRemaining": ["test_beta.BetaRemaining.test_beta_remaining"],
        }
    if kind in ("passing", "failing"):
        modules["test_delta_slow"] = {
            "test_delta_slow.SlowGroup": ["test_delta_slow.SlowGroup.test_delta_slow"],
        }
        modules["test_epsilon_fast"] = {
            "test_epsilon_fast.FastGroup": ["test_epsilon_fast.FastGroup.test_epsilon_fast"],
        }
        if kind == "failing":
            modules["test_zeta_fail"] = {
                "test_zeta_fail.ZetaError": ["test_zeta_fail.ZetaError.test_zeta_error"],
                "test_zeta_fail.ZetaFail": [
                    "test_zeta_fail.ZetaFail.test_zeta_fail",
                    "test_zeta_fail.ZetaFail.test_zeta_pass",
                ],
            }
        else:
            modules["test_zeta_fail"] = {
                "test_zeta_fail.ZetaPass": ["test_zeta_fail.ZetaPass.test_zeta_pass"],
            }
    if kind == "fixture_error":
        modules["test_broken"] = {
            "test_broken.BrokenModule": ["test_broken.BrokenModule.test_broken_module"],
        }
        modules["test_class_broken"] = {
            "test_class_broken.BrokenClass": ["test_class_broken.BrokenClass.test_broken_class"],
        }
    if kind == "load_tests":
        modules["test_custom"] = {"test_custom.CustomCase": ["test_custom.CustomCase.test_custom"]}
    if kind == "custom_suite":
        modules["test_custom_suite"] = {
            "test_custom_suite.CustomCase": ["test_custom_suite.CustomCase.test_custom"],
        }
    if kind == "duplicate_ids":
        modules["test_duplicate"] = {
            "test_duplicate.DuplicateCase": [
                "test_duplicate.DuplicateCase.test_one",
                "test_duplicate.DuplicateCase.test_one",
            ],
        }
    if kind == "zero_tests":
        modules = {}
    if kind == "mutation":
        modules["test_mutate"] = {"test_mutate.MutateCase": ["test_mutate.MutateCase.test_mutate"]}
    return modules


def _fake_feedback_events(modules: dict[str, dict[str, list[str]]], order: list[str],
                          *, skip: set[str] | None = None) -> str:
    skip = skip or set()
    lines: list[str] = []
    for module in order:
        lines.append(f"module_setup:{module}")
        for cls, tests in modules[module].items():
            lines.append(f"class_setup:{cls}")
            for test in tests:
                lines.append(f"test_setup:{test}")
                if test not in skip:
                    lines.append(f"test:{test}")
                lines.append(f"test_teardown:{test}")
            lines.append(f"class_teardown:{cls}")
        lines.append(f"module_teardown:{module}")
    return "\n".join(lines) + ("\n" if lines else "")


def _fake_feedback_plan(modules: dict[str, dict[str, list[str]]],
                        order: list[str]) -> list[dict[str, object]]:
    return [
        {"module": module, "class": cls, "tests": list(tests)}
        for module in order for cls, tests in modules[module].items()
    ]


def _fake_feedback_runner():
    def run(fixture: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        kind = fixture.name
        modules = _fake_feedback_structure(kind)
        ids = sorted(
            test for classes in modules.values() for tests in classes.values() for test in tests
        )
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=fixture, text=True
        ).strip()
        timings_path = fixture / ".build/test-timings.json"
        timings_status = "unavailable"
        if timings_path.is_file():
            try:
                json.loads(timings_path.read_text(encoding="utf-8"))
                timings_status = "used"
            except ValueError:
                timings_status = "ignored"

        def hints(prior: str = "unavailable", affected: str = "unavailable",
                  durations: str = "unavailable", prior_reason: str = "",
                  affected_reason: str = "", durations_reason: str = "") -> dict:
            def item(status: str, source: str, why: str = "") -> dict:
                return {"source": source, "status": status, "reason": why}
            return {
                "prior_failures": item(
                    prior, ".build/test-feedback.json" if prior != "unavailable" else "none",
                    prior_reason if prior == "ignored" else "",
                ),
                "affected": item(
                    affected, "selection" if affected != "unavailable" else "none",
                    affected_reason if affected == "ignored" else "",
                ),
                "durations": item(
                    durations, ".build/test-timings.json" if durations != "unavailable" else "none",
                    durations_reason if durations == "ignored" else "",
                ),
            }

        def failing_order_and_hints() -> tuple[list[str], dict]:
            durations = timings_status
            duration_reason = "malformed timing record" if durations == "ignored" else ""
            if "--change" in args:
                value = args[args.index("--change") + 1]
                if value == "scope.json":
                    affected, affected_reason = "used", ""
                elif value == "unlinked-scope.json":
                    affected, affected_reason = (
                        "ignored", "no accepted test for FR-02; fallback to full discovery",
                    )
                else:
                    affected, affected_reason = "ignored", "unlinked tests may cover this change"
            elif "FR-01" in args:
                affected, affected_reason = "used", ""
            elif "FR-02" in args:
                affected, affected_reason = (
                    "ignored", "no accepted test for FR-02; fallback to full discovery",
                )
            else:
                affected, affected_reason = "unavailable", ""
            hint_record = hints(
                "used", affected, durations,
                affected_reason=affected_reason, durations_reason=duration_reason,
            )
            if affected == "used" and durations == "used":
                order = [
                    "test_zeta_fail", "test_beta", "test_epsilon_fast",
                    "test_delta_slow", "test_alpha",
                ]
            elif durations == "used":
                order = [
                    "test_zeta_fail", "test_epsilon_fast", "test_delta_slow",
                    "test_alpha", "test_beta",
                ]
            else:
                order = [
                    "test_zeta_fail", "test_alpha", "test_beta",
                    "test_delta_slow", "test_epsilon_fast",
                ]
            return order, hint_record

        if kind == "mutation":
            return subprocess.CompletedProcess(
                args, 1, "Inputs changed during verification. Record discarded.\n", ""
            )
        if "--plan" in args:
            if kind == "failing" and "--ordered" in args:
                order, hint_record = failing_order_and_hints()
                fallback = None
            elif kind in ("load_tests", "custom_suite", "duplicate_ids", "zero_tests"):
                order = sorted(modules)
                hint_record = hints()
                fallback = {
                    "load_tests": "module load_tests protocol is not reorderable",
                    "custom_suite": "custom unittest suite class is not reorderable",
                    "duplicate_ids": "duplicate discovered test identifiers",
                    "zero_tests": "no tests discovered for ordering",
                }.get(kind)
            else:
                order = sorted(modules)
                hint_record = hints()
                fallback = None
            _write_json(fixture / ".build/test-feedback-diagnostic.json", {
                "version": 1, "mode": "plan", "revision": revision, "inventory": ids,
                "interpreter": sys.executable, "configuration": "fixture-config",
                "hint_sources": hint_record, "planned_order": _fake_feedback_plan(modules, order),
                "executed": [], "unstarted": ids, "first_failure_seconds": None,
                "fallback_reason": fallback,
            })
            return subprocess.CompletedProcess(args, 0, "", "")
        if "--failfast" in args:
            if kind == "failing":
                order, hint_record = failing_order_and_hints()
            else:
                order, hint_record = sorted(modules), hints()
            planned = _fake_feedback_plan(modules, order)
            first_test = planned[0]["tests"][0] if planned else None
            executed = [first_test] if first_test else []
            unstarted = sorted(test for test in ids if test not in executed)
            _write_json(fixture / ".build/test-feedback-diagnostic.json", {
                "version": 1, "mode": "failfast", "revision": revision, "inventory": ids,
                "interpreter": sys.executable, "configuration": "fixture-config",
                "hint_sources": hint_record, "planned_order": planned,
                "executed": executed, "unstarted": unstarted,
                "first_failure_seconds": 0.01, "fallback_reason": None,
            })
            event_log = fixture / ".build/events.log"
            event_log.parent.mkdir(parents=True, exist_ok=True)
            if first_test and planned:
                event_log.write_text(_fake_feedback_events(
                    {planned[0]["module"]: {planned[0]["class"]: [first_test]}},
                    [planned[0]["module"]],
                ), encoding="utf-8")
            else:
                event_log.write_text("", encoding="utf-8")
            return subprocess.CompletedProcess(args, 1, "FAIL: seeded\n", "")

        mode = "ordered" if "--ordered" in args else "reference"
        fallback: str | None = None
        order = sorted(modules)
        failed: list[str] = []
        errored: list[str] = []
        result = "passed"
        passed = list(ids)
        code = 0
        output = f"Ran {len(ids)} tests\n\nOK\n"
        hint_record = hints()
        skip: set[str] = set()
        if kind == "failing":
            skip = {"test_alpha.AlphaOne.test_alpha_skip"}
            failed = ["test_zeta_fail.ZetaFail.test_zeta_fail"]
            errored = ["test_zeta_fail.ZetaError.test_zeta_error"]
            passed = sorted(
                test for test in ids
                if test not in set(failed) | set(errored) | skip
            )
            result = "incomplete"
            code = 1
            output = f"Ran {len(ids)} tests\n\nFAILED (failures=1, errors=1, skipped=1)\n"
            if mode == "ordered":
                order, hint_record = failing_order_and_hints()
        elif kind in ("load_tests", "custom_suite", "duplicate_ids", "zero_tests", "fixture_error"):
            if kind == "fixture_error":
                passed = [
                    test for test in ids
                    if not test.startswith(("test_broken.", "test_class_broken."))
                ]
                result = "incomplete"
                code = 1
                output = f"Ran {len(ids)} tests\n\nFAILED (errors=2)\n"
            elif kind == "zero_tests":
                passed = []
                output = "Ran 0 tests\n\nOK\n"
            if mode == "ordered":
                fallback = {
                    "load_tests": "module load_tests protocol is not reorderable",
                    "custom_suite": "custom unittest suite class is not reorderable",
                    "duplicate_ids": "duplicate discovered test identifiers",
                    "zero_tests": "no tests discovered for ordering",
                }.get(kind)
        record = {
            "version": 1,
            "mode": mode,
            "revision": revision,
            "inventory": ids,
            "interpreter": sys.executable,
            "configuration": "fixture-config",
            "hint_sources": hint_record,
            "failed": failed,
            "errored": errored,
            "fallback_reason": fallback,
        }
        _write_json(fixture / ".build/test-feedback.json", record)
        (fixture / "metadata/provenance/tests.json").write_text(
            json.dumps({"inputs": {}, "result": result, "passed": sorted(passed)},
                       indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        event_log = fixture / ".build/events.log"
        event_log.parent.mkdir(parents=True, exist_ok=True)
        event_log.write_text(_fake_feedback_events(modules, order, skip=skip), encoding="utf-8")
        return subprocess.CompletedProcess(args, code, output, "")

    return run


def _feedback_candidate(base: Path) -> Path:
    candidate = base / "candidate"
    (candidate / "implementations/python").mkdir(parents=True)
    (candidate / "implementations/python/__init__.py").write_text("", encoding="utf-8")
    (candidate / "tools").mkdir()
    (candidate / "tools/record_checks.py").write_text("", encoding="utf-8")
    (candidate / "ontology").mkdir()
    (candidate / "ontology/semantic-index.json").write_text("{}", encoding="utf-8")
    return candidate


def _fake_focused_feedback():
    def run(fixture: Path) -> subprocess.CompletedProcess[str]:
        _write_json(fixture / ".build/test-timings.json", {
            "version": 1, "scope": "focused", "runner": "python-unittest",
            "tests": [], "modules": [], "unavailable_reason": None,
        })
        return subprocess.CompletedProcess(["python"], 0, "", "")

    return run


def _benchmark_negative_runner(mode: str):
    real = evaluator._run_process

    def run(snapshot: Path, project: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        proc = real(snapshot, project, args)
        source = project / "specmake-data/specifications/group-0008.md"
        text = source.read_text(encoding="utf-8") if source.is_file() else ""
        if mode == "warm_write" and args == ["plan"] and proc.stdout.strip() == "Reports current":
            (project / "specmake-data/specifications/unexpected.md").write_text(
                "## FR-900 Unexpected\n\nUnexpected write.\n", encoding="utf-8"
            )
        elif (
            mode == "branch_change"
            and args == ["graph", "snapshot", "--stats"]
            and "body v2." in text
        ):
            try:
                data = json.loads(proc.stdout)
            except Exception:
                return proc
            if isinstance(data, dict) and isinstance(data.get("nodes"), dict):
                node = data["nodes"].get("FR-109")
                if isinstance(node, dict):
                    node["title"] = "Mutated disjoint branch"
                    proc = subprocess.CompletedProcess(
                        proc.args, proc.returncode, json.dumps(data, sort_keys=True), proc.stderr
                    )
        elif mode == "stale_suppressed" and args == ["plan", "--diff"] and "body v3." in text:
            proc = subprocess.CompletedProcess(proc.args, proc.returncode, "Reports current\n", proc.stderr)
        return proc

    return run


def _benchmark_candidate_root(tmp: Path, runner: str | None = None) -> Path:
    root = tmp / "candidate"
    root.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".build")
    shutil.copytree(ROOT / "implementations", root / "implementations", ignore=ignore)
    shutil.copytree(ROOT / "tools", root / "tools", ignore=ignore)
    shutil.copytree(ROOT / "ontology", root / "ontology", ignore=ignore)
    for name in ("pyproject.toml", "specmake.toml"):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, root / name)
    target = root / "tools/bench_cli.py"
    if runner is None:
        target.unlink(missing_ok=True)
    else:
        target.write_text(runner, encoding="utf-8")
    return root


def _benchmark_runner_payload(oracle: dict) -> dict:
    samples = []
    for pair in (1, 2, 3):
        order = "A/B" if pair % 2 else "B/A"
        revisions = ("baseline", "candidate") if order == "A/B" else ("candidate", "baseline")
        for revision in revisions:
            samples.append({
                "metric": "engine_time_ms", "revision": revision, "pair": pair,
                "order": order, "value": float(pair), "unit": "ms",
            })
    return {
        "version": 1, "producer": "benchmark_cli", "revision": "",
        "instrument_revision": "1", "fixture_digest": "a" * 64,
        "config_digest": "b" * 64, "scenario": "engine_benchmark",
        "size": 100, "variant": "smoke",
        "environment": {"python": "3.12", "os": "linux"},
        "cache_state": "warm", "sample_count": 6, "outcome": "completed",
        "coverage": {"correctness": "available", "metrics": "available"},
        "metrics": {
            "samples": samples, "units": {"engine_time_ms": "ms"},
            "reproduction": ["python3 tools/bench_cli.py run --scenario engine_benchmark --profile smoke --size 100 --json"],
        },
        "correctness": evaluator._benchmark_runner_correctness(oracle),
    }


def _benchmark_runner_script(payload: dict, mode: str = "good") -> str:
    return f"""import json, sys
from pathlib import Path
args = sys.argv[1:]
def opt(name):
    return args[args.index(name) + 1] if name in args else ""
payload = json.loads({json.dumps(json.dumps(payload))})
baseline, candidate = opt("--baseline"), opt("--candidate")
payload["revision"] = candidate
payload["metrics"]["reproduction"] = [
    f"python3 tools/bench_cli.py run --scenario engine_benchmark --profile smoke --size 100 --baseline {{baseline}} --candidate {{candidate}} --json"
]
mode = {mode!r}
if mode == "no_op":
    raise SystemExit(0)
if mode == "false_report":
    payload["correctness"]["initial"]["graph_nodes"] = 99
elif mode == "stale_reuse":
    payload["correctness"]["stale"]["stale_inventory_equals_fresh"] = True
elif mode == "fabricated_counts":
    payload["sample_count"] = 3
    payload["metrics"]["samples"] = payload["metrics"]["samples"][:3]
elif mode == "tracked_write":
    (Path.cwd() / "tracked.txt").write_text("unexpected\\n", encoding="utf-8")
output = Path(opt("--output"))
if mode == "output_mismatch":
    output_payload = json.loads(json.dumps(payload))
    output_payload["producer"] = "wrong"
    output.write_text(json.dumps(output_payload, sort_keys=True) + "\\n", encoding="utf-8")
else:
    output.write_text(json.dumps(payload, sort_keys=True) + "\\n", encoding="utf-8")
print(json.dumps(payload, sort_keys=True))
"""


def _fake_fingerprint_driver(*, broken: bool = False):
    expected = evaluator.EXPECTED_OBSERVATIONS["CLM-84-FINGERPRINT"]
    good, faulty = expected["good"]["result"], expected["faulty"]["result"]

    def run(_root: Path, _base: Path, mode: str, _fixture: Path, *args: str) -> dict:
        if mode == "workload":
            repeated = args[0] == "10"
            value = copy.deepcopy(good["repeated" if repeated else "single"])
            value["digest"] = "a" * 64
            if not repeated:
                value.pop("all_digests_equal", None)
            if broken and repeated:
                value["calls"] = 9
            return value
        if mode == "changed":
            return copy.deepcopy(good["changed_input"])
        if mode == "failed_retry":
            return copy.deepcopy(good["failed_retry"])
        if mode == "redaction":
            return copy.deepcopy(good["redaction"])
        value = copy.deepcopy(faulty[mode])
        if broken and mode == "disabled":
            value["calls"] = 0
        return value

    return run


def _fake_fingerprint_command(*, broken: bool = False):
    real = evaluator.EXPECTED_OBSERVATIONS["CLM-84-FINGERPRINT"]["good"]["result"]["real_commands"]

    def run(_root: Path, _fixture: Path, _stage: str, _args: list[str], session: str) -> dict:
        value = copy.deepcopy(real[session])
        if broken and session == "next":
            value["calls"] = 1
        return value

    return run


_TYPE_FIXTURE_CASES = {
    "base.json": "current",
    "ambiguous.json": "ambiguity",
    "pin1.json": "pinned_first",
    "pin2.json": "pinned_second",
    "unknown_context.json": "unknown_context",
    "mismatch_context.json": "mismatched_context",
    "stale_basis.json": "stale_basis",
    "unaccepted.json": "unaccepted_standing",
    "version_mismatch.json": "version_mismatch",
    "absent_pin.json": "absent_pin",
    "missing_unit.json": "missing_unit",
    "missing_mapping.json": "missing_mapping",
    "cycle.json": "cyclic_shape",
    "collision.json": "symbol_collision",
    "lossy.json": "lossy_conversion",
    "unsupported_partial.json": "unsupported_conversion",
    "partial_supported.json": "partial_supported",
    "renamed.json": "renamed_domain",
    "cross_namespace.json": "cross_namespace",
    "altered.json": "altered_meaning",
    "reversed_current.json": "current",
    "reversed_ambiguous.json": "ambiguity",
    "unrelated_removed.json": "current",
    "unrelated_removed_ambiguous.json": "ambiguity",
}


def _fake_type_runner(*, broken: bool = False):
    def run(_snapshot: Path, project: Path, args: list[str]) -> tuple[int, dict | None, str]:
        if args[:1] != ["types"]:
            raise AssertionError(f"unexpected type command {args}")
        name = args[1]
        if name.startswith("malformed_"):
            return 2, None, "fake malformed catalog"
        expected = evaluator.EXPECTED_OBSERVATIONS["CLM-85-MAPPING"]["good"]["result"]
        case_key = _TYPE_FIXTURE_CASES[name]
        case = expected[case_key]
        catalog = json.loads((project / name).read_text(encoding="utf-8"))
        use_name = "invoice"
        use = catalog["uses"][use_name]
        modules = json.loads((project / catalog["ontology"]).read_text(encoding="utf-8"))["ontologies"]
        concepts = evaluator._type_concepts(modules)
        provenance = {
            "revisions": dict(sorted(evaluator._type_revisions(modules).items())),
            "catalog": evaluator._type_checksum("type-catalog@1", evaluator._canonical(catalog)),
        }
        digest = evaluator._type_candidates_digest(use_name, use, catalog["bindings"])
        if case["status"] == "gaps":
            role_name = sorted(use["roles"])[0]
            source = use["roles"][role_name]["source"]
            candidates = expected["ambiguity_candidates"] if case_key == "ambiguity" else []
            parsed = {
                "schema": 1, "status": "gaps", "use": use_name, "profile": use["profile"],
                "context": dict(sorted(use["context"].items())), "roles": [], "symbols": {},
                "obligations": [], "excluded": [], "candidate_set_digest": digest,
                "gaps": [{
                    "code": case["codes"][0], "use": use_name, "role": role_name,
                    "source": source, "candidates": candidates, "premises": ["fake"],
                }],
                "provenance": provenance,
            }
            if broken and name == "ambiguous.json":
                parsed.update({
                    "status": "complete", "gaps": [],
                    "roles": [{
                        "role": role_name, "binding": "money@1", "source": source,
                        "symbol": "Amount",
                        "shape": {"kind": "indexed", "unit": "ledger@1/Currency", "scale": 2},
                        "relation": {"kind": "exact"}, "preserves": ["minor-units", "unit"],
                        "residuals": ["balance"], "origin": "policy-2026",
                        "binding_basis": "0" * 64, "source_basis": "0" * 64,
                    }],
                    "symbols": {"Amount": role_name}, "obligations": ["balance"],
                })
                return 0, parsed, ""
            return 1, parsed, ""
        roles = [{
            **role,
            "binding_basis": evaluator._type_binding_basis(
                concepts, modules, role["binding"], catalog["bindings"][role["binding"]]
            ),
            "source_basis": evaluator._type_source_basis(
                concepts, modules, catalog["bindings"][role["binding"]]["source"]
            ),
        } for role in case["roles"]]
        parsed = {
            "schema": 1, "status": "complete", "use": use_name, "profile": use["profile"],
            "context": dict(sorted(use["context"].items())), "roles": roles,
            "symbols": case["symbols"], "obligations": case["obligations"],
            "excluded": case["excluded"], "candidate_set_digest": digest,
            "gaps": [], "provenance": provenance,
        }
        return 0, parsed, ""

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
        """TEST-407 / AC-73: AC-76 through AC-85 scenarios and case digests are independently frozen."""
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
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-80"],
            "33f153e12973099efb4a7e3b7073b16316e9eb0247499bc60ee2a5138ddd6e8a",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-81"],
            "8db25815be8cb7f6262393824c1aed6224cf8bf017cbaae6f79dcbacfbec871e",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-82"],
            "c1e7984a853252d86673cb434e2f454b15a7c0a9d9ffd19addd43255ad4831c1",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-83"],
            "215cbf692989e8b493afbb0f68e06092a75b70989f17184131c1c17d4652e75b",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-84"],
            "ecc541aebe6d31423be2c9e8af542aaf3b3f6b2fa589962f7f070caeb960f81a",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-85"],
            "056caaccec13c1b1fe193970ddc034480b005225a8ebba26204108322b7648a7",
        )
        self.assertEqual(
            evaluator.EXPECTED_CASE_DIGESTS["AC-86"],
            "b8724d1d04ea72a0c3a50614e443f5f94091bd09ea1dd8eb53c9541f69d31556",
        )
        for claim_id, digest in {
            "CLM-83-BENCHMARK": "9c7897caf25199c0fab50e8f0ec0c9ad33ae5a44879f76adb8b4b3f091c7df55",
            "CLM-84-FINGERPRINT": "06e48e53f09e91aace99a6308ec437b1be416b6899db47a26cfdd76657c50ae9",
            "CLM-85-MAPPING": "4e75c8579ea41e178112aa97ae309e74c85ba20e9ed3f43c17a8518d4f63acf7",
            "CLM-86-PARALLEL": "1325146000d88b4d1c388b606fad2f77831b3456d5ed8e11c6afaaecdcd30850",
        }.items():
            self.assertEqual(
                hashlib.sha256(evaluator._canonical(evaluator.EXPECTED_OBSERVATIONS[claim_id]).encode()).hexdigest(),
                digest,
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
        feedback = evaluator.EXPECTED_OBSERVATIONS["CLM-80-FEEDBACK"]
        self.assertEqual(feedback["good"]["result"]["failure"]["failing_group_earlier"], True)
        self.assertEqual(feedback["good"]["result"]["failure"]["affected_before_remaining"], True)
        self.assertTrue(feedback["good"]["result"]["passing"]["plan"]["planned_order_exact"])
        self.assertTrue(feedback["good"]["result"]["failure"]["plan"]["planned_order_exact"])
        self.assertTrue(feedback["good"]["result"]["passing"]["plan"]["plan_matches_execution"])
        self.assertTrue(feedback["good"]["result"]["failure"]["plan"]["plan_matches_execution"])
        self.assertTrue(feedback["good"]["result"]["hints"]["unlinked_selection"]["selection_ignored"])
        self.assertTrue(feedback["good"]["result"]["failfast"]["executed_exact"])
        self.assertTrue(feedback["good"]["result"]["failfast"]["no_later_test_events"])
        self.assertTrue(feedback["good"]["result"]["failfast"]["plan_matches_execution"])
        self.assertTrue(feedback["good"]["result"]["plan_fallback"]["planned_order_exact"])
        self.assertEqual(feedback["good"]["result"]["history"]["feedback_survives_focused"], True)
        self.assertEqual(feedback["good"]["result"]["failfast"]["receipt_unchanged"], True)
        self.assertEqual(feedback["good"]["result"]["fallback"]["load_tests"]["fallback_reported"], True)
        self.assertEqual(feedback["faulty"]["reason"], "input mutation during prioritized run discarded receipt")
        remote_exec = evaluator.EXPECTED_CLAIM_RESULTS["CLM-81-EXEC"]
        self.assertTrue(remote_exec["passing"]["sha_exact"])
        self.assertTrue(remote_exec["passing"]["tree_exact"])
        self.assertTrue(remote_exec["passing"]["note_verified"])
        self.assertEqual(remote_exec["passing"]["phases"], ["pending", "completed"])
        self.assertTrue(remote_exec["passing"]["fingerprint_matched"])
        self.assertTrue(remote_exec["passing"]["origin_note_present"])
        self.assertTrue(remote_exec["replay"]["note_unchanged"])
        self.assertFalse(remote_exec["show_b"]["latest_present"])
        self.assertEqual(remote_exec["failing"]["outcome"], "failed")
        self.assertFalse(remote_exec["failing"]["certified"])
        self.assertEqual(remote_exec["skipped"]["outcome"], "incomplete")
        self.assertEqual(remote_exec["timeout"]["outcome"], "incomplete")
        self.assertEqual(remote_exec["drift"]["outcome"], "incomplete")
        self.assertFalse(remote_exec["tamper"]["independent_verify"])
        self.assertEqual(remote_exec["tamper"]["signature_status"], "untrusted")
        self.assertTrue(remote_exec["conflict"]["rejected"])
        self.assertEqual(remote_exec["latest_failed"]["latest_outcome"], "failed")
        self.assertFalse(remote_exec["latest_failed"]["latest_certified"])
        remote_sync = evaluator.EXPECTED_CLAIM_RESULTS["CLM-82-SYNC"]
        missing = remote_sync["missing_sha"]
        self.assertEqual(missing["first"]["state"], "deferred_missing_sha")
        self.assertTrue(missing["first"]["post_attempted_422"])
        self.assertTrue(missing["first"]["note_preserved"])
        self.assertEqual(missing["after_push"]["state"], "posted")
        self.assertEqual(missing["after_push"]["status"], "success")
        self.assertEqual(missing["repeat"]["state"], "unchanged")
        self.assertEqual(missing["repeat"]["status_count"], 1)
        exact = remote_sync["exact_sha"]
        self.assertEqual(exact["without_note"]["state"], "failed")
        self.assertEqual(exact["without_note"]["status_count"], 0)
        self.assertEqual(exact["with_note"]["state"], "posted")
        self.assertEqual(exact["a_status_count"], 1)
        self.assertEqual(exact["b_status_count"], 1)
        self.assertTrue(exact["only_unit_context"])
        self.assertEqual(remote_sync["latest_failed"]["status"], "failure")
        self.assertFalse(remote_sync["unrelated_422"]["deferred"])
        self.assertEqual(remote_sync["unrelated_422"]["state"], "failed")
        self.assertEqual(remote_sync["auth_403"]["state"], "failed")
        self.assertEqual(remote_sync["rate_429"]["state"], "failed")
        self.assertEqual(remote_sync["server_500"]["state"], "failed")
        self.assertEqual(remote_sync["transport"]["state"], "uncertain")
        self.assertEqual(remote_sync["unsigned_note"]["state"], "failed")
        self.assertEqual(remote_sync["wrong_repository"]["state"], "failed")
        self.assertEqual(remote_sync["wrong_repository"]["new_status_count"], 0)
        self.assertTrue(remote_sync["wrong_repository"]["note_valid"])
        self.assertTrue(remote_sync["wrong_repository"]["distinct_from_transport"])
        self.assertEqual(remote_sync["wrong_tree"]["state"], "failed")
        self.assertEqual(remote_sync["wrong_tree"]["new_status_count"], 0)
        self.assertTrue(remote_sync["wrong_tree"]["note_valid"])
        self.assertEqual(
            evaluator.EXPECTED_FAULTY_REASONS["CLM-81-EXEC"],
            "failing test cannot certify success",
        )
        self.assertEqual(
            evaluator.EXPECTED_FAULTY_REASONS["CLM-82-SYNC"],
            "untrusted note cannot sync success",
        )
        mapping_result = evaluator.EXPECTED_CLAIM_RESULTS["CLM-85-MAPPING"]
        self.assertEqual(mapping_result["ambiguity"]["codes"], ["ambiguous_mapping"])
        self.assertEqual(
            [candidate["scale"] for candidate in mapping_result["ambiguity_candidates"]], [2, 3]
        )
        self.assertEqual(mapping_result["pinned_first"]["roles"][1]["binding"], "money@1")
        self.assertEqual(mapping_result["pinned_second"]["roles"][1]["shape"]["scale"], 3)
        self.assertTrue(mapping_result["reversed"]["current_equal"])
        self.assertTrue(mapping_result["reversed"]["ambiguity_equal"])
        self.assertTrue(mapping_result["unrelated_label_removal"]["selected_equal"])
        self.assertTrue(mapping_result["unrelated_label_removal"]["provenance_catalog_changed"])
        self.assertEqual(mapping_result["malformed"]["scale"]["exit_code"], 2)
        self.assertEqual(mapping_result["malformed"]["duplicate"]["exit_code"], 2)
        self.assertEqual(mapping_result["cyclic_shape"]["codes"], ["cyclic_shape"])
        self.assertEqual(mapping_result["cross_namespace"]["codes"], ["cross_namespace_conversion"])
        self.assertTrue(mapping_result["no_writes"])
        self.assertEqual(evaluator.EXPECTED_CLAIM_RESULTS["CLM-83-BENCHMARK"]["leaf"]["changed_nodes"], ["FR-108"])
        self.assertEqual(evaluator.EXPECTED_CLAIM_RESULTS["CLM-84-FINGERPRINT"]["repeated"]["repeats"], 9)
        self.assertEqual(evaluator.EXPECTED_CLAIM_RESULTS["CLM-84-FINGERPRINT"]["failed_retry"]["retries"], 1)
        parallel = evaluator.EXPECTED_CLAIM_RESULTS["CLM-86-PARALLEL"]
        self.assertEqual(parallel["passing"]["native_inventory"], [
            "test_alpha.AlphaOne.test_one",
            "test_alpha.AlphaOne.test_two",
            "test_alpha.AlphaTwo.test_three",
            "test_beta.BetaOne.test_one",
            "test_beta.BetaTwo.test_two",
            "test_gamma.GammaOne.test_one",
            "test_gamma.GammaTwo.test_two",
        ])
        self.assertEqual(parallel["failing"]["receipt_result"], "incomplete")
        self.assertEqual(parallel["focused"]["selected_ids"], [
            "test_alpha.AlphaOne.test_alpha_one",
            "test_alpha.AlphaTwo.test_alpha_two",
            "test_beta.BetaOne.test_beta_fail",
        ])
        self.assertEqual(sorted(parallel["fallback"]), ["custom_suite", "duplicate_ids", "load_tests"])
        self.assertTrue(parallel["passing"]["jobs2_overlap"])
        self.assertTrue(parallel["passing"]["receipt_fresh_write_jobs2"])
        self.assertTrue(parallel["focused"]["jobs2_overlap"])
        self.assertTrue(parallel["failing"]["fresh_receipt_written"])
        self.assertTrue(parallel["fallback"]["load_tests"]["fresh_receipt_written"])
        faulty_result = evaluator.EXPECTED_OBSERVATIONS["CLM-86-PARALLEL"]["faulty"]["result"]
        self.assertTrue(faulty_result["receipt_skip_control"]["skipped_receipt_write_rejected"])
        self.assertTrue(faulty_result["dead_setup_overlap_control"]["stale_setup_not_overlap"])
        self.assertTrue(faulty_result["serial_worker_control"]["serial_not_overlap"])
        self.assertTrue(faulty_result["over_budget_control"]["over_budget_detected"])
        self.assertTrue(faulty_result["timeout_group_reap_control"]["group_cleanup_complete"])
        self.assertTrue(faulty_result["liveness_unavailable_control"]["explicitly_unavailable"])
        self.assertTrue(faulty_result["liveness_unavailable_control"]["overlap_rejected"])
        self.assertTrue(faulty_result["liveness_unavailable_control"]["no_leak_rejected"])
        self.assertEqual(
            evaluator.EXPECTED_FAULTY_REASONS["CLM-86-PARALLEL"],
            "worker exit without result kept prior receipt unchanged and was refused as complete",
        )

        with self.subTest(case='CLM-83-BENCHMARK actual CLI observations'):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                oracle = evaluator._benchmark_fixture(ROOT, base / "oracle")
                candidate = _benchmark_candidate_root(
                    base, _benchmark_runner_script(_benchmark_runner_payload(oracle))
                )
                observed = evaluator._scenario_benchmark(candidate)
            self.assertEqual(observed, evaluator.EXPECTED_OBSERVATIONS["CLM-83-BENCHMARK"])
            result = observed["good"]["result"]
            self.assertEqual((result["initial"]["graph_nodes"], result["initial"]["graph_edges"]), (100, 98))
            self.assertEqual(result["warm"]["tracked_writes"], [])
            self.assertEqual(result["warm"]["plan_output"], "Reports current")
            self.assertEqual(result["leaf"]["changed_nodes"], ["FR-108"])
            self.assertEqual(result["leaf"]["changed_edges"], [])
            self.assertTrue(result["leaf"]["branch_unchanged"])
            self.assertEqual(result["leaf"]["impact_paths"], [
                "AC-108", "ADR-108", "ARCH-108", "DOC-108", "EX-108",
                "FM-108", "FR-108", "NFR-108", "RULE-108", "UC-108",
            ])
            self.assertTrue(result["rebuild"]["matches_incremental"])
            self.assertFalse(observed["faulty"]["result"]["stale_inventory_equals_fresh"])
            self.assertFalse(observed["faulty"]["result"]["stale_reports_equals_fresh"])
            self.assertEqual(
                observed["faulty"]["reason"],
                "stale report output reuse failed clean rebuild equivalence",
            )
            runner = result["runner"]
            self.assertTrue(runner["present"] and runner["identity_ok"])
            self.assertTrue(runner["correctness_matches"] and runner["stale_reuse_rejected"])
            self.assertTrue(runner["paired_order_ok"] and runner["no_tracked_writes"])

        with self.subTest(case='CLM-84-FINGERPRINT good and faulty fixtures'):
            with (
                mock.patch.object(evaluator, "_fingerprint_driver", side_effect=_fake_fingerprint_driver()),
                mock.patch.object(evaluator, "_run_fingerprint_command", side_effect=_fake_fingerprint_command()),
            ):
                observed = evaluator._scenario_fingerprint(ROOT)
            self.assertEqual(observed, evaluator.EXPECTED_OBSERVATIONS["CLM-84-FINGERPRINT"])
            result = observed["good"]["result"]
            self.assertEqual((result["repeated"]["calls"], result["repeated"]["repeats"]), (10, 9))
            self.assertEqual(result["real_commands"]["next"]["command_outcome"], "pending")
            self.assertEqual(result["failed_retry"]["retries"], 1)
            self.assertTrue(result["redaction"]["event_keys_exact"])
            self.assertIsNone(observed["faulty"]["result"]["disabled"]["calls"])
            with (
                mock.patch.object(evaluator, "_fingerprint_driver", side_effect=_fake_fingerprint_driver(broken=True)),
                mock.patch.object(evaluator, "_run_fingerprint_command", side_effect=_fake_fingerprint_command()),
            ):
                broken = evaluator._scenario_fingerprint(ROOT)
            self.assertNotEqual(broken, evaluator.EXPECTED_OBSERVATIONS["CLM-84-FINGERPRINT"])
            with self.assertRaises(SystemExit):
                evaluator._validate_observations("CLM-84-FINGERPRINT", broken)

        with self.subTest(case='CLM-85-MAPPING good and faulty fixtures'):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                evaluator, "_run_cli", side_effect=_fake_type_runner()
            ):
                mapping = evaluator._scenario_type_mapping(Path(tmp) / "candidate")
            self.assertEqual(mapping, evaluator.EXPECTED_OBSERVATIONS["CLM-85-MAPPING"])
            result = mapping["good"]["result"]
            self.assertEqual(result["ambiguity"]["codes"], ["ambiguous_mapping"])
            self.assertEqual(result["pinned_second"]["roles"][1]["shape"]["scale"], 3)
            self.assertTrue(result["reversed"]["current_equal"])
            self.assertTrue(result["no_writes"])
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                evaluator, "_run_cli", side_effect=_fake_type_runner(broken=True)
            ):
                broken = evaluator._scenario_type_mapping(Path(tmp) / "candidate")
            self.assertNotEqual(broken, evaluator.EXPECTED_OBSERVATIONS["CLM-85-MAPPING"])
            with self.assertRaises(SystemExit):
                evaluator._validate_observations("CLM-85-MAPPING", broken)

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
            elif claim_id == "CLM-79-TYPING":
                wrong_result["good"]["result"]["checker_failure"]["exit_code"] = 0
            elif claim_id == "CLM-80-FEEDBACK":
                wrong_result["good"]["result"]["failure"]["failing_group_earlier"] = False
            elif claim_id == "CLM-81-EXEC":
                wrong_result["good"]["result"]["passing"]["note_verified"] = False
            elif claim_id == "CLM-82-SYNC":
                wrong_result["good"]["result"]["missing_sha"]["first"]["post_attempted_422"] = False
            elif claim_id == "CLM-83-BENCHMARK":
                wrong_result["good"]["result"]["leaf"]["changed_nodes"] = ["FR-108", "FR-109"]
            elif claim_id == "CLM-84-FINGERPRINT":
                wrong_result["good"]["result"]["repeated"]["calls"] = 9
            elif claim_id == "CLM-86-PARALLEL":
                wrong_result["good"]["result"]["passing"]["jobs2_overlap"] = False
            else:
                wrong_result["good"]["result"]["ambiguity"]["codes"] = []
            with self.assertRaises(SystemExit):
                evaluator._validate_observations(claim_id, wrong_result)
            wrong_reason = copy.deepcopy(expected)
            wrong_reason["faulty"]["reason"] = "self-declared success"
            with self.assertRaises(SystemExit):
                evaluator._validate_observations(claim_id, wrong_reason)
            wrong_exit = copy.deepcopy(expected)
            wrong_exit["faulty"]["exit_code"] = (
                1 if claim_id in ("CLM-83-BENCHMARK", "CLM-84-FINGERPRINT") else 0
            )
            with self.assertRaises(SystemExit):
                evaluator._validate_observations(claim_id, wrong_exit)

        with self.subTest(case='CLM-83-BENCHMARK negative controls'):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                oracle = evaluator._benchmark_fixture(ROOT, base / "oracle")
                candidate = _benchmark_candidate_root(
                    base, _benchmark_runner_script(_benchmark_runner_payload(oracle))
                )
                for mode in ("warm_write", "branch_change", "stale_suppressed"):
                    with self.subTest(mode=mode), mock.patch.object(
                        evaluator, "_run_process", side_effect=_benchmark_negative_runner(mode)
                    ):
                        observed = evaluator._scenario_benchmark(candidate)
                    self.assertNotEqual(observed, evaluator.EXPECTED_OBSERVATIONS["CLM-83-BENCHMARK"])
                    with self.assertRaises(SystemExit):
                        evaluator._validate_observations("CLM-83-BENCHMARK", observed)

        with self.subTest(case='CLM-83-BENCHMARK runner controls'):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                oracle = evaluator._benchmark_fixture(ROOT, base / "oracle")
                payload = _benchmark_runner_payload(oracle)
                cases = {
                    "missing": None,
                    "no_op": "no_op",
                    "false_report": "false_report",
                    "stale_reuse": "stale_reuse",
                    "fabricated_counts": "fabricated_counts",
                    "output_mismatch": "output_mismatch",
                    "tracked_write": "tracked_write",
                }
                for index, (name, mode) in enumerate(cases.items()):
                    runner = None if mode is None else _benchmark_runner_script(payload, mode)
                    candidate = _benchmark_candidate_root(base / f"case-{index}", runner)
                    with self.subTest(name=name):
                        observed = evaluator._scenario_benchmark(candidate)
                        self.assertNotEqual(observed, evaluator.EXPECTED_OBSERVATIONS["CLM-83-BENCHMARK"])
                        self.assertEqual(observed["good"]["exit_code"], 1)
                        self.assertEqual(observed["good"]["reason"], "benchmark runner observation mismatch")
                        with self.assertRaises(SystemExit):
                            evaluator._validate_observations("CLM-83-BENCHMARK", observed)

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
        with tempfile.TemporaryDirectory() as tmp:
            candidate = _feedback_candidate(Path(tmp))
            with (
                mock.patch.object(evaluator, "_run_recorder", side_effect=_fake_feedback_runner()),
                mock.patch.object(
                    evaluator, "_run_focused_feedback", side_effect=_fake_focused_feedback()
                ),
            ):
                feedback = evaluator._scenario_feedback(candidate)
            self.assertEqual(feedback, evaluator.EXPECTED_OBSERVATIONS["CLM-80-FEEDBACK"])
        with tempfile.TemporaryDirectory() as tmp:
            candidate = _feedback_candidate(Path(tmp))
            good_runner = _fake_feedback_runner()

            def mutate_plan(fixture: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
                proc = good_runner(fixture, args)
                if "--plan" in args:
                    (fixture / "metadata/provenance/tests.json").write_text(
                        '{"result":"mutated"}', encoding="utf-8"
                    )
                return proc

            with (
                mock.patch.object(evaluator, "_run_recorder", side_effect=mutate_plan),
                mock.patch.object(
                    evaluator, "_run_focused_feedback", side_effect=_fake_focused_feedback()
                ),
            ):
                broken = evaluator._scenario_feedback(candidate)
            self.assertNotEqual(broken, evaluator.EXPECTED_OBSERVATIONS["CLM-80-FEEDBACK"])
            with self.assertRaises(SystemExit):
                evaluator._validate_observations("CLM-80-FEEDBACK", broken)
        with tempfile.TemporaryDirectory() as tmp:
            candidate = _feedback_candidate(Path(tmp))
            good_runner = _fake_feedback_runner()

            def declaration_order_plan(
                fixture: Path, args: list[str]
            ) -> subprocess.CompletedProcess[str]:
                proc = good_runner(fixture, args)
                if fixture.name == "failing" and "--plan" in args:
                    path = fixture / ".build/test-feedback-diagnostic.json"
                    record = json.loads(path.read_text(encoding="utf-8"))
                    for group in record.get("planned_order", []):
                        if group.get("class") == "test_alpha.AlphaOne":
                            group["tests"] = [
                                "test_alpha.AlphaOne.test_alpha_one",
                                "test_alpha.AlphaOne.test_alpha_two",
                                "test_alpha.AlphaOne.test_alpha_skip",
                            ]
                        elif group.get("class") == "test_zeta_fail.ZetaFail":
                            group["tests"] = [
                                "test_zeta_fail.ZetaFail.test_zeta_pass",
                                "test_zeta_fail.ZetaFail.test_zeta_fail",
                            ]
                    _write_json(path, record)
                return proc

            with (
                mock.patch.object(evaluator, "_run_recorder", side_effect=declaration_order_plan),
                mock.patch.object(
                    evaluator, "_run_focused_feedback", side_effect=_fake_focused_feedback()
                ),
            ):
                wrong_order = evaluator._scenario_feedback(candidate)
            self.assertNotEqual(wrong_order, evaluator.EXPECTED_OBSERVATIONS["CLM-80-FEEDBACK"])
            self.assertEqual(wrong_order["good"]["exit_code"], 1)
            self.assertEqual(wrong_order["good"]["reason"], "early feedback observation mismatch")
            self.assertFalse(
                wrong_order["good"]["result"]["failure"]["plan"]["planned_order_exact"]
            )
            self.assertFalse(
                wrong_order["good"]["result"]["failure"]["plan"]["plan_matches_execution"]
            )
            with self.assertRaises(SystemExit):
                evaluator._validate_observations("CLM-80-FEEDBACK", wrong_order)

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
