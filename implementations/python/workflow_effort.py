"""FR-69 through FR-71. Opt-in local workflow effort recorder and v1 export."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

try:  # POSIX advisory locking; the store is local to one session.
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback keeps the tool usable.
    fcntl = None  # type: ignore[assignment]


Record = dict[str, Any]
Event = dict[str, Any]

INSTRUMENT_VERSION = "1"
MAX_LOG_BYTES = 1024 * 1024
MAX_SESSIONS = 20
MAX_AFFECTED_CONSUMERS = 4096
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SAFE_SHA = re.compile(r"^(?:[0-9a-fA-F]{7,64}|HEAD)$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
STAGE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
OPERATION = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
CAUSE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

OUTCOMES = ("completed", "pending", "failed", "interrupted", "unknown")
SESSION_OUTCOMES = ("complete", "completed", "incomplete", "pending", "failed", "interrupted", "unknown")
CAUSES = ("initial", "repeat", "retry", "recovery", "changed_input", "unknown_input")
STAGES = (
    "discover",
    "design",
    "implement",
    "review",
    "verify",
    "guidance",
    "typing",
    "test",
    "build",
    "commit",
    "unknown",
)
OPERATIONS = (
    "build",
    "test",
    "test_selection",
    "typing",
    "full_suite",
    "shared_review",
    "shared_review_approval",
    "guidance_inspection",
    "evidence_replay",
    "index",
    "verify",
    "check",
    "plan",
    "status",
    "review",
    "review_approval",
    "opaque",
    "preservation_plan",
    "validator_launch",
)
ENV_DIR = "SPECMAKE_WORKFLOW_EFFORT_DIR"
ENV_PARENT = "SPECMAKE_WORKFLOW_EFFORT_PARENT"
ENV_STAGE = "SPECMAKE_WORKFLOW_EFFORT_STAGE"
ENV_INTERNAL = "SPECMAKE_WORKFLOW_EFFORT_INTERNAL"


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _os_family() -> str:
    name = sys.platform.lower()
    if name.startswith("linux"):
        return "linux"
    if name.startswith("darwin"):
        return "darwin"
    if name.startswith("win"):
        return "windows"
    return "posix"


def _validate_id(value: object, label: str) -> str:
    if not isinstance(value, str) or not SAFE_ID.fullmatch(value) or ".." in value:
        raise ValueError(f"invalid {label}")
    return value


def validate_session_id(value: object) -> str:
    return _validate_id(value, "session id")


def validate_scenario(value: object) -> str:
    return _validate_id(value, "scenario")


def validate_stage(value: object) -> str:
    if not isinstance(value, str) or value not in STAGES:
        raise ValueError(f"invalid stage; expected one of {', '.join(STAGES)}")
    return value


def validate_operation(value: object) -> str:
    if not isinstance(value, str) or value not in OPERATIONS:
        raise ValueError("invalid workflow effort operation")
    return value


def validate_outcome(value: object) -> str:
    if not isinstance(value, str) or value not in OUTCOMES:
        raise ValueError("invalid event outcome")
    return value


def validate_session_outcome(value: object) -> str:
    if not isinstance(value, str) or value not in SESSION_OUTCOMES:
        raise ValueError("invalid session outcome")
    return value


def _validate_digest(value: object, label: str, *, allow_none: bool = True) -> str | None:
    if value is None and allow_none:
        return None
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise ValueError(f"invalid {label} digest")
    return value


def _store(root: Path) -> Path:
    build = root / ".build"
    if build.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    if build.exists() and not build.is_dir():
        raise ValueError("invalid .build path for workflow effort store")
    store = build / "workflow-effort"
    if store.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    if store.exists() and not store.is_dir():
        raise ValueError("invalid workflow effort store")
    return store


def _ensure_store(root: Path) -> Path:
    build = root / ".build"
    if build.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    build.mkdir(exist_ok=True)
    if build.is_symlink() or not build.is_dir():
        raise ValueError("refusing workflow effort writes through a symlink")
    store = build / "workflow-effort"
    if store.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    store.mkdir(exist_ok=True)
    if store.is_symlink() or not store.is_dir():
        raise ValueError("refusing workflow effort writes through a symlink")
    return store


def _session_dir(root: Path, session_id: str, *, must_exist: bool = True) -> Path:
    sid = validate_session_id(session_id)
    store = _store(root)
    if store.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    path = store / sid
    if path.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    if must_exist and not path.is_dir():
        raise ValueError(f"unknown workflow effort session {sid}")
    return path


def _check_file(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    if path.exists() and not path.is_file():
        raise ValueError("invalid workflow effort store file")


def _atomic_write(path: Path, data: bytes) -> None:
    if path.parent.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    _check_file(path)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    _check_file(temporary)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    try:
        os.replace(temporary, path)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def _encode(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


@contextmanager
def _locked(session_dir: Path) -> Iterator[None]:
    if session_dir.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    lock = session_dir / "lock"
    _check_file(lock)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        if fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def _meta_path(session_dir: Path) -> Path:
    path = session_dir / "meta.json"
    _check_file(path)
    return path


def _events_path(session_dir: Path) -> Path:
    path = session_dir / "events.jsonl"
    _check_file(path)
    return path


def _load_meta(session_dir: Path) -> Record:
    path = _meta_path(session_dir)
    if not path.is_file():
        raise ValueError("missing workflow effort session metadata")
    try:
        text = path.read_text("utf-8")
    except OSError:
        raise
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ValueError("invalid workflow effort session metadata") from exc
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("invalid workflow effort session metadata")
    return data


def _write_meta(session_dir: Path, meta: Record) -> None:
    _atomic_write(_meta_path(session_dir), _encode(meta))


def _validate_event(event: object) -> Event:
    if not isinstance(event, dict) or set(event) != {
        "id", "parent_id", "stage", "operation", "input_digest", "cause", "outcome",
        "duration_ms", "exit_code", "counts",
    }:
        raise ValueError("invalid workflow effort event")
    identifier = event["id"]
    parent = event["parent_id"]
    duration = event["duration_ms"]
    exit_code = event["exit_code"]
    counts = event["counts"]
    if type(identifier) is not int or identifier < 1:
        raise ValueError("invalid workflow effort event id")
    if parent is not None and (type(parent) is not int or parent < 1):
        raise ValueError("invalid workflow effort event parent")
    stage = event["stage"]
    operation = event["operation"]
    cause = event["cause"]
    outcome = event["outcome"]
    if not isinstance(stage, str) or stage not in STAGES:
        raise ValueError("invalid workflow effort event stage")
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise ValueError("invalid workflow effort event operation")
    if not isinstance(cause, str) or cause not in CAUSES:
        raise ValueError("invalid workflow effort event cause")
    validate_outcome(outcome)
    _validate_digest(event["input_digest"], "input")
    if type(duration) is not int or duration < 0:
        raise ValueError("invalid workflow effort event duration")
    if exit_code is not None and type(exit_code) is not int:
        raise ValueError("invalid workflow effort event exit code")
    if not isinstance(counts, dict):
        raise ValueError("invalid workflow effort event counts")
    for key, value in counts.items():
        if not isinstance(key, str) or not OPERATION.fullmatch(key) or type(value) is not int or value < 0:
            raise ValueError("invalid workflow effort event count")
    return event


def _read_events_unlocked(session_dir: Path) -> list[Event]:
    path = _events_path(session_dir)
    if not path.is_file():
        return []
    raw = path.read_bytes()
    if len(raw) > MAX_LOG_BYTES:
        raise ValueError("workflow effort log exceeds limit")
    events: list[Event] = []
    for line in raw.decode("utf-8").splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError as exc:
            raise ValueError("invalid workflow effort event log") from exc
        events.append(_validate_event(value))
    ids = [int(e["id"]) for e in events]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate workflow effort event id")
    return sorted(events, key=lambda item: int(item["id"]))


def _write_events_unlocked(session_dir: Path, meta: Record, events: list[Event]) -> bool:
    ordered = sorted(events, key=lambda item: int(item["id"]))
    data = b"".join(
        (json.dumps(_validate_event(event), sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        for event in ordered
    )
    if len(data) > MAX_LOG_BYTES:
        meta["truncated"] = True
        _write_meta(session_dir, meta)
        return False
    _atomic_write(_events_path(session_dir), data)
    return True


def _append_event_unlocked(session_dir: Path, meta: Record, event: Event) -> bool:
    _validate_event(event)
    path = _events_path(session_dir)
    existing = path.stat().st_size if path.is_file() else 0
    line = (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if existing + len(line) > MAX_LOG_BYTES:
        meta["truncated"] = True
        _write_meta(session_dir, meta)
        return False
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)
    return True


def _failure_state(prior: list[Event]) -> tuple[bool, str | None]:
    active = False
    failed_digest: str | None = None
    for event in sorted(prior, key=lambda item: int(item["id"])):
        outcome = event["outcome"]
        if outcome in ("failed", "interrupted", "unknown"):
            active = True
            failed_digest = event["input_digest"] if isinstance(event["input_digest"], str) else None
        elif outcome in ("completed", "pending"):
            active = False
            failed_digest = None
    return active, failed_digest


def _classify_relation(
    prior: list[Event],
    operation: str,
    stage: str,
    digest: str | None,
) -> tuple[str, bool]:
    same_scope = [e for e in prior if e["operation"] == operation and e["stage"] == stage]
    if not same_scope:
        return "initial", False
    active, failed_digest = _failure_state(same_scope)
    seen = {e["input_digest"] for e in same_scope if isinstance(e["input_digest"], str)}
    repeat = digest is not None and digest in seen
    if digest is None:
        if active:
            return "retry", False
        return "unknown_input", False
    if active:
        if failed_digest is not None and failed_digest != digest:
            return "recovery", repeat
        return "retry", repeat
    if repeat:
        return "repeat", True
    return "changed_input", False


def _cause_for(events: list[Event], operation: str, stage: str, digest: str | None) -> str:
    cause, _ = _classify_relation(events, operation, stage, digest)
    return cause


def create_session(
    root: Path,
    session_id: str,
    scenario: str,
    base_sha: str,
    *,
    size: int | None = None,
    variant: str | None = None,
    fixture_digest: str | None = None,
    config_digest: str | None = None,
    revision: str | None = None,
    dirty: bool | None = None,
    cache_state: str = "unknown",
    internal_enabled: bool = True,
    source_has_instrumentation: bool = True,
    instrument_revision: str | None = None,
) -> Path:
    sid = validate_session_id(session_id)
    scenario_id = validate_scenario(scenario)
    if not isinstance(base_sha, str) or not SAFE_SHA.fullmatch(base_sha):
        raise ValueError("invalid base revision")
    if size is not None and (type(size) is not int or size < 0):
        raise ValueError("invalid workload size")
    variant_id = None if variant is None else _validate_id(variant, "variant")
    fixture = _validate_digest(fixture_digest, "fixture")
    config = _validate_digest(config_digest, "config")
    workload_revision = revision if isinstance(revision, str) and revision.strip() else "uncommitted"
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", workload_revision):
        raise ValueError("invalid workload revision")
    tool_revision = instrument_revision if isinstance(instrument_revision, str) and instrument_revision.strip() else workload_revision
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", tool_revision):
        raise ValueError("invalid instrument revision")
    if not isinstance(cache_state, str) or not SAFE_ID.fullmatch(cache_state):
        raise ValueError("invalid cache state")
    store = _ensure_store(root)
    entries = list(store.iterdir())
    if len(entries) >= MAX_SESSIONS:
        raise ValueError(
            f"workflow effort store capacity reached ({MAX_SESSIONS} sessions); remove a session explicitly"
        )
    path = store / sid
    if path.is_symlink() or path.exists():
        raise ValueError(f"workflow effort session already exists: {sid}")
    os.mkdir(path, 0o700)
    now = _now_ms()
    meta: Record = {
        "version": 1,
        "instrument_version": INSTRUMENT_VERSION,
        "instrument_revision": tool_revision,
        "session_id": sid,
        "scenario": scenario_id,
        "size": size,
        "variant": variant_id,
        "base_sha": base_sha,
        "revision": workload_revision,
        "dirty": bool(dirty) if dirty is not None else True,
        "fixture_digest": fixture,
        "config_digest": config,
        "environment": {"python": platform.python_version(), "os": _os_family()},
        "cache_state": cache_state,
        "started_at_ms": now,
        "ended_at_ms": None,
        "outcome": None,
        "next_event_id": 1,
        "active_command": None,
        "truncated": False,
        "write_failure": False,
        "internal_enabled": bool(internal_enabled),
        "source_has_instrumentation": bool(source_has_instrumentation),
        "affected_consumer_digests": [],
        "affected_consumer_overflow": False,
    }
    try:
        _write_meta(path, meta)
    except Exception:
        shutil.rmtree(path, ignore_errors=True)
        raise
    return path


def session_path(root: Path, session_id: str) -> Path:
    return _session_dir(root, session_id)


def session_meta(root: Path, session_id: str) -> Record:
    session_dir = _session_dir(root, session_id)
    with _locked(session_dir):
        return _load_meta(session_dir)


def set_internal_enabled(root: Path, session_id: str, enabled: bool) -> None:
    session_dir = _session_dir(root, session_id)
    with _locked(session_dir):
        meta = _load_meta(session_dir)
        meta["internal_enabled"] = bool(enabled)
        _write_meta(session_dir, meta)


def mark_write_failure(session_dir: Path) -> None:
    try:
        with _locked(session_dir):
            meta = _load_meta(session_dir)
            meta["write_failure"] = True
            _write_meta(session_dir, meta)
    except Exception:
        pass


def begin_command(
    session_dir: Path,
    stage: str,
    operation: str,
    input_digest: str | None,
    counts: dict[str, int] | None = None,
) -> int:
    stage_id = validate_stage(stage)
    operation_id = validate_operation(operation)
    digest = _validate_digest(input_digest, "input")
    initial_counts = dict(counts or {})
    with _locked(session_dir):
        meta = _load_meta(session_dir)
        if meta.get("outcome") is not None:
            raise ValueError("workflow effort session is already finished")
        if meta.get("active_command") is not None:
            raise ValueError("workflow effort session already has an active command")
        events = _read_events_unlocked(session_dir)
        cause = _cause_for(events, operation_id, stage_id, digest)
        identifier = int(meta["next_event_id"])
        meta["next_event_id"] = identifier + 1
        event = _validate_event({
            "id": identifier,
            "parent_id": None,
            "stage": stage_id,
            "operation": operation_id,
            "input_digest": digest,
            "cause": cause,
            "outcome": "pending",
            "duration_ms": 0,
            "exit_code": None,
            "counts": initial_counts,
        })
        if not _append_event_unlocked(session_dir, meta, event):
            raise ValueError("workflow effort log capacity reached; measurement truncated")
        meta["active_command"] = {"id": identifier, "stage": stage_id, "operation": operation_id}
        _write_meta(session_dir, meta)
        return identifier


def finish_command(
    session_dir: Path,
    identifier: int,
    outcome: str,
    exit_code: int | None,
    duration_ms: int,
    counts: dict[str, int] | None = None,
) -> None:
    outcome_id = validate_outcome(outcome)
    if type(identifier) is not int or identifier < 1:
        raise ValueError("invalid command identifier")
    if exit_code is not None and type(exit_code) is not int:
        raise ValueError("invalid command exit code")
    if type(duration_ms) is not int or duration_ms < 0:
        raise ValueError("invalid command duration")
    final_counts = dict(counts or {})
    with _locked(session_dir):
        meta = _load_meta(session_dir)
        events = _read_events_unlocked(session_dir)
        found = False
        for event in events:
            if event["id"] == identifier:
                if event["parent_id"] is not None:
                    raise ValueError("command event cannot be an internal event")
                event["outcome"] = outcome_id
                event["exit_code"] = exit_code
                event["duration_ms"] = duration_ms
                event["counts"] = final_counts
                _validate_event(event)
                found = True
                break
        if not found:
            raise ValueError("missing command event")
        if not _write_events_unlocked(session_dir, meta, events):
            raise ValueError("workflow effort log capacity reached; measurement truncated")
        active = meta.get("active_command")
        if isinstance(active, dict) and active.get("id") == identifier:
            meta["active_command"] = None
        _write_meta(session_dir, meta)


def finish_session(root: Path, session_id: str, outcome: str) -> None:
    outcome_id = validate_session_outcome(outcome)
    session_dir = _session_dir(root, session_id)
    with _locked(session_dir):
        meta = _load_meta(session_dir)
        if meta.get("outcome") is not None:
            raise ValueError("workflow effort session is already finished")
        if meta.get("active_command") is not None:
            raise ValueError("workflow effort session has an unfinished command")
        effective = outcome_id
        if (meta.get("truncated") or meta.get("write_failure")) and outcome_id in ("complete", "completed"):
            effective = "incomplete"
        meta["outcome"] = effective
        meta["ended_at_ms"] = _now_ms()
        _write_meta(session_dir, meta)


def remove_session(root: Path, session_id: str) -> None:
    sid = validate_session_id(session_id)
    store = _store(root)
    if store.is_symlink():
        raise ValueError("refusing workflow effort writes through a symlink")
    path = store / sid
    if path.is_symlink():
        raise ValueError("refusing to remove a symlink session")
    if not path.is_dir():
        raise ValueError(f"unknown workflow effort session {sid}")
    shutil.rmtree(path)


def context_from_env() -> tuple[Path, int, str] | None:
    raw = os.environ.get(ENV_DIR)
    if not raw:
        return None
    if os.environ.get(ENV_INTERNAL, "1").strip().lower() in ("0", "off", "false", "disabled", "no"):
        return None
    parent_raw = os.environ.get(ENV_PARENT, "")
    stage_raw = os.environ.get(ENV_STAGE, "unknown")
    try:
        parent = int(parent_raw)
        if parent < 1:
            return None
        stage = stage_raw if stage_raw in STAGES else "unknown"
        path = Path(raw)
        if not path.is_absolute() or path.is_symlink() or not path.is_dir():
            return None
        return path, parent, stage
    except (ValueError, OSError):
        return None


def active() -> bool:
    return context_from_env() is not None


def _consumer_digest(meta: Record, key: str) -> str | None:
    scope = meta.get("fixture_digest") or meta.get("base_sha") or meta.get("config_digest")
    if not isinstance(scope, str) or not scope:
        return None
    return hashlib.sha256((scope + "\0" + key).encode("utf-8")).hexdigest()


def record_internal(
    operation: str,
    input_digest: str | None,
    outcome: str,
    duration_ms: int,
    exit_code: int | None = None,
    counts: dict[str, int] | None = None,
    *,
    affected_consumers: list[str] | None = None,
) -> None:
    """Record work an instrumented function actually performed; never alter its result."""
    context = context_from_env()
    if context is None:
        return
    session_dir, parent_id, stage = context
    try:
        operation_id = validate_operation(operation)
        outcome_id = validate_outcome(outcome)
        digest = _validate_digest(input_digest, "input")
        if type(duration_ms) is not int or duration_ms < 0:
            raise ValueError("invalid duration")
        event_counts = dict(counts or {})
        with _locked(session_dir):
            meta = _load_meta(session_dir)
            events = _read_events_unlocked(session_dir)
            cause = _cause_for(events, operation_id, stage, digest)
            identifier = int(meta["next_event_id"])
            meta["next_event_id"] = identifier + 1
            event = _validate_event({
                "id": identifier,
                "parent_id": parent_id,
                "stage": stage,
                "operation": operation_id,
                "input_digest": digest,
                "cause": cause,
                "outcome": outcome_id,
                "duration_ms": int(duration_ms),
                "exit_code": exit_code,
                "counts": event_counts,
            })
            if not _append_event_unlocked(session_dir, meta, event):
                _write_meta(session_dir, meta)
                return
            if affected_consumers is not None:
                stored = meta.get("affected_consumer_digests")
                if not isinstance(stored, list) or any(not isinstance(item, str) for item in stored):
                    stored = []
                union = set(stored)
                overflow = bool(meta.get("affected_consumer_overflow", False))
                for key in sorted({str(item) for item in affected_consumers}):
                    item = _consumer_digest(meta, key)
                    if item is None:
                        overflow = True
                        break
                    if item not in union:
                        if len(union) >= MAX_AFFECTED_CONSUMERS:
                            overflow = True
                            break
                        union.add(item)
                meta["affected_consumer_digests"] = sorted(union)
                meta["affected_consumer_overflow"] = overflow
            _write_meta(session_dir, meta)
    except Exception:
        mark_write_failure(session_dir)
        print("workflow effort: internal measurement unavailable", file=sys.stderr)


def _events_and_meta(session_dir: Path) -> tuple[Record, list[Event]]:
    with _locked(session_dir):
        meta = _load_meta(session_dir)
        events = _read_events_unlocked(session_dir)
        return meta, events


def _project_stats(events: list[Event]) -> Record:
    commands = [e for e in events if e["parent_id"] is None]
    internal = [e for e in events if e["parent_id"] is not None]
    planner = [e for e in events if e["operation"] == "preservation_plan"]
    validators = [e for e in events if e["operation"] == "validator_launch"]
    ordered = sorted(events, key=lambda item: int(item["id"]))
    seen: set[tuple[str, str, str]] = set()
    failure: dict[tuple[str, str], tuple[bool, str | None]] = {}
    prior_scope: set[tuple[str, str]] = set()
    repeats = 0
    command_repeats = 0
    internal_repeats = 0
    retries = 0
    recoveries = 0
    computed_causes: dict[int, str] = {}
    for event in ordered:
        operation = str(event["operation"])
        stage = str(event["stage"])
        digest = event["input_digest"]
        key = (operation, stage, digest) if isinstance(digest, str) else None
        op_stage = (operation, stage)
        active, failed_digest = failure.get(op_stage, (False, None))
        repeat = key is not None and key in seen
        if digest is None:
            if active:
                cause = "retry"
            elif op_stage in prior_scope:
                cause = "unknown_input"
            else:
                cause = "initial"
        elif active:
            if failed_digest is not None and failed_digest != digest:
                cause = "recovery"
            else:
                cause = "retry"
        elif repeat:
            cause = "repeat"
        elif op_stage in prior_scope:
            cause = "changed_input"
        else:
            cause = "initial"
        computed_causes[int(event["id"])] = cause
        if repeat:
            repeats += 1
            if event["parent_id"] is None:
                command_repeats += 1
            else:
                internal_repeats += 1
        if cause in ("retry", "recovery"):
            retries += 1
        if cause == "recovery":
            recoveries += 1
        if key is not None:
            seen.add(key)
        prior_scope.add(op_stage)
        if event["outcome"] in ("failed", "interrupted", "unknown"):
            failure[op_stage] = (True, digest if isinstance(digest, str) else None)
        elif event["outcome"] in ("completed", "pending"):
            failure[op_stage] = (False, None)
    outcomes = {name: sum(1 for e in events if e["outcome"] == name) for name in OUTCOMES}
    unfinished = sum(
        1 for e in events
        if e["outcome"] == "interrupted" or (e["outcome"] == "pending" and e["exit_code"] is None)
    )
    def count_sum(items: list[Event], key: str) -> int:
        return sum(int(e["counts"].get(key, 0)) for e in items)
    def count_max(items: list[Event], key: str) -> int | None:
        if not items:
            return None
        return max(int(e["counts"].get(key, 0)) for e in items)
    consumer_visits = count_sum(planner, "consumer_visits")
    affected_claims = count_max(planner, "changed_digests")
    possible_groups = count_max(planner, "eligible_groups")
    preserved_consumers = count_max(planner, "preserved_consumers")
    individual_residuals = count_max(planner, "individual_consumers")
    unknown_ownership = count_max(planner, "unknown_ownership")
    validator_runs = count_sum(validators, "validator_launches")
    full_suites = sum(1 for e in commands if e["operation"] == "full_suite")
    focused_attempts = sum(1 for e in commands if e["operation"] == "test")
    selection_attempts = sum(1 for e in commands if e["operation"] == "test_selection")
    rebuilds = sum(1 for e in commands if e["operation"] == "build")
    typing_attempts = sum(1 for e in commands if e["operation"] == "typing")
    opaque_commands = sum(1 for e in commands if e["operation"] == "opaque")
    stage_totals: Record = {}
    for stage in sorted({str(e["stage"]) for e in events}):
        stage_events = [e for e in events if e["stage"] == stage]
        stage_commands = [e for e in stage_events if e["parent_id"] is None]
        stage_totals[stage] = {
            "attempts": len(stage_events),
            "commands": len(stage_commands),
            "internal_operations": len(stage_events) - len(stage_commands),
            "command_duration_ms": sum(int(e["duration_ms"]) for e in stage_commands),
        }
    return {
        "commands": commands,
        "internal": internal,
        "planner": planner,
        "validators": validators,
        "ordered": ordered,
        "computed_causes": computed_causes,
        "repeats": repeats,
        "command_repeats": command_repeats,
        "internal_repeats": internal_repeats,
        "retries": retries,
        "recoveries": recoveries,
        "outcomes": outcomes,
        "unfinished": unfinished,
        "consumer_visits": consumer_visits,
        "affected_claims": affected_claims,
        "possible_groups": possible_groups,
        "preserved_consumers": preserved_consumers,
        "individual_residuals": individual_residuals,
        "unknown_ownership": unknown_ownership,
        "validator_runs": validator_runs,
        "full_suites": full_suites,
        "focused_attempts": focused_attempts,
        "selection_attempts": selection_attempts,
        "rebuilds": rebuilds,
        "typing_attempts": typing_attempts,
        "opaque_commands": opaque_commands,
        "stage_totals": stage_totals,
    }


def _affected_claims_value(meta: Record, stats: Record) -> int | None:
    if not stats["planner"]:
        return None
    if bool(meta.get("affected_consumer_overflow", False)):
        return None
    stored = meta.get("affected_consumer_digests")
    if not isinstance(stored, list) or any(not isinstance(item, str) for item in stored):
        return None
    return len(set(stored))


def _coverage(meta: Record, events: list[Event], stats: Record) -> Record:
    internal_enabled = bool(meta.get("internal_enabled", True))
    source_instrumented = bool(meta.get("source_has_instrumentation", True))
    truncated = bool(meta.get("truncated", False))
    write_failure = bool(meta.get("write_failure", False))
    missing: list[Record] = []
    if not internal_enabled or not source_instrumented:
        internal_status = "unavailable"
        internal_reason = "internal instrumentation disabled" if not internal_enabled else "workload revision is uninstrumented"
    elif truncated:
        internal_status = "truncated"
        internal_reason = "event log reached 1 MiB limit"
    elif write_failure:
        internal_status = "unavailable"
        internal_reason = "recorder write failed"
    else:
        internal_status = "available"
        internal_reason = None
    planner_commands = [
        e for e in events
        if e["parent_id"] is None and e["operation"] == "shared_review" and e["outcome"] == "completed"
    ]
    if internal_status == "available" and planner_commands and not stats["planner"]:
        internal_status = "unavailable"
        internal_reason = "no internal planner observations recorded"
    if internal_status != "available":
        missing.append({"field": "internal_instrumentation", "reason": internal_reason})
    affected_value = _affected_claims_value(meta, stats)
    if affected_value is None:
        if internal_status != "available":
            reason = internal_reason
        elif bool(meta.get("affected_consumer_overflow", False)):
            reason = "affected consumer union exceeded bound"
        elif not stats["planner"]:
            reason = "no planner observation in session"
        else:
            reason = "affected consumer identity unavailable"
        missing.append({"field": "affected_claims", "reason": reason})
    if internal_status != "available" or (stats["opaque_commands"] and not stats["planner"]):
        reason = internal_reason if internal_status != "available" else "opaque command may hide planner work"
        missing.append({"field": "planner_calls", "reason": reason})
    if internal_status != "available" or (stats["opaque_commands"] and not stats["validators"]):
        reason = internal_reason if internal_status != "available" else "opaque command may hide validator launches"
        missing.append({"field": "validator_runs", "reason": reason})
    if meta.get("fixture_digest") is None:
        missing.append({"field": "fixture_digest", "reason": "not a fixed replay fixture"})
    if meta.get("size") is None:
        missing.append({"field": "size", "reason": "workload size not supplied"})
    if meta.get("variant") is None:
        missing.append({"field": "variant", "reason": "workload variant not supplied"})
    if meta.get("ended_at_ms") is None:
        missing.append({"field": "elapsed_ms", "reason": "session not finished"})
    if affected_value == 0:
        missing.append({"field": "cost_per_affected_claim", "reason": "zero affected claims"})
    if stats["opaque_commands"]:
        missing.append({"field": "command_classification", "reason": "opaque command recorded"})
    if truncated:
        missing.append({"field": "event_log", "reason": "truncated at 1 MiB limit"})
    if write_failure:
        missing.append({"field": "event_log", "reason": "recorder write failure"})
    return {
        "internal_instrumentation": internal_status,
        "internal_reason": internal_reason,
        "planner": "available" if internal_status == "available" else internal_status,
        "validator_launches": "available" if internal_status == "available" else internal_status,
        "command_classification": "partial" if stats["opaque_commands"] else "available",
        "human_effort": "unknown",
        "reads": "unknown",
        "review_writes": "unknown",
        "observed_interventions": "unknown",
        "log_limit_bytes": MAX_LOG_BYTES,
        "truncated": truncated,
        "write_failure": write_failure,
        "missing": missing,
    }


def _summary(meta: Record, events: list[Event], stats: Record, coverage: Record) -> Record:
    warnings: list[Record] = []
    planner = stats["planner"]
    planner_calls = len(planner)
    if planner:
        grouped: dict[tuple[str, str | None], list[Event]] = {}
        for event in planner:
            digest_value = event["input_digest"]
            digest_key = digest_value if isinstance(digest_value, str) else None
            grouped.setdefault((str(event["stage"]), digest_key), []).append(event)
        for (stage, digest_key), stage_events in sorted(
            grouped.items(), key=lambda item: (item[0][0], item[0][1] or "")
        ):
            repeated_plans = max(0, len(stage_events) - 1) if digest_key is not None else 0
            fanout = any(
                int(e["counts"].get("eligible_groups", 0)) > 0
                and int(e["counts"].get("consumer_visits", 0)) > max(1, int(e["counts"].get("changed_digests", 0)))
                for e in stage_events
            )
            meaningful = any(
                int(e["counts"].get("changed_digests", 0)) > 0
                or int(e["counts"].get("eligible_groups", 0)) > 0
                for e in stage_events
            )
            if meaningful and (repeated_plans or fanout):
                cause = (
                    "same full plan recomputed for each consumer"
                    if len(stage_events) > 1 and repeated_plans
                    else "unchanged full plan requested again"
                    if repeated_plans
                    else "one eligible shared transition repeated per consumer"
                )
                warnings.append({
                    "code": "repeated_planner_work",
                    "stage": stage,
                    "operation": "preservation_plan",
                    "input_digest": digest_key,
                    "cause": cause,
                    "action": "preview the existing shared-review plan with: python3 implementations/python/specmake.py shared-review --summary",
                    "automatic_action": "none; recorder never approves, suppresses or skips work",
                })
    elif coverage["internal_instrumentation"] != "available":
        warnings.append({
            "code": "unknown_internal_coverage",
            "stage": "unknown",
            "cause": "internal planner observations are unavailable",
            "action": "re-run with instrumentation enabled and preview with: python3 implementations/python/specmake.py shared-review --summary",
            "automatic_action": "none; do not claim improvement from unknown coverage",
        })
    machine_duration = sum(int(e["duration_ms"]) for e in stats["commands"])
    internal_known = coverage.get("internal_instrumentation") == "available"
    planner_known = internal_known and not (stats["opaque_commands"] and not planner)
    validator_known = internal_known and not (stats["opaque_commands"] and not stats["validators"])
    affected_value = _affected_claims_value(meta, stats) if planner_known else None
    planner_calls_value: int | None = planner_calls if planner_known else None
    consumer_visits_value: int | None = stats["consumer_visits"] if planner_known else None
    possible_groups_value: int | None = stats["possible_groups"] if planner_known else None
    preserved_value: int | None = stats["preserved_consumers"] if planner_known else None
    individual_value: int | None = stats["individual_residuals"] if planner_known else None
    unknown_ownership_value: int | None = stats["unknown_ownership"] if planner_known else None
    validator_runs_value: int | None = stats["validator_runs"] if validator_known else None
    cost_per_claim: Record = {"unit": "operations", "value": None, "reason": None}
    if affected_value == 0:
        cost_per_claim["reason"] = "zero affected claims"
    elif affected_value is None:
        cost_per_claim["reason"] = "affected claims unknown"
    else:
        cost_per_claim["value"] = round(len(events) / affected_value, 4)
    first_cause = warnings[0]["cause"] if warnings else "initial observed work only"
    next_action = warnings[0]["action"] if warnings else "inspect the exported events for any repeated operation"
    command_outcomes = {
        name: sum(1 for e in stats["commands"] if e["outcome"] == name) for name in OUTCOMES
    }
    internal_outcomes = {
        name: sum(1 for e in stats["internal"] if e["outcome"] == name) for name in OUTCOMES
    }
    return {
        "attempts": len(events),
        "command_attempts": len(stats["commands"]),
        "internal_attempts": len(stats["internal"]),
        "completed": stats["outcomes"]["completed"],
        "successes": stats["outcomes"]["completed"],
        "pending": stats["outcomes"]["pending"],
        "failed": stats["outcomes"]["failed"],
        "interrupted": stats["outcomes"]["interrupted"],
        "unknown": stats["outcomes"]["unknown"],
        "command_outcomes": command_outcomes,
        "internal_outcomes": internal_outcomes,
        "unfinished": stats["unfinished"],
        "retries": stats["retries"],
        "recoveries": stats["recoveries"],
        "repeats": stats["repeats"],
        "command_repeats": stats["command_repeats"],
        "internal_repeats": stats["internal_repeats"],
        "commands": len(stats["commands"]),
        "planner_calls": planner_calls_value,
        "consumer_visits": consumer_visits_value,
        "affected_claims": affected_value,
        "repeated_operations": stats["repeats"],
        "possible_shared_groups": possible_groups_value,
        "preserved_consumers": preserved_value,
        "individual_residuals": individual_value,
        "unknown_ownership": unknown_ownership_value,
        "validator_runs": validator_runs_value,
        "full_suites": stats["full_suites"],
        "focused_attempts": stats["focused_attempts"],
        "test_attempts": stats["focused_attempts"] + stats["full_suites"],
        "selection_attempts": stats["selection_attempts"],
        "rebuilds": stats["rebuilds"],
        "typing_attempts": stats["typing_attempts"],
        "fixture_recovery_actions": stats["recoveries"],
        "required_work": {
            "shared_decisions": None,
            "individual_decisions": None,
            "reason": "supplied by an independent fixture oracle; not inferred from plan groups",
        },
        "observed_work": {
            "commands": len(stats["commands"]),
            "internal_operations": len(stats["internal"]),
            "consumer_visits": consumer_visits_value,
            "validator_runs": validator_runs_value,
            "repeats": stats["repeats"],
            "command_repeats": stats["command_repeats"],
            "internal_repeats": stats["internal_repeats"],
            "retries": stats["retries"],
            "recoveries": stats["recoveries"],
            "focused_attempts": stats["focused_attempts"],
            "full_suites": stats["full_suites"],
        },
        "unobserved_work": {
            "human_decisions": None,
            "reads": None,
            "review_writes": None,
            "waiting_ms": None,
            "reason": "not observable from local process metadata",
        },
        "human_decisions": {
            "observed": None,
            "reason": "not observable from local process metadata",
        },
        "observed_interventions": {
            "observed": None,
            "reason": "not observable; fixture recovery actions are labelled separately",
        },
        "machine_work": {
            "operations": len(events),
            "commands": len(stats["commands"]),
            "internal_operations": len(stats["internal"]),
            "command_duration_ms": machine_duration,
        },
        "waiting": {
            "duration_ms": None,
            "reason": "waiting is not instrumented separately",
        },
        "stage_totals": stats["stage_totals"],
        "cost_per_affected_claim": cost_per_claim,
        "warnings": warnings,
        "first_cause": first_cause,
        "next_action": next_action,
    }


def export_session(root: Path, session_id: str) -> Record:
    session_dir = _session_dir(root, session_id)
    meta, events = _events_and_meta(session_dir)
    stats = _project_stats(events)
    coverage = _coverage(meta, events, stats)
    summary = _summary(meta, events, stats, coverage)
    if meta.get("outcome") is None:
        outcome = "incomplete"
    elif (meta.get("truncated") or meta.get("write_failure")) and meta.get("outcome") in ("complete", "completed"):
        outcome = "incomplete"
    else:
        outcome = str(meta.get("outcome"))
    if isinstance(meta.get("ended_at_ms"), int) and isinstance(meta.get("started_at_ms"), int):
        elapsed_ms: int | None = max(0, int(meta["ended_at_ms"]) - int(meta["started_at_ms"]))
    else:
        elapsed_ms = None
    if elapsed_ms is None and not any(
        item.get("field") == "elapsed_ms" for item in coverage["missing"]
    ):
        coverage["missing"].append({"field": "elapsed_ms", "reason": "session not finished"})
    environment = meta.get("environment")
    if not isinstance(environment, dict):
        environment = {"python": platform.python_version(), "os": _os_family()}
    return {
        "version": 1,
        "instrument_version": INSTRUMENT_VERSION,
        "instrument_revision": meta.get("instrument_revision"),
        "session_id": meta.get("session_id"),
        "scenario": meta.get("scenario"),
        "size": meta.get("size"),
        "variant": meta.get("variant"),
        "base_sha": meta.get("base_sha"),
        "revision": meta.get("revision"),
        "dirty": bool(meta.get("dirty", True)),
        "fixture_digest": meta.get("fixture_digest"),
        "config_digest": meta.get("config_digest"),
        "environment": {"python": str(environment.get("python")), "os": str(environment.get("os"))},
        "cache_state": meta.get("cache_state", "unknown"),
        "sample_count": len(stats["commands"]),
        "outcome": outcome,
        "elapsed_ms": elapsed_ms,
        "coverage": coverage,
        "events": sorted(events, key=lambda item: int(item["id"])),
        "summary": summary,
    }


def _format_value(value: object) -> str:
    return "unknown" if value is None else str(value)


def format_summary(data: Record) -> str:
    summary = data.get("summary", {})
    coverage = data.get("coverage", {})
    if not isinstance(summary, dict):
        summary = {}
    if not isinstance(coverage, dict):
        coverage = {}
    lines = [
        f"session {data.get('session_id')} · scenario {data.get('scenario')} · outcome {data.get('outcome')}",
        f"commands {summary.get('commands', 0)} · planner calls {_format_value(summary.get('planner_calls'))}"
        f" · validator launches {_format_value(summary.get('validator_runs'))}"
        f" · repeats {summary.get('repeats', 0)}"
        f" (commands {summary.get('command_repeats', 0)}, internal {summary.get('internal_repeats', 0)})"
        f" · retries {summary.get('retries', 0)}",
        f"consumer visits {_format_value(summary.get('consumer_visits'))}"
        f" · affected claims {_format_value(summary.get('affected_claims'))}"
        f" · possible shared groups {_format_value(summary.get('possible_shared_groups'))}"
        f" · individual residuals {_format_value(summary.get('individual_residuals'))}",
    ]
    warnings = summary.get("warnings")
    if isinstance(warnings, list):
        for warning in warnings:
            if isinstance(warning, dict):
                lines.append(
                    f"warning: stage {warning.get('stage')} · {warning.get('cause')}"
                )
                lines.append(f"action: {warning.get('action')}")
    lines.append(
        "human decisions unknown · review writes unknown · waiting unknown"
        f" · coverage: planner {coverage.get('planner', 'unknown')}, "
        f"validator launches {coverage.get('validator_launches', 'unknown')}"
    )
    return "\n".join(lines) + "\n"


def summary_session(root: Path, session_id: str) -> str:
    return format_summary(export_session(root, session_id))
