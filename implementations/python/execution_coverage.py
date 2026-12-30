"""Portable per-test execution evidence, reconciliation, incremental checks and mutation links.

This module is language independent.  Adapters produce versioned receipts whose
language-specific payload stays under ``adapter`` fields; decisions here use only
the normalized target, subject, universe, test and observation fields.
"""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
from html import escape
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable, Iterable, Mapping, Sequence

if __package__:
    from . import contracts as t
    from . import outputs, project, records
else:
    import contracts as t
    import outputs
    import project
    import records


FORMAT = "specmake-execution-evidence"
VERSION = 1
SCOPES = ("full-suite", "focused")
UNIVERSE_STATUSES = ("complete", "partial", "unavailable")
SUBJECT_KINDS = ("functions", "statements", "branches")
OUTCOME_STATUSES = ("passed", "failed", "error", "skipped", "expected-failure", "unexpected-success", "not-started", "incomplete")
MUTATION_OUTCOMES = (
    "killed",
    "survived",
    "uncovered",
    "static",
    "formal",
    "propagation",
    "preserved",
    "equivalent",
    "invalid",
    "unknown",
    "ungenerated",
    "pending",
    "unverified",
)


def sha256(data: bytes | str) -> str:
    raw = data.encode("utf8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _is_hex_digest(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _span_ok(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    if not isinstance(value.get("path"), str) or not value["path"]:
        return False
    for key in ("start", "end"):
        if key in value and (type(value[key]) is not int or value[key] < 0):
            return False
    if "start" in value and "end" in value and value["start"] > value["end"]:
        return False
    for key in ("start_line", "end_line", "line", "start_column", "end_column"):
        if key in value and (type(value[key]) is not int or value[key] < 0):
            return False
    return True


def _empty_observation() -> dict[str, list[str]]:
    return {"functions": [], "statements": [], "branches": []}


def _merge_observation(target: dict[str, list[str]], source: Mapping[str, Any]) -> None:
    for kind in SUBJECT_KINDS:
        values = source.get(kind, [])
        if isinstance(values, list):
            merged = set(target[kind])
            merged.update(value for value in values if isinstance(value, str))
            target[kind] = sorted(merged)


def _observation(value: object) -> dict[str, list[str]]:
    if not isinstance(value, dict):
        return _empty_observation()
    result = _empty_observation()
    _merge_observation(result, value)
    return result


def _universe_subjects(universe: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return every normalized subject indexed by its stable ID."""
    subjects: dict[str, dict[str, Any]] = {}
    files = universe.get("files", {})
    if not isinstance(files, dict):
        return subjects
    for path, entry in sorted(files.items()):
        if not isinstance(entry, dict):
            continue
        for kind in ("functions", "statements"):
            for item in entry.get(kind, []):
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    subjects[item["id"]] = dict(item, kind=kind[:-1], path=path)
        for branch in entry.get("branches", []):
            if not isinstance(branch, dict) or not isinstance(branch.get("id"), str):
                continue
            for outcome in branch.get("outcomes", []):
                if isinstance(outcome, dict) and isinstance(outcome.get("id"), str):
                    subjects[outcome["id"]] = dict(
                        outcome,
                        kind="branch-outcome",
                        branch=branch["id"],
                        branch_kind=branch.get("kind"),
                        path=path,
                        branch_span=branch.get("span"),
                    )
    return subjects


def subject_kind(subject: str, receipt: Mapping[str, Any]) -> str | None:
    universe = receipt.get("universe", {})
    if not isinstance(universe, dict):
        return None
    found = _universe_subjects(universe).get(subject)
    return str(found["kind"]) if found else None


def validate_receipt(
    receipt: Mapping[str, Any],
    root: Path | None = None,
) -> dict[str, Any]:
    """Validate a versioned receipt offline and report stale mappings."""
    errors: list[str] = []

    def require(condition: object, message: str) -> None:
        if not condition:
            errors.append(message)

    require(isinstance(receipt, dict), "receipt must be an object")
    if not isinstance(receipt, dict):
        return {"valid": False, "errors": errors, "stale": False, "stale_files": [],
                "stale_revision": False, "reasons": errors}
    require(receipt.get("format") == FORMAT, f"expected format {FORMAT}")
    require(type(receipt.get("version")) is int and receipt.get("version") == VERSION,
            f"expected version {VERSION}")
    require(isinstance(receipt.get("target"), str) and bool(receipt["target"].strip()),
            "target is required")
    require(isinstance(receipt.get("subject"), str) and bool(receipt["subject"].strip()),
            "stable subject is required")
    source = receipt.get("source")
    require(isinstance(source, dict), "source metadata is required")
    if isinstance(source, dict):
        require(isinstance(source.get("revision"), str) and bool(source["revision"].strip()),
                "source.revision is required")
        require(_is_hex_digest(source.get("digest")), "source.digest must be a sha256 digest")
        files = source.get("files")
        require(isinstance(files, dict) and bool(files), "source.files is required")
        if isinstance(files, dict):
            for path, value in files.items():
                require(isinstance(path, str) and bool(path), "source.files path must be a string")
                require(_is_hex_digest(value), f"source.files[{path}] must be a sha256 digest")
    tool = receipt.get("tool")
    require(isinstance(tool, dict), "tool provenance is required")
    if isinstance(tool, dict):
        for key in ("name", "version", "adapter", "adapter_version", "branch_semantics"):
            require(isinstance(tool.get(key), str) and bool(tool[key].strip()),
                    f"tool.{key} is required")
        require(isinstance(tool.get("configuration"), dict), "tool.configuration must be an object")
    require(isinstance(receipt.get("environment"), dict), "environment is required")
    run = receipt.get("run")
    require(isinstance(run, dict), "run metadata is required")
    if isinstance(run, dict):
        require(run.get("scope") in SCOPES, f"run.scope must be one of {list(SCOPES)}")
        require(type(run.get("complete")) is bool, "run.complete must be boolean")
        require(isinstance(run.get("tests"), list) and all(isinstance(x, str) for x in run["tests"]),
                "run.tests must be a string array")
        require(isinstance(run.get("unmeasured"), list)
                and all(isinstance(x, str) for x in run["unmeasured"]),
                "run.unmeasured must be a string array")
        for field in ("selected", "started", "completed"):
            if field in run:
                values = run[field]
                require(isinstance(values, list) and all(isinstance(x, str) for x in values),
                        f"run.{field} must be a string array")
        if "fixture_errors" in run:
            fixture_errors_value = run["fixture_errors"]
            require(isinstance(fixture_errors_value, list)
                    and all(isinstance(item, dict) and isinstance(item.get("id"), str)
                            and isinstance(item.get("message"), str) for item in fixture_errors_value),
                    "run.fixture_errors must be an array of error objects")
        if "test_digests" in run:
            digests = run["test_digests"]
            require(isinstance(digests, dict)
                    and all(isinstance(k, str) and _is_hex_digest(v) for k, v in digests.items()),
                    "run.test_digests must map paths to sha256 digests")
    universe = receipt.get("universe")
    require(isinstance(universe, dict), "universe is required")
    files = universe.get("files") if isinstance(universe, dict) else None
    require(isinstance(files, dict), "universe.files must be an object")
    if isinstance(universe, dict):
        require(universe.get("status") in UNIVERSE_STATUSES,
                f"universe.status must be one of {list(UNIVERSE_STATUSES)}")
        require(isinstance(universe.get("excluded", []), list),
                "universe.excluded must be an array")
        require(isinstance(universe.get("unavailable", []), list),
                "universe.unavailable must be an array")
    subjects: dict[str, dict[str, Any]] = {}
    if isinstance(files, dict):
        for path, entry in files.items():
            if not isinstance(entry, dict):
                errors.append(f"universe.files[{path}] must be an object")
                continue
            require(isinstance(entry.get("digest"), str) and bool(entry["digest"]),
                    f"universe.files[{path}].digest is required")
            require(entry.get("language") in ("python", "haskell", "c", "c++", "javascript", "abap", "other"),
                    f"universe.files[{path}].language is invalid")
            require(entry.get("status") in ("measured", "partial", "excluded", "unavailable"),
                    f"universe.files[{path}].status is invalid")
            for kind in ("functions", "statements"):
                items = entry.get(kind, [])
                if not isinstance(items, list):
                    errors.append(f"universe.files[{path}].{kind} must be an array")
                    continue
                for item in items:
                    if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
                        errors.append(f"universe.files[{path}].{kind} has an invalid subject")
                        continue
                    if not _span_ok(item.get("span")):
                        errors.append(f"subject {item['id']} needs a valid source span")
                    if item["id"] in subjects:
                        errors.append(f"duplicate subject {item['id']}")
                    subjects[item["id"]] = dict(item, kind=kind[:-1])
            branches = entry.get("branches", [])
            if not isinstance(branches, list):
                errors.append(f"universe.files[{path}].branches must be an array")
                continue
            for branch in branches:
                if (not isinstance(branch, dict) or not isinstance(branch.get("id"), str)
                        or not _span_ok(branch.get("span"))
                        or not isinstance(branch.get("outcomes"), list)
                        or len(branch["outcomes"]) < 2):
                    errors.append(f"universe.files[{path}] has an invalid branch")
                    continue
                if branch["id"] in subjects:
                    errors.append(f"duplicate subject {branch['id']}")
                subjects[branch["id"]] = dict(branch, kind="branch")
                for outcome in branch["outcomes"]:
                    if (not isinstance(outcome, dict) or not isinstance(outcome.get("id"), str)
                            or not outcome["id"]
                            or not isinstance(outcome.get("label"), str)
                            or not outcome["label"]):
                        errors.append(f"branch {branch['id']} has an invalid outcome")
                        continue
                    if outcome["id"] in subjects:
                        errors.append(f"duplicate subject {outcome['id']}")
                    subjects[outcome["id"]] = dict(outcome, kind="branch-outcome")
    observations = receipt.get("observations")
    require(isinstance(observations, dict), "observations are required")
    if isinstance(observations, dict):
        tests = observations.get("tests")
        require(isinstance(tests, dict), "observations.tests must be an object")
        if isinstance(tests, dict):
            for test_id, observation in tests.items():
                if not isinstance(test_id, str) or not test_id:
                    errors.append("test IDs must be nonempty strings")
                    continue
                if not isinstance(observation, dict):
                    errors.append(f"observation for {test_id} must be an object")
                    continue
                status = observation.get("status")
                require(status in OUTCOME_STATUSES, f"test {test_id} has invalid status")
                if "location" in observation and not _span_ok(observation["location"]):
                    errors.append(f"test {test_id} has an invalid location")
                if "failure" in observation:
                    failure = observation["failure"]
                    if (not isinstance(failure, dict)
                            or not all(isinstance(failure.get(k), str)
                                       for k in ("kind", "type", "message"))):
                        errors.append(f"test {test_id} has an invalid failure record")
                for kind in SUBJECT_KINDS:
                    values = observation.get(kind, [])
                    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                        errors.append(f"test {test_id}.{kind} must be a string array")
                        continue
                    for subject in values:
                        if subject not in subjects:
                            errors.append(f"test {test_id} observes unknown subject {subject}")
                        elif kind == "branches" and subjects[subject].get("kind") != "branch-outcome":
                            errors.append(f"test {test_id} branch subject {subject} is not an outcome")
                        elif kind != "branches" and subjects[subject].get("kind") != kind[:-1]:
                            errors.append(f"test {test_id} {kind} subject {subject} has the wrong kind")
                unknown_branches = observation.get("unknown_branches", [])
                if not isinstance(unknown_branches, list) or any(not isinstance(v, str) for v in unknown_branches):
                    errors.append(f"test {test_id}.unknown_branches must be a string array")
                else:
                    for subject in unknown_branches:
                        if subject not in subjects or subjects[subject].get("kind") != "branch":
                            errors.append(f"test {test_id} unknown branch {subject} is not a branch")
            run_tests = run.get("tests", []) if isinstance(run, dict) else []
            if isinstance(run_tests, list) and isinstance(run, dict):
                missing_tests = sorted(set(tests) - set(run_tests))
                if missing_tests:
                    errors.append(f"run.tests omits observed tests {missing_tests}")
        for bucket in ("shared", "unattributed", "combined", "total"):
            if bucket not in observations:
                continue
            value = observations[bucket]
            if bucket == "shared":
                if not isinstance(value, dict):
                    errors.append("observations.shared must be an object")
                    continue
                for phase in ("setup", "teardown", "other"):
                    obs = value.get(phase, {})
                    if not isinstance(obs, dict):
                        errors.append(f"observations.shared.{phase} must be an object")
                        continue
                    for kind in SUBJECT_KINDS:
                        values = obs.get(kind, [])
                        if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                            errors.append(f"shared.{phase}.{kind} must be a string array")
                            continue
                        for subject in values:
                            if subject not in subjects:
                                errors.append(f"shared.{phase} observes unknown subject {subject}")
                    unknown_branches = obs.get("unknown_branches", [])
                    if not isinstance(unknown_branches, list) or any(not isinstance(v, str) for v in unknown_branches):
                        errors.append(f"shared.{phase}.unknown_branches must be a string array")
            else:
                if not isinstance(value, dict):
                    errors.append(f"observations.{bucket} must be an object")
                    continue
                for kind in SUBJECT_KINDS:
                    values = value.get(kind, [])
                    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                        errors.append(f"observations.{bucket}.{kind} must be a string array")
                        continue
                    for subject in values:
                        if subject not in subjects:
                            errors.append(f"observations.{bucket} observes unknown subject {subject}")
                unknown_branches = value.get("unknown_branches", [])
                if not isinstance(unknown_branches, list) or any(not isinstance(v, str) for v in unknown_branches):
                    errors.append(f"observations.{bucket}.unknown_branches must be a string array")
    if isinstance(run, dict) and isinstance(observations, dict) and isinstance(observations.get("tests"), dict):
        tests_map = observations["tests"]
        selected = run.get("selected")
        started = run.get("started")
        completed = run.get("completed")
        if isinstance(selected, list) and isinstance(started, list) and isinstance(completed, list):
            selected_set, started_set, completed_set = set(selected), set(started), set(completed)
            require(completed_set <= started_set <= selected_set,
                    "run started/completed IDs must be subsets of selected")
            require(set(tests_map) <= selected_set, "observed tests must be selected tests")
            require(not (set(tests_map) - selected_set), "observed test not in run.selected")
            for test_id, observation in tests_map.items():
                if not isinstance(observation, dict):
                    continue
                status = observation.get("status")
                if status == "passed":
                    require(test_id in completed_set and test_id in started_set,
                            f"test {test_id} cannot pass without starting and completing")
                if status == "not-started":
                    require(test_id not in started_set, f"test {test_id} is not-started after start")
                if status == "incomplete":
                    require(test_id in started_set and test_id not in completed_set,
                            f"test {test_id} is incomplete but completion disagrees")
            totals = run.get("totals")
            if isinstance(totals, dict):
                require(totals.get("selected") == len(selected_set), "run.totals.selected disagrees")
                require(totals.get("started") == len(started_set), "run.totals.started disagrees")
                require(totals.get("completed") == len(completed_set), "run.totals.completed disagrees")
                require(totals.get("tests_run") == len(started_set),
                        "runner tests_run disagrees with started tests")
                counts = totals.get("outcomes")
                if isinstance(counts, dict):
                    actual_counts: dict[str, int] = {}
                    for observation in tests_map.values():
                        if isinstance(observation, dict):
                            status = str(observation.get("status"))
                            actual_counts[status] = actual_counts.get(status, 0) + 1
                    require(counts == actual_counts, "run.totals.outcomes disagrees with recorded outcomes")
        if run.get("fixture_errors"):
            require(run.get("complete") is False,
                    "run with fixture errors cannot claim complete execution")

    stale_files: list[str] = []
    stale_revision = False
    if root is not None and isinstance(source, dict) and isinstance(source.get("files"), dict):
        for path, expected in source["files"].items():
            if not isinstance(path, str) or not _is_hex_digest(expected):
                continue
            try:
                file = project.local(root, path)
                actual = sha256(file.read_bytes()) if file.is_file() else None
            except (ValueError, OSError):
                actual = None
            if actual != expected:
                stale_files.append(path)
        revision = source.get("revision")
        if isinstance(revision, str) and revision != "worktree":
            current = _git_revision(root)
            if current and current != revision:
                stale_revision = True
        if isinstance(run, dict) and isinstance(run.get("test_digests"), dict):
            for path, expected in run["test_digests"].items():
                if not isinstance(path, str) or not _is_hex_digest(expected):
                    continue
                try:
                    test_file = project.local(root, path)
                    test_actual = sha256(test_file.read_bytes()) if test_file.is_file() else None
                except (ValueError, OSError):
                    test_actual = None
                if test_actual != expected and path not in stale_files:
                    stale_files.append(path)
    reasons: list[str] = []
    if errors:
        reasons.append("invalid receipt")
    if stale_files:
        reasons.append("source files changed since the receipt was recorded")
    if stale_revision:
        reasons.append("source revision changed since the receipt was recorded")
    stale = bool(stale_files or stale_revision)
    return {
        "valid": not errors,
        "errors": errors,
        "stale": stale,
        "stale_files": sorted(stale_files),
        "stale_revision": stale_revision,
        "reasons": reasons,
    }


def _git_revision(root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def source_digest(files: Mapping[str, str]) -> str:
    return sha256("\n".join(f"{path}:{digest}" for path, digest in sorted(files.items())))


def _require_valid(receipt: Mapping[str, Any], root: Path | None = None) -> dict[str, Any]:
    result = validate_receipt(receipt, root)
    if not result["valid"]:
        raise ValueError("invalid execution receipt: " + "; ".join(result["errors"]))
    return result


def attribute(
    receipt: Mapping[str, Any],
    query: str | None = None,
    *,
    reverse: bool = False,
    kind: str | None = None,
) -> dict[str, Any]:
    """Map tests to subjects and subjects back to tests without losing per-test attribution."""
    _require_valid(receipt)
    observations = receipt["observations"]
    assert isinstance(observations, dict)
    tests = observations.get("tests", {})
    assert isinstance(tests, dict)
    by_test: dict[str, dict[str, list[str]]] = {}
    by_subject: dict[str, list[str]] = {}
    for test_id, observation in sorted(tests.items()):
        if not isinstance(observation, dict):
            continue
        normalized = _observation(observation)
        by_test[test_id] = normalized
        for subject_kind in SUBJECT_KINDS:
            for subject in normalized[subject_kind]:
                by_subject.setdefault(subject, [])
                if test_id not in by_subject[subject]:
                    by_subject[subject].append(test_id)
    for values in by_subject.values():
        values.sort()
    shared = observations.get("shared", {})
    if not isinstance(shared, dict):
        shared = {}
    shared_index = {phase: _observation(shared.get(phase, {})) for phase in ("setup", "teardown", "other")}
    unattributed = _observation(observations.get("unattributed", {}))
    combined = _observation(observations.get("combined", {}))
    result: dict[str, Any] = {
        "tests": by_test,
        "subjects": by_subject,
        "shared": shared_index,
        "unattributed": unattributed,
        "combined": combined,
    }
    if query is not None:
        if query in by_test:
            selected = {kind: by_test[query][kind] for kind in SUBJECT_KINDS if kind is None or kind == kind}
            result.update(query=query, role="test", selected=selected,
                          reverse=sorted(by_subject.get(subject, [])))
        elif query in by_subject:
            result.update(query=query, role="subject", selected=by_subject[query],
                          tests=by_subject[query])
        else:
            result.update(query=query, role="unknown", selected=[], tests=[])
    if reverse and query is not None:
        result["selected"] = by_subject.get(query, [])
    return result


def branch_distinction(receipt: Mapping[str, Any], branch_id: str) -> dict[str, Any]:
    """Return which tests exercised each outcome of a branch, keeping opposite outcomes distinct."""
    _require_valid(receipt)
    universe = receipt["universe"]
    assert isinstance(universe, dict)
    branch: dict[str, Any] | None = None
    for entry in universe.get("files", {}).values():
        if not isinstance(entry, dict):
            continue
        for item in entry.get("branches", []):
            if isinstance(item, dict) and item.get("id") == branch_id:
                branch = item
                break
        if branch is not None:
            break
    if branch is None:
        raise ValueError(f"unknown branch {branch_id}")
    tests = receipt["observations"]["tests"]
    assert isinstance(tests, dict)
    outcomes: dict[str, list[str]] = {}
    for outcome in branch.get("outcomes", []):
        if not isinstance(outcome, dict) or not isinstance(outcome.get("id"), str):
            continue
        outcome_id = outcome["id"]
        outcomes[outcome_id] = sorted(
            test_id
            for test_id, observation in tests.items()
            if isinstance(observation, dict)
            and outcome_id in observation.get("branches", [])
        )
    return {"branch": branch_id, "outcomes": outcomes,
            "distinguishable": len({tuple(v) for v in outcomes.values()}) == len(outcomes)
            and all(outcomes.values()) if outcomes else False}


def combine_receipts(
    receipts: Sequence[Mapping[str, Any]],
    *,
    target: str | None = None,
    subject: str | None = None,
) -> dict[str, Any]:
    """Combine compatible receipts while preserving per-test and run-scope provenance."""
    if not receipts:
        raise ValueError("at least one receipt is required")
    for receipt in receipts:
        _require_valid(receipt)
    first = receipts[0]
    for receipt in receipts[1:]:
        if receipt.get("target") != first.get("target") or receipt.get("subject") != first.get("subject"):
            raise ValueError("cannot combine receipts for different targets or subjects")
        if receipt.get("source", {}).get("digest") != first.get("source", {}).get("digest"):
            raise ValueError("cannot combine receipts from different source snapshots")
    files: dict[str, Any] = {}
    for receipt in receipts:
        for path, entry in receipt["universe"]["files"].items():
            if path in files and canonical(files[path]) != canonical(entry):
                raise ValueError(f"conflicting universe entry for {path}")
            files[path] = entry
    tests: dict[str, Any] = {}
    shared = {"setup": _empty_observation(), "teardown": _empty_observation(), "other": _empty_observation()}
    unattributed = _empty_observation()
    for receipt in receipts:
        for test_id, observation in receipt["observations"]["tests"].items():
            if test_id in tests:
                raise ValueError(f"duplicate test observation {test_id} in focused runs")
            tests[test_id] = observation
        for phase in shared:
            _merge_observation(shared[phase], receipt["observations"].get("shared", {}).get(phase, {}))
        _merge_observation(unattributed, receipt["observations"].get("unattributed", {}))
    combined = _empty_observation()
    for observation in tests.values():
        _merge_observation(combined, observation)
    scopes = [r["run"]["scope"] for r in receipts]
    complete = all(bool(r["run"]["complete"]) for r in receipts)
    universe_status = "complete" if all(r["universe"]["status"] == "complete" for r in receipts) else "partial"
    result = dict(first)
    selected_all: set[str] = set()
    started_all: set[str] = set()
    completed_all: set[str] = set()
    fixture_errors_all: list[Any] = []
    test_digests: dict[str, str] = {}
    for receipt in receipts:
        run = receipt["run"]
        assert isinstance(run, dict)
        receipt_tests = list(tests.keys())
        selected_all.update(str(x) for x in run.get("selected", receipt_tests))
        started_all.update(str(x) for x in run.get("started", receipt_tests))
        completed_all.update(str(x) for x in run.get("completed", receipt_tests))
        fixture_errors_all.extend(run.get("fixture_errors", []))
        digests = run.get("test_digests", {})
        if isinstance(digests, dict):
            for path, digest in digests.items():
                if isinstance(path, str) and isinstance(digest, str):
                    if path in test_digests and test_digests[path] != digest:
                        raise ValueError(f"conflicting test digest for {path}")
                    test_digests[path] = digest
    outcome_counts: dict[str, int] = {}
    for observation in tests.values():
        if isinstance(observation, dict):
            status = str(observation.get("status"))
            outcome_counts[status] = outcome_counts.get(status, 0) + 1
    result.update(
        target=target or first["target"],
        subject=subject or first["subject"],
        universe=dict(first["universe"], files=files, status=universe_status),
        observations={
            "tests": dict(sorted(tests.items())),
            "shared": shared,
            "unattributed": unattributed,
            "combined": combined,
            "total": _union_observations([combined, shared["setup"], shared["teardown"], shared["other"], unattributed]),
        },
        run=dict(
            first["run"],
            scope="full-suite" if scopes and all(scope == "full-suite" for scope in scopes) else "focused",
            complete=complete and not fixture_errors_all,
            tests=sorted(tests),
            selected=sorted(selected_all),
            started=sorted(started_all),
            completed=sorted(completed_all),
            fixture_errors=fixture_errors_all,
            totals={
                "selected": len(selected_all),
                "started": len(started_all),
                "completed": len(completed_all),
                "tests_run": len(started_all),
                "outcomes": outcome_counts,
            },
            test_digests=test_digests,
            runs=[dict(scope=r["run"]["scope"], id=r["run"].get("id"), tests=r["run"].get("tests", []))
                  for r in receipts],
        ),
    )
    return result


def _union_observations(observations: Iterable[Mapping[str, Any]]) -> dict[str, list[str]]:
    result = _empty_observation()
    for observation in observations:
        _merge_observation(result, observation)
    return result


def _covered_subjects(receipt: Mapping[str, Any], include_shared: bool = True) -> set[str]:
    observations = receipt["observations"]
    assert isinstance(observations, dict)
    covered: set[str] = set()
    for observation in observations.get("tests", {}).values():
        if isinstance(observation, dict):
            for kind in SUBJECT_KINDS:
                covered.update(v for v in observation.get(kind, []) if isinstance(v, str))
    if include_shared:
        shared = observations.get("shared", {})
        if isinstance(shared, dict):
            for phase in ("setup", "teardown", "other"):
                obs = shared.get(phase, {})
                if isinstance(obs, dict):
                    for kind in SUBJECT_KINDS:
                        covered.update(v for v in obs.get(kind, []) if isinstance(v, str))
    return covered


def _universe_by_kind(receipt: Mapping[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {kind: set() for kind in ("function", "statement", "branch-outcome")}
    for subject, info in _universe_subjects(receipt.get("universe", {})).items():
        kind = info.get("kind")
        if kind in result:
            result[kind].add(subject)
    return result


def _span_for(subject: str, receipt: Mapping[str, Any]) -> dict[str, Any] | None:
    info = _universe_subjects(receipt.get("universe", {})).get(subject)
    if not info:
        return None
    span = info.get("span") or info.get("branch_span")
    return span if isinstance(span, dict) else None


def reconcile(
    graph: Mapping[str, Any],
    receipt: Mapping[str, Any],
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Compare accepted implements/verifies links with observed execution evidence."""
    validation = _require_valid(receipt, root)
    universe = receipt["universe"]
    assert isinstance(universe, dict)
    subjects = _universe_subjects(universe)
    covered = _covered_subjects(receipt, include_shared=False)
    shared_covered = _covered_subjects(receipt, include_shared=True) - covered
    tests = receipt["observations"]["tests"]
    assert isinstance(tests, dict)
    run = receipt["run"]
    assert isinstance(run, dict)
    complete = (bool(run.get("complete")) and run.get("scope") == "full-suite"
                and universe.get("status") == "complete" and not validation["stale"])
    reasons: list[str] = []
    if not complete:
        if validation["stale"]:
            reasons.append("stale receipt")
        if run.get("scope") != "full-suite":
            reasons.append("focused run cannot establish global absence")
        if universe.get("status") != "complete":
            reasons.append(f"universe status is {universe.get('status')}")
        if not run.get("complete"):
            reasons.append("run incomplete")
        if run.get("unmeasured"):
            reasons.extend(str(reason) for reason in run["unmeasured"])
    nodes = graph.get("nodes", {})
    edges = graph.get("edges", {})
    if not isinstance(nodes, dict) or not isinstance(edges, dict):
        raise ValueError("expected a semantic graph snapshot")
    # Index graph functions and tests by source location for consumer fixtures that
    # use different node IDs than the adapter's module.qualname subjects.
    function_by_location: dict[tuple[str, int], str] = {}
    function_nodes: dict[str, list[str]] = {}
    for key, node in nodes.items():
        if not isinstance(node, dict):
            continue
        kind = node.get("kind")
        regions = node.get("regions", [])
        if not isinstance(regions, list):
            regions = []
        selected = [r.get("selected") for r in regions if isinstance(r, dict) and isinstance(r.get("selected"), dict)]
        location = selected[0] if selected else node.get("location") if isinstance(node.get("location"), dict) else None
        if not location:
            continue
        path = location.get("path")
        line = location.get("line", location.get("start_line"))
        if isinstance(path, str) and isinstance(line, int):
            if kind == "Function":
                function_by_location[(path, line)] = key
                function_nodes.setdefault(key, []).append(path)
    def map_function(subject: str) -> str | None:
        if subject in nodes and isinstance(nodes[subject], dict) and nodes[subject].get("kind") == "Function":
            return subject
        info = subjects.get(subject, {})
        span = info.get("span", {}) if isinstance(info.get("span"), dict) else {}
        path = info.get("path") or span.get("path")
        line = span.get("start_line", span.get("line"))
        if isinstance(path, str) and isinstance(line, int):
            if (path, line) in function_by_location:
                return function_by_location[(path, line)]
        # Fall back to a unique suffix match for project-relative module names.
        matches = [key for key in nodes if key == subject or key.endswith("." + subject)]
        return matches[0] if len(matches) == 1 else None
    def map_test(test_id: str) -> str | None:
        observation = tests.get(test_id, {})
        if not isinstance(observation, dict):
            return None
        location = observation.get("location")
        if isinstance(location, dict):
            path, line = location.get("path"), location.get("line")
            if isinstance(path, str) and isinstance(line, int):
                for key, node in nodes.items():
                    if not isinstance(node, dict) or node.get("kind") != "Test":
                        continue
                    for region in node.get("regions", []):
                        if not isinstance(region, dict):
                            continue
                        selected = region.get("selected") if isinstance(region.get("selected"), dict) else None
                        if selected and selected.get("path") == path and selected.get("line") == line:
                            return str(key)
                    loc = node.get("location")
                    if isinstance(loc, dict) and loc.get("path") == path and loc.get("line") == line:
                        return str(key)
        if test_id in nodes and isinstance(nodes[test_id], dict) and nodes[test_id].get("kind") == "Test":
            return test_id
        # Match module.Class.method against a test declaration's path and method name.
        parts = test_id.split(".")
        method = parts[-1]
        module = parts[0] if len(parts) >= 2 else parts[0]
        candidates = []
        for key, node in nodes.items():
            if not isinstance(node, dict) or node.get("kind") != "Test":
                continue
            for region in node.get("regions", []):
                if not isinstance(region, dict):
                    continue
                path = region.get("path") or (region.get("selected") or {}).get("path")
                text = region.get("text", "")
                if (isinstance(path, str) and path.endswith(f"{module}.py")
                        and (not text or method in str(text))):
                    candidates.append(key)
        return candidates[0] if len(candidates) == 1 else None
    declared: list[dict[str, Any]] = []
    unexercised: list[dict[str, Any]] = []
    undeclared: dict[str, dict[str, Any]] = {}
    linked_functions: set[str] = set()
    linked_tests: set[str] = set()
    for edge_id, edge in sorted(edges.items()):
        if not isinstance(edge, dict) or edge.get("standing") != "accepted":
            continue
        relation = edge.get("relation")
        if relation not in ("implements", "verifies"):
            continue
        source, target = edge.get("source"), edge.get("target")
        if not isinstance(source, str) or not isinstance(target, str):
            continue
        if target not in nodes:
            continue
        entry: dict[str, Any] = {"edge": edge_id, "relation": relation, "source": source, "target": target}
        if relation == "implements":
            subject = next((s for s, info in subjects.items()
                            if info.get("kind") == "function" and map_function(s) == source), None)
            if subject is None:
                entry.update(status="unknown", reason="declared function is not in the measured universe")
                if not complete:
                    entry["uncertainty"] = "partial receipt"
            else:
                linked_functions.add(subject)
                tests_hit = sorted(t for t, obs in tests.items()
                                   if isinstance(obs, dict) and subject in obs.get("functions", []))
                if tests_hit:
                    entry.update(status="exercised", subject=subject, tests=tests_hit,
                                 witness={"subject": subject, "span": _span_for(subject, receipt), "tests": tests_hit})
                elif subject in shared_covered:
                    entry.update(status="shared-only", subject=subject, tests=[],
                                 witness={"subject": subject, "span": _span_for(subject, receipt)})
                    if complete:
                        unexercised.append(entry)
                elif subject in covered:
                    entry.update(status="exercised", subject=subject, tests=[],
                                 witness={"subject": subject, "span": _span_for(subject, receipt)})
                elif complete:
                    entry.update(status="unexercised", subject=subject, tests=[],
                                 witness={"subject": subject, "span": _span_for(subject, receipt)})
                    unexercised.append(entry)
                else:
                    entry.update(status="unknown", subject=subject, tests=[],
                                 reason="partial or stale evidence cannot establish absence")
            declared.append(entry)
        else:
            graph_test = map_test(source) if isinstance(source, str) else None
            test_id: str | None
            if isinstance(source, str) and source in tests:
                test_id = source
            else:
                matching = [t_id for t_id in tests if map_test(t_id) == graph_test] if graph_test else []
                test_id = str(matching[0]) if len(matching) == 1 else None
            if test_id is None:
                entry.update(status="unknown", reason="declared test has no matching execution observation")
                if complete and source in nodes:
                    # A declared test that did not run in a complete full-suite run is unexercised.
                    entry["status"] = "unexercised"
                    entry["reason"] = "declared test did not run"
                    unexercised.append(entry)
            else:
                linked_tests.add(test_id)
                observation = tests[test_id]
                assert isinstance(observation, dict)
                hit_functions = [s for s in observation.get("functions", []) if isinstance(s, str)]
                relevant = [s for s in hit_functions if s in linked_functions]
                witness_subjects = hit_functions or [s for kind in SUBJECT_KINDS for s in observation.get(kind, [])]
                if relevant:
                    entry.update(status="exercised", test=test_id, subjects=sorted(relevant),
                                 witness={"test": test_id, "subjects": sorted(relevant),
                                          "status": observation.get("status")})
                elif hit_functions:
                    entry.update(status="incidental", test=test_id, subjects=sorted(hit_functions),
                                 witness={"test": test_id, "subjects": sorted(hit_functions)},
                                 reason="test executed functions without a declared implementation path to this target")
                elif witness_subjects:
                    entry.update(status="exercised", test=test_id, subjects=sorted(witness_subjects),
                                 witness={"test": test_id, "subjects": sorted(witness_subjects)})
                elif complete:
                    entry.update(status="no-execution", test=test_id, subjects=[],
                                 witness={"test": test_id, "status": observation.get("status")})
                    unexercised.append(entry)
                else:
                    entry.update(status="unknown", test=test_id,
                                 reason="partial or stale evidence cannot establish absence")
            declared.append(entry)
    for subject, info in sorted(subjects.items()):
        if info.get("kind") != "function" or subject in linked_functions:
            continue
        tests_hit = sorted(t for t, obs in tests.items()
                           if isinstance(obs, dict) and subject in obs.get("functions", []))
        if not tests_hit:
            continue
        graph_function = map_function(subject)
        undeclared[subject] = {
            "subject": subject,
            "span": _span_for(subject, receipt),
            "tests": tests_hit,
            "graph": graph_function,
            "relation": "executes",
            "status": "observed-not-declared",
            "incidental": True,
        }
    # Statements and branches inherit the function's declared link for uncovered checks.
    function_ranges: list[tuple[str, int, int, str]] = []
    for subject, info in subjects.items():
        if info.get("kind") != "function":
            continue
        span = info.get("span", {})
        if isinstance(span, dict) and isinstance(span.get("path"), str):
            start = span.get("start_line", span.get("line", 0))
            end = span.get("end_line", start)
            if isinstance(start, int) and isinstance(end, int):
                function_ranges.append((span["path"], start, end, subject))
    def owner_function(subject: str) -> str | None:
        info = subjects[subject]
        span = info.get("span") or info.get("branch_span") or {}
        path = info.get("path") or (span.get("path") if isinstance(span, dict) else None)
        line = span.get("start_line", span.get("line")) if isinstance(span, dict) else None
        if not isinstance(path, str) or not isinstance(line, int):
            return None
        matches = [f for p, start, end, f in function_ranges if p == path and start <= line <= end]
        return max(matches, key=lambda f: subjects[f].get("span", {}).get("start_line", 0)) if matches else None
    uncovered: list[dict[str, Any]] = []
    unknown_subjects: list[dict[str, Any]] = []
    for subject, info in sorted(subjects.items()):
        kind = info.get("kind")
        if kind == "branch":
            continue
        if subject in covered or subject in shared_covered:
            continue
        item = {
            "subject": subject,
            "kind": kind,
            "span": _span_for(subject, receipt),
            "owner": owner_function(subject),
        }
        if complete:
            uncovered.append(item)
        else:
            unknown_subjects.append(dict(item, reason="partial or stale evidence cannot establish global absence"))
    return {
        "status": "complete" if complete else "partial",
        "reasons": sorted(set(reasons)),
        "validation": validation,
        "declared": declared,
        "declared_without_exercise": unexercised,
        "undeclared_execution": list(undeclared.values()),
        "uncovered_subjects": uncovered,
        "unknown_subjects": unknown_subjects,
        "accepted_links_created": [],
        "observations": {
            "executes": [
                {"source": test_id, "relation": "executes", "target": subject, "standing": "observed"}
                for subject, tests_hit in sorted(attribute(receipt)["subjects"].items())
                for test_id in tests_hit
            ],
            "exercises": [
                {"source": test_id, "relation": "exercises", "target": outcome_id, "standing": "observed"}
                for test_id, observation in sorted(tests.items())
                if isinstance(observation, dict)
                for outcome_id in observation.get("branches", [])
            ],
        },
        "witnesses": {
            item["subject"]: {
                "span": item.get("span"),
                "tests": [t_id for t_id, obs in tests.items()
                          if isinstance(obs, dict) and item["subject"] in obs.get("branches", [])],
                "kind": item["kind"],
            }
            for item in uncovered + unknown_subjects
        },
    }


def _coverage_counts(receipt: Mapping[str, Any]) -> dict[str, Any]:
    by_kind = _universe_by_kind(receipt)
    covered = _covered_subjects(receipt, include_shared=True)
    test_covered = _covered_subjects(receipt, include_shared=False)
    result: dict[str, Any] = {}
    for label, kind in (("functions", "function"), ("statements", "statement"), ("branches", "branch-outcome")):
        total = len(by_kind[kind])
        hit = len(by_kind[kind] & covered)
        hit_by_tests = len(by_kind[kind] & test_covered)
        result[label] = {
            "total": total,
            "covered": hit,
            "covered_by_tests": hit_by_tests,
            "uncovered": total - hit,
            "ratio": (hit / total) if total else None,
        }
    return result


def _subject_covered(receipt: Mapping[str, Any], subject: str) -> bool:
    return subject in _covered_subjects(receipt, include_shared=True)


def _subject_path(subject: str, receipt: Mapping[str, Any]) -> str | None:
    info = _universe_subjects(receipt.get("universe", {})).get(subject)
    if not info:
        return None
    path = info.get("path")
    if isinstance(path, str):
        return path
    span = info.get("span")
    if isinstance(span, dict) and isinstance(span.get("path"), str):
        return str(span["path"])
    return None


def _match_any(value: str | None, patterns: object) -> bool:
    if value is None or not isinstance(patterns, list):
        return False
    return any(isinstance(pattern, str) and fnmatch.fnmatchcase(value, pattern) for pattern in patterns)


def _policy_exclusions(policy: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(policy, dict):
        return []
    raw = policy.get("exclusions", [])
    if isinstance(raw, dict):
        return [{"pattern": pattern, "reason": reason}
                for pattern, reason in raw.items() if isinstance(pattern, str) and isinstance(reason, str)]
    if isinstance(raw, list):
        result = []
        for item in raw:
            if isinstance(item, dict) and isinstance(item.get("pattern"), str):
                result.append({"pattern": item["pattern"],
                               "reason": item.get("reason") if isinstance(item.get("reason"), str) else ""})
        return result
    return []


def _excluded(subject: str, receipt: Mapping[str, Any], exclusions: Sequence[Mapping[str, Any]]) -> str | None:
    path = _subject_path(subject, receipt)
    for item in exclusions:
        pattern = item.get("pattern")
        if not isinstance(pattern, str):
            continue
        if fnmatch.fnmatchcase(subject, pattern) or (path is not None and fnmatch.fnmatchcase(path, pattern)):
            return str(item.get("reason", ""))
    return None


def compare_receipts(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    root: Path | None = None,
    baseline_root: Path | None = None,
    candidate_root: Path | None = None,
    policy: Mapping[str, Any] | None = None,
    changed_paths: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Compare a pinned baseline with a candidate and evaluate reviewed admission rules."""
    base_root = baseline_root if baseline_root is not None else root
    cand_root = candidate_root if candidate_root is not None else root
    base_validation = _require_valid(baseline, base_root)
    cand_validation = _require_valid(candidate, cand_root)
    base_subjects = _universe_subjects(baseline["universe"])
    cand_subjects = _universe_subjects(candidate["universe"])
    base_covered = _covered_subjects(baseline, include_shared=True)
    cand_covered = _covered_subjects(candidate, include_shared=True)
    base_path = {subject: _subject_path(subject, baseline) for subject in base_subjects}
    cand_path = {subject: _subject_path(subject, candidate) for subject in cand_subjects}
    # Conservative move detection: same qualified function name at a different path/span.
    base_functions = {info.get("qualname", subject): subject
                      for subject, info in base_subjects.items() if info.get("kind") == "function"}
    cand_functions = {info.get("qualname", subject): subject
                      for subject, info in cand_subjects.items() if info.get("kind") == "function"}
    moved: list[dict[str, Any]] = []
    moved_base: set[str] = set()
    moved_cand: set[str] = set()
    for qualname in sorted(set(base_functions) & set(cand_functions)):
        old, new = base_functions[qualname], cand_functions[qualname]
        old_info, new_info = base_subjects[old], cand_subjects[new]
        old_span, new_span = old_info.get("span"), new_info.get("span")
        old_path, new_path = base_path.get(old), cand_path.get(new)
        if old != new or old_path != new_path or (old_span != new_span):
            if old_path != new_path or old != new:
                moved.append({"subject": new, "baseline_subject": old, "qualname": qualname,
                              "baseline_path": old_path, "candidate_path": new_path})
                moved_base.add(old)
                moved_cand.add(new)
                # Conservative: mark contained statements/branches as moved too.
                for subjects, path, container in (
                    (base_subjects, old_path, old), (cand_subjects, new_path, new)
                ):
                    span = subjects[container].get("span", {})
                    if not isinstance(span, dict):
                        continue
                    start = span.get("start_line", span.get("line", 0))
                    end = span.get("end_line", start)
                    if not isinstance(start, int) or not isinstance(end, int):
                        continue
                    for subject, info in subjects.items():
                        if info.get("kind") == "function":
                            continue
                        sspan = info.get("span") or info.get("branch_span") or {}
                        if not isinstance(sspan, dict):
                            continue
                        line = sspan.get("start_line", sspan.get("line"))
                        if _subject_path(subject, baseline if container == old else candidate) == path and isinstance(line, int) and start <= line <= end:
                            if container == old:
                                moved_base.add(subject)
                            else:
                                moved_cand.add(subject)
    lost_coverage: list[dict[str, Any]] = []
    newly_uncovered_branches: list[dict[str, Any]] = []
    new_branches_uncovered: list[dict[str, Any]] = []
    pre_existing_gaps: list[dict[str, Any]] = []
    gained_coverage: list[dict[str, Any]] = []
    for subject in sorted(set(base_subjects) | set(cand_subjects)):
        in_base, in_cand = subject in base_subjects, subject in cand_subjects
        if subject in moved_base or subject in moved_cand:
            continue
        kind = (cand_subjects.get(subject) or base_subjects.get(subject) or {}).get("kind")
        if kind == "branch":
            continue
        item = {
            "subject": subject,
            "kind": kind,
            "baseline_path": base_path.get(subject),
            "candidate_path": cand_path.get(subject),
            "span": _span_for(subject, candidate) if in_cand else _span_for(subject, baseline),
        }
        if in_base and in_cand:
            was, now = subject in base_covered, subject in cand_covered
            if was and not now:
                lost_coverage.append(item)
                if kind == "branch-outcome":
                    newly_uncovered_branches.append(item)
            elif not was and now:
                gained_coverage.append(item)
            elif not was and not now:
                pre_existing_gaps.append(item)
        elif in_base and not in_cand:
            if subject in base_covered:
                lost_coverage.append(dict(item, reason="subject removed from candidate"))
        elif in_cand and not in_base:
            if subject not in cand_covered:
                pre_existing_gaps.append(dict(item, reason="new subject uncovered"))
                if kind == "branch-outcome":
                    new_branches_uncovered.append(dict(item, reason="new branch outcome uncovered"))
    base_files = baseline["source"]["files"]
    cand_files = candidate["source"]["files"]
    changed_files = sorted(
        set(changed_paths or [])
        | {p for p in set(base_files) | set(cand_files) if base_files.get(p) != cand_files.get(p)}
    )
    exclusions = _policy_exclusions(policy)
    excluded_items: list[dict[str, Any]] = []
    def partition(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        kept = []
        for item in items:
            reason = _excluded(str(item["subject"]), candidate, exclusions)
            if reason is not None:
                excluded_items.append(dict(item, reason=reason))
            else:
                kept.append(item)
        return kept
    lost_coverage = partition(lost_coverage)
    newly_uncovered_branches = partition(newly_uncovered_branches)
    new_branches_uncovered = partition(new_branches_uncovered)
    pre_existing_gaps = partition(pre_existing_gaps)
    unknowns: list[dict[str, Any]] = []
    for label, validation, receipt in (("baseline", base_validation, baseline),
                                       ("candidate", cand_validation, candidate)):
        if validation["stale"]:
            unknowns.append({"receipt": label, "reason": "stale evidence",
                             "files": validation["stale_files"], "revision": validation["stale_revision"]})
        universe = receipt["universe"]
        assert isinstance(universe, dict)
        run = receipt["run"]
        assert isinstance(run, dict)
        if universe.get("status") != "complete":
            unknowns.append({"receipt": label, "reason": f"universe {universe.get('status')}"})
        if not run.get("complete"):
            unknowns.append({"receipt": label, "reason": "run incomplete"})
        if run.get("scope") != "full-suite":
            unknowns.append({"receipt": label, "reason": "focused run cannot establish global absence"})
        for reason in run.get("unmeasured", []):
            unknowns.append({"receipt": label, "reason": str(reason)})
    base_counts, cand_counts = _coverage_counts(baseline), _coverage_counts(candidate)
    findings: dict[str, list[dict[str, Any]]] = {
        "lost_coverage": lost_coverage,
        "newly_uncovered_branches": newly_uncovered_branches,
        "new_branches_uncovered": new_branches_uncovered,
        "pre_existing_gaps": pre_existing_gaps,
        "stale_evidence": [u for u in unknowns if u.get("reason") == "stale evidence"],
        "missing_evidence": [u for u in unknowns if u.get("reason") in ("run incomplete", "universe unavailable", "universe partial")],
    }
    # Changed-code gaps are kept separate so projects can require changed-code
    # coverage without imposing a universal threshold on historical gaps.
    changed_code_gaps = [
        item for item in pre_existing_gaps + newly_uncovered_branches + new_branches_uncovered
        if _match_any(item.get("candidate_path"), changed_files)
    ]
    findings["changed_code_gaps"] = changed_code_gaps
    mode = policy.get("mode", "report") if isinstance(policy, dict) else "report"
    if mode not in ("report", "admit"):
        raise ValueError("policy mode must be report or admit")
    rules = policy.get("rules", []) if isinstance(policy, dict) else []
    if not isinstance(rules, list):
        raise ValueError("policy rules must be an array")
    violations: list[dict[str, Any]] = []
    waived: list[dict[str, Any]] = []
    def match_rule(rule: Mapping[str, Any], finding: str, item: Mapping[str, Any]) -> bool:
        if rule.get("finding") != finding:
            return False
        paths = rule.get("paths")
        subjects = rule.get("subjects")
        if paths is not None and not _match_any(str(item.get("candidate_path") or item.get("baseline_path") or ""), paths):
            return False
        if subjects is not None and not _match_any(str(item.get("subject", "")), subjects):
            return False
        return True
    if mode == "admit":
        # newly_uncovered_branches is a drill-down view of lost_coverage; do not
        # block the same branch twice under two names.
        default_block = ["lost_coverage", "new_branches_uncovered",
                         "stale_evidence", "missing_evidence"]
        if policy and policy.get("changed_only"):
            default_block.append("changed_code_gaps")
        for finding in default_block:
            if finding == "changed_code_gaps":
                # Avoid duplicate reporting of changed-code findings already blocked above.
                continue
            for item in findings.get(finding, []):
                aliases = [finding]
                if finding == "lost_coverage" and item.get("kind") == "branch-outcome":
                    aliases.append("newly_uncovered_branches")
                allow = [r for r in rules if isinstance(r, dict) and r.get("allow") is True
                         and any(match_rule(r, alias, item) for alias in aliases)]
                block = [r for r in rules if isinstance(r, dict) and r.get("allow") is False
                         and any(match_rule(r, alias, item) for alias in aliases)]
                if block:
                    violations.append({"finding": finding, "item": item,
                                       "rule": block[0].get("id"), "reason": block[0].get("reason")})
                elif allow:
                    waived.append({"finding": finding, "item": item,
                                   "rule": allow[0].get("id"), "reason": allow[0].get("reason")})
                else:
                    violations.append({"finding": finding, "item": item, "rule": "default",
                                       "reason": "unwaived admission finding"})
        if policy and policy.get("changed_only"):
            for item in changed_code_gaps:
                # Already reported through the specific finding lists when present.
                if any(item is existing for finding in ("lost_coverage", "newly_uncovered_branches", "new_branches_uncovered")
                       for existing in findings[finding]):
                    continue
                allow = [r for r in rules if isinstance(r, dict) and r.get("allow") is True
                         and any(match_rule(r, finding, item) for finding in ("changed_code_gaps", "pre_existing_gaps"))]
                if allow:
                    waived.append({"finding": "changed_code_gaps", "item": item,
                                   "rule": allow[0].get("id"), "reason": allow[0].get("reason")})
                else:
                    violations.append({"finding": "changed_code_gaps", "item": item, "rule": "default",
                                       "reason": "uncovered changed code"})
        thresholds = policy.get("thresholds", {}) if isinstance(policy, dict) else {}
        if isinstance(thresholds, dict):
            for kind, minimum in thresholds.items():
                if kind not in cand_counts or not isinstance(minimum, (int, float)):
                    continue
                ratio = cand_counts[kind]["ratio"]
                if ratio is None or ratio < minimum:
                    violations.append({"finding": "threshold", "kind": kind, "minimum": minimum,
                                       "actual": ratio, "rule": "thresholds",
                                       "reason": "coverage ratio below reviewed threshold"})
    else:
        for finding, items in findings.items():
            for item in items:
                allow = [r for r in rules if isinstance(r, dict) and r.get("allow") is True
                         and match_rule(r, finding, item)]
                if allow:
                    waived.append({"finding": finding, "item": item,
                                   "rule": allow[0].get("id"), "reason": allow[0].get("reason")})
    return {
        "status": "complete" if (base_validation["valid"] and cand_validation["valid"]
                                  and not base_validation["stale"] and not cand_validation["stale"]
                                  and baseline["universe"]["status"] == "complete"
                                  and candidate["universe"]["status"] == "complete") else "partial",
        "baseline": {
            "source": baseline["source"], "run": baseline["run"], "coverage": base_counts,
            "validation": base_validation,
        },
        "candidate": {
            "source": candidate["source"], "run": candidate["run"], "coverage": cand_counts,
            "validation": cand_validation,
        },
        "coverage": {"baseline": base_counts, "candidate": cand_counts},
        "trend": {
            kind: {
                "baseline_ratio": base_counts[kind]["ratio"],
                "candidate_ratio": cand_counts[kind]["ratio"],
                "delta": (cand_counts[kind]["ratio"] - base_counts[kind]["ratio"])
                if base_counts[kind]["ratio"] is not None and cand_counts[kind]["ratio"] is not None else None,
                "covered_delta": cand_counts[kind]["covered"] - base_counts[kind]["covered"],
            }
            for kind in ("functions", "statements", "branches")
        },
        "newly_uncovered_branches": newly_uncovered_branches,
        "new_branches_uncovered": new_branches_uncovered,
        "lost_coverage": lost_coverage,
        "gained_coverage": gained_coverage,
        "pre_existing_gaps": pre_existing_gaps,
        "changed_code_gaps": changed_code_gaps,
        "changed_files": changed_files,
        "moved": moved,
        "excluded": excluded_items,
        "unknowns": unknowns,
        "admission": {
            "mode": mode,
            "passed": not violations,
            "violations": violations,
            "waived": waived,
            "policy_version": policy.get("version") if isinstance(policy, dict) else None,
        },
    }


def derive_required_faults(
    changed_subjects: Sequence[Any],
    policy: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Derive required fault families from changed semantic subjects and reviewed policy only."""
    families = (policy or {}).get("families", (policy or {}).get("fault_families", []))
    if not isinstance(families, list):
        raise ValueError("policy families must be an array")
    required: list[dict[str, Any]] = []
    unmapped: list[str] = []
    for change in changed_subjects:
        if isinstance(change, str):
            info: dict[str, Any] = {"id": change}
        elif isinstance(change, Mapping):
            info = dict(change)
        else:
            raise ValueError("changed subject must be a string or object")
        identifier = str(info.get("id") or info.get("subject") or info.get("path") or "")
        path = info.get("path")
        matched = False
        for family in families:
            if not isinstance(family, dict):
                continue
            family_id = family.get("id")
            if not isinstance(family_id, str) or not family_id:
                continue
            subjects = family.get("subjects", [])
            paths = family.get("paths", [])
            selectors = family.get("selectors", [])
            hit = (
                (isinstance(subjects, list) and identifier in subjects)
                or (isinstance(paths, list) and isinstance(path, str)
                    and any(isinstance(p, str) and fnmatch.fnmatchcase(path, p) for p in paths))
                or (isinstance(selectors, list) and any(
                    isinstance(s, str) and (s == identifier or s == info.get("kind")) for s in selectors))
            )
            if hit:
                matched = True
                entry = {
                    "family": family_id,
                    "subject": identifier,
                    "path": path,
                    "operators": family.get("operators", []),
                    "required": bool(family.get("required", True)),
                    "reason": family.get("reason", "reviewed changed-subject policy"),
                }
                if entry not in required:
                    required.append(entry)
        if not matched and identifier:
            unmapped.append(identifier)
    return {
        "required": required,
        "unmapped_subjects": sorted(set(unmapped)),
        "complete": not unmapped,
        "policy_version": policy.get("version") if isinstance(policy, dict) else None,
    }


def prioritize_tests(
    receipt: Mapping[str, Any],
    mutant: Mapping[str, Any],
    *,
    root: Path | None = None,
    allow_discovery: bool = True,
) -> dict[str, Any]:
    """Select tests relevant to a mutant and widen when evidence is stale or incomplete."""
    validation = _require_valid(receipt, root)
    run = receipt["run"]
    assert isinstance(run, dict)
    universe = receipt["universe"]
    assert isinstance(universe, dict)
    subjects = _universe_subjects(universe)
    target = mutant.get("subject")
    if not isinstance(target, str):
        target = mutant.get("function")
    path = mutant.get("path")
    span = mutant.get("span")
    relevant: set[str] = set()
    # Historical campaign subjects may identify a requirement or file instead
    # of the runtime adapter's fully qualified function. Locate a unique actual
    # replacement inside a measured function body before falling back to the
    # entire file. Keep the semantic fault identity unchanged in the result.
    runtime_target = target
    old, new = mutant.get("old"), mutant.get("new")
    if (isinstance(runtime_target, str) and runtime_target not in subjects
            and root is not None and isinstance(path, str)
            and isinstance(old, str) and old and isinstance(new, str) and new and old != new):
        try:
            raw = project.local(root, path).read_bytes()
            original = old.encode("utf8")
        except (OSError, ValueError, UnicodeError):
            raw, original = b"", b""
        if (original and raw.count(original) == 1
                and receipt.get("source", {}).get("files", {}).get(path) == sha256(raw)):
            offset = raw.index(original)
            substitution_start = raw.count(b"\n", 0, offset) + 1
            substitution_end = raw.count(b"\n", 0, offset + len(original.rstrip(b"\r\n"))) + 1
            owners = []
            for subject, info in subjects.items():
                body, declaration = info.get("body"), info.get("span")
                if (info.get("kind") == "function" and info.get("path") == path
                        and isinstance(body, dict) and isinstance(body.get("start_line"), int)
                        and isinstance(body.get("end_line"), int) and isinstance(declaration, dict)
                        and isinstance(declaration.get("start_line"), int)
                        and declaration["start_line"] < substitution_start
                        and body["start_line"] <= substitution_start <= substitution_end <= body["end_line"]):
                    owners.append((body["end_line"] - body["start_line"], subject))
            owners.sort()
            if owners and (len(owners) == 1 or owners[0][0] < owners[1][0]):
                runtime_target = owners[0][1]
    if isinstance(runtime_target, str):
        if runtime_target in subjects:
            # A function includes its statements and branch outcomes.
            if subjects[runtime_target].get("kind") == "function":
                fspan = subjects[runtime_target].get("span", {})
                for subject, info in subjects.items():
                    if info.get("kind") == "function":
                        continue
                    sspan = info.get("span") or info.get("branch_span") or {}
                    fstart = fspan.get("start_line", fspan.get("line")) if isinstance(fspan, dict) else None
                    fend = fspan.get("end_line", fstart) if isinstance(fspan, dict) else None
                    sstart = sspan.get("start_line", sspan.get("line")) if isinstance(sspan, dict) else None
                    if (isinstance(fspan, dict) and isinstance(sspan, dict)
                            and fspan.get("path") == sspan.get("path")
                            and isinstance(fstart, int) and isinstance(fend, int)
                            and isinstance(sstart, int)
                            and fstart <= sstart <= fend):
                        relevant.add(subject)
            relevant.add(runtime_target)
        elif isinstance(path, str):
            for subject, info in subjects.items():
                sspan = info.get("span") or info.get("branch_span") or {}
                if not isinstance(sspan, dict) or sspan.get("path") != path:
                    continue
                if isinstance(span, dict):
                    start = span.get("start_line", span.get("line"))
                    end = span.get("end_line", start)
                    sstart = sspan.get("start_line", sspan.get("line"))
                    send = sspan.get("end_line", sstart)
                    if isinstance(start, int) and isinstance(end, int) and isinstance(sstart, int) and isinstance(send, int):
                        if sstart <= end and start <= send:
                            relevant.add(subject)
                else:
                    relevant.add(subject)
    attribution = attribute(receipt)
    mapping = attribution["subjects"]
    selected: set[str] = set()
    for subject in relevant:
        selected.update(mapping.get(subject, []))
    observed_tests = sorted(str(t) for t in receipt["observations"]["tests"].keys())
    recorded_discovery: dict[str, Any] = (
        run["discovery"] if isinstance(run.get("discovery"), dict) else {}
    )
    recorded_discovered = (
        [str(t) for t in recorded_discovery.get("discovered", [])]
        if isinstance(recorded_discovery.get("discovered"), list) else []
    )
    recorded_complete = bool(recorded_discovery.get("complete")) and run.get("scope") == "full-suite"
    discovery_available = False
    discovered_tests: list[str] = []
    discovery_error: str | None = None
    fresh_discovery_required = False
    if allow_discovery and root is not None:
        try:
            if __package__:
                from . import python_coverage
            else:
                import python_coverage
            found = python_coverage.discover(root)
            discovery_error = found.get("error") if isinstance(found, dict) else None
            raw_tests = found.get("tests", []) if isinstance(found, dict) else []
            if not discovery_error and isinstance(raw_tests, list):
                discovered_tests = [str(t) for t in raw_tests]
                discovery_available = bool(discovered_tests) or not observed_tests
            elif not discovery_error:
                discovery_error = "complete discovery returned no tests"
        except Exception as exc:
            discovery_error = f"discovery unavailable: {exc}"
    elif root is not None and not allow_discovery:
        discovered_tests = recorded_discovered
        discovery_error = None
        fresh_discovery_required = True
        # Inspect only recorded test file digests; never import project code here.
        digests = run.get("test_digests") if isinstance(run.get("test_digests"), dict) else {}
        if digests:
            for rel, expected in digests.items():
                if not isinstance(rel, str) or not isinstance(expected, str):
                    continue
                try:
                    path = project.local(root, rel)
                    actual = sha256(path.read_bytes()) if path.is_file() else None
                except (OSError, ValueError):
                    actual = None
                if actual != expected:
                    fresh_discovery_required = True
                    break
    else:
        discovery_error = "project root unavailable for complete discovery"
    if allow_discovery:
        current_tests = discovered_tests if discovery_available else observed_tests
    else:
        current_tests = recorded_discovered if recorded_discovered else observed_tests
    new_tests = sorted(set(current_tests) - set(observed_tests)) if discovery_available else []
    missing_tests = sorted(set(observed_tests) - set(current_tests)) if discovery_available else []
    widen = False
    widen_reasons: list[str] = []
    if validation["stale"]:
        widen = True
        widen_reasons.append("stale execution evidence")
    if universe.get("status") != "complete":
        widen = True
        widen_reasons.append("incomplete measured universe")
    if not run.get("complete"):
        widen = True
        widen_reasons.append("incomplete run")
    if run.get("scope") != "full-suite":
        widen = True
        widen_reasons.append("focused run cannot exclude unrelated tests")
    if not relevant:
        widen = True
        widen_reasons.append("mutant subject is not mapped to an observed subject")
    if runtime_target != target:
        shared_functions = set(attribution["unattributed"]["functions"])
        for observation in attribution["shared"].values():
            shared_functions.update(observation["functions"])
        if runtime_target in shared_functions:
            widen = True
            widen_reasons.append("located function has execution without per-test attribution")
    if not selected and relevant:
        # A runnable mutant whose subject was measured but never executed is a
        # survivor obligation, not a reason to silently drop it. Confirm with a
        # wider replay before classification.
        widen = True
        widen_reasons.append("subject was not exercised by the selected tests")
    if allow_discovery and root is not None:
        if not discovery_available:
            widen = True
            widen_reasons.append(discovery_error or "complete discovery unavailable")
        elif new_tests or missing_tests:
            widen = True
            widen_reasons.append("suite membership changed since collection")
    elif not allow_discovery and root is not None:
        if not recorded_complete:
            widen = True
            widen_reasons.append("recorded discovery is incomplete")
        if widen:
            fresh_discovery_required = True
            widen_reasons.append("fresh discovery required in explicit trusted execution")
    omitted_tests = sorted(set(current_tests) - selected) if widen else []
    confirmation_pending = bool(
        allow_discovery and widen and (not discovery_available or not current_tests) and root is not None
    )
    return {
        "mutant": mutant.get("id"),
        "subject": target,
        "relevant_subjects": sorted(relevant),
        "tests": sorted(current_tests) if widen else sorted(selected),
        "widen": widen,
        "widen_reasons": widen_reasons,
        "uncovered": bool(relevant) and not selected,
        "full_suite": sorted(current_tests),
        "observed_tests": observed_tests,
        "discovered_tests": discovered_tests,
        "omitted_tests": omitted_tests,
        "new_tests": new_tests,
        "discovery_available": discovery_available,
        "discovery_error": discovery_error,
        "fresh_discovery_required": fresh_discovery_required,
        "confirmation_pending": confirmation_pending,
    }


def _validate_record(record: object, inventory: Sequence[str], label: str) -> tuple[bool, str]:
    if not isinstance(record, dict):
        return False, f"{label} execution record is missing"
    if record.get("run_complete") is not True:
        return False, f"{label} execution record is missing run_complete"
    expected = set(inventory)
    for field in ("selected", "started", "completed"):
        values = record.get(field)
        if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
            return False, f"{label} execution record lacks {field} IDs"
        if set(values) != expected:
            return False, f"{label} execution {field} IDs disagree with replay inventory"
    results = record.get("results")
    if not isinstance(results, dict) or set(results) != expected:
        return False, f"{label} execution results disagree with replay inventory"
    for test_id, observation in results.items():
        if not isinstance(observation, dict) or observation.get("status") not in OUTCOME_STATUSES:
            return False, f"{label} execution result for {test_id} has no explicit status"
    return True, ""


def _validate_witness_result(
    witness: object,
    control: Mapping[str, Any],
    mutant: Mapping[str, Any],
    inventory: Sequence[str],
) -> tuple[bool, str]:
    if not isinstance(witness, dict):
        return False, "kill lacks a distinguishing test witness"
    test_id = witness.get("test")
    if not isinstance(test_id, str) or test_id not in set(inventory):
        return False, "witness test is absent from the replay inventory"
    control_results = control.get("results")
    mutant_results = mutant.get("results")
    if not isinstance(control_results, dict) or not isinstance(mutant_results, dict):
        return False, "execution results are missing"
    control_result = control_results.get(test_id)
    mutant_result = mutant_results.get(test_id)
    if not isinstance(control_result, dict) or control_result.get("status") != "passed":
        return False, "witness test did not pass on the control"
    if not isinstance(mutant_result, dict) or mutant_result.get("status") not in ("failed", "error"):
        return False, "witness test did not fail on the mutant"
    failure = mutant_result.get("failure")
    if not isinstance(failure, dict) or not all(
        isinstance(failure.get(key), str) for key in ("kind", "type", "message")
    ):
        return False, "mutant failure record is missing"
    witness_failure = witness.get("failure")
    if not isinstance(witness_failure, dict) or witness_failure != failure:
        return False, "witness failure does not match the mutant result"
    if witness.get("control_status") not in (None, "passed"):
        return False, "witness control status disagrees with the control result"
    if witness.get("mutant_status") not in (None, mutant_result.get("status")):
        return False, "witness mutant status disagrees with the mutant result"
    return True, ""


def _validate_discovery_authority(
    receipt: Mapping[str, Any] | None,
    observation: Mapping[str, Any],
    confirmation: Mapping[str, Any] | None,
    inventory: Sequence[str],
    test_digests: Mapping[str, Any],
) -> tuple[bool, str]:
    if receipt is None:
        return True, ""
    receipt_run: dict[str, Any] = receipt["run"] if isinstance(receipt.get("run"), dict) else {}
    receipt_digests: dict[str, Any] = (
        receipt_run["test_digests"] if isinstance(receipt_run.get("test_digests"), dict) else {}
    )
    for path, digest in receipt_digests.items():
        if test_digests.get(path) != digest:
            return False, "observation changed a test digest from the original receipt"
    receipt_discovery: dict[str, Any] = (
        receipt_run["discovery"] if isinstance(receipt_run.get("discovery"), dict) else {}
    )
    receipt_discovered = (
        [str(t) for t in receipt_discovery.get("discovered", [])]
        if receipt_discovery.get("complete") is True and isinstance(receipt_discovery.get("discovered"), list)
        else None
    )
    discovery = (
        confirmation.get("discovery") if isinstance(confirmation, dict)
        else observation.get("discovery")
    )
    scope = discovery.get("scope") if isinstance(discovery, dict) else None
    discovery_inventory = (
        [str(item) for item in discovery.get("inventory", [])]
        if isinstance(discovery, dict) and isinstance(discovery.get("inventory"), list)
        and all(isinstance(item, str) for item in discovery["inventory"])
        else None
    )
    selected_scope = (
        confirmation is None and scope == "selected" and discovery is not None
        and isinstance(discovery, dict) and discovery.get("complete") is True
        and discovery_inventory is not None
    )
    if selected_scope:
        assert discovery_inventory is not None
        if not set(inventory) <= set(discovery_inventory):
            return False, "selected tests are outside the independently established discovery inventory"
        if receipt_discovered is not None and not set(receipt_discovered) <= set(discovery_inventory):
            return False, "selected discovery inventory omits tests from the complete receipt discovery"
        if receipt_discovered is not None and scope == "selected" and set(discovery_inventory) != set(receipt_discovered):
            return False, "selected scope discovery inventory differs from the receipt discovery"
        if set(test_digests) - set(receipt_digests):
            return False, "selected scope cannot add unrecorded test files"
        return True, ""
    if receipt_discovered is not None:
        if not set(receipt_discovered) <= set(inventory):
            return False, "replay inventory omits tests from the complete receipt discovery"
    has_extra = bool(
        receipt_discovered is None
        or set(inventory) - set(receipt_discovered)
        or set(test_digests) - set(receipt_digests)
    )
    if has_extra:
        if (not isinstance(discovery, dict) or discovery.get("complete") is not True
                or discovery_inventory is None
                or set(discovery_inventory) != set(inventory)):
            return False, "widened replay lacks complete independent discovery authority"
    elif isinstance(discovery, dict) and discovery.get("complete") is True:
        if discovery_inventory is None or set(discovery_inventory) != set(inventory):
            return False, "recorded discovery inventory disagrees with the replay"
    return True, ""


def _validate_binding(
    receipt: Mapping[str, Any] | None,
    mutant: Mapping[str, Any],
    observation: Mapping[str, Any],
    root: Path | None,
    confirmation: Mapping[str, Any] | None = None,
) -> tuple[bool, str]:
    descriptor = observation.get("descriptor")
    if not isinstance(descriptor, dict):
        return False, "missing concrete mutant descriptor"
    for key in ("id", "path", "old", "new"):
        value = descriptor.get(key)
        if not isinstance(value, str) or not value:
            return False, f"mutant descriptor is missing {key}"
    if isinstance(mutant.get("id"), str) and descriptor.get("id") != mutant.get("id"):
        return False, "mutant descriptor ID does not match the required mutant"
    for key in ("path", "old", "new", "subject", "family"):
        expected = mutant.get(key)
        if isinstance(expected, str) and expected and descriptor.get(key) != expected:
            return False, f"mutant descriptor {key} does not match the required mutant"
    if mutant.get("path") is not None and descriptor.get("path") != mutant.get("path"):
        return False, "mutant descriptor path does not match the required mutant"
    source_digests = observation.get("source_digests")
    if not isinstance(source_digests, dict):
        return False, "missing source digests"
    for key in ("original", "mutant", "file_original", "file_mutant"):
        if not _is_hex_digest(source_digests.get(key)):
            return False, f"missing or invalid source digest {key}"
    if source_digests.get("original") == source_digests.get("mutant"):
        return False, "original and mutant source digests are identical"
    if source_digests.get("file_original") == source_digests.get("file_mutant"):
        return False, "original and mutant file digests are identical"
    test_digests = observation.get("test_digests")
    if not isinstance(test_digests, dict) or not test_digests:
        return False, "missing test digests"
    for path, digest in test_digests.items():
        if not isinstance(path, str) or not _is_hex_digest(digest):
            return False, "invalid test digest entry"
    if receipt is not None:
        receipt_source: dict[str, Any] = (
            receipt["source"] if isinstance(receipt.get("source"), dict) else {}
        )
        if isinstance(receipt_source.get("digest"), str) and source_digests.get("original") != receipt_source.get("digest"):
            return False, "observation source digest does not match the receipt"
        files: dict[str, Any] = (
            receipt_source["files"] if isinstance(receipt_source.get("files"), dict) else {}
        )
        path_value = descriptor.get("path")
        if isinstance(path_value, str) and isinstance(files.get(path_value), str):
            if source_digests.get("file_original") != files.get(path_value):
                return False, "original file digest does not match the receipt"
        run: dict[str, Any] = receipt["run"] if isinstance(receipt.get("run"), dict) else {}
        receipt_digests: dict[str, Any] = (
            run["test_digests"] if isinstance(run.get("test_digests"), dict) else {}
        )
        if not receipt_digests:
            return False, "receipt lacks test digests"
    control_record = observation.get("control")
    mutant_record = observation.get("mutant")
    if isinstance(control_record, dict):
        if control_record.get("source_digest") != source_digests.get("original"):
            return False, "control execution source digest does not match the observation"
        if control_record.get("test_digests") != test_digests:
            return False, "control execution test digests do not match the observation"
    if isinstance(mutant_record, dict):
        if mutant_record.get("source_digest") != source_digests.get("mutant"):
            return False, "mutant execution source digest does not match the observation"
        if mutant_record.get("test_digests") != test_digests:
            return False, "mutant execution test digests do not match the observation"
    if confirmation is not None:
        confirmation_digests = confirmation.get("test_digests")
        if not isinstance(confirmation_digests, dict) or confirmation_digests != test_digests:
            return False, "confirmation test digests do not match the observation"
        if confirmation.get("source_digest") not in (None, source_digests.get("original")):
            return False, "confirmation source digest does not match the observation"
    if root is not None:
        for path, expected in test_digests.items():
            try:
                test_file = project.local(root, path)
                actual = sha256(test_file.read_bytes()) if test_file.is_file() else None
            except (OSError, ValueError):
                actual = None
            if actual != expected:
                return False, f"test digest does not match current input {path}"
        path_value = descriptor.get("path")
        old = descriptor.get("old")
        new = descriptor.get("new")
        if isinstance(path_value, str) and isinstance(old, str) and isinstance(new, str):
            try:
                raw = project.local(root, path_value).read_bytes()
                text = raw.decode("utf8")
            except (OSError, ValueError, UnicodeDecodeError):
                return False, "mutant source cannot be read for binding"
            if text.count(old) != 1:
                return False, "mutant substitution does not match the source exactly once"
            if sha256(raw) != source_digests.get("file_original"):
                return False, "original file digest does not match the source input"
            changed = text.replace(old, new, 1)
            if sha256(changed.encode("utf8")) != source_digests.get("file_mutant"):
                return False, "mutant file digest does not match the required substitution"
    return True, ""


def _validate_confirmation(
    receipt: Mapping[str, Any] | None,
    mutant: Mapping[str, Any],
    observation: Mapping[str, Any],
    root: Path | None,
) -> tuple[str, str]:
    confirmation = observation.get("confirmation")
    if not isinstance(confirmation, dict):
        return "pending", "missing replay confirmation evidence"
    if confirmation.get("completed") is not True:
        return "pending", "replay confirmation was not completed"
    if confirmation.get("run_complete") is not True:
        return "unverified", "replay confirmation is missing run_complete"
    outcome = confirmation.get("outcome")
    if outcome not in ("survived", "killed"):
        return "pending" if outcome is None else "unverified", "replay outcome is not conclusive"
    inventory = confirmation.get("inventory")
    if (not isinstance(inventory, list) or not inventory
            or any(not isinstance(item, str) or not item for item in inventory)
            or len(set(inventory)) != len(inventory)):
        return "unverified", "replay inventory is missing, empty or duplicated"
    selected = confirmation.get("selected_tests")
    executed = confirmation.get("executed_tests")
    if (not isinstance(selected, list) or not isinstance(executed, list)
            or any(not isinstance(item, str) for item in selected)
            or any(not isinstance(item, str) for item in executed)):
        return "unverified", "replay selected or executed IDs are missing"
    if set(selected) != set(inventory) or set(executed) != set(inventory):
        return "unverified", "replay did not select and execute the complete inventory"
    control = confirmation.get("control")
    mutant_record = confirmation.get("mutant")
    for record, label in ((control, "control"), (mutant_record, "mutant")):
        valid, reason = _validate_record(record, inventory, label)
        if not valid:
            return "unverified", reason
    assert isinstance(control, dict) and isinstance(mutant_record, dict)
    control_digests = control.get("test_digests")
    mutant_digests = mutant_record.get("test_digests")
    if (not isinstance(control_digests, dict) or not isinstance(mutant_digests, dict)
            or control_digests != mutant_digests or confirmation.get("test_digests") != control_digests):
        return "unverified", "replay test digests are missing or inconsistent"
    if (observation.get("control") != control or observation.get("mutant") != mutant_record):
        return "unverified", "final replay execution records were not preserved"
    if (observation.get("selected_tests") != confirmation.get("selected_tests")
            or observation.get("executed_tests") != confirmation.get("executed_tests")):
        return "unverified", "final replay selected or executed IDs were not preserved"
    for test_id in inventory:
        if control["results"][test_id].get("status") != "passed":
            return "unverified", f"control did not pass {test_id} in the replay"
    if outcome == "survived":
        for test_id in inventory:
            if mutant_record["results"][test_id].get("status") != "passed":
                return "unverified", f"mutant did not pass {test_id} in the replay"
    else:
        witness = confirmation.get("witness") or observation.get("witness")
        valid, reason = _validate_witness_result(witness, control, mutant_record, inventory)
        if not valid:
            return "unverified", reason
        if observation.get("witness") != witness:
            return "unverified", "confirmation witness was not preserved"
    test_digests = observation.get("test_digests")
    if not isinstance(test_digests, dict):
        return "unverified", "missing test digests"
    valid, reason = _validate_discovery_authority(
        receipt, observation, confirmation, inventory, test_digests
    )
    if not valid:
        return "unverified", reason
    valid, reason = _validate_binding(receipt, mutant, observation, root, confirmation)
    if not valid:
        return "unverified", reason
    return "valid", ""


def _validate_kill(
    receipt: Mapping[str, Any] | None,
    mutant: Mapping[str, Any],
    observation: Mapping[str, Any],
    root: Path | None,
) -> tuple[bool, str]:
    confirmation = observation.get("confirmation")
    if isinstance(confirmation, dict) and confirmation.get("completed") is True:
        status, reason = _validate_confirmation(receipt, mutant, observation, root)
        if status != "valid":
            return False, reason
        if confirmation.get("outcome") != "killed":
            return False, "confirmation outcome is not a kill"
        return True, ""
    control = observation.get("control")
    mutant_record = observation.get("mutant")
    if not isinstance(control, dict) or not isinstance(mutant_record, dict):
        return False, "control or mutant execution records are missing"
    inventory = control.get("selected")
    if not isinstance(inventory, list) or not inventory or any(not isinstance(item, str) for item in inventory):
        return False, "control execution inventory is missing"
    if mutant_record.get("selected") != inventory:
        return False, "control and mutant inventories disagree"
    for record, label in ((control, "control"), (mutant_record, "mutant")):
        valid, reason = _validate_record(record, inventory, label)
        if not valid:
            return False, reason
    for test_id, result in control["results"].items():
        if result.get("status") != "passed":
            return False, f"control was not clean: {test_id} did not pass"
    valid, reason = _validate_witness_result(observation.get("witness"), control, mutant_record, inventory)
    if not valid:
        return False, reason
    test_digests = observation.get("test_digests")
    if not isinstance(test_digests, dict):
        return False, "missing test digests"
    valid, reason = _validate_discovery_authority(
        receipt, observation, None, inventory, test_digests
    )
    if not valid:
        return False, reason
    valid, reason = _validate_binding(receipt, mutant, observation, root)
    if not valid:
        return False, reason
    if receipt is not None:
        tests = receipt.get("observations", {}).get("tests", {}) if isinstance(receipt.get("observations"), dict) else {}
        witness = observation.get("witness")
        if isinstance(witness, dict) and isinstance(witness.get("test"), str) and isinstance(tests, dict):
            if witness["test"] in tests:
                observed = tests[witness["test"]]
                if isinstance(observed, dict) and observed.get("status") != "passed":
                    return False, "witness test did not pass on the receipt"
    return True, ""


def _validate_observation(
    receipt: Mapping[str, Any] | None,
    mutant: Mapping[str, Any],
    observation: Mapping[str, Any] | None,
    root: Path | None = None,
) -> dict[str, Any] | None:
    """Single evidence decision shared by CLI validation, summary and graph relations."""
    if not isinstance(observation, dict):
        return None
    if observation.get("unverified") is True:
        return observation
    if observation.get("confirmation_pending") is True:
        return observation
    raw = observation.get("outcome")
    if raw not in ("killed", "survived"):
        return observation
    if raw == "survived":
        status, reason = _validate_confirmation(receipt, mutant, observation, root)
        if status == "pending":
            return dict(observation, confirmation_pending=True, reason=reason)
        if status == "unverified":
            return dict(observation, unverified=True, reason=reason)
        return observation
    valid, reason = _validate_kill(receipt, mutant, observation, root)
    if not valid:
        return dict(observation, unverified=True, reason=reason)
    return observation


def classify_mutation(
    mutant: Mapping[str, Any],
    observation: Mapping[str, Any] | None,
    *,
    full_replay: bool = False,
    receipt: Mapping[str, Any] | None = None,
    root: Path | None = None,
    _validated: bool = False,
) -> dict[str, Any]:
    """Classify one mutant from one validated execution-evidence decision."""
    if observation is None:
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "ungenerated", "runnable": bool(mutant.get("runnable", True)),
                "confirmed": False, "confirmation_pending": False, "unverified": False,
                "generated": False, "missing_run": False,
                "witness": None, "reason": "required fault obligation has no generated mutant"}
    if not _validated:
        observation = _validate_observation(receipt, mutant, observation, root)
        if observation is None:
            return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                    "outcome": "unknown", "runnable": True, "confirmed": False,
                    "confirmation_pending": False, "unverified": False,
                    "generated": True, "missing_run": True,
                    "witness": None, "reason": "generated mutant has no execution observation"}
    raw = observation.get("outcome")
    if observation.get("unverified") is True:
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "unverified", "runnable": True, "confirmed": False,
                "confirmation_pending": False, "unverified": True,
                "witness": observation.get("witness"),
                "reason": str(observation.get("reason") or "mutation evidence could not be verified")}
    if raw == "invalid" or observation.get("valid") is False:
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "invalid", "runnable": False, "confirmed": True,
                "confirmation_pending": False, "unverified": False,
                "witness": observation.get("witness"), "reason": observation.get("reason", "invalid mutant")}
    if raw in ("static", "formal", "propagation", "preserved"):
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": raw, "runnable": False,
                "confirmed": bool(observation.get("confirmed", True)),
                "confirmation_pending": False, "unverified": False,
                "witness": observation.get("witness"),
                "reason": str(observation.get("reason") or f"independent {raw} observation")}
    if raw in ("unknown", "inconclusive", "error", "timeout"):
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "unknown", "runnable": True, "confirmed": False,
                "confirmation_pending": False,
                "unverified": False, "witness": observation.get("witness"),
                "reason": observation.get("reason", "inconclusive run")}
    if observation.get("confirmation_pending") is True:
        apparent = observation.get("apparent_outcome", raw)
        result = {"id": mutant.get("id"), "subject": mutant.get("subject"),
                  "outcome": "pending", "apparent_outcome": apparent,
                  "runnable": True, "confirmed": False, "confirmation_pending": True,
                  "unverified": False, "witness": observation.get("witness"),
                  "reason": str(observation.get("reason") or "full replay confirmation pending")}
        if apparent == "uncovered":
            result["obligation"] = "uncovered"
        return result
    if raw == "uncovered":
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "uncovered", "runnable": True,
                "confirmed": bool(observation.get("confirmed")),
                "confirmation_pending": False, "unverified": False,
                "witness": observation.get("witness"),
                "reason": "runnable mutant was not exercised; counted as a survivor"}
    if raw == "killed":
        witness = observation.get("witness")
        confirmation = observation.get("confirmation")
        if isinstance(confirmation, dict) and confirmation.get("completed") is True:
            if confirmation.get("outcome") == "killed":
                witness = confirmation.get("witness") or witness
                return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                        "outcome": "killed", "runnable": True, "confirmed": True,
                        "confirmation_pending": False, "unverified": False,
                        "witness": witness,
                        "reason": "full replay killed the apparent survivor"}
        if not isinstance(witness, dict) or not witness.get("test"):
            return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                    "outcome": "unverified", "runnable": True, "confirmed": False,
                    "confirmation_pending": False, "unverified": True,
                    "witness": witness, "reason": "kill lacks a distinguishing test witness"}
        if observation.get("complete") is False:
            return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                    "outcome": "unknown", "runnable": True, "confirmed": False,
                    "confirmation_pending": False, "unverified": False,
                    "witness": witness, "reason": "mutant run was incomplete"}
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "killed", "runnable": True, "confirmed": True,
                "confirmation_pending": False, "unverified": False,
                "witness": witness, "reason": observation.get("reason", "distinguishing test failed on mutant")}
    if raw == "survived":
        confirmation = observation.get("confirmation")
        if not isinstance(confirmation, dict) or confirmation.get("completed") is not True:
            return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                    "outcome": "pending", "apparent_outcome": "survived",
                    "runnable": True, "confirmed": False, "confirmation_pending": True,
                    "unverified": False, "witness": observation.get("witness"),
                    "reason": "replay confirmation is not completed"}
        if confirmation.get("outcome") == "killed":
            witness = confirmation.get("witness") or observation.get("witness")
            return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                    "outcome": "killed", "runnable": True, "confirmed": True,
                    "confirmation_pending": False, "unverified": False,
                    "witness": witness, "reason": "full replay killed the apparent survivor"}
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "survived", "runnable": True, "confirmed": True,
                "confirmation_pending": False, "unverified": False,
                "witness": observation.get("witness"),
                "reason": "full replay confirmed survivor"}
    if raw == "equivalent":
        rationale = observation.get("rationale") or mutant.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                    "outcome": "unknown", "runnable": True, "confirmed": False,
                    "confirmation_pending": False, "unverified": False,
                    "witness": observation.get("witness"), "reason": "equivalence lacks reviewed rationale"}
        return {"id": mutant.get("id"), "subject": mutant.get("subject"),
                "outcome": "equivalent", "runnable": False, "confirmed": True,
                "confirmation_pending": False, "unverified": False,
                "witness": observation.get("witness"), "reason": rationale}
    return {"id": mutant.get("id"), "subject": mutant.get("subject"),
            "outcome": "unknown", "runnable": True, "confirmed": False,
            "confirmation_pending": False, "unverified": False,
            "witness": observation.get("witness"), "reason": "unrecognized mutant outcome"}


