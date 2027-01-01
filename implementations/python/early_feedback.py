"""FR-79. Bounded serial early-feedback ordering for complete Python verification."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Iterable, Sequence
import unittest

if __package__:
    from . import focused, project, relevance, specmake, test_timings
else:
    import focused
    import project
    import relevance
    import specmake
    import test_timings


SIGNAL_RANK = {"prior_failure": 0, "affected": 1, "remaining": 2}
HISTORY_NAME = "test-feedback.json"
DIAGNOSTIC_NAME = "test-feedback-diagnostic.json"
TIMINGS_NAME = "test-timings.json"


@dataclass(frozen=True)
class Group:
    module: str
    class_name: str
    cases: tuple[unittest.TestCase, ...]
    ids: tuple[str, ...]


@dataclass(frozen=True)
class Plan:
    inventory: list[str]
    planned_order: list[dict[str, object]]
    ordered_groups: list[Group] | None
    fallback_reason: str | None
    hint_sources: dict[str, dict[str, str]]
    reference_fallback: bool
    revision: str
    interpreter: str
    configuration: str


class FeedbackResult(test_timings.TimedTextTestResult):
    """Timed result that also keeps executed, passing and failure identifiers."""

    def __init__(self, stream: Any, descriptions: bool, verbosity: int, **kwargs: Any) -> None:
        super().__init__(stream, descriptions, verbosity, **kwargs)
        self.passed: list[str] = []
        self.executed: list[str] = []
        self.failed_ids: list[str] = []
        self.errored_ids: list[str] = []
        self.first_failure_seconds: float | None = None
        self._run_started = time.perf_counter()

    @staticmethod
    def _test_id(test: unittest.TestCase) -> str:
        parent = getattr(test, "test_case", None)
        if isinstance(parent, unittest.TestCase):
            return parent.id()
        return test.id()

    def startTestRun(self) -> None:
        self._run_started = time.perf_counter()
        super().startTestRun()

    def _first_failure(self) -> None:
        if self.first_failure_seconds is None:
            self.first_failure_seconds = max(0.0, time.perf_counter() - self._run_started)

    def startTest(self, test: unittest.TestCase) -> None:
        self.executed.append(self._test_id(test))
        super().startTest(test)

    def addSuccess(self, test: unittest.TestCase) -> None:
        self.passed.append(self._test_id(test))
        super().addSuccess(test)

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        self.errored_ids.append(self._test_id(test))
        self._first_failure()
        super().addError(test, err)

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        self.failed_ids.append(self._test_id(test))
        self._first_failure()
        super().addFailure(test, err)

    def addSubTest(self, test: unittest.TestCase, subtest: unittest.TestCase, err: Any) -> None:
        if err is not None:
            outcome = "failed" if issubclass(err[0], subtest.failureException) else "errored"
            target = self.failed_ids if outcome == "failed" else self.errored_ids
            target.append(self._test_id(test))
            self._first_failure()
        super().addSubTest(test, subtest, err)


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
            prefix="." + path.name + ".", suffix=".tmp",
        ) as handle:
            temp_name = handle.name
            handle.write(text)
            handle.flush()
        os.replace(temp_name, path)
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass


def revision(root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError:
        return "unknown"
    value = proc.stdout.strip()
    return value if proc.returncode == 0 and value else "unknown"


def configuration(root: Path) -> str:
    try:
        data, _ = project.config(root)
        return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    except (OSError, ValueError, KeyError):
        path = root / "specmake.toml"
        if path.is_file():
            return "specmake.toml:" + hashlib.sha256(path.read_bytes()).hexdigest()
        return "configuration:unavailable"


def _walk_cases(item: object) -> Iterable[unittest.TestCase]:
    if isinstance(item, unittest.TestCase):
        yield item
        return
    if isinstance(item, unittest.TestSuite) or hasattr(item, "__iter__"):
        try:
            children = list(item)
        except TypeError:
            return
        for child in children:
            yield from _walk_cases(child)


def _reference_groups(suite: unittest.TestSuite) -> list[Group]:
    groups: list[Group] = []
    cases: list[unittest.TestCase] = []
    ids: list[str] = []
    key: tuple[str, str] | None = None
    for test in _walk_cases(suite):
        test_id = test.id()
        module = test.__class__.__module__
        class_name = test_id.rsplit(".", 1)[0]
        current = (module, class_name)
        if key is not None and current != key:
            groups.append(Group(key[0], key[1], tuple(cases), tuple(ids)))
            cases, ids = [], []
        key = current
        cases.append(test)
        ids.append(test_id)
    if key is not None:
        groups.append(Group(key[0], key[1], tuple(cases), tuple(ids)))
    return groups


def _load_tests_modules(tests_dir: Path) -> list[str]:
    root = tests_dir.resolve()
    found: list[str] = []
    for name, module in sorted(sys.modules.items()):
        path = getattr(module, "__file__", None)
        if not isinstance(path, str):
            continue
        try:
            file = Path(path).resolve()
            file.relative_to(root)
        except (OSError, ValueError):
            continue
        if file.suffix != ".py":
            continue
        if callable(getattr(module, "load_tests", None)):
            found.append(name)
    return found


def _standard_groups(suite: unittest.TestSuite, tests_dir: Path) -> tuple[list[Group] | None, str | None]:
    if type(suite) is not unittest.TestSuite:
        return None, "custom unittest suite class is not reorderable"
    if _load_tests_modules(tests_dir):
        return None, "module load_tests protocol is not reorderable"
    modules: list[Group] = []
    all_ids: list[str] = []
    try:
        module_suites = list(suite)
    except TypeError:
        return None, "unrecognized unittest suite structure"
    for module_suite in module_suites:
        if type(module_suite) is not unittest.TestSuite:
            return None, "custom unittest suite class is not reorderable"
        try:
            class_suites = list(module_suite)
        except TypeError:
            return None, "unrecognized unittest suite structure"
        if not class_suites:
            return None, "unrecognized empty unittest module suite"
        suite_modules: set[str] = set()
        for class_suite in class_suites:
            if type(class_suite) is not unittest.TestSuite:
                return None, "custom unittest suite class is not reorderable"
            try:
                tests = list(class_suite)
            except TypeError:
                return None, "unrecognized unittest suite structure"
            if not tests:
                return None, "unrecognized empty unittest suite structure"
            module_name: str | None = None
            class_name: str | None = None
            cases: list[unittest.TestCase] = []
            ids: list[str] = []
            for test in tests:
                if isinstance(test, unittest.TestSuite) or not isinstance(test, unittest.TestCase):
                    return None, "unrecognized unittest suite structure"
                test_id = test.id()
                test_class = test_id.rsplit(".", 1)[0]
                test_module = test.__class__.__module__
                if module_name is None:
                    module_name = test_module
                elif module_name != test_module:
                    return None, "unrecognized mixed module unittest suite"
                if class_name is None:
                    class_name = test_class
                elif class_name != test_class:
                    return None, "unrecognized mixed class unittest suite"
                cases.append(test)
                ids.append(test_id)
                all_ids.append(test_id)
            assert module_name is not None and class_name is not None
            suite_modules.add(module_name)
            if len(suite_modules) > 1:
                return None, "unrecognized mixed module unittest suite"
            modules.append(Group(module_name, class_name, tuple(cases), tuple(ids)))
    if not all_ids:
        return None, "no tests discovered for ordering"
    if len(all_ids) != len(set(all_ids)):
        return None, "duplicate discovered test identifiers"
    return modules, None


def _hint(status: str, source: str, reason: str = "") -> dict[str, str]:
    return {"source": source or "none", "status": status, "reason": reason}


def _valid_hint_sources(value: object) -> bool:
    if not isinstance(value, dict) or set(value) != {"prior_failures", "affected", "durations"}:
        return False
    for item in value.values():
        if not isinstance(item, dict) or set(item) != {"source", "status", "reason"}:
            return False
        if not isinstance(item["source"], str) or not item["source"]:
            return False
        if item["status"] not in ("used", "unavailable", "ignored"):
            return False
        if not isinstance(item["reason"], str):
            return False
    return True


def _load_prior_failures(
    root: Path,
    inventory: list[str],
    rev: str,
    interpreter: str,
    current_configuration: str,
) -> tuple[dict[str, str], set[str]]:
    path = root / ".build" / HISTORY_NAME
    source = ".build/" + HISTORY_NAME
    if not path.is_file():
        return _hint("unavailable", source, "no prior feedback observation"), set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _hint("ignored", source, "malformed feedback observation"), set()
    required = {
        "version", "mode", "revision", "inventory", "interpreter",
        "configuration", "hint_sources", "failed", "errored", "fallback_reason",
    }
    if (
        not isinstance(data, dict)
        or set(data) != required
        or type(data.get("version")) is not int or data.get("version") != 1
        or data.get("mode") not in ("reference", "ordered")
        or not isinstance(data.get("revision"), str) or not data["revision"]
        or not isinstance(data.get("inventory"), list)
        or not all(isinstance(v, str) for v in data["inventory"])
        or data["inventory"] != sorted(data["inventory"])
        or not isinstance(data.get("interpreter"), str) or not data["interpreter"]
        or not isinstance(data.get("configuration"), str) or not data["configuration"]
        or not _valid_hint_sources(data.get("hint_sources"))
        or not isinstance(data.get("failed"), list)
        or not isinstance(data.get("errored"), list)
        or not all(isinstance(v, str) for v in data["failed"] + data["errored"])
        or data["failed"] != sorted(data["failed"])
        or data["errored"] != sorted(data["errored"])
        or len(data["failed"]) != len(set(data["failed"]))
        or len(data["errored"]) != len(set(data["errored"]))
        or not (data.get("fallback_reason") is None or isinstance(data.get("fallback_reason"), str))
    ):
        return _hint("ignored", source, "malformed feedback observation"), set()
    if data["revision"] != rev:
        return _hint("ignored", source, "stale feedback observation revision"), set()
    if data["inventory"] != inventory:
        return _hint("ignored", source, "stale feedback observation inventory"), set()
    if data["interpreter"] != interpreter:
        return _hint("ignored", source, "stale feedback observation interpreter"), set()
    if data["configuration"] != current_configuration:
        return _hint("ignored", source, "stale feedback observation configuration"), set()
    raw = list(data["failed"]) + list(data["errored"])
    duplicates = len(raw) != len(set(raw))
    inventory_set = set(inventory)
    unknown = sorted(set(raw) - inventory_set)
    known = set(raw) & inventory_set
    notes = []
    if duplicates:
        notes.append("duplicate prior failure identifiers ignored")
    if unknown:
        notes.append(f"unknown prior failure identifiers ignored: {', '.join(unknown[:5])}")
    if not known:
        reason = "; ".join(notes) if notes else "no prior failure identifiers"
        return _hint("ignored", source, reason), set()
    return _hint("used", source, "; ".join(notes)), known

def _load_durations(root: Path, inventory: set[str]) -> tuple[dict[str, str], dict[str, float], bool]:
    path = root / ".build" / TIMINGS_NAME
    source = ".build/" + TIMINGS_NAME
    if not path.is_file():
        return _hint("unavailable", source, "no timing record"), {}, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _hint("ignored", source, "malformed timing record"), {}, True
    if (
        not isinstance(data, dict)
        or type(data.get("version")) is not int or data.get("version") != 1
        or not isinstance(data.get("tests"), list)
        or not isinstance(data.get("modules"), list)
        or not isinstance(data.get("scope"), str)
    ):
        return _hint("ignored", source, "malformed timing record"), {}, True
    if data["scope"] == "full":
        return _hint("unavailable", source, "full-suite timing record is not a focused hint"), {}, False
    if data["scope"] != "focused":
        return _hint("ignored", source, "malformed timing record"), {}, True
    unavailable = data.get("unavailable_reason")
    if unavailable is not None and (not isinstance(unavailable, str) or not unavailable.strip()):
        return _hint("ignored", source, "malformed timing record"), {}, True
    if unavailable and not data["tests"]:
        return _hint("unavailable", source, unavailable), {}, False
    durations: dict[str, float] = {}
    seen: set[str] = set()
    duplicate = False
    invalid = False
    unknown: list[str] = []
    for item in data["tests"]:
        if not isinstance(item, dict):
            invalid = True
            break
        test_id = item.get("id")
        module = item.get("module")
        outcome = item.get("outcome")
        wall = item.get("wall_seconds")
        if (
            not isinstance(test_id, str) or not test_id
            or not isinstance(module, str) or not module
            or not isinstance(outcome, str) or not outcome
            or isinstance(wall, bool) or not isinstance(wall, (int, float))
            or not math.isfinite(wall) or wall < 0
        ):
            invalid = True
            break
        for key in ("self_cpu_seconds", "child_cpu_seconds"):
            value = item.get(key)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0
            ):
                invalid = True
                break
        if invalid:
            break
        if test_id in seen:
            duplicate = True
            continue
        seen.add(test_id)
        if test_id not in inventory:
            unknown.append(test_id)
            continue
        durations[test_id] = float(wall)
    if invalid:
        return _hint("ignored", source, "malformed timing record"), {}, True
    if duplicate:
        return _hint("ignored", source, "duplicate test timing identifiers"), {}, True
    if not durations:
        reason = "no known test timing records" if unknown else "no timing records"
        return _hint("ignored", source, reason), {}, True
    reason = f"ignored unknown test timing identifiers: {', '.join(sorted(unknown)[:5])}" if unknown else ""
    return _hint("used", source, reason), durations, False


def _selection_args(args: Any) -> tuple[list[str], str | None]:
    subjects = list(getattr(args, "subjects", []) or [])
    change = getattr(args, "change", None)
    return subjects, change


def _load_selection(
    root: Path, args: Any, inventory: set[str]
) -> tuple[dict[str, str], set[str], str | None]:
    subjects, change = _selection_args(args)
    source = f"change:{change}" if change else (f"subjects:{','.join(subjects)}" if subjects else "selection")
    if not change and not subjects:
        return _hint("unavailable", "selection", "no FR-31 selection supplied"), set(), None
    try:
        graph, texts = relevance.snapshot(root, specmake.index)
        if change:
            brief = relevance.brief(root, change, graph, texts)
            requested = {
                key for key, item in brief.get("entries", {}).items()
                if isinstance(item, dict) and item.get("status") != "prerequisite"
            }
            selected = focused.select_brief(root, graph, brief)
        else:
            requested = set(subjects)
            selected = focused.selection(root, graph, texts, args)
    except Exception as exc:  # selection is a hint only; never fail the run
        reason = f"selection unavailable: {exc}"
        return _hint("ignored", source, reason), set(), f"selection fallback: {reason}"
    matches = selected.get("matches", {})
    reasons = [str(item) for item in selected.get("reasons", [])]
    if not isinstance(matches, dict) or not matches:
        reason = "; ".join(reasons) if reasons else "no linked matches"
        return _hint("ignored", source, reason), set(), f"selection fallback: {reason}"
    known = {
        name for name, targets in matches.items()
        if name in inventory and isinstance(targets, list) and set(targets) & requested
    }
    if not known:
        reason = "; ".join(reasons) if reasons else "no linked tests for requested subjects"
        return _hint("ignored", source, reason), set(), f"selection fallback: {reason}"
    warning = "; ".join(reasons)
    return _hint("used", source, warning), known, None


def _group_key(
    ids: Sequence[str],
    discovery: dict[str, int],
    prior: set[str],
    affected: set[str],
    durations: dict[str, float],
) -> tuple[int, int, float, int]:
    signals = []
    for test_id in ids:
        if test_id in prior:
            signals.append("prior_failure")
        elif test_id in affected:
            signals.append("affected")
        else:
            signals.append("remaining")
    strongest = min(signals, key=lambda name: SIGNAL_RANK[name])
    rank = SIGNAL_RANK[strongest]
    carrying = [test_id for test_id, signal in zip(ids, signals) if signal == strongest]
    known = [durations[test_id] for test_id in carrying if test_id in durations]
    duration_key = (0, min(known)) if known else (1, 0.0)
    first = min(discovery[test_id] for test_id in ids)
    return rank, duration_key[0], duration_key[1], first


def _ordered_groups(
    groups: Sequence[Group],
    inventory: Sequence[str],
    prior: set[str],
    affected: set[str],
    durations: dict[str, float],
) -> list[Group]:
    discovery = {test_id: index for index, test_id in enumerate(inventory)}
    modules: dict[str, list[Group]] = {}
    for group in groups:
        modules.setdefault(group.module, []).append(group)
    ordered_modules: list[tuple[tuple[int, int, float, int], list[Group]]] = []
    for module, class_groups in modules.items():
        class_ordered = sorted(
            class_groups,
            key=lambda group: _group_key(group.ids, discovery, prior, affected, durations),
        )
        module_ids = [test_id for group in class_groups for test_id in group.ids]
        key = _group_key(module_ids, discovery, prior, affected, durations)
        ordered_modules.append((key, class_ordered))
    ordered_modules.sort(key=lambda item: item[0])
    return [group for _, class_groups in ordered_modules for group in class_groups]


def _plan_dict(groups: Sequence[Group]) -> list[dict[str, object]]:
    return [
        {"module": group.module, "class": group.class_name, "tests": list(group.ids)}
        for group in groups
    ]


def build_plan(
    root: Path,
    suite: unittest.TestSuite,
    tests_dir: Path,
    args: Any,
    *,
    ordered: bool,
) -> Plan:
    rev = revision(root)
    interpreter = sys.executable
    config = configuration(root)
    all_ids = [test.id() for test in _walk_cases(suite)]
    inventory = sorted(all_ids)
    inventory_set = set(all_ids)
    if not ordered:
        hints = {
            "prior_failures": _hint(
                "unavailable", ".build/" + HISTORY_NAME,
                "reference discovery does not use ordering hints",
            ),
            "affected": _hint(
                "unavailable", "selection", "reference discovery does not use ordering hints"
            ),
            "durations": _hint(
                "unavailable", ".build/" + TIMINGS_NAME,
                "reference discovery does not use ordering hints",
            ),
        }
        groups = _reference_groups(suite)
        return Plan(
            inventory=inventory,
            planned_order=_plan_dict(groups),
            ordered_groups=None,
            fallback_reason=None,
            hint_sources=hints,
            reference_fallback=True,
            revision=rev,
            interpreter=interpreter,
            configuration=config,
        )

    prior_hint, prior = _load_prior_failures(
        root, inventory, rev, interpreter, config
    )
    selection_hint, affected, selection_fallback = _load_selection(root, args, inventory_set)
    duration_hint, durations, duration_fallback = _load_durations(root, inventory_set)
    hints = {
        "prior_failures": prior_hint,
        "affected": selection_hint,
        "durations": duration_hint,
    }
    standard, structure_reason = _standard_groups(suite, tests_dir)
    reference_groups = _reference_groups(suite)
    reference_plan = _plan_dict(reference_groups)
    reference_fallback_reason: str | None = structure_reason
    if reference_fallback_reason is None and duration_fallback:
        reference_fallback_reason = duration_hint["reason"] or "malformed timing record"
    if reference_fallback_reason is not None:
        for key, item in hints.items():
            if item["status"] == "used":
                item = dict(item)
                item["status"] = "ignored"
                item["reason"] = "reference discovery fallback: " + reference_fallback_reason
                hints[key] = item
        return Plan(
            inventory=inventory,
            planned_order=reference_plan,
            ordered_groups=None,
            fallback_reason=reference_fallback_reason,
            hint_sources=hints,
            reference_fallback=True,
            revision=rev,
            interpreter=interpreter,
            configuration=config,
        )
    assert standard is not None
    ordered_groups = _ordered_groups(standard, all_ids, prior, affected, durations)
    fallback_reason = selection_fallback
    return Plan(
        inventory=inventory,
        planned_order=_plan_dict(ordered_groups),
        ordered_groups=ordered_groups,
        fallback_reason=fallback_reason,
        hint_sources=hints,
        reference_fallback=False,
        revision=rev,
        interpreter=interpreter,
        configuration=config,
    )


def suite_for_plan(reference_suite: unittest.TestSuite, plan: Plan) -> unittest.TestSuite:
    if plan.reference_fallback or plan.ordered_groups is None:
        return reference_suite
    root = unittest.TestSuite()
    module_name: str | None = None
    module_suite: unittest.TestSuite | None = None
    for group in plan.ordered_groups:
        if module_name != group.module:
            module_suite = unittest.TestSuite()
            root.addTest(module_suite)
            module_name = group.module
        assert module_suite is not None
        class_suite = unittest.TestSuite(group.cases)
        module_suite.addTest(class_suite)
    return root


def complete_record(plan: Plan, mode: str, result: FeedbackResult) -> dict[str, object]:
    return {
        "version": 1,
        "mode": mode,
        "revision": plan.revision,
        "inventory": plan.inventory,
        "interpreter": plan.interpreter,
        "configuration": plan.configuration,
        "hint_sources": plan.hint_sources,
        "failed": sorted(set(result.failed_ids)),
        "errored": sorted(set(result.errored_ids)),
        "fallback_reason": plan.fallback_reason,
    }


def _fixture_error_target(test_id: str) -> tuple[str, str] | None:
    match = re.match(r"^(setUpModule|setUpClass|tearDownModule|tearDownClass) \((.+)\)$", test_id)
    if match is None:
        return None
    kind, target = match.groups()
    if kind in ("setUpModule", "tearDownModule"):
        return "module", target
    return "class", target


def _result_ids(entries: Sequence[object]) -> list[str]:
    result = []
    for item in entries:
        test = item[0] if isinstance(item, tuple) else item
        if isinstance(test, unittest.TestCase):
            result.append(FeedbackResult._test_id(test))
    return result


def validate_complete(plan: Plan, result: FeedbackResult) -> list[str]:
    """Check complete-run plan, executed inventory, outcomes and result consistency."""
    errors: list[str] = []
    planned: list[str] = []
    group_for: dict[str, tuple[str, str]] = {}
    for group in plan.planned_order:
        if not isinstance(group, dict):
            errors.append("planned order contains a malformed group")
            continue
        tests = group.get("tests")
        if not isinstance(tests, list) or not all(isinstance(v, str) for v in tests):
            errors.append("planned order contains malformed tests")
            continue
        module = str(group.get("module", ""))
        class_name = str(group.get("class", ""))
        planned.extend(tests)
        for test_id in tests:
            group_for.setdefault(test_id, (module, class_name))
    inventory_counts = Counter(plan.inventory)
    planned_counts = Counter(planned)
    if planned_counts != inventory_counts:
        errors.append("planned order differs from discovered inventory")

    executed = list(result.executed)
    executed_counts = Counter(executed)
    extra_executed = executed_counts - inventory_counts
    if extra_executed:
        errors.append(f"executed tests outside inventory: {sorted(extra_executed.elements())}")
    position = 0
    for test_id in executed:
        while position < len(planned) and planned[position] != test_id:
            position += 1
        if position >= len(planned):
            errors.append(f"executed order differs from planned order at {test_id}")
            break
        position += 1

    blocked_modules: set[str] = set()
    blocked_classes: set[str] = set()
    for raw_id in result.errored_ids:
        fixture_target = _fixture_error_target(raw_id)
        if fixture_target is not None:
            kind, target = fixture_target
            if kind == "module":
                blocked_modules.add(target)
            else:
                blocked_classes.add(target)
    missing = inventory_counts - executed_counts
    unexplained = []
    for test_id in missing.elements():
        module, class_name = group_for.get(test_id, ("", ""))
        if module in blocked_modules or class_name in blocked_classes:
            continue
        unexplained.append(test_id)
    if unexplained:
        errors.append(f"unstarted discovered tests: {sorted(unexplained)}")

    if result.testsRun != len(executed):
        errors.append("result testsRun differs from executed inventory")
    timing_ids = [timing.id for timing in result.timings]
    if Counter(timing_ids) != executed_counts:
        errors.append("timing outcomes differ from executed inventory")

    outcome_ids = {
        "passed": list(result.passed),
        "failed": list(result.failed_ids),
        "errored": list(result.errored_ids),
        "skipped": _result_ids(result.skipped),
        "expected failure": _result_ids(result.expectedFailures),
        "unexpected success": _result_ids(result.unexpectedSuccesses),
    }
    outcome_set: set[str] = set()
    for label, ids in outcome_ids.items():
        for test_id in ids:
            if test_id in inventory_counts:
                outcome_set.add(test_id)
            elif _fixture_error_target(test_id) is not None:
                continue
            else:
                errors.append(f"{label} outcome outside inventory: {test_id}")
    if outcome_set != set(executed):
        missing_outcomes = sorted(set(executed) - outcome_set)
        extra_outcomes = sorted(outcome_set - set(executed))
        if missing_outcomes:
            errors.append(f"executed tests without recorded outcome: {missing_outcomes}")
        if extra_outcomes:
            errors.append(f"outcomes for unexecuted tests: {extra_outcomes}")
    expected_success = (
        not result.failed_ids and not result.errored_ids and not result.unexpectedSuccesses
    )
    if bool(result.wasSuccessful()) != expected_success:
        errors.append("result success summary differs from recorded outcomes")
    return errors


def write_complete(root: Path, record: dict[str, object]) -> None:
    _write_json(root / ".build" / HISTORY_NAME, record)


def diagnostic_record(plan: Plan, mode: str, result: FeedbackResult | None) -> dict[str, object]:
    if result is None:
        executed: list[str] = []
        unstarted = list(plan.inventory)
        first_failure = None
    else:
        executed = list(result.executed)
        remaining = Counter(plan.inventory)
        remaining.subtract(executed)
        unstarted = sorted(remaining.elements())
        first_failure = result.first_failure_seconds
    return {
        "version": 1,
        "mode": mode,
        "revision": plan.revision,
        "inventory": plan.inventory,
        "interpreter": plan.interpreter,
        "configuration": plan.configuration,
        "hint_sources": plan.hint_sources,
        "planned_order": plan.planned_order,
        "executed": executed,
        "unstarted": unstarted,
        "first_failure_seconds": first_failure,
        "fallback_reason": plan.fallback_reason,
    }


def write_diagnostic(root: Path, record: dict[str, object]) -> None:
    _write_json(root / ".build" / DIAGNOSTIC_NAME, record)
