"""FR-75. Record disposable per-test timings and slowest-test diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any, Sequence
import unittest

try:
    import resource
except ImportError:  # pragma: no cover - non-POSIX platforms omit CPU measurements.
    resource = None  # type: ignore[assignment]


DEFAULT_SLOWEST = 10


@dataclass(frozen=True)
class TestTiming:
    id: str
    module: str
    outcome: str
    wall_seconds: float
    self_cpu_seconds: float | None
    child_cpu_seconds: float | None


def _cpu_usage() -> tuple[float, float] | None:
    if resource is None:
        return None
    try:
        own = resource.getrusage(resource.RUSAGE_SELF)
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
    except (AttributeError, OSError, ValueError):
        return None
    return (own.ru_utime + own.ru_stime, children.ru_utime + children.ru_stime)


class _CaptureStream:
    """Minimal stream buffer compatible with TextTestResult output helpers."""

    def __init__(self) -> None:
        self.parts: list[str] = []

    def write(self, text: str) -> None:
        self.parts.append(text)

    def writeln(self, text: str = "") -> None:
        self.parts.append(text + "\n")

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False

    def getvalue(self) -> str:
        return "".join(self.parts)


class TimedTextTestResult(unittest.TextTestResult):
    """TextTestResult that records wall/CPU time and appends verbose durations."""

    def __init__(self, stream: Any, descriptions: bool, verbosity: int, **kwargs: Any) -> None:
        super().__init__(stream, descriptions, verbosity, **kwargs)
        self.timings: list[TestTiming] = []
        self._starts: dict[str, tuple[float, tuple[float, float] | None]] = {}
        self._outcomes: dict[str, str] = {}
        self._skip_reasons: dict[str, str] = {}
        self._pending_status: dict[str, str] = {}
        self._subtest_progress: dict[str, bool] = {}

    def _key(self, test: unittest.TestCase) -> str:
        parent = getattr(test, "test_case", None)
        if isinstance(parent, unittest.TestCase):
            return parent.id()
        return test.id()

    def _set_outcome(self, test: unittest.TestCase, outcome: str) -> None:
        key = self._key(test)
        prior = self._outcomes.get(key)
        if prior == "error":
            return
        if prior == "failed" and outcome != "error":
            return
        if prior in ("passed", "skipped", "expected failure", "unexpected success"):
            if prior in ("skipped", "expected failure", "unexpected success") and outcome == "passed":
                return
        self._outcomes[key] = outcome

    def _capture(self, method: Any, test: unittest.TestCase, *args: Any) -> str:
        real = self.stream
        buffer = _CaptureStream()
        self.stream = buffer  # type: ignore[assignment]
        try:
            method(self, test, *args)
        finally:
            self.stream = real
        return buffer.getvalue()

    def _write(self, text: str) -> None:
        if text:
            self.stream.write(text)
            self.stream.flush()

    def _decorate(self, text: str, wall: float) -> str:
        suffix = f" [{wall:.2f}s]"
        decorated = []
        for line in text.splitlines(keepends=True):
            if line.endswith("\n") and line.strip():
                decorated.append(line[:-1] + suffix + "\n")
            else:
                decorated.append(line)
        return "".join(decorated)

    def _terminal(self, outcome: str, method: Any, test: unittest.TestCase, *args: Any) -> None:
        self._set_outcome(test, outcome)
        text = self._capture(method, test, *args)
        if not text:
            return
        key = self._key(test)
        if getattr(test, "test_case", None) is not None:
            self._subtest_progress[key] = True
            self._write(text)
            return
        if self.showAll and key in self._starts:
            self._pending_status[key] = self._pending_status.get(key, "") + text
        else:
            self._write(text)

    def startTest(self, test: unittest.TestCase) -> None:
        key = self._key(test)
        self._outcomes.pop(key, None)
        self._skip_reasons.pop(key, None)
        self._pending_status.pop(key, None)
        self._subtest_progress.pop(key, None)
        self._starts[key] = (time.perf_counter(), _cpu_usage())
        super().startTest(test)

    def addSuccess(self, test: unittest.TestCase) -> None:
        self._terminal("passed", unittest.TextTestResult.addSuccess, test)

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        self._terminal("error", unittest.TextTestResult.addError, test, err)

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        self._terminal("failed", unittest.TextTestResult.addFailure, test, err)

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        self._skip_reasons[self._key(test)] = reason
        self._terminal("skipped", unittest.TextTestResult.addSkip, test, reason)

    def addExpectedFailure(self, test: unittest.TestCase, err: Any) -> None:
        self._terminal("expected failure", unittest.TextTestResult.addExpectedFailure, test, err)

    def addUnexpectedSuccess(self, test: unittest.TestCase) -> None:
        self._terminal("unexpected success", unittest.TextTestResult.addUnexpectedSuccess, test)

    def addSubTest(self, test: unittest.TestCase, subtest: unittest.TestCase, err: Any) -> None:
        if err is not None:
            outcome = "failed" if issubclass(err[0], subtest.failureException) else "error"
            self._set_outcome(test, outcome)
        text = self._capture(unittest.TextTestResult.addSubTest, test, subtest, err)
        if text:
            self._subtest_progress[self._key(test)] = True
            self._write(text)

    def stopTest(self, test: unittest.TestCase) -> None:
        key = self._key(test)
        start = self._starts.pop(key, None)
        wall = 0.0
        self_cpu: float | None = None
        child_cpu: float | None = None
        if start is not None:
            started, before_cpu = start
            wall = max(0.0, time.perf_counter() - started)
            after_cpu = _cpu_usage()
            if before_cpu is not None and after_cpu is not None:
                self_cpu = max(0.0, after_cpu[0] - before_cpu[0])
                child_cpu = max(0.0, after_cpu[1] - before_cpu[1])
        outcome = self._outcomes.pop(key, "passed")
        self.timings.append(TestTiming(
            id=key,
            module=key.split(".", 1)[0],
            outcome=outcome,
            wall_seconds=wall,
            self_cpu_seconds=self_cpu,
            child_cpu_seconds=child_cpu,
        ))
        pending = self._pending_status.pop(key, None)
        progress = self._subtest_progress.pop(key, False)
        if self.showAll:
            if pending is not None:
                self._write(self._decorate(pending, wall))
            elif progress:
                status = {
                    "passed": "ok",
                    "failed": "FAIL",
                    "error": "ERROR",
                    "skipped": f"skipped {self._skip_reasons.get(key, '')!r}",
                    "expected failure": "expected failure",
                    "unexpected success": "unexpected success",
                }.get(outcome, outcome)
                self._write(f"{self.getDescription(test)} ... {status} [{wall:.2f}s]\n")
        super().stopTest(test)


def build_timing_payload(
    timings: Sequence[TestTiming],
    *,
    scope: str,
    runner: str = "python-unittest",
    unavailable_reason: str | None = None,
) -> dict[str, object]:
    ordered = sorted(timings, key=lambda item: item.id)
    tests = [
        {
            "id": item.id,
            "module": item.module,
            "outcome": item.outcome,
            "wall_seconds": item.wall_seconds,
            "self_cpu_seconds": item.self_cpu_seconds,
            "child_cpu_seconds": item.child_cpu_seconds,
        }
        for item in ordered
    ]
    grouped: dict[str, list[TestTiming]] = {}
    for item in ordered:
        grouped.setdefault(item.module, []).append(item)
    modules = []
    for name in sorted(grouped):
        rows = grouped[name]
        self_values = [row.self_cpu_seconds for row in rows if row.self_cpu_seconds is not None]
        child_values = [row.child_cpu_seconds for row in rows if row.child_cpu_seconds is not None]
        modules.append({
            "module": name,
            "tests": len(rows),
            "wall_seconds": sum(row.wall_seconds for row in rows),
            "self_cpu_seconds": sum(self_values) if self_values else None,
            "child_cpu_seconds": sum(child_values) if child_values else None,
        })
    return {
        "version": 1,
        "scope": scope,
        "runner": runner,
        "tests": tests,
        "modules": modules,
        "unavailable_reason": unavailable_reason,
    }


def write_timings(
    root: Path,
    timings: Sequence[TestTiming],
    *,
    scope: str,
    runner: str = "python-unittest",
    unavailable_reason: str | None = None,
) -> Path:
    target = root / ".build/test-timings.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = build_timing_payload(
        timings, scope=scope, runner=runner, unavailable_reason=unavailable_reason
    )
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, delete=False,
            prefix=".test-timings.", suffix=".tmp",
        ) as handle:
            temp_name = handle.name
            handle.write(text)
            handle.flush()
        os.replace(temp_name, target)
        temp_name = None
    finally:
        if temp_name is not None:
            Path(temp_name).unlink(missing_ok=True)
    return target


def slowest_lines(timings: Sequence[TestTiming], limit: int = DEFAULT_SLOWEST) -> list[str]:
    if limit <= 0 or not timings:
        return []
    ordered = sorted(timings, key=lambda item: (-item.wall_seconds, item.id))[:limit]
    count = len(ordered)
    title = f"Slowest {count} test:" if count == 1 else f"Slowest {count} tests:"
    return [title] + [f"  {item.wall_seconds:.2f}s  {item.id}" for item in ordered]


def report_timings(
    root: Path,
    timings: Sequence[TestTiming],
    *,
    scope: str,
    stream: Any,
    runner: str = "python-unittest",
    unavailable_reason: str | None = None,
) -> Path | None:
    try:
        path = write_timings(
            root, timings, scope=scope, runner=runner, unavailable_reason=unavailable_reason
        )
    except OSError as exc:
        stream.write(f"warning: could not write test timings: {exc}\n")
        stream.flush()
        return None
    for line in slowest_lines(timings):
        stream.write(line + "\n")
    stream.flush()
    return path