def mutation_summary(classifications: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    counts = {outcome: 0 for outcome in MUTATION_OUTCOMES}
    for item in classifications:
        outcome = item.get("outcome")
        if outcome in counts:
            counts[outcome] += 1
    runnable_survivors = counts["survived"] + counts["uncovered"]
    denominator = counts["killed"] + runnable_survivors
    score = counts["killed"] / denominator if denominator else None
    pending_uncovered = sum(
        1 for item in classifications
        if item.get("outcome") == "pending" and item.get("apparent_outcome") == "uncovered"
    )
    return {
        "counts": counts,
        "dynamic_score": score,
        "denominator": denominator,
        "confirmed_survivors": counts["survived"],
        "uncovered_runnable_survivors": counts["uncovered"],
        "pending_uncovered_obligations": pending_uncovered,
        "runnable_uncovered_obligations": counts["uncovered"] + pending_uncovered,
        "confirmation_pending": counts["pending"],
        "unknown": counts["unknown"] + counts["ungenerated"],
        "invalid": counts["invalid"],
        "unverified": counts["unverified"],
    }


def mutation_relations(
    receipt: Mapping[str, Any],
    classifications: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Record relations consistent with the single validated classification decision."""
    edges: list[dict[str, Any]] = []
    for item in classifications:
        mutant = item.get("id")
        subject = item.get("subject")
        if not isinstance(mutant, str) or not isinstance(subject, str):
            continue
        generated = item.get("generated")
        if generated is False or item.get("outcome") == "ungenerated":
            continue
        edges.append({
            "source": mutant, "relation": "mutates", "target": subject,
            "standing": "observed", "witness": {"mutant": mutant, "subject": subject},
        })
        witness = item.get("witness")
        if (item.get("outcome") == "killed" and item.get("confirmed") is True
                and isinstance(witness, dict) and isinstance(witness.get("test"), str)):
            test = witness["test"]
            edges.append({
                "source": test, "relation": "detects", "target": mutant,
                "standing": "observed",
                "witness": {"test": test, "mutant": mutant, "subject": subject,
                            "observation": witness},
            })
    return edges


def mutation_report(
    receipt: Mapping[str, Any],
    required_faults: Sequence[Mapping[str, Any]],
    mutants: Sequence[Mapping[str, Any]],
    observations: Mapping[str, Mapping[str, Any]],
    *,
    full_replay: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    """Classify generated mutants, keep ungenerated obligations visible and summarize."""
    classifications: list[dict[str, Any]] = []
    def matches(obligation: Mapping[str, Any], mutant: Mapping[str, Any]) -> bool:
        family = obligation.get("family")
        subject = obligation.get("subject")
        if family is not None and mutant.get("family") != family:
            return False
        if subject is not None and mutant.get("subject") != subject:
            return False
        operator = obligation.get("operator")
        if isinstance(operator, str) and mutant.get("operator") != operator:
            return False
        operators = obligation.get("operators")
        if isinstance(operators, list) and operators and "operator" not in obligation:
            if mutant.get("operator") is not None and mutant.get("operator") not in operators:
                return False
        for field in ("target", "kind"):
            expected = obligation.get(field)
            if isinstance(expected, str) and mutant.get(field) is not None and mutant.get(field) != expected:
                return False
        return family is not None or subject is not None

    for obligation in required_faults:
        family = obligation.get("family")
        subject = obligation.get("subject")
        operator = obligation.get("operator")
        candidates = [m for m in mutants if matches(obligation, m)]
        obligation_label = f"obligation:{family}:{subject}" + (f":{operator}" if isinstance(operator, str) else "")
        if not candidates:
            classifications.append({
                "id": obligation_label,
                "subject": subject,
                "family": family,
                **({"operator": operator} if isinstance(operator, str) else {}),
                **({"target": obligation.get("target")} if isinstance(obligation.get("target"), str) else {}),
                **({"kind": obligation.get("kind")} if isinstance(obligation.get("kind"), str) else {}),
                "outcome": "ungenerated",
                "generated": False,
                "missing_run": False,
                "obligation": "no-mutant",
                "runnable": True,
                "confirmed": False,
                "confirmation_pending": False,
                "unverified": False,
                "witness": None,
                "reason": "required fault family has no generated mutant",
            })
            continue
        for mutant in candidates:
            mutant_id = str(mutant.get("id"))
            observation = observations.get(mutant_id)
            if observation is None:
                classified = {
                    "id": mutant_id,
                    "subject": mutant.get("subject"),
                    "family": family,
                    "outcome": "unknown",
                    "generated": True,
                    "missing_run": True,
                    "obligation": "generated-missing-run",
                    "runnable": True,
                    "confirmed": False,
                    "confirmation_pending": False,
                    "unverified": False,
                    "witness": None,
                    "reason": "generated mutant has no execution observation",
                }
            else:
                validated = _validate_observation(receipt, mutant, observation, root)
                classified = classify_mutation(
                    mutant, validated, full_replay=full_replay,
                    receipt=receipt, root=root, _validated=True,
                )
                classified["generated"] = True
                classified["missing_run"] = False
            classified["family"] = family
            if isinstance(operator, str):
                classified["operator"] = operator
            if isinstance(obligation.get("target"), str):
                classified["target"] = obligation.get("target")
            if isinstance(obligation.get("kind"), str):
                classified["kind"] = obligation.get("kind")
            classifications.append(classified)
    return {
        "required_faults": list(required_faults),
        "mutants": list(mutants),
        "classifications": classifications,
        "summary": mutation_summary(classifications),
        "relations": mutation_relations(receipt, classifications),
        "full_replay": full_replay,
    }


def run_mutant(
    root: Path,
    mutant: Mapping[str, Any],
    *,
    tests: Sequence[str] | None = None,
    source_patterns: Sequence[str] | None = None,
    pattern: str | None = None,
    test_dir: str | Path | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Execute an original control and one isolated substitution from actual results."""
    if __package__:
        from . import python_coverage
    else:
        import python_coverage
    root = root.resolve()
    mutant_id = mutant.get("id")
    subject = mutant.get("subject")
    path_value = mutant.get("path")
    old = mutant.get("old")
    new = mutant.get("new")
    result: dict[str, Any] = {
        "id": mutant_id,
        "subject": subject,
        "family": mutant.get("family"),
        "path": path_value,
        "descriptor": {
            "id": mutant_id, "path": path_value, "old": old, "new": new,
            "subject": subject, "family": mutant.get("family"),
        },
        "selected_tests": sorted(str(t) for t in tests) if tests is not None else [],
        "executed_tests": [],
        "source_digests": {},
        "test_digests": {},
        "control": None,
        "mutant": None,
        "witness": None,
        "outcome": "unknown",
        "reason": "",
        "valid": True,
    }
    if (not isinstance(path_value, str) or not isinstance(old, str) or not isinstance(new, str)
            or not old or not new or old == new):
        result.update(outcome="invalid", valid=False, reason="mutant requires a non-no-op path, old and new text")
        return result
    try:
        original_path = project.local(root, path_value)
        original_bytes = original_path.read_bytes()
        original_text = original_bytes.decode("utf8")
    except (ValueError, OSError, UnicodeDecodeError) as exc:
        result.update(outcome="invalid", valid=False, reason=f"invalid mutant path or source: {exc}")
        return result
    occurrences = original_text.count(old)
    if occurrences != 1:
        result.update(
            outcome="invalid", valid=False,
            reason=f"substitution must match exactly once; matched {occurrences} times",
        )
        return result
    if tests is not None and not tests:
        result.update(
            outcome="uncovered",
            reason="no selected tests exercised the mutant subject",
            source_digests={"original": sha256(original_bytes)},
        )
        return result
    try:
        control = python_coverage.collect(
            root,
            test_names=list(tests) if tests is not None else None,
            source_patterns=source_patterns,
            pattern=pattern,
            test_dir=test_dir,
            backend=backend,
        )
    except Exception as exc:
        result.update(outcome="unknown", reason=f"control execution unavailable: {exc}")
        return result
    control_tests = control.get("observations", {}).get("tests", {})
    if not isinstance(control_tests, dict):
        control_tests = {}
    control_run = control.get("run", {}) if isinstance(control.get("run"), dict) else {}
    selected = sorted(str(t) for t in tests) if tests is not None else sorted(str(t) for t in control_tests)
    result["selected_tests"] = selected
    result["test_digests"] = (
        dict(control_run.get("test_digests", {}))
        if isinstance(control_run.get("test_digests"), dict) else {}
    )
    result["control"] = {
        "source_digest": control.get("source", {}).get("digest"),
        "run_complete": bool(control_run.get("complete")),
        "selected": list(control_run.get("selected", [])),
        "started": list(control_run.get("started", [])),
        "completed": list(control_run.get("completed", [])),
        "fixture_errors": list(control_run.get("fixture_errors", [])),
        "test_digests": dict(control_run.get("test_digests", {})) if isinstance(control_run.get("test_digests"), dict) else {},
        "results": {
            test_id: {
                "status": observation.get("status"),
                **({"failure": observation.get("failure")} if isinstance(observation, dict) and observation.get("failure") else {}),
            }
            for test_id, observation in sorted(control_tests.items())
            if isinstance(observation, dict)
        },
    }
    if not control_tests:
        result.update(
            outcome="uncovered", reason="control executed no selected tests",
            source_digests={"original": control.get("source", {}).get("digest")},
        )
        return result
    if not control_run.get("complete") or control_run.get("fixture_errors"):
        result.update(
            outcome="unknown",
            reason="control run incomplete or fixture error",
            source_digests={"original": control.get("source", {}).get("digest")},
        )
        return result
    failing_control = sorted(
        test_id for test_id, observation in control_tests.items()
        if not isinstance(observation, dict) or observation.get("status") != "passed"
    )
    if failing_control:
        result.update(
            outcome="unknown",
            reason=f"control did not pass: {', '.join(failing_control)}",
            source_digests={"original": control.get("source", {}).get("digest")},
        )
        return result
    mutant_text = original_text.replace(old, new, 1)
    with tempfile.TemporaryDirectory(prefix="specmake-mutant-") as temp:
        copy = Path(temp) / "tree"
        shutil.copytree(
            root, copy,
            ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", ".venv", "venv", "node_modules"),
        )
        try:
            target = project.local(copy, path_value)
            target.write_bytes(mutant_text.encode("utf8"))
            mutant_receipt = python_coverage.collect(
                copy,
                test_names=list(tests) if tests is not None else None,
                source_patterns=source_patterns,
                pattern=pattern,
                test_dir=test_dir,
                backend=backend,
            )
        except Exception as exc:
            result.update(
                outcome="unknown", reason=f"mutant execution unavailable: {exc}",
                source_digests={"original": control.get("source", {}).get("digest")},
            )
            return result
    mutant_tests = mutant_receipt.get("observations", {}).get("tests", {})
    if not isinstance(mutant_tests, dict):
        mutant_tests = {}
    mutant_run = mutant_receipt.get("run", {}) if isinstance(mutant_receipt.get("run"), dict) else {}
    result["executed_tests"] = sorted(set(control_tests) & set(mutant_tests))
    result["test_digests"] = (
        dict(mutant_run.get("test_digests", {}))
        if isinstance(mutant_run.get("test_digests"), dict) else result.get("test_digests", {})
    )
    result["started_tests"] = list(mutant_run.get("started", []))
    result["completed_tests"] = list(mutant_run.get("completed", []))
    result["source_digests"] = {
        "original": control.get("source", {}).get("digest"),
        "mutant": mutant_receipt.get("source", {}).get("digest"),
        "file_original": sha256(original_bytes),
        "file_mutant": sha256(mutant_text.encode("utf8")),
        "tests_original": dict(control_run.get("test_digests", {}))
        if isinstance(control_run.get("test_digests"), dict) else {},
        "tests_mutant": dict(mutant_run.get("test_digests", {}))
        if isinstance(mutant_run.get("test_digests"), dict) else {},
    }
    result["mutant"] = {
        "source_digest": mutant_receipt.get("source", {}).get("digest"),
        "run_complete": bool(mutant_run.get("complete")),
        "selected": list(mutant_run.get("selected", [])),
        "started": list(mutant_run.get("started", [])),
        "completed": list(mutant_run.get("completed", [])),
        "fixture_errors": list(mutant_run.get("fixture_errors", [])),
        "test_digests": dict(mutant_run.get("test_digests", {}))
        if isinstance(mutant_run.get("test_digests"), dict) else {},
        "results": {
            test_id: {
                "status": observation.get("status"),
                **({"failure": observation.get("failure")} if isinstance(observation, dict) and observation.get("failure") else {}),
            }
            for test_id, observation in sorted(mutant_tests.items())
            if isinstance(observation, dict)
        },
    }
    if not mutant_tests:
        result.update(outcome="unknown", reason="mutant run executed no selected tests")
        return result
    if not mutant_run.get("complete") or mutant_run.get("fixture_errors"):
        result.update(outcome="unknown", reason="mutant run incomplete or fixture error")
        return result
    syntax_errors = sorted(
        test_id for test_id, observation in mutant_tests.items()
        if isinstance(observation, dict)
        and isinstance(observation.get("failure"), dict)
        and observation["failure"].get("type") in ("SyntaxError", "IndentationError", "TabError")
    )
    if syntax_errors:
        result.update(outcome="invalid", valid=False,
                      reason=f"mutant introduced a syntax error: {syntax_errors[0]}")
        return result
    killed = sorted(
        test_id for test_id, observation in mutant_tests.items()
        if isinstance(observation, dict) and observation.get("status") in ("failed", "error")
        and test_id in control_tests
    )
    if killed:
        first = killed[0]
        observation = mutant_tests[first]
        failure = observation.get("failure") if isinstance(observation, dict) else None
        witness = {
            "test": first,
            "control_status": control_tests.get(first, {}).get("status"),
            "mutant_status": observation.get("status"),
            "failure": failure,
        }
        result.update(
            outcome="killed", witness=witness,
            reason=f"test {first} failed on the isolated mutant after passing on the control",
        )
        return result
    if all(
        isinstance(observation, dict) and observation.get("status") == "passed"
        for observation in mutant_tests.values()
    ):
        result.update(
            outcome="survived",
            reason="all selected tests passed on the isolated mutant",
        )
        return result
    result.update(outcome="unknown", reason="mutant test statuses were inconclusive")
    return result


def _receipt_summary(receipt: Mapping[str, Any]) -> dict[str, Any]:
    run: dict[str, Any] = receipt["run"] if isinstance(receipt.get("run"), dict) else {}
    source: dict[str, Any] = receipt["source"] if isinstance(receipt.get("source"), dict) else {}
    return {
        "revision": source.get("revision"),
        "source_digest": source.get("digest"),
        "tests": list(run.get("tests", [])) if isinstance(run.get("tests"), list) else [],
        "test_digests": dict(run.get("test_digests", {}))
        if isinstance(run.get("test_digests"), dict) else {},
        "discovery": dict(run.get("discovery", {}))
        if isinstance(run.get("discovery"), dict) else {},
    }


def _confirmation_from_execution(
    execution: Mapping[str, Any],
    inventory: Sequence[str],
    discovery: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    control: dict[str, Any] = (
        execution["control"] if isinstance(execution.get("control"), dict) else {}
    )
    mutant: dict[str, Any] = (
        execution["mutant"] if isinstance(execution.get("mutant"), dict) else {}
    )
    executed: list[Any] = (
        execution["executed_tests"] if isinstance(execution.get("executed_tests"), list) else []
    )
    source_digests: dict[str, Any] = (
        execution["source_digests"] if isinstance(execution.get("source_digests"), dict) else {}
    )
    outcome = execution.get("outcome")
    completed = bool(
        inventory and outcome in ("killed", "survived", "uncovered")
        and control.get("run_complete") is True and mutant.get("run_complete") is True
        and set(str(x) for x in executed) == set(inventory)
    )
    selected = [str(x) for x in execution.get("selected_tests", [])]
    completed = bool(
        completed and set(selected) == set(inventory)
        and set(str(x) for x in executed) == set(inventory)
    )
    return {
        "completed": completed,
        "inventory": list(inventory),
        "selected_tests": selected,
        "executed_tests": [str(x) for x in executed],
        "outcome": outcome if completed else None,
        "run_complete": bool(control.get("run_complete") and mutant.get("run_complete")),
        "source_digest": source_digests.get("original"),
        "test_digests": dict(control.get("test_digests", {})) if isinstance(control.get("test_digests"), dict) else {},
        "control": control,
        "mutant": mutant,
        "discovery": dict(discovery) if isinstance(discovery, dict) else {},
        "witness": execution.get("witness"),
        "reason": execution.get("reason"),
    }


def run_mutation_campaign(
    root: Path,
    required_faults: Sequence[Mapping[str, Any]],
    mutants: Sequence[Mapping[str, Any]],
    receipt: Mapping[str, Any],
    *,
    full: bool = False,
    confirm_survivors: bool = True,
    source_patterns: Sequence[str] | None = None,
    pattern: str | None = None,
    test_dir: str | Path | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Run optimized or full mutation campaigns from actual test execution."""
    root = root.resolve()
    results: list[dict[str, Any]] = []
    observations: dict[str, dict[str, Any]] = {}
    original_receipt = _receipt_summary(receipt)
    if __package__:
        from . import python_coverage
    else:
        import python_coverage
    for mutant in mutants:
        mutant_id = str(mutant.get("id"))
        execution: dict[str, Any]
        if full:
            discovered = python_coverage.discover(root)
            tests = [str(t) for t in discovered.get("tests", [])] if not discovered.get("error") else []
            discovery = {
                "scope": "full",
                "complete": bool(not discovered.get("error") and tests),
                "inventory": list(tests),
                "widen": bool(set(tests) != set(original_receipt.get("tests", []))),
                "configured": discovered.get("configured"),
                "used": discovered.get("used"),
                "error": discovered.get("error"),
            }
            if discovered.get("error") or not tests:
                execution = {
                    "id": mutant_id, "subject": mutant.get("subject"),
                    "family": mutant.get("family"), "path": mutant.get("path"),
                    "selected_tests": tests, "executed_tests": [], "source_digests": {},
                    "control": None, "mutant": None, "witness": None,
                    "outcome": "uncovered", "apparent_outcome": "uncovered",
                    "reason": str(discovered.get("error") or "complete discovery returned no tests"),
                    "valid": True, "confirmation_pending": True, "confirmed": False,
                    "discovery": discovery, "original_receipt": original_receipt,
                    "confirmation": {
                        "completed": False, "inventory": tests, "executed_tests": [],
                        "outcome": None, "status": "pending",
                        "discovery": discovery,
                        "reason": str(discovered.get("error") or "empty replay inventory"),
                    },
                }
            else:
                execution = run_mutant(
                    root, mutant, tests=tests, source_patterns=source_patterns,
                    pattern=pattern, test_dir=test_dir, backend=backend,
                )
                execution["discovery"] = discovery
                execution["original_receipt"] = original_receipt
                outcome = execution.get("outcome")
                if outcome in ("survived", "uncovered"):
                    confirmation = _confirmation_from_execution(execution, tests, discovery)
                    execution["confirmation"] = confirmation
                    execution["confirmation_pending"] = not bool(confirmation["completed"])
                    execution["confirmed"] = False
                    if not confirmation["completed"]:
                        execution["apparent_outcome"] = outcome
                        execution["reason"] = "full replay was incomplete; confirmation pending"
                elif outcome == "killed":
                    confirmation = _confirmation_from_execution(execution, tests, discovery)
                    execution["confirmation"] = confirmation
                    execution["confirmation_pending"] = False
                    execution["confirmed"] = bool(confirmation["completed"])
                else:
                    execution["confirmation"] = None
                    execution["confirmation_pending"] = False
                    execution["confirmed"] = False
        else:
            plan = prioritize_tests(receipt, mutant, root=root, allow_discovery=True)
            if plan.get("confirmation_pending"):
                discovery = {
                    "scope": "unavailable",
                    "complete": False, "inventory": list(plan.get("tests", [])),
                    "widen": bool(plan.get("widen")),
                    "error": plan.get("discovery_error"),
                }
                execution = {
                    "id": mutant_id, "subject": mutant.get("subject"),
                    "family": mutant.get("family"), "path": mutant.get("path"),
                    "selected_tests": list(plan.get("tests", [])), "executed_tests": [],
                    "source_digests": {}, "control": None, "mutant": None, "witness": None,
                    "outcome": "unknown",
                    "reason": "complete discovery unavailable; confirmation pending",
                    "valid": True, "confirmation_pending": True, "confirmed": False,
                    "discovery": discovery, "original_receipt": original_receipt,
                    "confirmation": {"completed": False, "status": "pending",
                                     "discovery": discovery,
                                     "reason": str(plan.get("discovery_error") or "discovery unavailable")},
                    "plan": plan,
                }
            else:
                tests = list(plan.get("tests", []))
                execution = run_mutant(
                    root, mutant, tests=tests, source_patterns=source_patterns,
                    pattern=pattern, test_dir=test_dir, backend=backend,
                )
                discovery = {
                    "scope": "widened" if plan.get("widen") else "selected",
                    "complete": bool(plan.get("discovery_available") and plan.get("full_suite")),
                    "inventory": list(plan.get("full_suite", [])),
                    "widen": bool(plan.get("widen")),
                    "observed_tests": list(plan.get("observed_tests", [])),
                    "new_tests": list(plan.get("new_tests", [])),
                    "omitted_tests": list(plan.get("omitted_tests", [])),
                }
                execution["discovery"] = discovery
                execution["original_receipt"] = original_receipt
                execution["plan"] = plan
                execution["confirmation_pending"] = False
                execution["confirmed"] = execution.get("outcome") == "killed"
        execution["descriptor"] = {
            "id": mutant_id,
            "path": mutant.get("path"),
            "old": mutant.get("old"),
            "new": mutant.get("new"),
            "subject": mutant.get("subject"),
            "family": mutant.get("family"),
        }
        initial_outcome = execution.get("outcome")
        if (not full and confirm_survivors and initial_outcome in ("survived", "uncovered")
                and not execution.get("confirmation_pending")):
            discovered = python_coverage.discover(root)
            inventory = [str(t) for t in discovered.get("tests", [])] if not discovered.get("error") else []
            confirmation_discovery = {
                "scope": "confirmation",
                "complete": bool(not discovered.get("error") and inventory),
                "inventory": list(inventory),
                "configured": discovered.get("configured"),
                "used": discovered.get("used"),
                "error": discovered.get("error"),
            }
            if discovered.get("error") or not inventory:
                execution["apparent_outcome"] = initial_outcome
                execution["confirmation_pending"] = True
                execution["confirmed"] = False
                execution["confirmation"] = {
                    "completed": False, "inventory": inventory, "executed_tests": [],
                    "outcome": None, "status": "pending",
                    "discovery": confirmation_discovery,
                    "reason": str(discovered.get("error") or "complete discovery returned no tests"),
                }
                execution["reason"] = (
                    "apparent " + str(initial_outcome) + " requires full replay; confirmation pending"
                )
            else:
                confirmation_result = run_mutant(
                    root, mutant, tests=inventory,
                    source_patterns=source_patterns, pattern=pattern,
                    test_dir=test_dir, backend=backend,
                )
                initial_digests = execution.get("source_digests", {})
                initial_control: dict[str, Any] = (
                    execution["control"] if isinstance(execution.get("control"), dict) else {}
                )
                execution["initial"] = {
                    "outcome": initial_outcome,
                    "selected_tests": execution.get("selected_tests", []),
                    "executed_tests": execution.get("executed_tests", []),
                    "witness": execution.get("witness"),
                    "source_digests": initial_digests,
                    "test_digests": initial_control.get("test_digests", {}),
                    "control": execution.get("control"),
                    "mutant": execution.get("mutant"),
                    "discovery": execution.get("discovery"),
                    "original_receipt": execution.get("original_receipt"),
                }
                confirmation = _confirmation_from_execution(
                    confirmation_result, inventory, confirmation_discovery
                )
                execution["confirmation"] = confirmation
                execution["confirmation_selected_tests"] = confirmation_result.get("selected_tests", [])
                execution["confirmation_executed_tests"] = confirmation_result.get("executed_tests", [])
                if confirmation["completed"]:
                    execution["outcome"] = confirmation_result.get("outcome")
                    execution["witness"] = confirmation_result.get("witness")
                    execution["reason"] = (
                        f"full replay completed with {execution['outcome']}: "
                        f"{confirmation_result.get('reason')}"
                    )
                    execution["source_digests"] = confirmation_result.get("source_digests", initial_digests)
                    execution["control"] = confirmation_result.get("control")
                    execution["mutant"] = confirmation_result.get("mutant")
                    execution["selected_tests"] = confirmation_result.get("selected_tests", [])
                    execution["executed_tests"] = confirmation_result.get("executed_tests", [])
                    execution["started_tests"] = confirmation_result.get("started_tests", [])
                    execution["completed_tests"] = confirmation_result.get("completed_tests", [])
                    execution["discovery"] = confirmation_discovery
                    execution["confirmation_pending"] = False
                    execution["confirmed"] = execution.get("outcome") in ("killed", "survived")
                else:
                    execution["apparent_outcome"] = initial_outcome
                    execution["confirmation_pending"] = True
                    execution["confirmed"] = False
                    execution["reason"] = "full replay was incomplete; confirmation pending"
        elif (not full and initial_outcome in ("survived", "uncovered")
              and not execution.get("confirmation_pending")):
            execution["apparent_outcome"] = initial_outcome
            execution["confirmation_pending"] = True
            execution["confirmed"] = False
            execution["confirmation"] = {"completed": False, "status": "pending",
                                         "reason": "full replay not requested"}
        results.append(execution)
        control: dict[str, Any] = (
            execution["control"] if isinstance(execution.get("control"), dict) else {}
        )
        observations[mutant_id] = {
            "descriptor": execution.get("descriptor"),
            "outcome": execution.get("outcome"),
            "apparent_outcome": execution.get("apparent_outcome"),
            "witness": execution.get("witness"),
            "valid": execution.get("valid", True),
            "reason": execution.get("reason"),
            "confirmation_pending": bool(execution.get("confirmation_pending")),
            "confirmed": bool(execution.get("confirmed")),
            "confirmation": execution.get("confirmation"),
            "discovery": execution.get("discovery"),
            "original_receipt": execution.get("original_receipt"),
            "source_digests": execution.get("source_digests"),
            "test_digests": control.get("test_digests"),
            "control": execution.get("control"),
            "mutant": execution.get("mutant"),
            "selected_tests": execution.get("selected_tests"),
            "executed_tests": execution.get("executed_tests"),
        }
    return {
        "campaign": "full" if full else "optimized",
        "results": results,
        "observations": observations,
        "report": mutation_report(
            receipt, required_faults, mutants, observations, full_replay=full, root=root
        ),
    }


def plan_mutation(
    root: Path,
    receipt: Mapping[str, Any],
    changed_subjects: Sequence[Any],
    policy: Mapping[str, Any] | None,
    *,
    allow_discovery: bool = False,
) -> dict[str, Any]:
    """Derive required families independently of hits, then prioritize from recorded evidence."""
    faults = derive_required_faults(changed_subjects, policy)
    prioritization: list[dict[str, Any]] = []
    for obligation in faults.get("required", []):
        if not isinstance(obligation, dict):
            continue
        mutant = {
            "id": f"obligation:{obligation.get('family')}:{obligation.get('subject')}",
            "family": obligation.get("family"),
            "subject": obligation.get("subject"),
            "path": obligation.get("path"),
        }
        plan = prioritize_tests(
            receipt, mutant, root=root, allow_discovery=allow_discovery
        )
        plan["family"] = obligation.get("family")
        plan["obligation_subject"] = obligation.get("subject")
        prioritization.append(plan)
    return dict(faults, prioritization=prioritization)


def report(
    root: Path,
    receipt: Mapping[str, Any],
    graph: Mapping[str, Any] | None = None,
    *,
    baseline: Mapping[str, Any] | None = None,
    baseline_root: Path | None = None,
    candidate_root: Path | None = None,
    policy: Mapping[str, Any] | None = None,
    changed_paths: Sequence[str] | None = None,
    required_faults: Sequence[Mapping[str, Any]] | None = None,
    mutants: Sequence[Mapping[str, Any]] | None = None,
    mutation_observations: Mapping[str, Mapping[str, Any]] | None = None,
    full_replay: bool = False,
) -> dict[str, Any]:
    """Assemble integrated machine-readable evidence with declared/observed views."""
    validation = validate_receipt(receipt, candidate_root if candidate_root is not None else root)
    if not validation["valid"]:
        raise ValueError("invalid execution receipt: " + "; ".join(validation["errors"]))
    reconciliation = reconcile(graph, receipt, root=candidate_root if candidate_root is not None else root) if graph is not None else None
    incremental = compare_receipts(
        baseline, receipt, root=root, baseline_root=baseline_root,
        candidate_root=candidate_root, policy=policy, changed_paths=changed_paths,
    ) if baseline is not None else None
    counts = _coverage_counts(receipt)
    universe = receipt["universe"]
    assert isinstance(universe, dict)
    by_requirement: dict[str, dict[str, Any]] = {}
    if reconciliation is not None:
        for item in reconciliation["declared"]:
            req = str(item.get("target"))
            bucket = by_requirement.setdefault(req, {"declared": [], "observed_tests": set(),
                                                     "subjects": set()})
            bucket["declared"].append(item)
            for test_id in item.get("tests", []):
                bucket["observed_tests"].add(test_id)
            for subject in item.get("subjects", []):
                bucket["subjects"].add(subject)
        for bucket in by_requirement.values():
            bucket["observed_tests"] = sorted(bucket["observed_tests"])
            bucket["subjects"] = sorted(bucket["subjects"])
    mutation = None
    if required_faults is not None:
        observations = dict(mutation_observations or {})
        if validation["stale"] and observations:
            observations = {
                key: dict(value, unverified=True,
                          reason="receipt is stale; refresh source and test evidence")
                if isinstance(value, dict) else value
                for key, value in observations.items()
            }
        mutation = mutation_report(
            receipt, required_faults, mutants or [], observations,
            full_replay=full_replay, root=candidate_root if candidate_root is not None else root,
        )
    by_function = {
        subject: {
            "covered": subject in _covered_subjects(receipt),
            "tests": attribute(receipt)["subjects"].get(subject, []),
            "span": _span_for(subject, receipt),
        }
        for subject, info in _universe_subjects(universe).items()
        if info.get("kind") == "function"
    }
    by_branch = {
        outcome: {
            "branch": info.get("branch"),
            "covered": outcome in _covered_subjects(receipt),
            "tests": [t_id for t_id, obs in receipt["observations"]["tests"].items()
                      if isinstance(obs, dict) and outcome in obs.get("branches", [])],
            "span": _span_for(outcome, receipt),
        }
        for outcome, info in _universe_subjects(universe).items()
        if info.get("kind") == "branch-outcome"
    }
    excluded = universe.get("excluded", [])
    unknowns: list[object] = list(universe.get("unavailable", []))
    run = receipt["run"]
    assert isinstance(run, dict)
    unknowns.extend(run.get("unmeasured", []))
    if validation["stale"]:
        unknowns.append({"reason": "stale mapping", "files": validation["stale_files"],
                         "revision": validation["stale_revision"]})
    return {
        "format": FORMAT,
        "version": VERSION,
        "target": receipt["target"],
        "subject": receipt["subject"],
        "provenance": {
            "source": receipt["source"],
            "tool": receipt["tool"],
            "environment": receipt["environment"],
            "run": run,
        },
        "counts": counts,
        "denominators": {kind: value["total"] for kind, value in counts.items()},
        "exclusions": excluded,
        "unknowns": unknowns,
        "validation": validation,
        "declared": reconciliation["declared"] if reconciliation else [],
        "reconciliation": reconciliation,
        "observed": {
            "functions": by_function,
            "branches": by_branch,
            "tests": receipt["observations"]["tests"],
            "shared": receipt["observations"].get("shared", {}),
            "unattributed": receipt["observations"].get("unattributed", {}),
        },
        "by_requirement": by_requirement,
        "incremental": incremental,
        "trends": incremental["trend"] if incremental else None,
        "mutation": mutation,
    }


def render_text(data: Mapping[str, Any]) -> str:
    """Human-readable view that keeps declared, observed and mutation views separate."""
    lines = [
        f"Execution evidence {data.get('subject')} · target {data.get('target')} · v{data.get('version')}",
        f"Source {data.get('provenance', {}).get('source', {}).get('revision')} · "
        f"run {data.get('provenance', {}).get('run', {}).get('scope')}",
    ]
    counts = data.get("counts", {})
    if isinstance(counts, dict):
        for kind in ("functions", "statements", "branches"):
            entry = counts.get(kind, {})
            if isinstance(entry, dict):
                ratio = entry.get("ratio")
                percent = f"{100 * ratio:.1f}%" if isinstance(ratio, (int, float)) else "unavailable"
                lines.append(
                    f"{kind}: {entry.get('covered')}/{entry.get('total')} ({percent}) · "
                    f"tests {entry.get('covered_by_tests')} · uncovered {entry.get('uncovered')}"
                )
    reconciliation = data.get("reconciliation")
    if isinstance(reconciliation, dict):
        lines.append(f"Reconciliation: {reconciliation.get('status')}")
        for item in reconciliation.get("declared_without_exercise", []):
            lines.append(
                f"  declared without exercise: {item.get('edge')} "
                f"{item.get('relation')} {item.get('source')} -> {item.get('target')} ({item.get('status')})"
            )
        for item in reconciliation.get("undeclared_execution", []):
            lines.append(
                f"  undeclared execution (incidental, no link created): {item.get('subject')} "
                f"tests {', '.join(item.get('tests', []))}"
            )
        for item in reconciliation.get("uncovered_subjects", []):
            lines.append(f"  uncovered {item.get('kind')}: {item.get('subject')}")
        for item in reconciliation.get("unknown_subjects", []):
            lines.append(f"  unknown {item.get('kind')}: {item.get('subject')} ({item.get('reason')})")
        if reconciliation.get("reasons"):
            lines.append("  uncertainty: " + "; ".join(str(r) for r in reconciliation["reasons"]))
    incremental = data.get("incremental")
    if isinstance(incremental, dict):
        lines.append(f"Incremental: {incremental.get('status')}")
        for key in ("newly_uncovered_branches", "new_branches_uncovered", "lost_coverage",
                    "pre_existing_gaps", "moved"):
            items = incremental.get(key, [])
            if isinstance(items, list) and items:
                labels = ", ".join(str(i.get("subject")) for i in items if isinstance(i, dict))
                lines.append(f"  {key}: {len(items)} ({labels})")
        admission = incremental.get("admission", {})
        if isinstance(admission, dict):
            lines.append(f"  admission {admission.get('mode')}: "
                         f"{'passed' if admission.get('passed') else 'blocked'}")
            for item in admission.get("violations", []):
                lines.append(f"    violation: {item.get('finding')} {item.get('item', {}).get('subject')}")
            for item in admission.get("waived", []):
                lines.append(f"    waived: {item.get('finding')} {item.get('item', {}).get('subject')} "
                             f"({item.get('rule')}: {item.get('reason')})")
    mutation = data.get("mutation")
    if not isinstance(mutation, dict) and "classifications" in data and "summary" in data:
        mutation = data
    if isinstance(mutation, dict):
        summary = mutation.get("summary", {})
        if isinstance(summary, dict):
            lines.append(f"Mutation: dynamic score {summary.get('dynamic_score')} · "
                         f"counts {canonical(summary.get('counts'))} · "
                         f"confirmed survivors {summary.get('confirmed_survivors')} · "
                         f"confirmation pending {summary.get('confirmation_pending')} · "
                         f"unverified {summary.get('unverified')}")
        for item in mutation.get("classifications", []):
            if isinstance(item, dict):
                witness = item.get("witness")
                witness_text = ""
                if isinstance(witness, dict) and isinstance(witness.get("test"), str):
                    witness_text = f" · witness {witness['test']}"
                    failure = witness.get("failure")
                    if isinstance(failure, dict):
                        if type(failure.get("subtest_ordinal")) is int:
                            witness_text += f" subtest #{failure['subtest_ordinal']}"
                        elif isinstance(failure.get("subtest"), str) and data.get("public") is not True:
                            witness_text += f" subtest {failure['subtest']}"
                        witness_text += f" assertion={bool(failure.get('assertion'))}"
                flags = []
                if item.get("confirmed") is True:
                    flags.append("confirmed")
                if item.get("confirmation_pending") is True:
                    flags.append("confirmation pending")
                if item.get("unverified") is True:
                    flags.append("unverified")
                flag_text = f" [{' / '.join(flags)}]" if flags else ""
                lines.append(f"  mutant {item.get('id')}: {item.get('outcome')} "
                             f"({item.get('reason')}){witness_text}{flag_text}")
    return "\n".join(lines) + "\n"


def _as_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _public_category(value: object) -> str:
    if isinstance(value, Mapping):
        for key in ("reason", "category", "error", "message"):
            if key in value:
                return _public_category(value[key])
        return "unknown"
    text = str(value or "").lower()
    if "unverified" in text or "mismatch" in text or "does not match" in text or "absent" in text:
        return "unverified-evidence"
    if "stale" in text:
        return "stale-evidence"
    if "focused" in text:
        return "focused-run"
    if "incomplete" in text:
        return "incomplete-run"
    if "unavailable" in text or "discovery" in text:
        return "unavailable-discovery"
    if "subprocess" in text or "unmeasured" in text:
        return "unmeasured-execution"
    if "pending" in text or "confirmation" in text or "replay" in text:
        return "confirmation-pending"
    if "excluded" in text:
        return "excluded"
    if "uncovered" in text:
        return "uncovered"
    if "partial" in text:
        return "partial-universe"
    if "not exercised" in text or "no selected tests" in text:
        return "unexercised"
    if "fixture" in text:
        return "fixture-error"
    return "unknown"


def _safe_span(span: object) -> dict[str, Any] | None:
    if not isinstance(span, dict):
        return None
    result: dict[str, Any] = {}
    for key in ("path", "start", "end", "line", "column", "start_line", "end_line",
                "start_column", "end_column", "digest"):
        value = span.get(key)
        if isinstance(value, str) and key in ("path", "digest"):
            result[key] = value
        elif type(value) is int and key not in ("path", "digest"):
            result[key] = value
    return result or None


def _safe_observation(observation: object) -> dict[str, Any]:
    if not isinstance(observation, dict):
        return {"functions": [], "statements": [], "branches": [], "unknown_branches": []}
    result: dict[str, Any] = {}
    for kind in SUBJECT_KINDS + ("unknown_branches",):
        values = observation.get(kind, [])
        result[kind] = [str(v) for v in values if isinstance(v, str)] if isinstance(values, list) else []
    return result


def _safe_failure(failure: object) -> dict[str, Any] | None:
    if not isinstance(failure, dict):
        return None
    result: dict[str, Any] = {
        "assertion": bool(failure.get("assertion")),
        "redacted": True,
    }
    if isinstance(failure.get("kind"), str):
        result["kind"] = failure["kind"]
    if isinstance(failure.get("type"), str):
        result["type"] = failure["type"]
    ordinal = failure.get("subtest_ordinal")
    if type(ordinal) is int and ordinal > 0:
        result["subtest_ordinal"] = ordinal
    return result


def _safe_witness(witness: object) -> dict[str, Any] | None:
    if not isinstance(witness, dict):
        return None
    result: dict[str, Any] = {}
    for key in ("test", "subject", "status", "kind", "control_status", "mutant_status",
                "branch", "graph", "edge", "relation", "source", "target", "mutant"):
        if isinstance(witness.get(key), str):
            result[key] = witness[key]
    for key in ("tests", "subjects"):
        values = witness.get(key)
        if isinstance(values, list):
            result[key] = [str(v) for v in values if isinstance(v, str)]
    span = _safe_span(witness.get("span"))
    if span is not None:
        result["span"] = span
    failure = _safe_failure(witness.get("failure"))
    if failure is not None:
        result["failure"] = failure
    return result or None


def _safe_declared(item: object) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    result: dict[str, Any] = {}
    for key in ("edge", "relation", "source", "target", "status", "subject", "test", "reason"):
        value = item.get(key)
        if isinstance(value, str):
            result[key] = _public_category(value) if key == "reason" else value
    for key in ("tests", "subjects"):
        values = item.get(key)
        if isinstance(values, list):
            result[key] = [str(v) for v in values if isinstance(v, str)]
    witness = _safe_witness(item.get("witness"))
    if witness is not None:
        result["witness"] = witness
    return result


def _safe_validation(validation: object) -> dict[str, Any] | None:
    if not isinstance(validation, dict):
        return None
    return {
        "valid": bool(validation.get("valid")),
        "stale": bool(validation.get("stale")),
        "stale_revision": bool(validation.get("stale_revision")),
        "stale_file_count": len(validation.get("stale_files", []))
        if isinstance(validation.get("stale_files"), list) else 0,
        "error_count": len(validation.get("errors", []))
        if isinstance(validation.get("errors"), list) else 0,
        "reasons": [_public_category(r) for r in validation.get("reasons", [])]
        if isinstance(validation.get("reasons"), list) else [],
    }


def _safe_discovery(discovery: object) -> dict[str, Any] | None:
    if not isinstance(discovery, dict):
        return None
    discovered = discovery.get("discovered")
    selected = discovery.get("selected")
    omitted = discovery.get("omitted")
    return {
        "complete": bool(discovery.get("complete")),
        "discovered_count": len(discovered) if isinstance(discovered, list) else 0,
        "selected_count": len(selected) if isinstance(selected, list) else 0,
        "omitted_count": len(omitted) if isinstance(omitted, list) else 0,
        "error_present": bool(discovery.get("error")),
    }


def _safe_run(run: object) -> dict[str, Any] | None:
    if not isinstance(run, dict):
        return None
    result: dict[str, Any] = {}
    for key in ("id", "scope"):
        if isinstance(run.get(key), str):
            result[key] = run[key]
    result["complete"] = bool(run.get("complete"))
    for key in ("tests", "selected", "started", "completed"):
        values = run.get(key)
        if isinstance(values, list):
            result[key] = [str(v) for v in values if isinstance(v, str)]
    result["fixture_error_count"] = len(run.get("fixture_errors", []))         if isinstance(run.get("fixture_errors"), list) else 0
    result["unmeasured_count"] = len(run.get("unmeasured", []))         if isinstance(run.get("unmeasured"), list) else 0
    result["test_digest_count"] = len(run.get("test_digests", {}))         if isinstance(run.get("test_digests"), dict) else 0
    totals = run.get("totals")
    if isinstance(totals, dict):
        result["totals"] = {
            key: totals.get(key) if type(totals.get(key)) is int else 0
            for key in ("selected", "started", "completed", "tests_run")
        }
        outcomes = totals.get("outcomes")
        result["totals"]["outcomes"] = {
            str(k): v for k, v in outcomes.items() if isinstance(v, int)
        } if isinstance(outcomes, dict) else {}
    discovery = _safe_discovery(run.get("discovery"))
    if discovery is not None:
        result["discovery"] = discovery
    subprocesses = run.get("subprocesses")
    if isinstance(subprocesses, dict):
        result["subprocesses"] = {
            "supported": bool(subprocesses.get("supported")),
            "measured": bool(subprocesses.get("measured")),
        }
    return result


def _safe_provenance(data: Mapping[str, Any]) -> dict[str, Any]:
    provenance = _as_dict(data.get("provenance"))
    source = _as_dict(provenance.get("source"))
    tool = _as_dict(provenance.get("tool"))
    environment = _as_dict(provenance.get("environment"))
    files = _as_dict(source.get("files"))
    configuration = _as_dict(tool.get("configuration"))
    return {
        "source": {
            "revision": str(source.get("revision", "")),
            "digest": str(source.get("digest", "")),
            "files": {
                str(path): str(digest) for path, digest in sorted(files.items())
                if isinstance(path, str) and isinstance(digest, str)
            },
        },
        "tool": {
            "name": str(tool.get("name", "")),
            "version": str(tool.get("version", "")),
            "adapter": str(tool.get("adapter", "")),
            "adapter_version": str(tool.get("adapter_version", "")),
            "branch_semantics": str(tool.get("branch_semantics", "")),
            "configuration": {
                "backend": str(configuration.get("backend", "")),
                "coverage_py_available": bool(configuration.get("coverage_py_available")),
            },
        },
        "environment": {
            "python": str(environment.get("python", "")),
            "implementation": str(environment.get("implementation", "")),
            "platform": str(environment.get("platform", "")),
        },
        "run": _safe_run(provenance.get("run")) or {},
    }


def _safe_counts(counts: object) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if not isinstance(counts, dict):
        return result
    for kind in ("functions", "statements", "branches"):
        entry = counts.get(kind)
        if not isinstance(entry, dict):
            continue
        result[kind] = {
            key: entry.get(key) if type(entry.get(key)) in (int, float) else None
            for key in ("total", "covered", "covered_by_tests", "uncovered", "ratio")
        }
    return result


def _safe_reconciliation(reconciliation: object) -> dict[str, Any] | None:
    if not isinstance(reconciliation, dict):
        return None
    result: dict[str, Any] = {
        "status": str(reconciliation.get("status", "")),
        "reasons": [_public_category(r) for r in reconciliation.get("reasons", [])]
        if isinstance(reconciliation.get("reasons"), list) else [],
        "validation": _safe_validation(reconciliation.get("validation")),
        "declared": [d for d in (_safe_declared(i) for i in reconciliation.get("declared", [])) if d],
        "declared_without_exercise": [
            d for d in (_safe_declared(i) for i in reconciliation.get("declared_without_exercise", [])) if d
        ],
        "undeclared_execution": [
            d for d in (_safe_declared(i) for i in reconciliation.get("undeclared_execution", [])) if d
        ],
        "uncovered_subjects": [
            d for d in (_safe_declared(i) for i in reconciliation.get("uncovered_subjects", [])) if d
        ],
        "unknown_subjects": [
            d for d in (_safe_declared(i) for i in reconciliation.get("unknown_subjects", [])) if d
        ],
        "accepted_links_created": [],
    }
    observations = reconciliation.get("observations")
    if isinstance(observations, dict):
        result["observations"] = {}
        for relation in ("executes", "exercises"):
            items = observations.get(relation)
            if isinstance(items, list):
                result["observations"][relation] = [
                    {key: str(item[key]) for key in ("source", "relation", "target", "standing")
                     if isinstance(item, dict) and isinstance(item.get(key), str)}
                    for item in items if isinstance(item, dict)
                ]
    witnesses = reconciliation.get("witnesses")
    if isinstance(witnesses, dict):
        result["witnesses"] = {}
        for subject, witness in witnesses.items():
            if isinstance(subject, str) and isinstance(witness, dict):
                safe: dict[str, Any] = {
                    "kind": str(witness.get("kind", "")),
                    "tests": [str(t) for t in witness.get("tests", [])]
                    if isinstance(witness.get("tests"), list) else [],
                }
                span = _safe_span(witness.get("span"))
                if span is not None:
                    safe["span"] = span
                result["witnesses"][subject] = safe
    return result


def _safe_finding(item: object) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    result: dict[str, Any] = {}
    for key in ("subject", "kind", "baseline_path", "candidate_path", "receipt"):
        if isinstance(item.get(key), str):
            result[key] = item[key]
    if "reason" in item:
        result["reason"] = _public_category(item.get("reason"))
    if "files" in item and isinstance(item.get("files"), list):
        result["stale_file_count"] = len(item["files"])
    if "revision" in item:
        result["stale_revision"] = bool(item.get("revision"))
    span = _safe_span(item.get("span"))
    if span is not None:
        result["span"] = span
    return result


def _safe_incremental(incremental: object) -> dict[str, Any] | None:
    if not isinstance(incremental, dict):
        return None
    result: dict[str, Any] = {"status": str(incremental.get("status", ""))}
    for key in ("newly_uncovered_branches", "new_branches_uncovered", "lost_coverage",
                "gained_coverage", "pre_existing_gaps", "changed_code_gaps", "moved",
                "excluded", "unknowns"):
        values = incremental.get(key)
        if isinstance(values, list):
            result[key] = [f for f in (_safe_finding(i) for i in values) if f]
    for key in ("changed_files",):
        values = incremental.get(key)
        if isinstance(values, list):
            result[key] = [str(v) for v in values if isinstance(v, str)]
    for key in ("coverage", "trend"):
        values = incremental.get(key)
        if isinstance(values, dict):
            if key == "coverage":
                result[key] = {
                    "baseline": _safe_counts(values.get("baseline")),
                    "candidate": _safe_counts(values.get("candidate")),
                }
            else:
                result[key] = {
                    str(kind): {
                        field: entry.get(field) if type(entry.get(field)) in (int, float) else None
                        for field in ("baseline_ratio", "candidate_ratio", "delta", "covered_delta")
                    }
                    for kind, entry in values.items() if isinstance(entry, dict)
                }
    for key in ("baseline", "candidate"):
        entry = incremental.get(key)
        if isinstance(entry, dict):
            source = _as_dict(entry.get("source"))
            result[key] = {
                "source": {
                    "revision": str(source.get("revision", "")),
                    "digest": str(source.get("digest", "")),
                },
                "run": _safe_run(entry.get("run")) or {},
                "coverage": _safe_counts(entry.get("coverage")),
                "validation": _safe_validation(entry.get("validation")),
            }
    admission = incremental.get("admission")
    if isinstance(admission, dict):
        result["admission"] = {
            "mode": str(admission.get("mode", "")),
            "passed": bool(admission.get("passed")),
            "policy_version": admission.get("policy_version")
            if type(admission.get("policy_version")) is int else None,
            "violations": [
                {
                    "finding": str(item.get("finding", "")),
                    "rule": str(item.get("rule", "")),
                    "reason": _public_category(item.get("reason")),
                    "item": _safe_finding(item.get("item")),
                }
                for item in admission.get("violations", [])
                if isinstance(item, dict)
            ] if isinstance(admission.get("violations"), list) else [],
            "waived": [
                {
                    "finding": str(item.get("finding", "")),
                    "rule": str(item.get("rule", "")),
                    "reason": _public_category(item.get("reason")),
                    "item": _safe_finding(item.get("item")),
                }
                for item in admission.get("waived", [])
                if isinstance(item, dict)
            ] if isinstance(admission.get("waived"), list) else [],
        }
    return result


def _safe_mutation(mutation: object) -> dict[str, Any] | None:
    if not isinstance(mutation, dict):
        return None
    result: dict[str, Any] = {}
    faults = mutation.get("required_faults")
    if isinstance(faults, list):
        result["required_faults"] = [
            {
                "family": str(item.get("family", "")),
                "subject": str(item.get("subject", "")),
                "path": str(item.get("path", "")) if isinstance(item.get("path"), str) else None,
                "operators": [str(x) for x in item.get("operators", [])]
                if isinstance(item.get("operators"), list) else [],
                "required": bool(item.get("required", True)),
                "reason": _public_category(item.get("reason")),
            }
            for item in faults if isinstance(item, dict)
        ]
    mutants = mutation.get("mutants")
    if isinstance(mutants, list):
        result["mutants"] = [
            {
                "id": str(item.get("id", "")),
                "subject": str(item.get("subject", "")),
                "family": str(item.get("family", "")),
                "path": str(item.get("path", "")) if isinstance(item.get("path"), str) else None,
            }
            for item in mutants if isinstance(item, dict)
        ]
    classifications = mutation.get("classifications")
    if isinstance(classifications, list):
        safe_classifications = []
        for item in classifications:
            if not isinstance(item, dict):
                continue
            safe_classifications.append({
                "id": str(item.get("id", "")),
                "subject": str(item.get("subject", "")),
                "family": str(item.get("family", "")),
                "outcome": str(item.get("outcome", "")),
                "apparent_outcome": str(item.get("apparent_outcome", ""))
                if item.get("apparent_outcome") is not None else None,
                "runnable": bool(item.get("runnable", True)),
                "confirmed": bool(item.get("confirmed")),
                "confirmation_pending": bool(item.get("confirmation_pending")),
                "unverified": bool(item.get("unverified")),
                "generated": bool(item.get("generated", True)),
                "missing_run": bool(item.get("missing_run")),
                "obligation": str(item.get("obligation", "")) if item.get("obligation") else None,
                "reason": _public_category(item.get("reason")),
                "witness": _safe_witness(item.get("witness")),
            })
        result["classifications"] = safe_classifications
    summary = mutation.get("summary")
    if isinstance(summary, dict):
        counts = summary.get("counts")
        result["summary"] = {
            "counts": {str(k): v for k, v in counts.items() if isinstance(v, int)}
            if isinstance(counts, dict) else {},
            "dynamic_score": summary.get("dynamic_score")
            if type(summary.get("dynamic_score")) in (int, float) else None,
            "denominator": summary.get("denominator")
            if type(summary.get("denominator")) is int else 0,
            "confirmed_survivors": summary.get("confirmed_survivors")
            if type(summary.get("confirmed_survivors")) is int else 0,
            "uncovered_runnable_survivors": summary.get("uncovered_runnable_survivors")
            if type(summary.get("uncovered_runnable_survivors")) is int else 0,
            "pending_uncovered_obligations": summary.get("pending_uncovered_obligations")
            if type(summary.get("pending_uncovered_obligations")) is int else 0,
            "runnable_uncovered_obligations": summary.get("runnable_uncovered_obligations")
            if type(summary.get("runnable_uncovered_obligations")) is int else 0,
            "confirmation_pending": summary.get("confirmation_pending")
            if type(summary.get("confirmation_pending")) is int else 0,
            "unknown": summary.get("unknown") if type(summary.get("unknown")) is int else 0,
            "invalid": summary.get("invalid") if type(summary.get("invalid")) is int else 0,
            "unverified": summary.get("unverified") if type(summary.get("unverified")) is int else 0,
        }
    relations = mutation.get("relations")
    if isinstance(relations, list):
        safe_relations = []
        for item in relations:
            if not isinstance(item, dict):
                continue
            safe_relations.append({
                "source": str(item.get("source", "")),
                "relation": str(item.get("relation", "")),
                "target": str(item.get("target", "")),
                "standing": str(item.get("standing", "")),
                "witness": _safe_witness(item.get("witness")),
            })
        result["relations"] = safe_relations
    result["full_replay"] = bool(mutation.get("full_replay"))
    prioritization = mutation.get("prioritization")
    if isinstance(prioritization, list):
        safe_prioritization = []
        for item in prioritization:
            if not isinstance(item, dict):
                continue
            safe_prioritization.append({
                "mutant": item.get("mutant") if isinstance(item.get("mutant"), str) else None,
                "subject": item.get("subject") if isinstance(item.get("subject"), str) else None,
                "family": item.get("family") if isinstance(item.get("family"), str) else None,
                "relevant_subjects": [str(x) for x in item.get("relevant_subjects", [])]
                if isinstance(item.get("relevant_subjects"), list) else [],
                "tests": [str(x) for x in item.get("tests", [])]
                if isinstance(item.get("tests"), list) else [],
                "widen": bool(item.get("widen")),
                "widen_reasons": [_public_category(x) for x in item.get("widen_reasons", [])]
                if isinstance(item.get("widen_reasons"), list) else [],
                "uncovered": bool(item.get("uncovered")),
                "full_suite": [str(x) for x in item.get("full_suite", [])]
                if isinstance(item.get("full_suite"), list) else [],
                "observed_tests": [str(x) for x in item.get("observed_tests", [])]
                if isinstance(item.get("observed_tests"), list) else [],
                "discovered_tests": [str(x) for x in item.get("discovered_tests", [])]
                if isinstance(item.get("discovered_tests"), list) else [],
                "omitted_tests": [str(x) for x in item.get("omitted_tests", [])]
                if isinstance(item.get("omitted_tests"), list) else [],
                "new_tests": [str(x) for x in item.get("new_tests", [])]
                if isinstance(item.get("new_tests"), list) else [],
                "discovery_available": bool(item.get("discovery_available")),
                "fresh_discovery_required": bool(item.get("fresh_discovery_required")),
                "confirmation_pending": bool(item.get("confirmation_pending")),
                "discovery_error_present": bool(item.get("discovery_error")),
            })
        result["prioritization"] = safe_prioritization
    if isinstance(mutation.get("unmapped_subjects"), list):
        result["unmapped_subjects"] = [str(x) for x in mutation["unmapped_subjects"]]
    if "plan_complete" in mutation:
        result["plan_complete"] = bool(mutation.get("plan_complete"))
    return result


def public_report(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return an explicit allowlisted public view preserving safe evidence and uncertainty."""
    unknowns = data.get("unknowns", [])
    categories: set[str] = set()
    if isinstance(unknowns, list):
        for item in unknowns:
            categories.add(_public_category(item))
    reconciliation = data.get("reconciliation")
    if isinstance(reconciliation, dict):
        for reason in reconciliation.get("reasons", []) or []:
            categories.add(_public_category(reason))
        for item in reconciliation.get("unknown_subjects", []) or []:
            if isinstance(item, dict):
                categories.add(_public_category(item.get("reason")))
    incremental = data.get("incremental")
    if isinstance(incremental, dict):
        for item in incremental.get("unknowns", []) or []:
            categories.add(_public_category(item))
    mutation = data.get("mutation")
    if isinstance(mutation, dict):
        for item in mutation.get("classifications", []) or []:
            if isinstance(item, dict) and item.get("outcome") in ("unknown", "ungenerated", "pending", "unverified"):
                categories.add(_public_category(item.get("reason")))
    declared = data.get("declared", [])
    observed = _as_dict(data.get("observed"))
    tests = _as_dict(observed.get("tests"))
    safe_tests: dict[str, Any] = {}
    for test_id, observation in sorted(tests.items()):
        if not isinstance(test_id, str) or not isinstance(observation, dict):
            continue
        entry = _safe_observation(observation)
        entry["status"] = str(observation.get("status", ""))
        failure = _safe_failure(observation.get("failure"))
        if failure is not None:
            entry["failure"] = failure
        location = observation.get("location")
        if isinstance(location, dict):
            safe_location: dict[str, Any] = {}
            if isinstance(location.get("name"), str):
                safe_location["name"] = location["name"]
            if type(location.get("line")) is int:
                safe_location["line"] = location["line"]
            if safe_location:
                entry["location"] = safe_location
        safe_tests[test_id] = entry
    functions: dict[str, Any] = {}
    observed_functions = _as_dict(observed.get("functions"))
    if observed_functions:
        for subject, entry in sorted(observed_functions.items()):
            if isinstance(subject, str) and isinstance(entry, dict):
                functions[subject] = {
                    "covered": bool(entry.get("covered")),
                    "tests": [str(t) for t in entry.get("tests", [])]
                    if isinstance(entry.get("tests"), list) else [],
                    "span": _safe_span(entry.get("span")),
                }
    branches: dict[str, Any] = {}
    observed_branches = _as_dict(observed.get("branches"))
    if observed_branches:
        for subject, entry in sorted(observed_branches.items()):
            if isinstance(subject, str) and isinstance(entry, dict):
                branches[subject] = {
                    "branch": entry.get("branch") if isinstance(entry.get("branch"), str) else None,
                    "covered": bool(entry.get("covered")),
                    "tests": [str(t) for t in entry.get("tests", [])]
                    if isinstance(entry.get("tests"), list) else [],
                    "span": _safe_span(entry.get("span")),
                }
    shared: dict[str, Any] = {}
    observed_shared = _as_dict(observed.get("shared"))
    if observed_shared:
        for phase in ("setup", "teardown", "other"):
            shared[phase] = _safe_observation(observed_shared.get(phase, {}))
    by_requirement: dict[str, Any] = {}
    if isinstance(data.get("by_requirement"), dict):
        for key, bucket in sorted(data["by_requirement"].items()):
            if not isinstance(key, str) or not isinstance(bucket, dict):
                continue
            by_requirement[key] = {
                "declared": [d for d in (_safe_declared(i) for i in bucket.get("declared", [])) if d]
                if isinstance(bucket.get("declared"), list) else [],
                "observed_tests": [str(t) for t in bucket.get("observed_tests", [])]
                if isinstance(bucket.get("observed_tests"), list) else [],
                "subjects": [str(s) for s in bucket.get("subjects", [])]
                if isinstance(bucket.get("subjects"), list) else [],
            }
    exclusions: list[dict[str, Any]] = []
    if isinstance(data.get("exclusions"), list):
        for item in data["exclusions"]:
            if isinstance(item, dict):
                exclusions.append({
                    "pattern": str(item.get("pattern", "")),
                    "reason": _public_category(item.get("reason")),
                })
            elif isinstance(item, str):
                exclusions.append({"pattern": item})
    result = {
        "format": str(data.get("format", "")),
        "version": data.get("version") if type(data.get("version")) is int else None,
        "target": str(data.get("target", "")),
        "subject": str(data.get("subject", "")),
        "public": True,
        "counts": _safe_counts(data.get("counts")),
        "denominators": {
            str(k): v for k, v in (data.get("denominators") or {}).items()
            if isinstance(k, str) and type(v) is int
        } if isinstance(data.get("denominators"), dict) else {},
        "exclusions": exclusions,
        "unknowns": sorted(categories),
        "uncertainty": sorted(categories),
        "provenance": _safe_provenance(data),
        "validation": _safe_validation(data.get("validation")),
        "declared": [d for d in (_safe_declared(i) for i in declared) if d] if isinstance(declared, list) else [],
        "reconciliation": _safe_reconciliation(reconciliation),
        "observed": {
            "functions": functions,
            "branches": branches,
            "tests": safe_tests,
            "shared": shared,
            "unattributed": _safe_observation(observed.get("unattributed", {})),
        },
        "by_requirement": by_requirement,
        "incremental": _safe_incremental(incremental),
        "trends": None,
        "mutation": _safe_mutation(mutation),
        "redactions": {
            "code_excerpts": True,
            "diagnostics": True,
            "failure_messages": True,
            "source_configuration_paths": True,
        },
    }
    trends = data.get("trends")
    if isinstance(trends, dict):
        result["trends"] = {
            str(kind): {
                field: entry.get(field) if type(entry.get(field)) in (int, float) else None
                for field in ("baseline_ratio", "candidate_ratio", "delta", "covered_delta")
            }
            for kind, entry in trends.items() if isinstance(entry, dict)
        }
    return result


def render_public_html(data: Mapping[str, Any]) -> str:
    """Render a small offline public report with consistent counts and drill-down."""
    public = data if data.get("public") is True else public_report(data)
    counts = public.get("counts", {})
    public_provenance: dict[str, Any] = (
        public["provenance"] if isinstance(public.get("provenance"), dict) else {}
    )
    public_run: dict[str, Any] = (
        public_provenance["run"] if isinstance(public_provenance.get("run"), dict) else {}
    )
    lines = [
        "<!doctype html>",
        '<html lang="en"><head><meta charset="utf-8">',
        "<title>Execution coverage · public view</title>",
        "<style>body{font:16px/1.5 system-ui,sans-serif;margin:2rem auto;max-width:1100px;padding:0 1rem}"
        "table{border-collapse:collapse;width:100%;margin:1rem 0}th,td{border:1px solid #ccc;padding:.4rem;text-align:left}"
        "code{font-family:monospace}</style></head><body>",
        f"<h1>Execution coverage · {escape(str(public.get('subject', '')))}</h1>",
        f"<p>Target <code>{escape(str(public.get('target', '')))}</code> · format v{escape(str(public.get('version', '')))} · "
        f"scope <code>{escape(str(public_run.get('scope', '')))}</code> · public redacted view</p>",
        "<h2>Counts</h2><table><tr><th>Kind</th><th>Covered</th><th>Total</th><th>Ratio</th><th>Uncovered</th></tr>",
    ]
    if isinstance(counts, dict):
        for kind in ("functions", "statements", "branches"):
            entry = counts.get(kind, {})
            if isinstance(entry, dict):
                lines.append(
                    f"<tr><td>{escape(kind)}</td><td>{escape(str(entry.get('covered')))}</td>"
                    f"<td>{escape(str(entry.get('total')))}</td>"
                    f"<td>{escape(str(entry.get('ratio')))}</td>"
                    f"<td>{escape(str(entry.get('uncovered')))}</td></tr>"
                )
    lines.append("</table>")
    uncertainty = public.get("uncertainty", [])
    lines.append("<h2>Uncertainty</h2><p>" + escape(", ".join(uncertainty) if uncertainty else "none recorded") + "</p>")
    lines.append("<h2>Declared links</h2><table><tr><th>Edge</th><th>Relation</th><th>Source</th><th>Target</th><th>Status</th></tr>")
    for item in public.get("declared", []):
        if isinstance(item, dict):
            lines.append(
                f"<tr><td>{escape(str(item.get('edge')))}</td><td>{escape(str(item.get('relation')))}</td>"
                f"<td><code>{escape(str(item.get('source')))}</code></td>"
                f"<td><code>{escape(str(item.get('target')))}</code></td>"
                f"<td>{escape(str(item.get('status')))}</td></tr>"
            )
    lines.append("</table>")
    observed = public.get("observed", {})
    lines.append("<h2>Observed execution</h2>")
    if isinstance(observed, dict):
        functions = observed.get("functions", {})
        lines.append("<table><tr><th>Function</th><th>Covered</th><th>Tests</th></tr>")
        if isinstance(functions, dict):
            for subject, entry in sorted(functions.items()):
                if isinstance(entry, dict):
                    lines.append(
                        f"<tr><td><code>{escape(str(subject))}</code></td>"
                        f"<td>{escape(str(entry.get('covered')))}</td>"
                        f"<td>{escape(', '.join(str(t) for t in entry.get('tests', [])))}</td></tr>"
                    )
        lines.append("</table>")
        branches = observed.get("branches", {})
        lines.append("<table><tr><th>Branch outcome</th><th>Covered</th><th>Tests</th></tr>")
        if isinstance(branches, dict):
            for subject, entry in sorted(branches.items()):
                if isinstance(entry, dict):
                    lines.append(
                        f"<tr><td><code>{escape(str(subject))}</code></td>"
                        f"<td>{escape(str(entry.get('covered')))}</td>"
                        f"<td>{escape(', '.join(str(t) for t in entry.get('tests', [])))}</td></tr>"
                    )
        lines.append("</table>")
    incremental = public.get("incremental")
    if isinstance(incremental, dict):
        lines.append("<h2>Trends and incremental comparison</h2><table><tr><th>Finding</th><th>Count</th></tr>")
        for key in ("lost_coverage", "newly_uncovered_branches", "new_branches_uncovered",
                    "pre_existing_gaps", "changed_code_gaps", "moved", "excluded", "unknowns"):
            value = incremental.get(key, [])
            lines.append(f"<tr><td>{escape(key)}</td><td>{len(value) if isinstance(value, list) else escape(str(value))}</td></tr>")
        lines.append("</table>")
        trends = public.get("trends")
        if isinstance(trends, dict):
            lines.append("<table><tr><th>Kind</th><th>Baseline</th><th>Candidate</th><th>Delta</th></tr>")
            for kind, entry in sorted(trends.items()):
                if isinstance(entry, dict):
                    lines.append(
                        f"<tr><td>{escape(str(kind))}</td><td>{escape(str(entry.get('baseline_ratio')))}</td>"
                        f"<td>{escape(str(entry.get('candidate_ratio')))}</td>"
                        f"<td>{escape(str(entry.get('delta')))}</td></tr>"
                    )
            lines.append("</table>")
    mutation = public.get("mutation")
    if isinstance(mutation, dict):
        lines.append("<h2>Mutation obligations and detection</h2>")
        summary = mutation.get("summary", {})
        if isinstance(summary, dict):
            lines.append("<p>Dynamic score: " + escape(str(summary.get("dynamic_score"))) + "</p>")
        lines.append("<table><tr><th>ID</th><th>Subject</th><th>Family</th><th>Outcome</th><th>Confirmed</th><th>Confirmation pending</th><th>Witness</th></tr>")
        for item in mutation.get("classifications", []):
            if isinstance(item, dict):
                witness: dict[str, Any] = (
                    item["witness"] if isinstance(item.get("witness"), dict) else {}
                )
                witness_text = str(witness.get("test", ""))
                failure = witness.get("failure") if isinstance(witness.get("failure"), dict) else None
                if failure:
                    if type(failure.get("subtest_ordinal")) is int:
                        witness_text += f" / subtest #{failure['subtest_ordinal']}"
                    witness_text += f" / assertion={bool(failure.get('assertion'))}"
                lines.append(
                    f"<tr><td><code>{escape(str(item.get('id')))}</code></td>"
                    f"<td><code>{escape(str(item.get('subject')))}</code></td>"
                    f"<td>{escape(str(item.get('family')))}</td>"
                    f"<td>{escape(str(item.get('outcome')))}</td>"
                    f"<td>{escape(str(item.get('confirmed')))}</td>"
                    f"<td>{escape(str(item.get('confirmation_pending')))}</td>"
                    f"<td>{escape(witness_text)}</td></tr>"
                )
        lines.append("</table>")
    lines.append("</body></html>")
    return "\n".join(lines) + "\n"


def _input_path(root: Path, name: str) -> Path:
    candidate = Path(name)
    return candidate if candidate.is_absolute() else project.local(root, name)


def load_policy(root: Path, name: str | None) -> dict[str, Any] | None:
    if name is None:
        return None
    path = _input_path(root, name)
    data = records.load(path)
    if not isinstance(data, dict):
        raise ValueError("policy must be a JSON object")
    if type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("policy must declare version 1")
    return data


def run(root: Path, index: Callable[..., t.Rows], args: t.Namespace) -> int:
    """CLI dispatcher for execution evidence operations."""
    operation = args.operation
    if operation == "collect":
        if __package__:
            from . import python_coverage
        else:
            import python_coverage
        select = getattr(args, "test", None) or None
        source = getattr(args, "source", None) or None
        receipt = python_coverage.collect(
            root,
            test_names=select,
            source_patterns=source,
            pattern=getattr(args, "pattern", None),
            test_dir=getattr(args, "tests_dir", None),
            output=getattr(args, "output", None),
            backend=getattr(args, "backend", "auto"),
        )
        output = getattr(args, "output", None)
        if output:
            path = _input_path(root, output)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                            encoding="utf8")
            print(f"wrote {output}")
        else:
            print(json.dumps(receipt, indent=2, sort_keys=True, ensure_ascii=False))
        return 0
    if operation == "validate":
        path = _input_path(root, args.receipt)
        receipt = records.load(path)
        result = validate_receipt(receipt, root)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["valid"] and not result["stale"] else 1
    if operation == "attribute":
        receipt = records.load(_input_path(root, args.receipt))
        result = attribute(receipt, getattr(args, "query", None),
                           reverse=bool(getattr(args, "reverse", False)),
                           kind=getattr(args, "kind", None))
        if getattr(args, "branch", None):
            result = branch_distinction(receipt, args.branch)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    if operation == "reconcile":
        if __package__:
            from . import semantic
        else:
            import semantic
        receipt = records.load(_input_path(root, args.receipt))
        groups: t.Records = {}
        rows = index(root, interventions=groups)
        graph = semantic.snapshot(root, rows)
        result = reconcile(graph, receipt, root=root)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["status"] == "complete" else 1
    if operation == "compare":
        baseline = records.load(_input_path(root, args.baseline))
        candidate = records.load(_input_path(root, args.candidate))
        policy = load_policy(root, getattr(args, "policy", None))
        baseline_root = (
            _input_path(root, args.baseline_root) if getattr(args, "baseline_root", None) else None
        )
        candidate_root = (
            _input_path(root, args.candidate_root) if getattr(args, "candidate_root", None) else None
        )
        result = compare_receipts(
            baseline, candidate, root=root, baseline_root=baseline_root,
            candidate_root=candidate_root, policy=policy,
            changed_paths=getattr(args, "changed_path", None) or None,
        )
        print(json.dumps(result, indent=2, sort_keys=True))
        admission = result["admission"]
        return 0 if admission["passed"] else 1
    if operation == "report":
        if __package__:
            from . import semantic
        else:
            import semantic
        receipt = records.load(_input_path(root, args.receipt))
        report_groups: t.Records = {}
        rows = index(root, interventions=report_groups)
        report_graph: dict[str, Any] | None = semantic.snapshot(root, rows) if getattr(args, "graph", True) else None
        report_baseline: dict[str, Any] | None = (
            records.load(_input_path(root, args.baseline)) if getattr(args, "baseline", None) else None
        )
        policy = load_policy(root, getattr(args, "policy", None))
        baseline_root = (
            _input_path(root, args.baseline_root) if getattr(args, "baseline_root", None) else None
        )
        candidate_root = (
            _input_path(root, args.candidate_root) if getattr(args, "candidate_root", None) else None
        )
        required_faults: list[dict[str, Any]] | None = None
        planned_mutation: dict[str, Any] | None = None
        mutation_policy_path = getattr(args, "mutation_policy", None)
        if mutation_policy_path:
            mutation_policy = load_policy(root, mutation_policy_path)
            report_changed: list[object] = []
            for raw in getattr(args, "changed_subject", None) or []:
                if "=" in raw:
                    key, value = raw.split("=", 1)
                    report_changed.append({key: value})
                else:
                    report_changed.append(raw)
            planned_mutation = plan_mutation(root, receipt, report_changed, mutation_policy)
            required_faults = [
                item for item in planned_mutation.get("required", [])
                if isinstance(item, dict)
            ]
        mutants: list[dict[str, Any]] | None = None
        if getattr(args, "mutants", None):
            raw_text = _input_path(root, args.mutants).read_text("utf8")
            raw_mutants = json.loads(raw_text)
            if isinstance(raw_mutants, dict):
                raw_mutants = raw_mutants.get("mutants", [])
            if not isinstance(raw_mutants, list) or not all(isinstance(m, dict) for m in raw_mutants):
                raise ValueError("mutants file must contain an array of mutant objects")
            mutants = raw_mutants
        mutation_observations: dict[str, dict[str, Any]] | None = None
        if getattr(args, "mutation_observations", None):
            raw_observations = records.load(_input_path(root, args.mutation_observations))
            if not isinstance(raw_observations, dict):
                raise ValueError("mutation observations must be an object")
            mutation_observations = {
                str(key): value for key, value in raw_observations.items() if isinstance(value, dict)
            }
        result = report(
            root, receipt, report_graph, baseline=report_baseline,
            baseline_root=baseline_root, candidate_root=candidate_root, policy=policy,
            changed_paths=getattr(args, "changed_path", None) or None,
            required_faults=required_faults, mutants=mutants,
            mutation_observations=mutation_observations,
            full_replay=bool(getattr(args, "full_replay", False)),
        )
        if planned_mutation is not None and isinstance(result.get("mutation"), dict):
            result["mutation"]["prioritization"] = planned_mutation.get("prioritization", [])
            result["mutation"]["unmapped_subjects"] = planned_mutation.get("unmapped_subjects", [])
            result["mutation"]["plan_complete"] = planned_mutation.get("complete", False)
        if getattr(args, "public", False) or getattr(args, "html", False):
            public = public_report(result)
            if getattr(args, "html", False):
                print(render_public_html(result), end="")
            elif getattr(args, "text", False):
                print(render_text(public), end="")
            else:
                print(json.dumps(public, indent=2, sort_keys=True, ensure_ascii=False))
            return 0
        if getattr(args, "text", False):
            print(render_text(result), end="")
        else:
            print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
        return 0
    if operation == "mutation-plan":
        receipt = records.load(_input_path(root, args.receipt))
        policy = load_policy(root, args.policy)
        changed: list[object] = []
        for raw in getattr(args, "changed_subject", None) or []:
            if "=" in raw:
                key, value = raw.split("=", 1)
                changed.append({key: value})
            else:
                changed.append(raw)
        planned = plan_mutation(root, receipt, changed, policy)
        print(json.dumps(planned, indent=2, sort_keys=True))
        pending = any(
            isinstance(item, dict) and item.get("confirmation_pending")
            for item in planned.get("prioritization", [])
        )
        return 0 if planned["complete"] and not pending else 1
    raise ValueError(f"unknown execution operation {operation}")
