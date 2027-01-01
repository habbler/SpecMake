"""FR-69 through FR-71. Opt-in workflow effort recorder, export, summary and fixed replays."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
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
        "max_affected_consumers": recorder.MAX_AFFECTED_CONSUMERS,
        "operations": list(recorder.OPERATIONS),
        "stages": list(recorder.STAGES),
        "causes": list(recorder.CAUSES),
    })


def _environment() -> Record:
    return {"python": platform.python_version(), "os": recorder._os_family()}


def _fixture_digest(name: str, root: Path | None = None) -> str:
    base = (root or ROOT).resolve()
    files: list[tuple[str, str]] = []
    if name == "shared":
        folder = base / "tests/fixtures/workflow_effort"
        if folder.is_dir():
            files = [
                (path.relative_to(folder).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest())
                for path in sorted(folder.rglob("*.py"))
                if path.is_file() and not path.is_symlink() and path.name != "__init__.py"
            ]
    elif name == "guidance":
        folder = base / "examples/evidence-guidance"
        if folder.is_dir():
            files = _tree_files(folder)
    elif name == "typing":
        paths = [
            base / "tools/check_types.py",
            base / "tests/typing/invalid.py",
            base / "requirements-typing.txt",
        ]
        files = [
            (path.relative_to(base).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest())
            for path in paths if path.is_file()
        ]
    elif name == "collision":
        folder = base / "examples/evidence-guidance"
        if folder.is_dir():
            files = _tree_files(folder)
        files = sorted(files) + [
            ("fixture/specs/a.md", _digest({"heading": "FR-99 Alpha", "body": "Alpha branch addition with distinct body."})),
            ("fixture/specs/b.md", _digest({"heading": "FR-99 Beta", "body": "Beta branch addition with distinct body."})),
        ]
    return _digest({"scenario": name, "fixture_files": files})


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


def _normalized_result(
    scenario: str,
    outputs: list[tuple[int, str, str]],
    *,
    result_data: Record | None = None,
    result_available: bool = False,
) -> tuple[str | None, str | None]:
    if scenario == "shared":
        if not result_available or result_data is None:
            return None, "shared workload result unavailable"
        return _digest(result_data), None
    if scenario == "guidance":
        normalized: list[Record] = []
        for code, stdout, _ in outputs:
            try:
                data = json.loads(stdout)
            except ValueError:
                normalized.append({"exit_code": code, "parsed": False})
                continue
            if isinstance(data, dict) and "claims" in data:
                claims = data.get("claims")
                normalized_claims = []
                if isinstance(claims, list):
                    for claim in claims:
                        if isinstance(claim, dict):
                            references = claim.get("evidence_references")
                            if isinstance(references, list):
                                references = [
                                    re.sub(r"run-[0-9a-f]+", "run-<id>", str(item))
                                    for item in references
                                ]
                            normalized_claims.append({
                                key: (
                                    references if key == "evidence_references"
                                    else claim.get(key)
                                )
                                for key in (
                                    "requirement", "ac", "claim", "title", "target", "status",
                                    "reason", "missing", "unmet_prerequisites", "evidence_references",
                                    "counts", "witnesses", "scope", "confirmation", "next_action",
                                )
                            })
                mapped = data.get("mapped_tests")
                normalized_mapped = []
                if isinstance(mapped, list):
                    for item in mapped:
                        if isinstance(item, dict):
                            normalized_mapped.append({
                                "id": item.get("id"), "status": item.get("status"),
                            })
                normalized.append({
                    "exit_code": code,
                    "parsed": True,
                    "requirement": data.get("requirement"),
                    "target": data.get("target"),
                    "status": data.get("status"),
                    "acceptance": data.get("acceptance"),
                    "mapped_tests": normalized_mapped,
                    "claims": normalized_claims,
                    "execution_summary": data.get("execution_summary"),
                    "next_action": data.get("next_action"),
                    "killed": (data.get("counts") or {}).get("killed") if isinstance(data.get("counts"), dict) else None,
                })
            else:
                normalized.append({"exit_code": code, "parsed": True, "value": data})
        return _digest(normalized), None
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
        return _digest(normalized_typing), None
    return _digest([
        {
            "exit_code": code,
            "duplicate": "duplicate ID FR-99" in stdout + stderr,
            "five_artifacts": "5 artifacts indexed" in stdout + stderr,
        }
        for code, stdout, stderr in outputs
    ]), None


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


SAFE_FILTER = re.compile(r"^[a-z0-9_.*?!() /+-]{1,128}$")
SAFE_SELECTION = re.compile(r"^[a-z0-9_.:/-]{1,128}$")
SAFE_TARGET = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
FULL_DISCOVERY_SCOPES = {"tests/python"}
SAFE_ID_TOKEN = re.compile(r"^[A-Z]{2,}-[0-9]+$")


def _safe_filter(value: str | None) -> str | None:
    if isinstance(value, str) and SAFE_FILTER.fullmatch(value):
        return value
    return None


def _safe_relative_path(value: str | None) -> str | None:
    if (
        isinstance(value, str)
        and not value.startswith("/")
        and ".." not in Path(value).parts
        and re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", value)
    ):
        return value
    return None


def _option_values(tokens: list[str], flags: set[str]) -> tuple[dict[str, str], list[str], bool]:
    values: dict[str, str] = {}
    positional: list[str] = []
    ambiguous = False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        matched = False
        for flag in flags:
            if token == flag:
                if index + 1 >= len(tokens):
                    ambiguous = True
                    index += 1
                    matched = True
                    break
                values[flag] = tokens[index + 1]
                index += 2
                matched = True
                break
            if token.startswith(flag + "="):
                values[flag] = token.partition("=")[2]
                index += 1
                matched = True
                break
        if matched:
            continue
        if token.startswith("-"):
            index += 1
            continue
        positional.append(token)
        index += 1
    return values, positional, ambiguous


def _unittest_discover(tokens: list[str], cwd: Path) -> tuple[str, str | None, dict[str, int]]:
    start: str | None = None
    top_level: str | None = None
    pattern: str | None = None
    keywords: list[str] = []
    ambiguous = False
    harmless_flags = {
        "-v", "--verbose", "-q", "--quiet", "-f", "--failfast", "-c", "--catch",
        "-b", "--buffer", "--locals",
    }
    value_flags = {
        "-s": "start", "--start-directory": "start",
        "-p": "pattern", "--pattern": "pattern",
        "-t": "top", "--top-level-directory": "top",
        "-k": "keyword",
    }

    def assign(kind: str, raw: str) -> None:
        nonlocal start, top_level, pattern, ambiguous
        if kind == "keyword":
            value = _safe_filter(raw)
            if value is None:
                ambiguous = True
            else:
                keywords.append(value)
            return
        if kind == "pattern":
            value = _safe_filter(raw)
            if value is None:
                ambiguous = True
                return
            pattern = None if value == "test*.py" else value
            return
        value = _safe_relative_path(raw)
        if value is None:
            ambiguous = True
            return
        if kind == "start":
            start = value
        else:
            top_level = value

    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in harmless_flags:
            index += 1
            continue
        if token == "--durations":
            if index + 1 >= len(tokens):
                ambiguous = True
                break
            index += 2
            continue
        if token.startswith("--durations="):
            index += 1
            continue
        if token in value_flags:
            if index + 1 >= len(tokens):
                ambiguous = True
                break
            assign(value_flags[token], tokens[index + 1])
            index += 2
            continue
        if token.startswith("--") and "=" in token:
            name, _, raw = token.partition("=")
            if name in value_flags and value_flags[name] != "keyword":
                assign(value_flags[name], raw)
                index += 1
                continue
            ambiguous = True
            break
        if token.startswith("-") and not token.startswith("--") and len(token) > 2:
            short = "-" + token[1]
            if short in value_flags:
                assign(value_flags[short], token[2:])
                index += 1
                continue
        if token.startswith("-"):
            ambiguous = True
            break
        ambiguous = True
        break
    if ambiguous:
        return "test", None, {"commands": 1, "test_attempts": 1}
    pattern_value = pattern
    default_pattern = pattern_value is None or pattern_value == "test*.py"
    filtered = bool(keywords) or not default_pattern
    canonical_full = (
        not filtered
        and start in FULL_DISCOVERY_SCOPES
        and top_level in (None, start)
    )
    payload: Record = {
        "operation": "full_suite" if canonical_full else "test",
        "runner": "unittest.discover",
        "snapshot": _snapshot_digest(cwd),
        "start": start,
        "top_level": top_level,
        "pattern": pattern_value,
        "keywords": keywords,
    }
    if canonical_full:
        return "full_suite", _digest(payload), {"commands": 1, "full_suites": 1}
    return "test", _digest(payload), {"commands": 1, "test_attempts": 1}


def _specmake_subcommand(tokens: list[str]) -> tuple[str | None, list[str]]:
    skip_next = False
    for index, token in enumerate(tokens):
        if skip_next:
            skip_next = False
            continue
        if token in ("--project",):
            skip_next = True
            continue
        if token.startswith("-"):
            continue
        return token, tokens[index + 1:]
    return None, []


def _specmake_test(tokens: list[str], cwd: Path, project_root: Path) -> tuple[str, str | None, dict[str, int]]:
    values, positional, ambiguous = _option_values(tokens, {"--change", "--project"})
    list_only = "--list" in tokens
    operation = "test_selection" if list_only else "test"
    counts = {"commands": 1} if list_only else {"commands": 1, "test_attempts": 1}
    subjects: list[str] = []
    for token in positional:
        if SAFE_ID_TOKEN.fullmatch(token):
            subjects.append(token)
        else:
            ambiguous = True
    change_digest: str | None = None
    if "--change" in values:
        change_path = Path(values["--change"])
        if not change_path.is_absolute():
            change_path = cwd / change_path
        if change_path.is_file():
            change_digest = hashlib.sha256(change_path.read_bytes()).hexdigest()
        else:
            ambiguous = True
    if ambiguous:
        return operation, None, counts
    payload = {
        "operation": operation,
        "snapshot": _snapshot_digest(project_root),
        "subjects": sorted(set(subjects)),
        "change_digest": change_digest,
        "list_only": list_only,
    }
    return operation, _digest(payload), counts


def _specmake_review(tokens: list[str], project_root: Path) -> tuple[str, str | None, dict[str, int]]:
    values, positional, ambiguous = _option_values(tokens, {"--reason", "--accept", "--project"})
    approval = "--accept" in values or "--accept" in tokens
    operation = "review_approval" if approval else "review"
    counts = {"commands": 1}
    if len(positional) != 1 or not SAFE_ID_TOKEN.fullmatch(positional[0]):
        ambiguous = True
    requirement = positional[0] if len(positional) == 1 and SAFE_ID_TOKEN.fullmatch(positional[0]) else None
    if ambiguous:
        return operation, None, counts
    payload = {
        "operation": operation,
        "requirement": requirement,
        "snapshot": _snapshot_digest(project_root),
    }
    return operation, _digest(payload), counts


def _resolve_git_commit(ref: str, cwd: Path) -> str | None:
    if (
        not isinstance(ref, str)
        or not re.fullmatch(r"[A-Za-z0-9_./-]{1,128}", ref)
        or ref.startswith("-")
        or ".." in ref
    ):
        return None
    run = subprocess.run(
        ["git", "rev-parse", "--verify", f"{ref}^{{commit}}"],
        cwd=cwd, capture_output=True, text=True, check=False,
    )
    resolved = run.stdout.strip()
    if run.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", resolved):
        return None
    return resolved


def _specmake_next(
    tokens: list[str], cwd: Path, project_root: Path
) -> tuple[str, str | None, dict[str, int]]:
    values: dict[str, str] = {}
    baselines_raw: list[str] = []
    positional: list[str] = []
    boolean_flags = {"--json", "--public", "--html", "--renewals"}
    value_flags = {"--target", "--ledger", "--baseline", "--project"}
    ambiguous = False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in boolean_flags:
            values[token] = "1"
            index += 1
            continue
        matched = False
        for flag in value_flags:
            if token == flag:
                if index + 1 >= len(tokens):
                    ambiguous = True
                    index += 1
                    matched = True
                    break
                value = tokens[index + 1]
                if flag == "--baseline":
                    baselines_raw.append(value)
                else:
                    values[flag] = value
                index += 2
                matched = True
                break
            if token.startswith(flag + "="):
                value = token.partition("=")[2]
                if flag == "--baseline":
                    baselines_raw.append(value)
                else:
                    values[flag] = value
                index += 1
                matched = True
                break
        if matched:
            continue
        if token.startswith("-"):
            ambiguous = True
            index += 1
            continue
        positional.append(token)
        index += 1
    if "--ledger" in values:
        ambiguous = True
    if len(positional) > 1:
        ambiguous = True
    requirement = None
    if positional:
        if SAFE_ID_TOKEN.fullmatch(positional[0]):
            requirement = positional[0]
        else:
            ambiguous = True
    target_raw = values.get("--target")
    if target_raw is not None and not SAFE_TARGET.fullmatch(target_raw):
        ambiguous = True
    resolved_baselines: list[str] = []
    for raw in baselines_raw:
        resolved = _resolve_git_commit(raw, project_root)
        if resolved is None:
            ambiguous = True
            break
        resolved_baselines.append(resolved)
    if ambiguous:
        return "guidance_inspection", None, {"commands": 1}
    payload = {
        "operation": "guidance_inspection",
        "mode": "renewals" if "--renewals" in values else "guidance",
        "snapshot": _snapshot_digest(project_root),
        "requirement": requirement,
        "target": target_raw if target_raw and SAFE_TARGET.fullmatch(target_raw) else None,
        "baselines": sorted(set(resolved_baselines)),
        "json": "--json" in values,
        "public": "--public" in values,
        "html": "--html" in values,
    }
    return "guidance_inspection", _digest(payload), {"commands": 1}


def classify_command(argv: list[str], cwd: Path, meta: Record) -> tuple[str, str | None, dict[str, int]]:
    """Return an allowlisted operation, semantic digest and initial counts; never hash raw argv."""
    if not argv:
        raise ValueError("run requires a command after --")
    first = Path(argv[0]).name.lower()
    if first.startswith("python"):
        if len(argv) >= 3 and argv[1] == "-m":
            module = argv[2]
            rest = argv[3:]
            if module == "unittest":
                if "discover" in rest:
                    discover_tokens = rest[rest.index("discover") + 1:]
                    return _unittest_discover(discover_tokens, cwd)
                return "test", None, {"commands": 1, "test_attempts": 1}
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
            subcommand, sub_tokens = _specmake_subcommand(tokens)
            project_root = _parse_project(tokens, cwd)
            if subcommand == "build":
                return "build", _digest({
                    "operation": "build", "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1, "build_attempts": 1}
            if subcommand == "test":
                return _specmake_test(sub_tokens, cwd, project_root)
            if subcommand == "shared-review":
                approval = any(flag in tokens for flag in ("--accept", "--revoke", "--compact"))
                operation = "shared_review_approval" if approval else "shared_review"
                values, _, ambiguous = _option_values(
                    sub_tokens, {"--accept", "--authority", "--reason", "--evidence", "--group", "--requirement"}
                )
                requirement = values.get("--requirement")
                if requirement is not None and not SAFE_ID_TOKEN.fullmatch(requirement):
                    ambiguous = True
                return operation, None if ambiguous else _digest({
                    "operation": operation,
                    "snapshot": _snapshot_digest(project_root),
                    "baselines": _safe_baselines(tokens),
                    "requirement": requirement if requirement and SAFE_ID_TOKEN.fullmatch(requirement) else None,
                }), {"commands": 1}
            if subcommand == "next":
                return _specmake_next(sub_tokens, cwd, project_root)
            if subcommand == "index":
                return "index", _digest({
                    "operation": "index", "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1}
            if subcommand == "verify":
                values, positional, ambiguous = _option_values(sub_tokens, {"--project"})
                subject = positional[0] if len(positional) == 1 and SAFE_ID_TOKEN.fullmatch(positional[0]) else None
                if len(positional) > 1 or (positional and subject is None):
                    ambiguous = True
                return "verify", None if ambiguous else _digest({
                    "operation": "verify",
                    "snapshot": _snapshot_digest(project_root),
                    "subject": subject,
                    "affected": "--affected" in sub_tokens,
                }), {"commands": 1}
            if subcommand in ("check", "plan", "status"):
                return subcommand, _digest({
                    "operation": subcommand, "snapshot": _snapshot_digest(project_root),
                }), {"commands": 1}
            if subcommand == "review":
                return _specmake_review(sub_tokens, project_root)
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
        rest = argv[1:]
        values, positional, ambiguous = _option_values(rest, {"-k", "-m", "--rootdir", "-c"})
        keyword = _safe_filter(values.get("-k"))
        marker = _safe_filter(values.get("-m"))
        if (values.get("-k") is not None and keyword is None) or (values.get("-m") is not None and marker is None):
            ambiguous = True
        selected: list[str] = []
        for token in positional:
            if SAFE_SELECTION.fullmatch(token) and ".." not in Path(token).parts and not token.startswith("/"):
                selected.append(token)
            else:
                ambiguous = True
        if ambiguous:
            return "test", None, {"commands": 1, "test_attempts": 1}
        if keyword is not None or marker is not None or selected:
            return "test", _digest({
                "operation": "test",
                "snapshot": _snapshot_digest(cwd),
                "keyword": keyword,
                "marker": marker,
                "selected": sorted(set(selected)),
            }), {"commands": 1, "test_attempts": 1}
        return "full_suite", _digest({
            "operation": "full_suite", "snapshot": _snapshot_digest(cwd),
        }), {"commands": 1, "full_suites": 1}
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
    stage_id = recorder.validate_stage(stage)
    session_dir = recorder.session_path(root, session_id)
    try:
        meta: Record | None = recorder.session_meta(root, session_id)
    except OSError:
        meta = None
        recorder.mark_write_failure(session_dir)
    if meta is not None:
        if meta.get("outcome") is not None:
            raise ValueError("workflow effort session is already finished")
        if meta.get("active_command") is not None:
            raise ValueError("workflow effort session already has an active command")
    operation, digest, counts = classify_command(argv, working, meta or {})
    internal = _internal_enabled_from_env()
    if not internal and meta is not None:
        try:
            recorder.set_internal_enabled(root, session_id, False)
        except Exception:
            pass
    event_id: int | None = None
    try:
        event_id = recorder.begin_command(session_dir, stage_id, operation, digest, counts)
    except Exception:
        recorder.mark_write_failure(session_dir)
        print("workflow effort: measurement unavailable for command", file=sys.stderr)
    env = _child_env(session_dir if event_id is not None else None, event_id, stage_id, internal)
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
        if outcome.get("blockers") != []:
            errors.append(f"consumer {key} blockers differ from oracle")
        if outcome.get("fallback") != []:
            errors.append(f"consumer {key} fallback or unknown ownership differs from oracle")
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
        "command_repeats": 0,
        "internal_repeats": oracle["repeats"],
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
    identity: Record,
    normalized_result_digest: str | None = None,
    tracked_files_unchanged: bool = True,
    inconclusive: bool = False,
    blocked: bool = False,
) -> Record:
    ok = not errors and not inconclusive and not blocked
    summary = export.get("summary") if isinstance(export, dict) else None
    warnings = summary.get("warnings") if isinstance(summary, dict) else []
    return {
        **identity,
        "identity": identity,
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


REPLAY_IDENTITY_FIELDS = (
    "version", "instrument_version", "instrument_revision", "revision", "dirty",
    "base_sha", "scenario", "size", "variant", "fixture_digest", "config_digest",
    "environment", "cache_state",
)


def _validate_replay_identity(report: Record) -> list[str]:
    if not isinstance(report, dict):
        return ["invalid replay report"]
    errors: list[str] = []
    missing = [key for key in REPLAY_IDENTITY_FIELDS if key not in report]
    if missing:
        errors.append("missing replay identity fields: " + ", ".join(missing))
        return errors
    if type(report.get("version")) is not int or report.get("version") != 1:
        errors.append("invalid replay version")
    if not isinstance(report.get("instrument_version"), str) or not report["instrument_version"].strip():
        errors.append("invalid instrument_version")
    if not isinstance(report.get("instrument_revision"), str) or not re.fullmatch(
        r"[A-Za-z0-9_.-]{1,128}", report["instrument_revision"]
    ):
        errors.append("invalid instrument_revision")
    if not isinstance(report.get("revision"), str) or not re.fullmatch(
        r"[A-Za-z0-9_.-]{1,128}", report["revision"]
    ):
        errors.append("invalid revision")
    if not isinstance(report.get("dirty"), bool):
        errors.append("invalid dirty state")
    if not isinstance(report.get("base_sha"), str) or not recorder.SAFE_SHA.fullmatch(report["base_sha"]):
        errors.append("invalid base_sha")
    if not isinstance(report.get("scenario"), str) or not recorder.SAFE_ID.fullmatch(report["scenario"]):
        errors.append("invalid scenario")
    if type(report.get("size")) is not int or report["size"] < 0:
        errors.append("invalid size")
    if not isinstance(report.get("variant"), str) or not recorder.SAFE_ID.fullmatch(report["variant"]):
        errors.append("invalid variant")
    if not isinstance(report.get("fixture_digest"), str) or not recorder.SHA256.fullmatch(report["fixture_digest"]):
        errors.append("invalid fixture_digest")
    if not isinstance(report.get("config_digest"), str) or not recorder.SHA256.fullmatch(report["config_digest"]):
        errors.append("invalid config_digest")
    environment = report.get("environment")
    if (
        not isinstance(environment, dict)
        or set(environment) != {"python", "os"}
        or any(not isinstance(environment.get(key), str) or not environment[key].strip() for key in ("python", "os"))
    ):
        errors.append("invalid environment")
    if not isinstance(report.get("cache_state"), str) or not recorder.SAFE_ID.fullmatch(report["cache_state"]):
        errors.append("invalid cache_state")
    return errors


def compare_replay_reports(
    left: Record,
    right: Record,
    *,
    allow_revision_change: bool = False,
) -> list[str]:
    """Validate saved v1 identity before treating two replay runs as an equivalent pair."""
    errors: list[str] = []
    left_errors = _validate_replay_identity(left)
    right_errors = _validate_replay_identity(right)
    if left_errors or right_errors:
        errors.extend(f"left: {item}" for item in left_errors)
        errors.extend(f"right: {item}" for item in right_errors)
        return errors
    common = (
        "version", "instrument_version", "scenario", "size", "variant",
        "fixture_digest", "config_digest", "environment", "cache_state",
    )
    if not allow_revision_change:
        common += ("revision", "dirty", "instrument_revision", "base_sha", "source_instrumented")
    for key in common:
        if left.get(key) != right.get(key):
            errors.append(f"incompatible replay {key}: {left.get(key)!r} != {right.get(key)!r}")
    return errors


MEASUREMENT_REGISTRY_PATH = ROOT / "tools/workflow_measurements.json"
MEASUREMENT_REQUIRED_FIELDS = (
    "id", "status", "summary_field", "metric_field", "source", "owner", "question",
    "unit", "direction", "population", "denominator", "scenario", "instrument_version",
    "comparison", "baseline_policy", "expected_overhead", "cadence", "validity",
    "guardrails", "experiment", "coverage_field", "advisory",
)


def load_measurement_registry(path: Path | None = None) -> Record:
    """Load and validate the versioned static measurement registry without writes."""
    registry_path = (path or MEASUREMENT_REGISTRY_PATH)
    if registry_path.is_symlink():
        raise ValueError("measurement registry cannot be a symlink")
    if not registry_path.is_file():
        raise ValueError("measurement registry is missing")
    try:
        data = json.loads(registry_path.read_text("utf-8"))
    except ValueError as exc:
        raise ValueError("invalid measurement registry JSON") from exc
    if not isinstance(data, dict) or set(data) != {"version", "required_scenarios", "measures"}:
        raise ValueError("invalid measurement registry fields")
    if type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("invalid measurement registry version")
    scenarios = data.get("required_scenarios")
    if (
        not isinstance(scenarios, list) or not scenarios
        or any(not isinstance(item, str) or not item.strip() for item in scenarios)
        or len(set(scenarios)) != len(scenarios)
    ):
        raise ValueError("invalid required_scenarios")
    measures = data.get("measures")
    if not isinstance(measures, list) or not measures:
        raise ValueError("measurement registry needs measures")
    seen: set[str] = set()
    for entry in measures:
        if not isinstance(entry, dict) or set(entry) != set(MEASUREMENT_REQUIRED_FIELDS):
            raise ValueError("invalid measurement entry fields")
        identifier = entry.get("id")
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", identifier)
            or identifier in seen
        ):
            raise ValueError(f"invalid or duplicate measurement id {identifier!r}")
        seen.add(identifier)
        if entry.get("status") not in ("active", "unmeasured"):
            raise ValueError(f"invalid measurement status for {identifier}")
        for field in (
            "source", "owner", "question", "unit", "population", "denominator",
            "scenario", "instrument_version", "baseline_policy", "expected_overhead",
            "cadence", "experiment",
        ):
            if not isinstance(entry.get(field), str) or not entry[field].strip():
                raise ValueError(f"invalid measurement {field} for {identifier}")
        if entry.get("direction") not in ("lower_is_better", "higher_is_better"):
            raise ValueError(f"invalid measurement direction for {identifier}")
        if entry.get("comparison") not in ("deterministic_count", "timing_sample", "memory_sample"):
            raise ValueError(f"invalid measurement comparison for {identifier}")
        for field in ("validity", "guardrails"):
            values = entry.get(field)
            if (
                not isinstance(values, list) or not values
                or any(not isinstance(item, str) or not item.strip() for item in values)
            ):
                raise ValueError(f"invalid measurement {field} for {identifier}")
        if type(entry.get("advisory")) is not bool:
            raise ValueError(f"invalid measurement advisory flag for {identifier}")
        if entry["status"] == "active":
            if (
                not isinstance(entry.get("summary_field"), str) or not entry["summary_field"].strip()
                or entry.get("metric_field") is not None
                or not isinstance(entry.get("coverage_field"), str) or not entry["coverage_field"].strip()
            ):
                raise ValueError(f"invalid active measurement fields for {identifier}")
        else:
            if (
                entry.get("summary_field") is not None
                or not isinstance(entry.get("metric_field"), str) or not entry["metric_field"].strip()
                or entry.get("coverage_field") is not None
            ):
                raise ValueError(f"invalid unmeasured measurement fields for {identifier}")
    return data


def _load_observation(path: Path) -> Record:
    observation_path = Path(path)
    if observation_path.is_symlink():
        raise ValueError("refusing symlink observation path")
    if not observation_path.is_file():
        raise ValueError(f"observation file missing: {observation_path.name}")
    try:
        data = json.loads(observation_path.read_text("utf-8"))
    except ValueError as exc:
        raise ValueError(f"invalid observation JSON: {observation_path.name}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"observation must be a JSON object: {observation_path.name}")
    return data


def _record_events(record: Record) -> list[Record] | None:
    events = record.get("events")
    if isinstance(events, list):
        return events
    export = record.get("export")
    if isinstance(export, dict) and isinstance(export.get("events"), list):
        return export["events"]
    return None


def _record_summary(record: Record) -> Record:
    summary = record.get("summary")
    if isinstance(summary, dict):
        return summary
    export = record.get("export")
    if isinstance(export, dict) and isinstance(export.get("summary"), dict):
        return export["summary"]
    return {}


def _record_coverage(record: Record) -> Record:
    coverage = record.get("coverage")
    if isinstance(coverage, dict):
        return coverage
    export = record.get("export")
    if isinstance(export, dict) and isinstance(export.get("coverage"), dict):
        return export["coverage"]
    return {}


def _identity_errors(left: Record, right: Record, allow_variant: bool) -> list[str]:
    errors = compare_replay_reports(left, right, allow_revision_change=True)
    if allow_variant:
        errors = [item for item in errors if not item.startswith("incompatible replay variant:")]
    return errors


def _is_repeated_to_shared(base: Record, candidate: Record, reference: Record) -> bool:
    return (
        isinstance(base, dict) and isinstance(candidate, dict) and isinstance(reference, dict)
        and candidate.get("intervention") == "repeated_to_shared"
        and base.get("scenario") == "shared"
        and candidate.get("scenario") == "shared"
        and reference.get("scenario") == "shared"
        and base.get("variant") == "repeated"
        and candidate.get("variant") == "shared"
        and reference.get("variant") in ("repeated", "shared")
    )


def _metric_value(record: Record, entry: Record) -> tuple[object, object, str | None, list[float] | None]:
    if entry["status"] == "unmeasured":
        metrics = record.get("metrics")
        metric = metrics.get(entry["metric_field"]) if isinstance(metrics, dict) else None
        if isinstance(metric, dict):
            samples = metric.get("samples")
            if (
                isinstance(samples, list) and samples
                and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in samples)
            ):
                ordered = sorted(float(item) for item in samples)
                raw = ordered[len(ordered) // 2]
                return raw, raw, None, [float(item) for item in samples]
            reason = metric.get("reason") if isinstance(metric.get("reason"), str) else "missing metric samples"
            return None, None, reason, None
        return None, None, f"unmeasured placeholder; {entry['owner']} producer adapter not in slice A", None
    coverage = _record_coverage(record)
    if not isinstance(coverage, dict) or coverage.get(entry["coverage_field"]) != "available":
        reason = f"coverage {entry['coverage_field']} unavailable"
        if isinstance(coverage, dict) and isinstance(coverage.get("missing"), list):
            for item in coverage["missing"]:
                if (
                    isinstance(item, dict)
                    and item.get("field") in (entry["id"], entry["coverage_field"])
                    and item.get("reason")
                ):
                    reason = str(item["reason"])
                    break
        return None, None, reason, None
    summary = _record_summary(record)
    if not isinstance(summary, dict):
        return None, None, "summary unavailable", None
    value = summary.get(entry["summary_field"])
    if value is None:
        return None, None, "missing", None
    if type(value) is not int or value < 0:
        return None, None, "invalid value", None
    size = record.get("size")
    if type(size) is int and size > 0:
        return value, value / size, None, None
    return value, None, "zero denominator" if size == 0 else "denominator unavailable", None


def _delta_values(base_raw: object, candidate_raw: object, direction: str) -> Record:
    if base_raw is None or candidate_raw is None:
        return {
            "absolute": None, "relative": None, "status": "inconclusive",
            "reason": "missing metric value",
        }
    assert isinstance(base_raw, (int, float)) and isinstance(candidate_raw, (int, float))
    absolute = candidate_raw - base_raw
    if base_raw == 0:
        relative = None
        reason: str | None = "zero baseline"
    else:
        relative = absolute / base_raw
        reason = None
    if absolute == 0:
        status = "stable"
    elif (direction == "lower_is_better" and absolute < 0) or (
        direction == "higher_is_better" and absolute > 0
    ):
        status = "improved"
    else:
        status = "degraded"
    result: Record = {"absolute": absolute, "relative": relative, "status": status}
    if reason is not None:
        result["reason"] = reason
    return result


def _identity_summary(record: Record) -> Record:
    return {
        "revision": record.get("revision"),
        "instrument_revision": record.get("instrument_revision"),
        "scenario": record.get("scenario"),
        "size": record.get("size"),
        "variant": record.get("variant"),
        "dirty": record.get("dirty"),
        "synthetic": bool(record.get("synthetic", False)),
    }


def compare_observations(
    base: Record,
    candidate: Record,
    reference: Record,
    *,
    registry: Record | None = None,
    history: list[Record] | None = None,
) -> Record:
    """Compare pinned replay V1 observations without writes, network or persistence."""
    current_registry = registry if registry is not None else load_measurement_registry()
    records = {"base": base, "candidate": candidate, "reference": reference}
    errors: list[str] = []
    if not all(isinstance(record, dict) for record in records.values()):
        errors.append("invalid observation record")
        return {
            "version": 1, "registry_version": current_registry.get("version"),
            "synthetic": False, "intervention": None, "ok": False, "blocked": True,
            "errors": errors, "approval_writes": None, "rows": [], "findings": [],
            "obligation_preview": [],
            "historical_comparison": {
                "status": "unavailable",
                "reason": "no qualifying historical revision supplied; controlled variant experiment is not a past regression",
            },
        }
    assert isinstance(base, dict) and isinstance(candidate, dict) and isinstance(reference, dict)
    synthetic_flags = [bool(record.get("synthetic", False)) for record in records.values()]
    synthetic = any(synthetic_flags)
    if synthetic and not all(synthetic_flags):
        errors.append("mixed synthetic and non-synthetic records")
    allow_variant = _is_repeated_to_shared(base, candidate, reference)
    for name, record in records.items():
        for item in _validate_replay_identity(record):
            errors.append(f"{name}: {item}")
    for left_name, right_name in (
        ("base", "candidate"), ("base", "reference"), ("candidate", "reference")
    ):
        for item in _identity_errors(records[left_name], records[right_name], allow_variant):
            errors.append(f"{left_name}/{right_name}: {item}")
    required_scenarios = current_registry.get("required_scenarios", [])
    active_entries = [entry for entry in current_registry.get("measures", []) if entry["status"] == "active"]
    for name, record in records.items():
        if record.get("dirty") is not False:
            errors.append(f"{name}: revision is dirty or unpinned")
        revision = record.get("revision")
        if not isinstance(revision, str) or revision == "uncommitted":
            errors.append(f"{name}: revision is not pinned")
        scenario = record.get("scenario")
        if not isinstance(scenario, str) or scenario not in required_scenarios:
            errors.append(f"{name}: removed or unsupported scenario {scenario!r}")
        approval = record.get("approval_writes")
        if type(approval) is not int or approval != 0:
            errors.append(f"{name}: approval mutations must be zero")
        if record.get("tracked_files_unchanged") is not True:
            errors.append(f"{name}: tracked files changed or unverified")
        if record.get("source_instrumented") is not True:
            errors.append(f"{name}: workload source is not instrumented")
        digest = record.get("normalized_result_digest")
        if not isinstance(digest, str) or not recorder.SHA256.fullmatch(digest):
            errors.append(f"{name}: missing normalized result digest")
        exit_codes = record.get("exit_codes")
        if not isinstance(exit_codes, list):
            errors.append(f"{name}: missing exit codes")
    if not allow_variant and len({record.get("normalized_result_digest") for record in records.values()}) != 1:
        errors.append("normalized outcomes differ")
    exit_signatures = {
        tuple(record["exit_codes"]) if isinstance(record.get("exit_codes"), list) else None
        for record in records.values()
    }
    if len(exit_signatures) != 1:
        errors.append("exit codes differ")

    for name, record in records.items():
        summary = _record_summary(record)
        coverage = _record_coverage(record)
        events = _record_events(record)
        if events is not None:
            validated: list[Record] = []
            seen_ids: set[int] = set()
            try:
                for event in events:
                    validated.append(recorder._validate_event(event))
                    event_id = event.get("id")
                    if event_id in seen_ids:
                        raise ValueError("duplicate event id")
                    seen_ids.add(event_id)
            except (ValueError, TypeError) as exc:
                errors.append(f"{name}: invalid events: {exc}")
                validated = []
            if validated or events == []:
                stats = recorder._project_stats(validated)
                recomputed = {
                    "planner_calls": len(stats["planner"]),
                    "consumer_visits": stats["consumer_visits"],
                    "internal_repeats": stats["internal_repeats"],
                    "validator_runs": stats["validator_runs"],
                }
                for entry in active_entries:
                    field = entry["summary_field"]
                    value = summary.get(field) if isinstance(summary, dict) else None
                    if value is not None and type(value) is int:
                        if value != recomputed[field]:
                            errors.append(
                                f"{name}: persisted summary {field}={value} differs from recomputed {recomputed[field]}"
                            )
                    elif value is not None:
                        errors.append(f"{name}: invalid summary {field}")
        else:
            for entry in active_entries:
                coverage_value = coverage.get(entry["coverage_field"]) if isinstance(coverage, dict) else None
                if coverage_value == "available":
                    errors.append(f"{name}: events missing for available {entry['coverage_field']} coverage")

    if not synthetic:
        for name, record in records.items():
            scenario = record.get("scenario")
            size = record.get("size")
            variant = record.get("variant")
            summary = _record_summary(record)
            coverage = _record_coverage(record)
            events = _record_events(record)
            export_view = {"summary": summary, "coverage": coverage, "events": events or []}
            if scenario == "shared":
                if not isinstance(size, int) or variant not in ("repeated", "shared"):
                    errors.append(f"{name}: invalid shared replay size or variant")
                else:
                    expected_oracle = _shared_oracle(size, variant)
                    if record.get("oracle") != expected_oracle:
                        errors.append(f"{name}: oracle differs from independent expected oracle")
                    if events is not None:
                        try:
                            for item in _check_shared_export(export_view, size, variant, None):
                                errors.append(f"{name}: shared export {item}")
                        except (ValueError, TypeError, KeyError) as exc:
                            errors.append(f"{name}: shared export validation failed: {exc}")
            elif scenario == "guidance" and events is not None:
                try:
                    for item in _check_guidance_export(export_view):
                        errors.append(f"{name}: guidance export {item}")
                except (ValueError, TypeError, KeyError) as exc:
                    errors.append(f"{name}: guidance export validation failed: {exc}")
            elif scenario == "typing" and events is not None:
                try:
                    for item in _check_typing_export(export_view):
                        errors.append(f"{name}: typing export {item}")
                except (ValueError, TypeError, KeyError) as exc:
                    errors.append(f"{name}: typing export validation failed: {exc}")
            elif scenario == "collision" and events is not None:
                try:
                    for item in _check_collision_export(export_view):
                        errors.append(f"{name}: collision export {item}")
                except (ValueError, TypeError, KeyError) as exc:
                    errors.append(f"{name}: collision export validation failed: {exc}")

    if allow_variant:
        correctness_keys = (
            "consumer_ids", "changed_digests", "required_shared_decisions",
            "required_individual_decisions", "approval_writes", "group_entries",
            "group_consumers",
        )
        correctness: list[Record] = []
        for name, record in records.items():
            size = record.get("size")
            variant = record.get("variant")
            if not isinstance(size, int) or variant not in ("repeated", "shared"):
                errors.append(f"{name}: invalid intervention size or variant")
                continue
            expected = _shared_oracle(size, variant)
            if record.get("oracle") != expected:
                errors.append(f"{name}: intervention oracle differs from independent expected oracle")
            summary = _record_summary(record)
            expected_summary = {
                "planner_calls": expected["planner_calls"],
                "consumer_visits": expected["consumer_visits"],
                "repeats": expected["repeats"],
                "internal_repeats": expected["repeats"],
            }
            for field, value in expected_summary.items():
                if summary.get(field) != value:
                    errors.append(
                        f"{name}: intervention {field}={summary.get(field)!r} differs from expected {value!r}"
                    )
            oracle = record.get("oracle")
            if isinstance(oracle, dict):
                correctness.append({key: oracle.get(key) for key in correctness_keys})
        if len(correctness) != 3 or any(item != correctness[0] for item in correctness[1:]):
            errors.append("intervention oracle correctness differs across records")

    errors = list(dict.fromkeys(errors))
    blocked = bool(errors)
    intervention = "repeated_to_shared" if allow_variant and not blocked else None
    measures = current_registry.get("measures", [])
    rows: list[Record] = []
    for entry in measures:
        values: Record = {}
        samples: Record = {}
        for name, record in records.items():
            raw, normalized, reason, sample_values = _metric_value(record, entry)
            values[name] = {
                "raw": raw,
                "normalized": normalized,
                "unit": entry["unit"],
                "reason": reason,
            }
            if sample_values is not None:
                values[name]["samples"] = sample_values
                samples[name] = sample_values
        base_raw = values["base"]["raw"]
        candidate_raw = values["candidate"]["raw"]
        reference_raw = values["reference"]["raw"]
        adjacent = _delta_values(base_raw, candidate_raw, entry["direction"])
        cumulative = _delta_values(reference_raw, candidate_raw, entry["direction"])
        if entry["advisory"] or entry["comparison"] in ("timing_sample", "memory_sample"):
            status = "blocked" if blocked else "inconclusive"
            reason = (
                errors[0] if blocked
                else "advisory timing/memory samples; repeated same-version controls required"
            )
            adjacent["status"] = "inconclusive"
            cumulative["status"] = "inconclusive"
        elif blocked:
            status = "blocked"
            reason = errors[0]
        else:
            statuses = [adjacent["status"], cumulative["status"]]
            if "degraded" in statuses:
                status = "degraded"
            elif "improved" in statuses:
                status = "improved"
            elif all(item == "stable" for item in statuses):
                status = "stable"
            else:
                status = "inconclusive"
            reason = (
                adjacent.get("reason") or cumulative.get("reason")
                if status == "inconclusive" else None
            )
        coverage_row = {
            name: (
                _record_coverage(record).get(entry["coverage_field"])
                if entry["coverage_field"] and isinstance(_record_coverage(record), dict)
                else "not_applicable"
            )
            for name, record in records.items()
        }
        row = {
            "measure": entry["id"],
            "unit": entry["unit"],
            "direction": entry["direction"],
            "population": entry["population"],
            "denominator": entry["denominator"],
            "scenario": base.get("scenario"),
            "size": base.get("size"),
            "variant": base.get("variant"),
            "policy": entry["baseline_policy"],
            "synthetic": synthetic,
            "advisory": bool(entry["advisory"]),
            "values": values,
            "adjacent": adjacent,
            "cumulative": cumulative,
            "coverage": coverage_row,
            "status": status,
            "reason": reason,
            "finding_key": None,
        }
        if samples:
            row["samples"] = samples
        rows.append(row)

    findings: list[Record] = []
    obligation_preview: list[Record] = []
    measures_by_id = {entry["id"]: entry for entry in measures}
    for row in rows:
        if row["advisory"] or row["status"] not in ("degraded", "blocked"):
            continue
        entry = measures_by_id[row["measure"]]
        cause = f"excess_{row['measure']}" if row["status"] == "degraded" else "correctness_failure"
        scenario = row["scenario"] if isinstance(row["scenario"], str) else "unknown"
        size = row["size"]
        policy = entry["baseline_policy"]
        key = _digest({
            "measure": row["measure"],
            "scenario": scenario,
            "size": size,
            "policy": policy,
            "cause": cause,
        })
        first_observed: Record = {
            "interval": None, "revision": None,
            "reason": "no persisted history supplied in slice A",
        }
        if history is not None:
            first_observed = {
                "interval": None, "revision": None,
                "reason": "not previously observed in supplied history",
            }
            for item in history:
                if isinstance(item, dict) and item.get("key") == key:
                    raw_first = item.get("first_observed")
                    if isinstance(raw_first, dict):
                        first_observed = {
                            "interval": raw_first.get("interval"),
                            "revision": raw_first.get("revision"),
                        }
                    elif isinstance(item.get("interval"), str):
                        first_observed = {
                            "interval": item.get("interval"),
                            "revision": item.get("revision"),
                        }
                    break
        replay_command = entry["experiment"]
        if "{" in replay_command:
            try:
                replay_command = replay_command.format(
                    scenario=scenario, size=size, variant=row.get("variant") or ""
                )
            except (KeyError, ValueError):
                pass
        hypothesis = {
            "label": "hypothesis",
            "statement": (
                f"{row['measure']} excess may be removable; validate with the independent replay "
                "and correctness controls before claiming improvement"
            ),
            "status": "unverified",
        }
        obligation_draft = {
            "title": f"Review {row['measure']} {cause} for {scenario} size {size}",
            "kind": "decision",
            "question": f"Should the observed {row['measure']} change be investigated with the independent replay?",
            "cases": {cause: f"{row['measure']} {row['status']} for {scenario} size {size}"},
            "links": {"measurement": [row["measure"]], "requirement": ["FR-77"]},
            "preview_only": True,
        }
        finding = {
            "key": key,
            "measure": row["measure"],
            "scenario": scenario,
            "size": size,
            "variant": row.get("variant"),
            "policy": policy,
            "cause": cause,
            "status": row["status"],
            "first_observed": first_observed,
            "action_owner": entry["owner"],
            "hypothesis": hypothesis,
            "replay_command": replay_command,
            "obligation_draft": obligation_draft,
            "synthetic": row["synthetic"],
        }
        findings.append(finding)
        obligation_preview.append(obligation_draft)
        row["finding_key"] = key

    approvals = [record.get("approval_writes") for record in records.values()]
    approval_writes = sum(approvals) if all(type(item) is int for item in approvals) else None
    historical = (
        {"status": "available", "reason": "history explicitly supplied by caller"}
        if history is not None
        else {
            "status": "unavailable",
            "reason": "no qualifying historical revision supplied; controlled variant experiment is not a past regression",
        }
    )
    return {
        "version": 1,
        "registry_version": current_registry.get("version"),
        "base": _identity_summary(base),
        "candidate": _identity_summary(candidate),
        "reference": _identity_summary(reference),
        "synthetic": synthetic,
        "intervention": intervention,
        "ok": not blocked,
        "blocked": blocked,
        "errors": errors,
        "approval_writes": approval_writes,
        "rows": rows,
        "findings": findings,
        "obligation_preview": obligation_preview,
        "historical_comparison": historical,
    }


def _format_comparison(report: Record) -> str:
    lines = [
        f"comparison v{report.get('version')} · registry v{report.get('registry_version')}"
        f" · synthetic {str(report.get('synthetic')).lower()} · ok {str(report.get('ok')).lower()}"
    ]
    if report.get("intervention"):
        lines.append(f"intervention: {report['intervention']}")
    for row in report.get("rows", []):
        values = row.get("values", {})
        lines.append(
            f"{row.get('measure')} · {row.get('status')}"
            f" · base {values.get('base', {}).get('raw')} ({values.get('base', {}).get('normalized')})"
            f" · candidate {values.get('candidate', {}).get('raw')} ({values.get('candidate', {}).get('normalized')})"
            f" · reference {values.get('reference', {}).get('raw')} ({values.get('reference', {}).get('normalized')})"
            f" · adjacent {row.get('adjacent', {}).get('absolute')} ({row.get('adjacent', {}).get('relative')})"
            f" · cumulative {row.get('cumulative', {}).get('absolute')} ({row.get('cumulative', {}).get('relative')})"
            f" · coverage {row.get('coverage')}"
        )
        if row.get("advisory"):
            lines.append("  advisory: timing/memory samples are uncertain without repeated same-version controls")
        if row.get("reason"):
            lines.append(f"  reason: {row.get('reason')}")
    for finding in report.get("findings", []):
        hypothesis = finding.get("hypothesis", {})
        lines.append(
            f"finding {finding.get('key')} · {finding.get('measure')} · {finding.get('cause')}"
            f" · {finding.get('status')} · owner {finding.get('action_owner')}"
            f" · {hypothesis.get('label')}: {hypothesis.get('statement')}"
            f" · replay: {finding.get('replay_command')}"
        )
        draft = finding.get("obligation_draft", {})
        lines.append(
            f"  obligation_draft: {draft.get('title')}"
            f" (preview_only={str(draft.get('preview_only')).lower()})"
        )
    historical = report.get("historical_comparison", {})
    if isinstance(historical, dict):
        lines.append(f"historical comparison: {historical.get('status')} · {historical.get('reason')}")
    for item in report.get("errors", []):
        lines.append(f"error: {item}")
    return "\n".join(lines) + "\n"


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
    store_root: Path | None = None,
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
    session_store = (store_root or ROOT).resolve()
    session_store.mkdir(parents=True, exist_ok=True)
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
        fixture_digest = _fixture_digest(scenario, checkout)
        config_digest = _config_digest()
        environment = _environment()
        record_enabled = record == "on"
        session_id: str | None = None
        session_dir: Path | None = None
        if record_enabled:
            session_id = f"replay-{scenario}-{size_value}-{variant_value}-{os.urandom(4).hex()}"
            session_dir = recorder.create_session(
                session_store, session_id, scenario, BASE_SHA,
                size=size_value, variant=variant_value,
                fixture_digest=fixture_digest,
                config_digest=config_digest,
                revision=source_revision, dirty=source_dirty,
                cache_state="cold",
                internal_enabled=_internal_enabled_from_env(),
                source_has_instrumentation=source_instrumented,
                instrument_revision=tool_revision,
            )

        def identity_for(export_value: Record | None) -> Record:
            if isinstance(export_value, dict):
                return {
                    "version": export_value.get("version", 1),
                    "instrument_version": export_value.get("instrument_version"),
                    "instrument_revision": export_value.get("instrument_revision"),
                    "revision": export_value.get("revision"),
                    "dirty": bool(export_value.get("dirty", source_dirty)),
                    "base_sha": export_value.get("base_sha"),
                    "scenario": export_value.get("scenario", scenario),
                    "size": export_value.get("size", size_value),
                    "variant": export_value.get("variant", variant_value),
                    "fixture_digest": export_value.get("fixture_digest"),
                    "config_digest": export_value.get("config_digest"),
                    "environment": export_value.get("environment"),
                    "cache_state": export_value.get("cache_state", "cold"),
                    "session_id": export_value.get("session_id"),
                    "outcome": export_value.get("outcome"),
                }
            return {
                "version": 1,
                "instrument_version": recorder.INSTRUMENT_VERSION,
                "instrument_revision": tool_revision,
                "revision": source_revision,
                "dirty": source_dirty,
                "base_sha": BASE_SHA,
                "scenario": scenario,
                "size": size_value,
                "variant": variant_value,
                "fixture_digest": fixture_digest,
                "config_digest": config_digest,
                "environment": environment,
                "cache_state": "cold",
                "session_id": session_id,
                "outcome": None if record_enabled else "unrecorded",
            }

        outputs: list[tuple[int, str, str]] = []
        result_data: Record | None = None
        result_available = False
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
                        session_store, session_id, "review", argv, capture=True, cwd=checkout,
                    )
                else:
                    code, out, err, _ = _run_unrecorded(argv, checkout)
                outputs.append((code, out, err))
                if code != 0 or not result_path.is_file():
                    errors.append("shared workload result unavailable")
                else:
                    try:
                        parsed_result = json.loads(result_path.read_text("utf-8"))
                    except ValueError:
                        parsed_result = None
                    if not isinstance(parsed_result, dict):
                        errors.append("shared workload result is invalid")
                    else:
                        result_data = parsed_result
                        result_available = True
                        errors, oracle = _check_shared_result(
                            parsed_result, size_value, variant_value, None
                        )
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
                            session_store, session_id, "guidance", argv, capture=True, cwd=checkout,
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
                        source_instrumented=source_instrumented, identity=identity_for(None), blocked=True,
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
                        source_instrumented=source_instrumented, identity=identity_for(None), blocked=True,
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
                            session_store, session_id, "typing", argv, capture=True, cwd=checkout,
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
                        session_store, session_id, "discover", argv, capture=True, cwd=checkout,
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
                        session_store, session_id, "discover", argv, capture=True, cwd=checkout,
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
                    recorder.finish_session(session_store, session_id, "complete")
                except Exception as exc:
                    errors.append(f"could not finish recorder session: {exc}")
                export = recorder.export_session(session_store, session_id)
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
            normalized_digest, normalized_error = _normalized_result(
                scenario, outputs, result_data=result_data, result_available=result_available
            )
            if normalized_error and normalized_error not in errors:
                errors.append(normalized_error)
            return _replay_report(
                scenario, size_value, variant_value, record,
                errors=errors, oracle=oracle, outputs=outputs, export=export,
                elapsed_ms=elapsed_ms, extra_operations=extra_operations,
                storage_bytes=storage_bytes, export_bytes=export_bytes,
                coverage=coverage if isinstance(coverage, dict) else {},
                fixture_actions=fixture_actions, approval_writes=approval_writes,
                source_instrumented=source_instrumented,
                identity=identity_for(export),
                normalized_result_digest=normalized_digest,
                tracked_files_unchanged=tracked_files_unchanged,
                inconclusive=inconclusive,
            )
        finally:
            if record_enabled and session_id is not None:
                try:
                    recorder.remove_session(session_store, session_id)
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
    compare_cmd = commands.add_parser("compare", help="compare pinned replay observations without writes")
    compare_cmd.add_argument("--base", type=Path, required=True)
    compare_cmd.add_argument("--candidate", type=Path, required=True)
    compare_cmd.add_argument("--reference", type=Path, required=True)
    compare_cmd.add_argument("--json", action="store_true")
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
        if args.command == "compare":
            registry = load_measurement_registry()
            base = _load_observation(args.base)
            candidate = _load_observation(args.candidate)
            reference = _load_observation(args.reference)
            report = compare_observations(base, candidate, reference, registry=registry)
            if args.json:
                sys.stdout.write(json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n")
            else:
                sys.stdout.write(_format_comparison(report))
            return 0 if report.get("ok") else 1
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
