"""FR-69 through FR-71. Opt-in workflow effort recorder, export, summary and fixed replays."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from implementations.python import workflow_effort as recorder

Record = dict[str, Any]
BASE_SHA = "0a0041ea7c192a5b70b418eccbf0d378aa12e848"
IGNORED_COPY = (".git", ".build", "__pycache__", ".mypy_cache", ".pytest_cache")


def _digest(payload: object) -> str:
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _config_digest() -> str:
    return _digest({
        "instrument_version": recorder.INSTRUMENT_VERSION,
        "log_limit_bytes": recorder.MAX_LOG_BYTES,
        "max_sessions": recorder.MAX_SESSIONS,
        "operations": list(recorder.OPERATIONS),
        "stages": list(recorder.STAGES),
    })


def _fixture_digest(name: str) -> str:
    return _digest({"fixture": name, "version": 1})


def _git_identity(root: Path) -> tuple[str, bool]:
    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"], cwd=root, capture_output=True, text=True, check=False
    )
    if head.returncode != 0:
        return "uncommitted", True
    status = subprocess.run(
        ["git", "--no-optional-locks", "status", "--porcelain"],
        cwd=root, capture_output=True, text=True, check=False,
    )
    return head.stdout.strip(), bool(status.stdout.strip())


def _tree_map(root: Path, *, skip: tuple[str, ...] = IGNORED_COPY) -> dict[str, str]:
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in skip for part in rel.parts):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        files[rel.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def _tree_files(root: Path, *, skip: tuple[str, ...] = IGNORED_COPY) -> list[tuple[str, str]]:
    return sorted(_tree_map(root, skip=skip).items())


def _snapshot_digest(root: Path) -> str:
    return _digest(_tree_files(root))


def _normalized_result(scenario: str, outputs: list[tuple[int, str, str]]) -> str:
    if scenario == "shared":
        return _digest(outputs)
    if scenario == "guidance":
        normalized: list[Record] = []
        for code, stdout, _ in outputs:
            try:
                data = json.loads(stdout)
            except ValueError:
                normalized.append({"exit_code": code})
                continue
            if isinstance(data, dict) and "claims" in data:
                claims = data.get("claims")
                first_claim = claims[0] if isinstance(claims, list) and claims and isinstance(claims[0], dict) else {}
                mapped = data.get("mapped_tests")
                first_mapped = mapped[0] if isinstance(mapped, list) and mapped and isinstance(mapped[0], dict) else {}
                normalized.append({
                    "exit_code": code,
                    "acceptance": data.get("acceptance"),
                    "claim": first_claim.get("claim"),
                    "claim_status": first_claim.get("status"),
                    "missing": first_claim.get("missing"),
                    "mapped_status": first_mapped.get("status"),
                    "killed": (data.get("counts") or {}).get("killed") if isinstance(data.get("counts"), dict) else None,
                })
            else:
                normalized.append({"exit_code": code})
        return _digest(normalized)
    if scenario == "typing":
        normalized_typing = []
        for code, stdout, stderr in outputs:
            text = stdout + stderr
            normalized_typing.append({
                "exit_code": code,
                "missing_mypy": "mypy" in text.lower() or "no module" in text.lower(),
                "both_targets": "Checking Python 3.10" in text and "Checking Python 3.12" in text,
                "negative_fixture": "Rejected a swapped token" in text,
            })
        return _digest(normalized_typing)
    return _digest([
        {
            "exit_code": code,
            "duplicate": "duplicate ID FR-99" in stdout + stderr,
            "five_artifacts": "5 artifacts indexed" in stdout + stderr,
        }
        for code, stdout, stderr in outputs
    ])


def _parse_project(argv: list[str], cwd: Path) -> Path:
    value: str | None = None
    for index, token in enumerate(argv):
        if token == "--project" and index + 1 < len(argv):
            value = argv[index + 1]
        elif token.startswith("--project="):
            value = token.partition("=")[2]
    if value is None:
        return cwd
    path = Path(value)
    return path if path.is_absolute() else cwd / path


def _flag_value(argv: list[str], flag: str) -> str | None:
    value: str | None = None
    for index, token in enumerate(argv):
        if token == flag and index + 1 < len(argv):
            value = argv[index + 1]
        elif token.startswith(flag + "="):
            value = token.partition("=")[2]
    return value


def _typing_checker(interpreter: str, cwd: Path) -> Record:
    executable = Path(interpreter)
    if not executable.is_absolute():
        executable = cwd / executable
    code = (
        "import importlib.util\n"
        "available = importlib.util.find_spec('mypy') is not None\n"
        "print('1' if available else '0')\n"
        "if available:\n"
        "    try:\n"
        "        import mypy.version\n"
        "        print(mypy.version.__version__)\n"
        "    except Exception:\n"
        "        print('')\n"
    )
    try:
        run = subprocess.run(
            [str(executable), "-c", code], cwd=cwd, capture_output=True, text=True,
            timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"available": False, "version": None}
    lines = run.stdout.splitlines()
    available = bool(lines and lines[0].strip() == "1")
    version = lines[1].strip() if available and len(lines) > 1 and lines[1].strip() else None
    return {"available": available, "version": version}


def _typing_digest(interpreter: str, cwd: Path) -> str:
    return _digest({"operation": "typing", "checker": _typing_checker(interpreter, cwd)})


def _safe_baselines(argv: list[str]) -> list[str]:
    values: list[str] = []
    for index, token in enumerate(argv):
        if token == "--baseline" and index + 1 < len(argv):
            values.append(argv[index + 1])
        elif token.startswith("--baseline="):
            values.append(token.partition("=")[2])
    return sorted(value for value in values if recorder.SAFE_SHA.fullmatch(value))


def _script_after_interpreter(argv: list[str]) -> tuple[str, list[str]] | None:
    index = 1
    while index < len(argv):
        token = argv[index]
        if token == "-m":
            return None
        if token in ("-B", "-u", "-I", "-O", "-OO"):
            index += 1
            continue
        if token.startswith("-"):
            return None
        return token, argv[index + 1:]
    return None


def classify_command(argv: list[str], cwd: Path, meta: Record) -> tuple[str, str | None, dict[str, int]]:
    """Return an allowlisted operation, semantic digest and initial counts; never hash raw argv."""
    if not argv:
        raise ValueError("run requires a command after --")
    first = Path(argv[0]).name.lower()
    if first.startswith("python"):
        if len(argv) >= 3 and argv[1] == "-m":
            module = argv[2]
            rest = argv[3:]
            if module == "unittest" and "discover" in rest:
                return "full_suite", _digest({
                    "operation": "full_suite", "snapshot": _snapshot_digest(cwd),
                }), {"commands": 1, "full_suites": 1}
            if module == "examples.evidence-guidance.tools.evaluator":
                return "evidence_replay", _digest({
                    "operation": "evidence_replay",
                    "snapshot": _snapshot_digest(cwd / "examples/evidence-guidance"),
                }), {"commands": 1}
            if module == "mypy":
                return "typing", _typing_digest(argv[0], cwd), {"commands": 1, "typing_attempts": 1}
            return "opaque", None, {"commands": 1}
        found = _script_after_interpreter(argv)
        if found is None:
            return "opaque", None, {"commands": 1}
        script, rest = found
        if script.endswith("specmake.py"):
            tokens = list(rest)
            subcommand = None
            skip_next = False
            for token in tokens:
                if skip_next:
                    skip_next = False
                    continue
                if token in ("--project",):
                    skip_next = True
                    continue
                if token.startswith("-"):
                    continue
                subcommand = token
                break
            project_root = _parse_project(tokens, cwd)
            if subcommand == "build":
                return "build", _digest({
                    "operation": "build", "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1, "build_attempts": 1}
            if subcommand == "test":
                return "test", _digest({
                    "operation": "test", "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1, "test_attempts": 1}
            if subcommand == "shared-review":
                approval = any(flag in tokens for flag in ("--accept", "--revoke", "--compact"))
                operation = "shared_review_approval" if approval else "shared_review"
                return operation, _digest({
                    "operation": operation,
                    "snapshot": _snapshot_digest(project_root),
                    "baselines": _safe_baselines(tokens),
                }), {"commands": 1}
            if subcommand == "next":
                requirement = next(
                    (token for token in tokens if recorder.re.fullmatch(r"FR-[0-9]+", token)), None
                )
                target = _flag_value(tokens, "--target")
                safe_target = target if isinstance(target, str) and recorder.SAFE_ID.fullmatch(target) else None
                return "guidance_inspection", _digest({
                    "operation": "guidance_inspection",
                    "snapshot": _snapshot_digest(project_root),
                    "requirement": requirement,
                    "target": safe_target,
                    "json": "--json" in tokens,
                    "public": "--public" in tokens,
                }), {"commands": 1}
            if subcommand == "index":
                return "index", _digest({
                    "operation": "index", "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1}
            if subcommand == "verify":
                return "verify", _digest({
                    "operation": "verify", "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1}
            if subcommand in ("check", "plan", "status"):
                return subcommand, _digest({
                    "operation": subcommand, "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1}
            if subcommand == "review":
                approval = "--accept" in tokens
                operation = "review_approval" if approval else "review"
                return operation, _digest({
                    "operation": operation, "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1}
            return "opaque", None, {"commands": 1}
        if script.endswith("check_types.py"):
            return "typing", _typing_digest(argv[0], cwd), {"commands": 1, "typing_attempts": 1}
        if script.endswith("record_checks.py"):
            return "full_suite", _digest({
                "operation": "full_suite", "snapshot": _snapshot_digest(cwd),
            }), {"commands": 1, "full_suites": 1}
        if script.endswith("shared_workload.py"):
            return "shared_review", _digest({
                "operation": "shared_review",
                "fixture_digest": meta.get("fixture_digest"),
                "size": meta.get("size"),
                "variant": meta.get("variant"),
            }), {"commands": 1}
        return "opaque", None, {"commands": 1}
    if first in ("pytest", "py.test"):
        return "test", _digest({
            "operation": "test", "snapshot": _snapshot_digest(cwd),
        }), {"commands": 1, "test_attempts": 1}
    if first == "mypy":
        return "typing", _typing_digest(argv[0], cwd), {"commands": 1, "typing_attempts": 1}
    return "opaque", None, {"commands": 1}


def _command_outcome(operation: str, returncode: int) -> str:
    if returncode == 0:
        return "completed"
    if returncode < 0:
        return "interrupted"
    if operation == "guidance_inspection" and returncode == 1:
        return "pending"
    return "failed"


def _internal_enabled_from_env() -> bool:
    return os.environ.get(recorder.ENV_INTERNAL, "1").strip().lower() not in (
        "0", "off", "false", "disabled", "no",
    )


def _child_env(session_dir: Path | None, parent_id: int | None, stage: str, internal: bool) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for key in (recorder.ENV_DIR, recorder.ENV_PARENT, recorder.ENV_STAGE, recorder.ENV_INTERNAL):
        env.pop(key, None)
    if session_dir is not None and parent_id is not None:
        env[recorder.ENV_DIR] = str(session_dir)
        env[recorder.ENV_PARENT] = str(parent_id)
        env[recorder.ENV_STAGE] = stage
        env[recorder.ENV_INTERNAL] = "1" if internal else "0"
    return env


def run_command(
    root: Path,
    session_id: str,
    stage: str,
    argv: list[str],
    *,
    capture: bool = False,
    cwd: Path | None = None,
) -> tuple[int, str, str, int | None]:
    working = cwd or Path.cwd()
    session_dir = recorder.session_path(root, session_id)
    meta = recorder.session_meta(root, session_id)
    operation, digest, counts = classify_command(argv, working, meta)
    internal = _internal_enabled_from_env()
    if not internal:
        try:
            recorder.set_internal_enabled(root, session_id, False)
        except Exception:
            pass
    event_id: int | None = None
    try:
        event_id = recorder.begin_command(session_dir, stage, operation, digest, counts)
    except Exception:
        recorder.mark_write_failure(session_dir)
        print("workflow effort: measurement unavailable for command", file=sys.stderr)
    env = _child_env(session_dir if event_id is not None else None, event_id, stage, internal)
    started = time.monotonic_ns()
    spawn_error = False
    stdout_text = ""
    stderr_text = ""
    try:
        completed = subprocess.run(
            argv, cwd=working, env=env, shell=False, check=False,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            text=capture,
        )
        returncode = completed.returncode
        if capture:
            stdout_text = completed.stdout or ""
            stderr_text = completed.stderr or ""
    except OSError as exc:
        spawn_error = True
        returncode = 127
        if capture:
            stderr_text = str(exc)
        else:
            print(exc, file=sys.stderr)
    duration_ms = (time.monotonic_ns() - started) // 1_000_000
    outcome = "unknown" if spawn_error else _command_outcome(operation, returncode)
    if event_id is not None:
        try:
            recorder.finish_command(
                session_dir, event_id, outcome, None if spawn_error else returncode,
                duration_ms, counts,
            )
        except Exception:
            recorder.mark_write_failure(session_dir)
            print("workflow effort: measurement unavailable for command", file=sys.stderr)
    return returncode, stdout_text, stderr_text, event_id


def _run_unrecorded(argv: list[str], cwd: Path, *, capture: bool = True) -> tuple[int, str, str, int]:
    env = _child_env(None, None, "unknown", False)
    started = time.monotonic_ns()
    try:
        completed = subprocess.run(
            argv, cwd=cwd, env=env, shell=False, check=False,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            text=capture,
        )
        code = completed.returncode
        out = completed.stdout or "" if capture else ""
        err = completed.stderr or "" if capture else ""
    except OSError as exc:
        code, out, err = 127, "", str(exc)
    elapsed = (time.monotonic_ns() - started) // 1_000_000
    return code, out, err, elapsed


def _copy_checkout(source: Path, destination: Path) -> None:
    shutil.copytree(
        source, destination,
        ignore=shutil.ignore_patterns(*IGNORED_COPY),
    )
    fixture = ROOT / "tests/fixtures/workflow_effort/shared_workload.py"
    target = destination / "tests/fixtures/workflow_effort/shared_workload.py"
    if fixture.is_file() and not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(fixture, target)


def _session_storage_bytes(session_dir: Path) -> int:
    total = 0
    for path in session_dir.rglob("*"):
        if path.is_file() and not path.is_symlink():
            total += path.stat().st_size
    return total


def _shared_oracle(size: int, variant: str) -> Record:
    keys = [f"FR-{index:03d}" for index in range(size)]
    planner_calls = size if variant == "repeated" else 1
    repeats = size - 1 if variant == "repeated" else 0
    visits = size * size if variant == "repeated" else size
    entries = {
        "validator:bindings": ["old", "new"],
        "validator:bindings:tool.py": ["old-file", "new-file"],
    }
    return {
        "consumer_ids": keys,
        "planner_calls": planner_calls,
        "repeats": repeats,
        "consumer_visits": visits,
        "changed_digests": size,
        "required_shared_decisions": 1,
        "required_individual_decisions": 0,
        "approval_writes": 0,
        "group_entries": entries,
        "group_consumers": keys,
    }


def _check_shared_result(result: Record, size: int, variant: str, fault: str | None) -> tuple[list[str], Record]:
    oracle = _shared_oracle(size, variant)
    errors: list[str] = []
    if result.get("size") != size or result.get("variant") != variant:
        errors.append("workload result identity mismatch")
    if result.get("consumer_ids") != oracle["consumer_ids"]:
        errors.append("consumer IDs differ from independent oracle")
    if result.get("planner_calls") != oracle["planner_calls"]:
        errors.append("planner call count differs from independent oracle")
    if result.get("consumer_visits") != oracle["consumer_visits"]:
        errors.append("consumer visit count differs from independent oracle")
    consumers = result.get("consumers")
    if not isinstance(consumers, dict):
        errors.append("missing consumer outcomes")
        consumers = {}
    if set(consumers) != set(oracle["consumer_ids"]):
        errors.append("consumer outcome set differs from independent oracle")
    expected_entries = oracle["group_entries"]
    for key in oracle["consumer_ids"]:
        outcome = consumers.get(key)
        if not isinstance(outcome, dict):
            errors.append(f"missing consumer outcome {key}")
            continue
        if outcome.get("review") != "stale" or outcome.get("evidence") != "passed" or outcome.get("ready") is not True:
            errors.append(f"consumer {key} review state differs from oracle")
        if outcome.get("checks") != ["validator:bindings"] or outcome.get("cases") != ["AC-10"]:
            errors.append(f"consumer {key} mapping differs from oracle")
        if outcome.get("support") != [] or outcome.get("joint_required") is not False:
            errors.append(f"consumer {key} unexpectedly reports accepted preservation")
        changes = outcome.get("changes")
        residual = outcome.get("residual")
        if not isinstance(changes, dict) or not isinstance(residual, dict):
            errors.append(f"consumer {key} lacks change detail")
            continue
        expected_change = {
            "validator:bindings": ["old", "new"],
            "validator:bindings:tool.py": ["old-file", "new-file"],
        }
        if fault == "assertion-fr-000" and key == "FR-000":
            expected_change["test:assertions.py"] = [None, "changed-assertion"]
        if changes != expected_change:
            errors.append(f"consumer {key} changes differ from oracle")
        if residual != expected_change:
            errors.append(f"consumer {key} residual differs from oracle")
        expected_individual = fault == "assertion-fr-000" and key == "FR-000"
        if outcome.get("individual") is not expected_individual:
            errors.append(f"consumer {key} individual residual flag differs from oracle")
    groups = result.get("groups")
    if not isinstance(groups, list) or len(groups) != 1:
        errors.append("expected one possible shared group")
    else:
        group = groups[0]
        if not isinstance(group, dict):
            errors.append("invalid shared group")
        else:
            if group.get("entries") != expected_entries:
                errors.append("shared group entries differ from oracle")
            if group.get("consumers") != oracle["group_consumers"]:
                errors.append("shared group membership differs from oracle")
    return errors, oracle


def _check_shared_export(export: Record, size: int, variant: str, fault: str | None) -> list[str]:
    oracle = _shared_oracle(size, variant)
    errors: list[str] = []
    summary = export.get("summary", {})
    coverage = export.get("coverage", {})
    if not isinstance(summary, dict) or not isinstance(coverage, dict):
        return ["invalid export structure"]
    if coverage.get("internal_instrumentation") != "available":
        return [f"internal coverage unavailable: {coverage.get('internal_reason')}"]
    expected = {
        "commands": 1,
        "planner_calls": oracle["planner_calls"],
        "repeats": oracle["repeats"],
        "consumer_visits": oracle["consumer_visits"],
        "affected_claims": oracle["changed_digests"],
        "possible_shared_groups": 1,
        "individual_residuals": 1 if fault == "assertion-fr-000" else 0,
        "validator_runs": 0,
    }
    for key, value in expected.items():
        if summary.get(key) != value:
            errors.append(f"recorded {key}={summary.get(key)!r} differs from oracle {value!r}")
    events = export.get("events")
    if not isinstance(events, list) or len(events) < 2:
        errors.append("recorded events are missing")
    else:
        commands = [e for e in events if isinstance(e, dict) and e.get("parent_id") is None]
        if len(commands) != 1 or commands[0].get("operation") != "shared_review":
            errors.append("expected one recorded shared_review command")
        planner_events = [e for e in events if isinstance(e, dict) and e.get("operation") == "preservation_plan"]
        if len(planner_events) != oracle["planner_calls"]:
            errors.append("recorded planner event count differs from oracle")
    return errors


def _guidance_oracle() -> Record:
    return {
        "commands": 3,
        "operations": ["guidance_inspection", "evidence_replay", "guidance_inspection"],
        "exit_codes": [1, 0, 1],
        "outcomes": ["pending", "completed", "pending"],
        "approval_writes": 0,
    }


def _check_guidance(outputs: list[tuple[int, str, str]], fixture_unchanged: bool) -> tuple[list[str], Record]:
    oracle = _guidance_oracle()
    errors: list[str] = []
    if [item[0] for item in outputs] != oracle["exit_codes"]:
        errors.append("guidance exit codes differ from oracle")
    if not fixture_unchanged:
        errors.append("original evidence-guidance fixture changed during replay")
    if len(outputs) != 3:
        return ["expected three guidance commands"], oracle
    def parse(text: str) -> Record | None:
        try:
            value = json.loads(text)
        except ValueError:
            return None
        return value if isinstance(value, dict) else None
    first, second, third = (parse(item[1]) for item in outputs)
    for label, report in (("first", first), ("third", third)):
        if report is None:
            errors.append(f"{label} guidance output is not JSON")
            continue
        mapped = report.get("mapped_tests")
        if not isinstance(mapped, list) or not mapped or mapped[0].get("status") != "passed":
            errors.append(f"{label} guidance lacks passed mapped classifier")
        claims = report.get("claims")
        if not isinstance(claims, list) or len(claims) != 1:
            errors.append(f"{label} guidance claim count differs from oracle")
        else:
            claim = claims[0]
            if claim.get("claim") != "CLM-01" or claim.get("status") != "pending":
                errors.append(f"{label} guidance claim is not pending CLM-01")
            missing = claim.get("missing")
            if not isinstance(missing, list) or not any("OBS-MUTATION" in str(item) for item in missing):
                errors.append(f"{label} guidance does not report missing OBS-MUTATION")
        if report.get("acceptance") != "unmapped":
            errors.append(f"{label} guidance acceptance differs from oracle")
    if second is not None:
        counts = second.get("counts")
        if not isinstance(counts, dict) or counts.get("killed") != 1:
            errors.append("evaluator did not report one kill")
        claims = second.get("claims")
        if not isinstance(claims, list) or not claims or claims[0].get("status") != "supported":
            errors.append("evaluator did not report supported CLM-01")
        if second.get("acceptance") != "unmapped":
            errors.append("evaluator acceptance differs from oracle")
    return errors, oracle


def _check_guidance_export(export: Record) -> list[str]:
    oracle = _guidance_oracle()
    errors: list[str] = []
    summary = export.get("summary", {})
    if not isinstance(summary, dict):
        return ["invalid export summary"]
    commands = [e for e in export.get("events", []) if isinstance(e, dict) and e.get("parent_id") is None]
    if len(commands) != oracle["commands"]:
        errors.append("recorded guidance command count differs from oracle")
    if [e.get("operation") for e in commands] != oracle["operations"]:
        errors.append("recorded guidance operations differ from oracle")
    if [e.get("exit_code") for e in commands] != oracle["exit_codes"]:
        errors.append("recorded guidance exit codes differ from oracle")
    if [e.get("outcome") for e in commands] != oracle["outcomes"]:
        errors.append("recorded guidance outcomes differ from oracle")
    if any(e.get("operation") in ("shared_review_approval", "review_approval") for e in commands):
        errors.append("approval command was recorded in a measurement fixture")
    if summary.get("commands") != oracle["commands"]:
        errors.append("summary command count differs from oracle")
    command_outcomes = summary.get("command_outcomes")
    if not isinstance(command_outcomes, dict) or command_outcomes.get("pending") != 2 or command_outcomes.get("completed") != 1:
        errors.append("summary command pending/completed outcomes differ from oracle")
    return errors


def _typing_oracle() -> Record:
    return {
        "commands": 2,
        "operations": ["typing", "typing"],
        "first_failure": True,
        "second_success": True,
        "repeats": 0,
        "recovery": True,
        "approval_writes": 0,
    }


def _check_typing(outputs: list[tuple[int, str, str]]) -> tuple[list[str], Record]:
    oracle = _typing_oracle()
    errors: list[str] = []
    if len(outputs) != 2:
        return ["expected two typing attempts"], oracle
    first_code, first_out, first_err = outputs[0]
    second_code, second_out, second_err = outputs[1]
    first_text = first_out + first_err
    second_text = second_out + second_err
    if first_code == 0:
        errors.append("empty typing environment unexpectedly passed")
    if "mypy" not in first_text.lower() and "no module" not in first_text.lower():
        errors.append("empty typing environment did not report missing checker")
    if second_code != 0:
        errors.append(f"recovered typing environment exited {second_code}")
    if "Checking Python 3.10" not in second_text or "Checking Python 3.12" not in second_text:
        errors.append("recovered typing environment did not check both targets")
    if "Rejected a swapped token" not in second_text:
        errors.append("recovered typing environment did not exercise negative fixture")
    return errors, oracle


def _check_typing_export(export: Record) -> list[str]:
    oracle = _typing_oracle()
    errors: list[str] = []
    commands = [e for e in export.get("events", []) if isinstance(e, dict) and e.get("parent_id") is None]
    summary = export.get("summary", {})
    if not isinstance(summary, dict):
        return ["invalid export summary"]
    if len(commands) != oracle["commands"]:
        errors.append("recorded typing attempt count differs from oracle")
    if [e.get("operation") for e in commands] != oracle["operations"]:
        errors.append("recorded typing operations differ from oracle")
    if len(commands) == 2:
        if commands[0].get("outcome") != "failed" or commands[0].get("exit_code") == 0:
            errors.append("first typing attempt was not recorded as a failure")
        if commands[1].get("outcome") != "completed" or commands[1].get("exit_code") != 0:
            errors.append("recovered typing attempt was not recorded as completed")
        if commands[0].get("input_digest") == commands[1].get("input_digest"):
            errors.append("typing checker environment change was not reflected in input digest")
        if commands[1].get("cause") != "recovery":
            errors.append("recovered typing attempt lacks recovery cause")
    if summary.get("typing_attempts") != 2 or summary.get("repeats") != 0:
        errors.append("typing summary differs from oracle")
    if summary.get("retries") != 1 or summary.get("recoveries") != 1:
        errors.append("typing recovery counts differ from oracle")
    return errors


def _collision_oracle() -> Record:
    return {
        "commands": 2,
        "operations": ["index", "index"],
        "exit_codes": [2, 0],
        "artifacts": 5,
        "repeats": 0,
        "recovery": True,
        "approval_writes": 0,
    }


def _check_collision(outputs: list[tuple[int, str, str]]) -> tuple[list[str], Record]:
    oracle = _collision_oracle()
    errors: list[str] = []
    if len(outputs) != 2:
        return ["expected two collision attempts"], oracle
    if [item[0] for item in outputs] != oracle["exit_codes"]:
        errors.append("collision exit codes differ from oracle")
    first_text = outputs[0][1] + outputs[0][2]
    second_text = outputs[1][1] + outputs[1][2]
    if "duplicate ID FR-99" not in first_text:
        errors.append("first collision attempt did not report duplicate FR-99")
    if "5 artifacts indexed" not in second_text:
        errors.append("recovered collision attempt did not index five artifacts")
    return errors, oracle


def _check_collision_export(export: Record) -> list[str]:
    oracle = _collision_oracle()
    errors: list[str] = []
    commands = [e for e in export.get("events", []) if isinstance(e, dict) and e.get("parent_id") is None]
    summary = export.get("summary", {})
    if not isinstance(summary, dict):
        return ["invalid export summary"]
    if len(commands) != oracle["commands"]:
        errors.append("recorded collision attempt count differs from oracle")
    if [e.get("operation") for e in commands] != oracle["operations"]:
        errors.append("recorded collision operations differ from oracle")
    if [e.get("exit_code") for e in commands] != oracle["exit_codes"]:
        errors.append("recorded collision exit codes differ from oracle")
    if len(commands) == 2:
        if commands[0].get("outcome") != "failed" or commands[1].get("outcome") != "completed":
            errors.append("collision child outcomes differ from oracle")
        if commands[0].get("input_digest") == commands[1].get("input_digest"):
            errors.append("collision input snapshot change was not reflected in input digest")
        if commands[1].get("cause") != "recovery":
            errors.append("recovered collision attempt lacks recovery cause")
    if summary.get("repeats") != 0:
        errors.append("collision replay reported unchanged-input repeats")
    if summary.get("retries") != 1 or summary.get("recoveries") != 1:
        errors.append("collision recovery counts differ from oracle")
    return errors


def _replay_report(
    scenario: str,
    size: int,
    variant: str,
    record: str,
    *,
    errors: list[str],
    oracle: Record,
    outputs: list[tuple[int, str, str]],
    export: Record | None,
    elapsed_ms: int,
    extra_operations: int,
    storage_bytes: int,
    export_bytes: int,
    coverage: Record,
    fixture_actions: list[str],
    approval_writes: int,
    source_instrumented: bool,
    normalized_result_digest: str = "",
    tracked_files_unchanged: bool = True,
    inconclusive: bool = False,
    blocked: bool = False,
) -> Record:
    ok = not errors and not inconclusive and not blocked
    summary = export.get("summary") if isinstance(export, dict) else None
    warnings = summary.get("warnings") if isinstance(summary, dict) else []
    return {
        "scenario": scenario,
        "size": size,
        "variant": variant,
        "record": record,
        "ok": ok,
        "inconclusive": inconclusive,
        "blocked": blocked,
        "errors": errors,
        "oracle": oracle,
        "exit_codes": [item[0] for item in outputs],
        "elapsed_ms": elapsed_ms,
        "sample_count": 1,
        "extra_operations": extra_operations,
        "storage_bytes": storage_bytes,
        "export_bytes": export_bytes,
        "coverage": coverage,
        "fixture_actions": fixture_actions,
        "approval_writes": approval_writes,
        "normalized_result_digest": normalized_result_digest,
        "tracked_files_unchanged": tracked_files_unchanged,
        "source_instrumented": source_instrumented,
        "summary": summary,
        "warnings": warnings,
        "export": export,
    }


def _show(value: object) -> str:
    return "unknown" if value is None else str(value)


def _format_replay(report: Record) -> str:
    scenario = report["scenario"]
    variant = report["variant"]
    size = report["size"]
    record = report["record"]
    lines = [f"scenario {scenario} / {variant} / N={size} · record {record}"]
    summary = report.get("summary")
    if isinstance(summary, dict):
        lines.append(
            f"commands {_show(summary.get('commands'))} · planner calls {_show(summary.get('planner_calls'))}"
            f" · unchanged repeats {_show(summary.get('repeats'))} · retries {_show(summary.get('retries'))}"
        )
        lines.append(
            f"consumer visits {_show(summary.get('consumer_visits'))}"
            f" · affected claims {_show(summary.get('affected_claims'))}"
            f" · possible shared groups {_show(summary.get('possible_shared_groups'))}"
            f" · individual residuals {_show(summary.get('individual_residuals'))}"
        )
        lines.append(
            f"validator launches {_show(summary.get('validator_runs'))}"
            f" · approval writes {report.get('approval_writes', 0)}"
            f" · oracle {'matched' if report.get('ok') else 'mismatch'}"
        )
        if summary.get("first_cause"):
            lines.append(f"cause: {summary.get('first_cause')}")
        if summary.get("next_action"):
            lines.append(f"action: {summary.get('next_action')}")
    else:
        lines.append(
            f"exit codes {report.get('exit_codes')} · approval writes {report.get('approval_writes', 0)}"
            f" · oracle {'matched' if report.get('ok') else 'mismatch'}"
        )
        lines.append("cause: recording disabled; workload observations only")
        lines.append("action: re-run with --record on to measure internal operations")
    if report.get("fixture_actions"):
        lines.append("fixture actions: " + ", ".join(str(item) for item in report["fixture_actions"]))
    coverage = report.get("coverage", {})
    if isinstance(coverage, dict):
        lines.append(
            f"coverage: internal {coverage.get('internal_instrumentation', 'unknown')}"
            f" · planner {coverage.get('planner', 'unknown')}"
            f" · validator launches {coverage.get('validator_launches', 'unknown')}"
            " · human effort unknown"
        )
    lines.append(
        f"elapsed_ms {report.get('elapsed_ms')} · sample_count {report.get('sample_count')}"
        f" · extra operations {report.get('extra_operations')}"
        f" · storage_bytes {report.get('storage_bytes')} · export_bytes {report.get('export_bytes')}"
    )
    if report.get("inconclusive"):
        lines.append("inconclusive: unknown coverage prevents a claimed improvement")
    if report.get("blocked"):
        lines.append("blocked: required recovery environment is unavailable")
    for error in report.get("errors", []):
        lines.append(f"error: {error}")
    return "\n".join(lines) + "\n"


def replay(
    scenario: str,
    size: int | None,
    variant: str | None,
    record: str,
    *,
    source: Path | None = None,
) -> Record:
    if scenario not in ("shared", "guidance", "typing", "collision"):
        raise ValueError("unknown replay scenario")
    if record not in ("on", "off"):
        raise ValueError("record must be on or off")
    if scenario == "shared":
        size_value = 10 if size is None else size
        variant_value = "shared" if variant is None else variant
        if variant_value not in ("repeated", "shared"):
            raise ValueError("shared replay variant must be repeated or shared")
    else:
        size_value = 1 if size is None else size
        variant_value = "fixed" if variant is None else variant
    if size_value < 1:
        raise ValueError("size must be positive")
    source_root = (source or ROOT).resolve()
    source_revision, source_dirty = _git_identity(source_root)
    tool_revision, _ = _git_identity(ROOT)
    source_instrumented = (
        (source_root / "implementations/python/workflow_effort.py").is_file()
        and "workflow_effort.record_internal" in (source_root / "implementations/python/development.py").read_text("utf-8")
    )
    fixture_actions: list[str] = []
    with tempfile.TemporaryDirectory(prefix="specmake-effort-") as raw_tmp:
        base = Path(raw_tmp)
        checkout = base / "checkout"
        _copy_checkout(source_root, checkout)
        before_map = _tree_map(checkout)
        before_tree = _digest(sorted(before_map.items()))
        record_enabled = record == "on"
        session_id: str | None = None
        session_dir: Path | None = None
        if record_enabled:
            session_id = f"replay-{scenario}-{size_value}-{variant_value}-{os.urandom(4).hex()}"
            session_dir = recorder.create_session(
                ROOT, session_id, scenario, BASE_SHA,
                size=size_value, variant=variant_value,
                fixture_digest=_fixture_digest(scenario),
                config_digest=_config_digest(),
                revision=source_revision, dirty=source_dirty,
                cache_state="cold",
                internal_enabled=_internal_enabled_from_env(),
                source_has_instrumentation=source_instrumented,
                instrument_revision=tool_revision,
            )
        outputs: list[tuple[int, str, str]] = []
        external_start = time.monotonic_ns()
        errors: list[str] = []
        oracle: Record = {}
        export: Record | None = None
        approval_writes = 0
        inconclusive = False
        blocked = False
        project_provenance_before: dict[str, str] | None = None
        try:
            if scenario == "shared":
                result_path = base / "result.json"
                argv = [
                    sys.executable, "tests/fixtures/workflow_effort/shared_workload.py",
                    "--size", str(size_value), "--variant", variant_value, "--result", str(result_path),
                ]
                if record_enabled and session_id is not None:
                    code, out, err, _ = run_command(
                        ROOT, session_id, "review", argv, capture=True, cwd=checkout,
                    )
                else:
                    code, out, err, _ = _run_unrecorded(argv, checkout)
                outputs.append((code, out, err))
                if code != 0 or not result_path.is_file():
                    errors.append("shared workload did not complete")
                else:
                    try:
                        result = json.loads(result_path.read_text("utf-8"))
                    except ValueError:
                        result = None
                    if not isinstance(result, dict):
                        errors.append("shared workload result is invalid")
                    else:
                        errors, oracle = _check_shared_result(result, size_value, variant_value, None)
            elif scenario == "guidance":
                commands = [
                    [sys.executable, "implementations/python/specmake.py", "--project",
                     "examples/evidence-guidance", "next", "FR-01", "--json"],
                    [sys.executable, "-m", "examples.evidence-guidance.tools.evaluator"],
                    [sys.executable, "implementations/python/specmake.py", "--project",
                     "examples/evidence-guidance", "next", "FR-01", "--json"],
                ]
                for argv in commands:
                    if record_enabled and session_id is not None:
                        code, out, err, _ = run_command(
                            ROOT, session_id, "guidance", argv, capture=True, cwd=checkout,
                        )
                    else:
                        code, out, err, _ = _run_unrecorded(argv, checkout)
                    outputs.append((code, out, err))
                fixture_unchanged = before_tree == _snapshot_digest(checkout)
                errors, oracle = _check_guidance(outputs, fixture_unchanged)
                fixture_actions = ["run-evaluator-in-temporary-copy"]
            elif scenario == "typing":
                recovery_candidates = [source_root / ".build/typing", ROOT / ".build/typing"]
                recovery = next((item for item in recovery_candidates if (item / "bin/python").exists()), None)
                if recovery is None or not _typing_checker(str(recovery / "bin/python"), checkout).get("available"):
                    return _replay_report(
                        scenario, size_value, variant_value, record,
                        errors=["typing recovery environment missing or lacks mypy"],
                        oracle=_typing_oracle(), outputs=[], export=None,
                        elapsed_ms=0, extra_operations=0, storage_bytes=0, export_bytes=0,
                        coverage={"internal_instrumentation": "unavailable", "internal_reason": "blocked"},
                        fixture_actions=[], approval_writes=0,
                        source_instrumented=source_instrumented, blocked=True,
                    )
                empty = base / "empty"
                setup = subprocess.run(
                    [sys.executable, "-m", "venv", "--without-pip", str(empty)],
                    capture_output=True, text=True, check=False,
                )
                if setup.returncode != 0:
                    return _replay_report(
                        scenario, size_value, variant_value, record,
                        errors=["could not create isolated empty typing environment"],
                        oracle=_typing_oracle(), outputs=[], export=None,
                        elapsed_ms=0, extra_operations=0, storage_bytes=0, export_bytes=0,
                        coverage={"internal_instrumentation": "unavailable", "internal_reason": "blocked"},
                        fixture_actions=[], approval_writes=0,
                        source_instrumented=source_instrumented, blocked=True,
                    )
                (checkout / ".build").mkdir(exist_ok=True)
                os.symlink(recovery.resolve(), checkout / ".build/typing")
                commands = [
                    [str(empty / "bin/python"), "tools/check_types.py"],
                    [".build/typing/bin/python", "tools/check_types.py"],
                ]
                for argv in commands:
                    if record_enabled and session_id is not None:
                        code, out, err, _ = run_command(
                            ROOT, session_id, "typing", argv, capture=True, cwd=checkout,
                        )
                    else:
                        code, out, err, _ = _run_unrecorded(argv, checkout)
                    outputs.append((code, out, err))
                errors, oracle = _check_typing(outputs)
                fixture_actions = [
                    "provision-isolated-empty-environment",
                    "switch-to-pinned-typing-environment",
                ]
            else:
                project = base / "project"
                shutil.copytree(checkout / "examples/evidence-guidance", project)
                project_provenance_before = {
                    path: digest for path, digest in _tree_map(project).items()
                    if "metadata/provenance/" in path
                }
                (project / "specs/a.md").write_text(
                    "## FR-99 Alpha\nAlpha branch addition with distinct body.\n", encoding="utf-8"
                )
                (project / "specs/b.md").write_text(
                    "## FR-99 Beta\nBeta branch addition with distinct body.\n", encoding="utf-8"
                )
                argv = [
                    sys.executable, "implementations/python/specmake.py",
                    "--project", str(project), "index",
                ]
                if record_enabled and session_id is not None:
                    code, out, err, _ = run_command(
                        ROOT, session_id, "discover", argv, capture=True, cwd=checkout,
                    )
                else:
                    code, out, err, _ = _run_unrecorded(argv, checkout)
                outputs.append((code, out, err))
                beta = project / "specs/b.md"
                beta.write_text(
                    beta.read_text("utf-8").replace("## FR-99 Beta", "## FR-98 Beta"), encoding="utf-8"
                )
                fixture_actions = ["edit-spec-b-FR-98"]
                if record_enabled and session_id is not None:
                    code, out, err, _ = run_command(
                        ROOT, session_id, "discover", argv, capture=True, cwd=checkout,
                    )
                else:
                    code, out, err, _ = _run_unrecorded(argv, checkout)
                outputs.append((code, out, err))
                errors, oracle = _check_collision(outputs)
            elapsed_ms = (time.monotonic_ns() - external_start) // 1_000_000
            after_map = _tree_map(checkout)
            after_tree = _digest(sorted(after_map.items()))
            tracked_files_unchanged = before_tree == after_tree
            if not tracked_files_unchanged:
                errors.append("tracked checkout files changed during replay")
            changed_paths = {
                path for path in set(before_map) | set(after_map)
                if before_map.get(path) != after_map.get(path)
            }
            approval_writes = sum(
                1 for path in changed_paths
                if path.endswith(("metadata/provenance/reviews.json", "metadata/provenance/preservation.json"))
            )
            if scenario == "collision" and project_provenance_before is not None:
                project_after = {
                    path: digest for path, digest in _tree_map(base / "project").items()
                    if "metadata/provenance/" in path
                }
                approval_writes += sum(
                    1 for path in set(project_provenance_before) | set(project_after)
                    if project_provenance_before.get(path) != project_after.get(path)
                )
            if record_enabled and session_id is not None and session_dir is not None:
                try:
                    recorder.finish_session(ROOT, session_id, "complete")
                except Exception as exc:
                    errors.append(f"could not finish recorder session: {exc}")
                export = recorder.export_session(ROOT, session_id)
                if scenario == "shared":
                    if source_instrumented:
                        errors.extend(_check_shared_export(export, size_value, variant_value, None))
                elif scenario == "guidance":
                    errors.extend(_check_guidance_export(export))
                elif scenario == "typing":
                    errors.extend(_check_typing_export(export))
                else:
                    errors.extend(_check_collision_export(export))
                coverage = export.get("coverage", {})
                if not isinstance(coverage, dict):
                    coverage = {}
                if source_instrumented and _internal_enabled_from_env() and coverage.get("internal_instrumentation") != "available":
                    inconclusive = True
                if source_instrumented and not _internal_enabled_from_env():
                    inconclusive = True
                extra_operations = len(export.get("events", [])) if isinstance(export.get("events"), list) else 0
                storage_bytes = _session_storage_bytes(session_dir)
                export_bytes = len(json.dumps(export, sort_keys=True, indent=2).encode("utf-8"))
                if isinstance(export.get("coverage"), dict):
                    if any(
                        isinstance(item, dict) and item.get("field") == "review_writes"
                        for item in export["coverage"].get("missing", [])
                    ):
                        pass
            else:
                elapsed_ms = (time.monotonic_ns() - external_start) // 1_000_000
                coverage = {
                    "internal_instrumentation": "unavailable",
                    "internal_reason": "recording disabled",
                    "planner": "unavailable",
                    "validator_launches": "unavailable",
                    "human_effort": "unknown",
                    "reads": "unknown",
                    "review_writes": "unknown",
                }
                extra_operations = 0
                storage_bytes = 0
                export_bytes = 0
            if record_enabled and not source_instrumented and scenario == "shared":
                # Uninstrumented historical base establishes oracle values; coverage stays unavailable.
                if not errors:
                    coverage = {
                        **(coverage if isinstance(coverage, dict) else {}),
                        "internal_instrumentation": "unavailable",
                        "internal_reason": "workload revision is uninstrumented",
                    }
            return _replay_report(
                scenario, size_value, variant_value, record,
                errors=errors, oracle=oracle, outputs=outputs, export=export,
                elapsed_ms=elapsed_ms, extra_operations=extra_operations,
                storage_bytes=storage_bytes, export_bytes=export_bytes,
                coverage=coverage if isinstance(coverage, dict) else {},
                fixture_actions=fixture_actions, approval_writes=approval_writes,
                source_instrumented=source_instrumented,
                normalized_result_digest=_normalized_result(scenario, outputs),
                tracked_files_unchanged=tracked_files_unchanged,
                inconclusive=inconclusive,
            )
        finally:
            if record_enabled and session_id is not None:
                try:
                    recorder.remove_session(ROOT, session_id)
                except Exception:
                    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="start a bounded local effort session")
    start.add_argument("--session", required=True)
    start.add_argument("--scenario", required=True)
    start.add_argument("--base", required=True)
    run = commands.add_parser("run", help="run one explicit command under recorder context")
    run.add_argument("--session", required=True)
    run.add_argument("--stage", required=True)
    run.add_argument("argv", nargs=argparse.REMAINDER)
    finish = commands.add_parser("finish", help="finish a session explicitly")
    finish.add_argument("--session", required=True)
    finish.add_argument("--outcome", required=True)
    summary = commands.add_parser("summary", help="show a short projection of recorded facts")
    summary.add_argument("--session", required=True)
    export = commands.add_parser("export", help="emit the version 1 JSON object")
    export.add_argument("--session", required=True)
    remove = commands.add_parser("remove", help="remove one named session explicitly")
    remove.add_argument("--session", required=True)
    replay_cmd = commands.add_parser("replay", help="run one fixed scenario with an independent checker")
    replay_cmd.add_argument("--scenario", choices=("shared", "guidance", "typing", "collision"), required=True)
    replay_cmd.add_argument("--size", type=int)
    replay_cmd.add_argument("--variant", choices=("repeated", "shared"))
    replay_cmd.add_argument("--record", choices=("on", "off"), default="on")
    replay_cmd.add_argument("--source", type=Path, help="checkout to copy for a historical baseline replay")
    replay_cmd.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path.cwd()
    try:
        if args.command == "start":
            revision, dirty = _git_identity(root)
            recorder.create_session(
                root, args.session, args.scenario, args.base,
                revision=revision, dirty=dirty, instrument_revision=revision,
                config_digest=_config_digest(),
                internal_enabled=_internal_enabled_from_env(),
            )
            print(f"Started workflow effort session {args.session}")
            return 0
        if args.command == "run":
            command = list(args.argv)
            if command and command[0] == "--":
                command = command[1:]
            if not command:
                raise ValueError("run requires an explicit argument vector after --")
            code, _, _, _ = run_command(root, args.session, args.stage, command, capture=False)
            return code
        if args.command == "finish":
            recorder.finish_session(root, args.session, args.outcome)
            print(f"Finished workflow effort session {args.session}")
            return 0
        if args.command == "summary":
            sys.stdout.write(recorder.summary_session(root, args.session))
            return 0
        if args.command == "export":
            data = recorder.export_session(root, args.session)
            sys.stdout.write(json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
            return 0
        if args.command == "remove":
            recorder.remove_session(root, args.session)
            print(f"Removed workflow effort session {args.session}")
            return 0
        if args.command == "replay":
            report = replay(
                args.scenario, args.size, args.variant, args.record,
                source=args.source,
            )
            if args.json:
                payload = {k: v for k, v in report.items() if k != "export"}
                if isinstance(report.get("export"), dict):
                    payload["summary"] = report["export"].get("summary")
                    payload["coverage"] = report["export"].get("coverage")
                    payload["events"] = report["export"].get("events")
                sys.stdout.write(json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
            else:
                sys.stdout.write(_format_replay(report))
            if report.get("blocked"):
                return 2
            return 0 if report.get("ok") else 1
    except (ValueError, OSError) as exc:
        print(f"workflow effort: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
