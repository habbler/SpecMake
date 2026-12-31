"""FR-57: project-owned mutation policy, reviewed history and staged admission."""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import io
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tokenize
from pathlib import Path
from typing import Any, Mapping, Sequence

if __package__:
    from . import execution_coverage as ec
    from . import hook_activation, incremental, project, python_facts, records, revisions
else:
    import execution_coverage as ec
    import hook_activation
    import incremental
    import project
    import python_facts
    import records
    import revisions

RECEIPT = "metadata/provenance/mutation.json"
APPROVALS_ENV = "SPECMAKE_MUTATION_APPROVALS"
POLICY_VERSION = 2
ALLOWED_OUTCOMES = {
    "killed", "survived", "static", "formal", "propagation", "preserved",
    "equivalent", "invalid", "unknown", "uncovered",
}
DYNAMIC_OUTCOMES = {"killed", "survived", "uncovered"}
IGNORED_PARTS = {".git", "__pycache__", ".venv", "venv", "node_modules",
                 ".mypy_cache", ".pytest_cache"}


def sha256(data: bytes | str) -> str:
    raw = data.encode("utf8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value: object) -> str:
    return sha256(canonical(value))


def load_unique(path: Path, label: str = "JSON") -> Any:
    """Load JSON while rejecting duplicate object keys."""
    def load_pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"{label}: duplicate key {key}")
            result[key] = value
        return result

    try:
        return json.loads(path.read_text(encoding="utf8"), object_pairs_hook=load_pairs)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label}: {exc}") from exc


def parse_unique(text: str, label: str) -> Any:
    def parse_pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"{label}: duplicate key {key}")
            result[key] = value
        return result

    try:
        return json.loads(text, object_pairs_hook=parse_pairs)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label}: malformed JSON: {exc}") from exc


def command(value: object, controller: Path, tree: Path) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(s, str) and s for s in value):
        raise ValueError("mutation: expected nonempty command array")
    return [s.replace("{python}", sys.executable).replace("{controller}", str(controller)).replace("{tree}", str(tree))
            for s in value]


def _command_digests(value: object, root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not isinstance(value, list):
        return result
    for token in value:
        if not isinstance(token, str):
            continue
        candidate = token
        for prefix in ("{controller}/", "{tree}/"):
            if candidate.startswith(prefix):
                candidate = candidate[len(prefix):]
        if candidate.startswith(("{", "/")) or not candidate:
            continue
        try:
            path = project.local(root, candidate)
        except (ValueError, OSError):
            continue
        if path.is_file() and not path.is_symlink():
            result[candidate] = sha256(path.read_bytes())
    return result


def _cc_version() -> str | None:
    compiler = shutil.which("cc")
    if compiler is None:
        return None
    try:
        run = subprocess.run([compiler, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if run.returncode:
        return None
    lines = run.stdout.strip().splitlines()
    return lines[0].strip() if lines else None


def environment() -> dict[str, Any]:
    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}",
        "python_major": str(sys.version_info.major),
        "python_minor": str(sys.version_info.minor),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "toolchain": {"cc": _cc_version()},
    }


def _default_input(case: Mapping[str, Any]) -> dict[str, Any]:
    return {"path": case.get("path"), "old": case.get("old"), "new": case.get("new")}


def _default_property(case: Mapping[str, Any]) -> str:
    operator = case.get("operator")
    subject = case.get("subject")
    return f"{operator} on {subject}"


def _check_spec(case: Mapping[str, Any]) -> dict[str, Any]:
    if "tests" in case:
        tests = case.get("tests")
        if not isinstance(tests, list) or not tests or not all(isinstance(t, str) and t for t in tests):
            raise ValueError("mutation: tests must be a nonempty string array")
        patterns = case.get("source_patterns", [])
        if not isinstance(patterns, list) or not all(isinstance(p, str) and p for p in patterns):
            raise ValueError("mutation: source_patterns must be a string array")
        return {"tests": list(tests), "source_patterns": list(patterns)}
    check = case.get("check")
    if not isinstance(check, list) or not check:
        raise ValueError("mutation: case needs check command or tests")
    return {"check": list(check)}


def _case_fields(case: Mapping[str, Any], identifier: str) -> dict[str, Any]:
    for field in ("subject", "kind", "target", "family", "operator", "path"):
        if not isinstance(case.get(field), str) or not str(case.get(field)).strip():
            raise ValueError(f"mutation: invalid case {identifier}: missing {field}")
    old, new = case.get("old"), case.get("new")
    if not isinstance(old, str) or not old or not isinstance(new, str) or not new or old == new:
        raise ValueError(f"mutation: case {identifier} needs an independent nontrivial substitution")
    covers = case.get("covers")
    if not isinstance(covers, list) or not covers or not all(isinstance(p, str) and p for p in covers):
        raise ValueError(f"mutation: missing coverage selectors for {identifier}")
    expected = case.get("expected")
    if not isinstance(expected, dict) or not isinstance(expected.get("outcome"), str):
        raise ValueError(f"mutation: missing expected observation for {identifier}")
    outcome = expected["outcome"]
    if outcome not in ALLOWED_OUTCOMES - {"invalid", "unknown", "uncovered"}:
        raise ValueError(f"mutation: invalid expected outcome for {identifier}")
    if outcome == "equivalent" and (
        not isinstance(case.get("rationale"), str) or not str(case.get("rationale", "")).strip()
    ):
        raise ValueError(f"mutation: equivalence needs reviewed rationale for {identifier}")
    control = case.get("control")
    if "tests" not in case:
        if not isinstance(control, dict) or not isinstance(control.get("outcome"), str):
            raise ValueError(f"mutation: missing control observation for {identifier}")
        if control["outcome"] != "pass":
            raise ValueError(f"mutation: case {identifier} needs a passing control")
    if "input" not in case and "distinguishing_input" not in case:
        raise ValueError(f"mutation: case {identifier} needs a distinguishing input")
    property_value = case.get("property")
    if not isinstance(property_value, str) or not property_value.strip():
        raise ValueError(f"mutation: case {identifier} needs a property")
    check = _check_spec(case)
    result = dict(case)
    result["subject"] = str(case["subject"])
    result["kind"] = str(case["kind"])
    result["target"] = str(case["target"])
    result["family"] = str(case["family"])
    result["operator"] = str(case["operator"])
    result["path"] = str(case["path"])
    result["old"] = old
    result["new"] = new
    result["covers"] = list(covers)
    result["expected"] = dict(expected)
    result["input"] = case.get("input", case.get("distinguishing_input"))
    result["property"] = property_value
    result["check_spec"] = check
    if "tests" in case:
        result["tests"] = list(check["tests"])
        result["source_patterns"] = list(check["source_patterns"])
    return result


def meaning_digest(case: Mapping[str, Any]) -> str:
    check = _check_spec(case)
    return digest({
        "subject": case["subject"],
        "kind": case["kind"],
        "target": case["target"],
        "family": case["family"],
        "operator": case["operator"],
        "covers": list(case.get("covers", [])),
        "input": case.get("input", case.get("distinguishing_input")),
        "property": case.get("property", _default_property(case)),
        "check": check,
        "control": case.get("control"),
        "expected": case["expected"],
    })


def realization_digest(case: Mapping[str, Any]) -> str:
    return digest({
        "path": case["path"],
        "old": case["old"],
        "new": case["new"],
    })


def _normalize_v1(data: Mapping[str, Any], root: Path | None) -> dict[str, Any]:
    converted: dict[str, Any] = {
        "version": 2,
        "migrated_from_version": 1,
        "timeout": data.get("timeout"),
        "mutator": data.get("mutator"),
        "cases": {},
        "families": [],
        "exclusions": {},
        "retirements": {},
        "dispositions": {},
        "migrations": {},
        "transitions": {},
        "reviewers": data.get("reviewers", []),
    }
    cases = data.get("cases")
    if not isinstance(cases, dict) or not cases:
        raise ValueError("mutation: independently required cases missing")
    families: dict[tuple[str, str], dict[str, Any]] = {}
    for key, raw in cases.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(raw, dict):
            raise ValueError(f"mutation: invalid case {key}")
        case = dict(raw)
        case.setdefault("family", case.get("operator"))
        case.setdefault("input", _default_input(case))
        case.setdefault("property", _default_property(case))
        converted["cases"][key] = _case_fields(case, key)
        family_id = str(case["family"])
        subject = str(case["subject"])
        families.setdefault((family_id, subject), {
            "id": family_id,
            "subjects": [subject],
            "operators": [str(case.get("operator"))],
            "required": True,
            "reason": "migrated version 1 case family",
        })
    converted["families"] = list(families.values())
    raw_exclusions = data.get("exclusions", {})
    if isinstance(raw_exclusions, dict):
        for pattern, reason in raw_exclusions.items():
            if isinstance(reason, str) and reason.strip():
                converted["exclusions"][pattern] = {"reason": reason, "authority": "version 1 migration"}
            else:
                raise ValueError("mutation: exclusions require identities and rationale")
    raw_retirements = data.get("retirements", {})
    if isinstance(raw_retirements, dict):
        for key, reason in raw_retirements.items():
            if isinstance(reason, str) and reason.strip():
                converted["retirements"][key] = {"rationale": reason, "authority": "version 1 migration"}
            else:
                raise ValueError("mutation: retirements require identities and rationale")
    return converted


def validate_policy(data: Any, root: Path | None = None) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("mutation: policy must be an object")
    version = data.get("version")
    if type(version) is not int or version not in (1, 2):
        raise ValueError("mutation: expected policy version 1 or 2")
    if version == 1:
        data = _normalize_v1(data, root)
    timeout = data.get("timeout")
    if type(timeout) is not int or timeout <= 0:
        raise ValueError("mutation: positive timeout required")
    mutator = data.get("mutator")
    if not isinstance(mutator, list) or not mutator or not all(isinstance(s, str) and s for s in mutator):
        raise ValueError("mutation: expected nonempty mutator command array")
    reviewers = data.get("reviewers", [])
    if not isinstance(reviewers, list) or not all(isinstance(r, str) and r.strip() for r in reviewers):
        raise ValueError("mutation: reviewers must be a string array")
    families = data.get("families", [])
    if not isinstance(families, list):
        raise ValueError("mutation: policy families must be an array")
    family_ids: set[str] = set()
    for family in families:
        if not isinstance(family, dict):
            raise ValueError("mutation: invalid family")
        family_id = family.get("id")
        if not isinstance(family_id, str) or not family_id.strip() or family_id in family_ids:
            raise ValueError("mutation: duplicate or missing family id")
        family_ids.add(family_id)
        for field in ("subjects", "paths", "selectors", "operators", "required_operators", "mandatory_operators", "targets"):
            if field in family and (not isinstance(family[field], list)
                                    or not all(isinstance(x, str) and x for x in family[field])):
                raise ValueError(f"mutation: family {family_id} {field} must be a string array")
        if "mandatory_operators" in family:
            if "required_operators" in family:
                raise ValueError(f"mutation: family {family_id} cannot mix required_operators and mandatory_operators")
            family["required_operators"] = family.pop("mandatory_operators")
        if "required_operators" in family and "operators" in family:
            raise ValueError(f"mutation: family {family_id} cannot mix required_operators and alternative operators")
        if not any(family.get(k) for k in ("subjects", "paths", "selectors")):
            raise ValueError(f"mutation: family {family_id} needs a subject, path or selector")
        if "expected" in family:
            expected = family.get("expected")
            if not isinstance(expected, dict) or expected.get("outcome") not in ALLOWED_OUTCOMES - {"invalid", "unknown"}:
                raise ValueError(f"mutation: family {family_id} has invalid expected observation")
        if "tests" in family:
            _check_spec(family)
        if "check" in family:
            _check_spec(family)
    cases = data.get("cases")
    if not isinstance(cases, dict):
        raise ValueError("mutation: independently required cases missing")
    normalized_cases: dict[str, Any] = {}
    for key, case in cases.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(case, dict):
            raise ValueError(f"mutation: invalid case {key}")
        normalized = _case_fields(case, key)
        if root is not None:
            project.local(root, normalized["path"])
        normalized_cases[key] = normalized
    if not normalized_cases and not families and not data.get("retirements"):
        raise ValueError("mutation: independently required cases missing")
    exclusions = data.get("exclusions", {})
    if not isinstance(exclusions, dict):
        raise ValueError("mutation: exclusions must be an object")
    normalized_exclusions: dict[str, dict[str, str]] = {}
    for pattern, value in exclusions.items():
        if not isinstance(pattern, str) or not pattern.strip():
            raise ValueError("mutation: exclusions require identities and rationale")
        if isinstance(value, str):
            if not value.strip():
                raise ValueError("mutation: exclusions require rationale")
            normalized_exclusions[pattern] = {"reason": value}
        elif isinstance(value, dict) and isinstance(value.get("reason"), str) and value["reason"].strip():
            normalized_exclusions[pattern] = {"reason": value["reason"]}
        else:
            raise ValueError("mutation: exclusions require identities and rationale")
    for field in ("retirements", "migrations", "transitions", "dispositions"):
        if field in data and not isinstance(data[field], dict):
            raise ValueError(f"mutation: {field} must be an object")
    result: dict[str, Any] = dict(copy.deepcopy(data))
    result["version"] = 2
    result["reviewers"] = list(reviewers)
    result["families"] = list(families)
    result["cases"] = normalized_cases
    result["exclusions"] = normalized_exclusions
    result["retirements"] = dict(data.get("retirements", {}))
    result["migrations"] = dict(data.get("migrations", {}))
    result["transitions"] = dict(data.get("transitions", {}))
    result["dispositions"] = dict(data.get("dispositions", {}))
    result["environment"] = dict(data.get("environment", {})) if isinstance(data.get("environment"), dict) else {}
    result["function_subjects"] = list(data.get("function_subjects", [])) if isinstance(data.get("function_subjects"), list) else []
    result["source_patterns"] = list(data.get("source_patterns", [])) if isinstance(data.get("source_patterns"), list) else []
    return result


def policy(root: Path, *, strict: bool = True) -> dict[str, Any] | None:
    options = project.config(root)[0].get("mutation")
    if options is None:
        return None
    if not isinstance(options, dict) or set(options) != {"policy"} or not isinstance(options.get("policy"), str):
        raise ValueError("mutation: specify a project policy file")
    path = project.local(root, options["policy"])
    if not path.is_file():
        raise ValueError("mutation: policy file is missing")
    data = load_unique(path, "mutation policy")
    try:
        return validate_policy(data, root)
    except ValueError as exc:
        if strict:
            raise
        return None


def inputs(root: Path, *, exclude: str = RECEIPT) -> dict[str, str]:
    result: dict[str, str] = {}
    for file in sorted(root.rglob("*")):
        relative = file.relative_to(root)
        if any(part in IGNORED_PARTS for part in relative.parts):
            continue
        posix = relative.as_posix()
        if posix == exclude:
            continue
        if file.is_symlink():
            raise ValueError(f"mutation: unsupported symlink {relative}")
        if file.is_file():
            result[posix] = sha256(file.read_bytes())
    return result


def selected(data: dict[str, Any], before: dict[str, str], after: dict[str, str]) -> tuple[list[str], list[str]]:
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    cases = data["cases"]
    required: set[str] = set()
    uncovered: list[str] = []
    exclusions = data.get("exclusions", {})
    for path in sorted(changed):
        matches = {key for key, case in cases.items()
                   if any(fnmatch.fnmatchcase(path, pattern) for pattern in case["covers"])}
        if matches:
            required.update(matches)
        elif not any(fnmatch.fnmatchcase(path, pattern) for pattern in exclusions):
            uncovered.append(path)
    return sorted(required), uncovered


def _case_for_mutant(data: Mapping[str, Any], identifier: str) -> dict[str, Any] | None:
    cases = data.get("cases", {})
    case = cases.get(identifier) if isinstance(cases, dict) else None
    return case if isinstance(case, dict) else None


def _family_for(data: Mapping[str, Any], family_id: str) -> dict[str, Any] | None:
    for family in data.get("families", []):
        if isinstance(family, dict) and family.get("id") == family_id:
            return family
    return None


def _selected_family_defaults(family: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(family, dict):
        return {}
    defaults: dict[str, Any] = {}
    for key in ("tests", "source_patterns", "check", "expected", "input",
                "distinguishing_input", "property", "rationale", "authority"):
        if key in family:
            defaults[key] = family[key]
    return defaults


def _generated_obligation_case(
    data: Mapping[str, Any], obligation: Mapping[str, Any]
) -> dict[str, Any]:
    family = _family_for(data, str(obligation.get("family")))
    defaults = _selected_family_defaults(family)
    obligation_operator = obligation.get("operator")
    if not isinstance(obligation_operator, str) and isinstance(family, dict):
        family_operators = family.get("operators")
        if isinstance(family_operators, list) and family_operators and isinstance(family_operators[0], str):
            obligation_operator = family_operators[0]
        else:
            obligation_operator = obligation.get("family")
    if not isinstance(obligation_operator, str):
        obligation_operator = str(obligation.get("family") or "generated")
    case = {
        "subject": obligation.get("subject"),
        "kind": obligation.get("kind", family.get("kind", "implementation") if isinstance(family, dict) else "implementation"),
        "target": obligation.get("target", family.get("target", "python") if isinstance(family, dict) else "python"),
        "family": obligation.get("family"),
        "operator": obligation_operator,
        "path": obligation.get("path"),
        "covers": ["*"],
        "old": "generated",
        "new": "generated",
        "expected": defaults.get("expected", {"outcome": "killed"}),
        "input": defaults.get("input", {"subject": obligation.get("subject")}),
        "property": defaults.get("property", f"required {obligation.get('family')} obligation"),
        "control": {"outcome": "pass"},
    }
    for key in ("tests", "source_patterns", "check", "rationale", "authority"):
        if key in defaults:
            case[key] = defaults[key]
    case["check_spec"] = _check_spec(case)
    return case


def _changed_python_functions(old: bytes | None, new: bytes | None) -> tuple[list[str], bool]:
    import ast
    empty_module = incremental.canonical(
        python_facts.canonical_ast(ast.Module(body=[], type_ignores=[]))
    )

    def functions(raw: bytes | None) -> tuple[dict[str, str], str]:
        if raw is None:
            return {}, empty_module
        try:
            tree = ast.parse(raw.decode("utf-8-sig"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            return {}, sha256(raw)
        result: dict[str, str] = {}
        stack: list[tuple[Sequence[ast.stmt], str]] = [(tree.body, "")]
        while stack:
            body, prefix = stack.pop()
            for node in body:
                if isinstance(node, ast.ClassDef):
                    qualname = f"{prefix}.{node.name}" if prefix else node.name
                    stack.append((node.body, qualname))
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qualname = f"{prefix}.{node.name}" if prefix else node.name
                    result[qualname] = incremental.canonical(python_facts.canonical_ast(node))
                    stack.append((node.body, qualname))
        module_body = [node for node in tree.body
                       if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
        return result, incremental.canonical(
            python_facts.canonical_ast(ast.Module(body=module_body, type_ignores=[]))
        )
    before, before_module = functions(old)
    after, after_module = functions(new)
    changed = sorted(name for name, value in after.items() if before.get(name) != value)
    changed.extend(sorted(name for name in before if name not in after))
    return changed, before_module != after_module


def _matches_function_subjects(path: str, function_paths: Sequence[str] | set[str]) -> bool:
    if path.startswith("implementations/python/"):
        return True
    return any(
        isinstance(pattern, str) and (path == pattern or fnmatch.fnmatchcase(path, pattern))
        for pattern in function_paths
    )


def _module_subject(path: str) -> str:
    if path.startswith("implementations/python/"):
        stem = path[len("implementations/python/"):-3]
    else:
        stem = path[:-3]
    return stem.replace("/", ".")


def _markdown_sections(raw: bytes | None) -> dict[str, str]:
    if raw is None:
        return {}
    text = raw.decode("utf8", errors="replace")
    matches = list(re.finditer(r"^#{1,4}\s+((?:FR|FM|AC|ADR|BR|NFR|INV)-\d+)\b.*$", text, re.M))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        sections[match.group(1)] = text[match.start():end]
    return sections


def _markdown_subjects(old: bytes | None, new: bytes | None, path: str) -> list[str]:
    before, after = _markdown_sections(old), _markdown_sections(new)
    changed = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
    return sorted(changed) or [path]


def changed_subjects(
    base: Path | None,
    root: Path,
    data: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    before = inputs(base) if base is not None else {}
    after = inputs(root)
    changed = sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
    function_paths = set((data or {}).get("function_subjects", []))
    subjects: list[dict[str, Any]] = []
    exclusions = (data or {}).get("exclusions", {})
    for path in changed:
        if path.startswith((".build/", "__pycache__/")):
            continue
        if isinstance(exclusions, dict) and any(fnmatch.fnmatchcase(path, pattern) for pattern in exclusions):
            continue
        old = (project.local(base, path).read_bytes()
               if base is not None and project.local(base, path).is_file() else None)
        new = project.local(root, path).read_bytes() if project.local(root, path).is_file() else None
        if path.endswith(".md") and path.startswith(("specifications/", "tests/abstract/")):
            mapped_md: list[str] = []
            for family in (data or {}).get("families", []):
                if not isinstance(family, dict):
                    continue
                paths = family.get("paths", [])
                family_subjects = family.get("subjects", [])
                if (isinstance(paths, list) and any(isinstance(p, str) and fnmatch.fnmatchcase(path, p) for p in paths)
                        and isinstance(family_subjects, list) and family_subjects
                        and all(isinstance(s, str) and s for s in family_subjects)):
                    mapped_md.extend(str(s) for s in family_subjects)
            if mapped_md:
                for identifier in sorted(set(mapped_md)):
                    subjects.append({"id": identifier, "path": path, "kind": "requirement"})
            else:
                for identifier in _markdown_subjects(old, new, path):
                    subjects.append({"id": identifier, "path": path, "kind": "requirement"})
        elif path.endswith(".py") and _matches_function_subjects(path, function_paths):
            explicit_function_path = any(
                isinstance(pattern, str) and (path == pattern or fnmatch.fnmatchcase(path, pattern))
                for pattern in function_paths
            )
            if old is None and not explicit_function_path:
                subjects.append({"id": path, "path": path, "kind": "file"})
            else:
                module = _module_subject(path)
                names, module_changed = _changed_python_functions(old, new)
                for name in names:
                    subjects.append({"id": f"{module}.{name}", "path": path, "kind": "function"})
                if module_changed or not names:
                    subjects.append({"id": path, "path": path, "kind": "file"})
        else:
            mapped: list[str] = []
            for family in (data or {}).get("families", []):
                if not isinstance(family, dict):
                    continue
                paths = family.get("paths", [])
                family_subjects = family.get("subjects", [])
                if (isinstance(paths, list) and any(isinstance(p, str) and fnmatch.fnmatchcase(path, p) for p in paths)
                        and isinstance(family_subjects, list) and family_subjects
                        and all(isinstance(s, str) and s for s in family_subjects)):
                    mapped.extend(str(s) for s in family_subjects)
            if mapped:
                for identifier in sorted(set(mapped)):
                    subjects.append({"id": identifier, "path": path, "kind": "file"})
            else:
                subjects.append({"id": path, "path": path, "kind": "file"})
    return subjects


def _derive_faults(
    base: Path | None, root: Path, data: Mapping[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    subjects = changed_subjects(base, root, data)
    faults = _expand_faults(data, ec.derive_required_faults(subjects, data))
    return faults, subjects


def _transition_digest(meaning: object, realization: object) -> str:
    return digest({"meaning": meaning, "realization": realization})


def _equivalence_digest(case: Mapping[str, Any]) -> str:
    return digest({"meaning": meaning_digest(case), "rationale": case.get("rationale", "")})


def policy_payload(data: Mapping[str, Any]) -> dict[str, Any]:
    payload = copy.deepcopy(dict(data))
    payload.pop("approvals", None)
    return payload


def policy_payload_digest(data: Mapping[str, Any]) -> str:
    return digest(policy_payload(data))


def load_approvals(root: Path | None = None, path: str | Path | None = None) -> list[dict[str, Any]]:
    value = path if path is not None else os.environ.get(APPROVALS_ENV)
    if not value:
        return []
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    candidate = candidate.resolve()
    roots: list[Path] = []
    if root is not None:
        roots.append(root.resolve())
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=Path.cwd(),
                             capture_output=True, text=True, check=False)
        if top.returncode == 0 and top.stdout.strip():
            roots.append(Path(top.stdout.strip()).resolve())
    except OSError:
        pass
    for candidate_root in roots:
        try:
            candidate.relative_to(candidate_root)
        except ValueError:
            continue
        raise ValueError("mutation: approval material must be outside the candidate tree")
    data = load_unique(candidate, "mutation approvals")
    if not isinstance(data, dict) or type(data.get("version")) is not int or data.get("version") != 1:
        raise ValueError("mutation: approvals must use version 1")
    transitions = data.get("transitions")
    if not isinstance(transitions, list) or not all(isinstance(item, dict) for item in transitions):
        raise ValueError("mutation: approvals transitions must be an array of objects")
    return [dict(item) for item in transitions]


def _approval_error(
    records: Sequence[Mapping[str, Any]],
    kind: str,
    key: str,
    old_digest: str,
    new_digest: str,
    *,
    base_digest: str,
    reviewed_digest: str,
    scope: Mapping[str, Any],
    label: str,
) -> str | None:
    matching = [record for record in records
                if isinstance(record, dict) and record.get("decision") == "approved"
                and record.get("kind") == kind and record.get("key") == key]
    if not matching:
        return f"mutation: {label} lacks independently reviewed pinned approval"
    for record in matching:
        if record.get("old_digest") != old_digest or record.get("new_digest") != new_digest:
            continue
        if record.get("base_inputs_digest") != base_digest or record.get("reviewed_inputs_digest") != reviewed_digest:
            continue
        if record.get("scope") != dict(scope):
            continue
        rationale = record.get("rationale")
        reviewer = record.get("reviewer")
        if not isinstance(rationale, str) or not rationale.strip():
            continue
        if not isinstance(reviewer, str) or not reviewer.strip():
            continue
        return None
    return f"mutation: {label} approval is stale, wrongly scoped or has wrong digests"


def enrich_obligations(data: Mapping[str, Any], faults: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for obligation in faults:
        entry = dict(obligation)
        family = _family_for(data, str(obligation.get("family")))
        if isinstance(family, dict):
            for key in ("generator", "expected", "tests", "check", "input",
                        "distinguishing_input", "property", "source_patterns",
                        "rationale", "kind", "target"):
                if key in family:
                    entry[key] = family[key]
        enriched.append(entry)
    return enriched


def _expand_faults(data: Mapping[str, Any], faults: Mapping[str, Any]) -> dict[str, Any]:
    required: list[dict[str, Any]] = []
    for entry in faults.get("required", []):
        if not isinstance(entry, dict):
            continue
        family = _family_for(data, str(entry.get("family"))) or {}
        if isinstance(family.get("targets"), list) and family.get("targets"):
            targets: list[Any] = list(family.get("targets") or [])
        elif isinstance(family.get("target"), str):
            targets = [family.get("target")]
        else:
            targets = [None]
        required_operators = family.get("required_operators")
        allowed_operators = family.get("operators", entry.get("operators", []))
        kind = family.get("kind") if isinstance(family.get("kind"), str) else None
        for target in targets:
            base = dict(entry)
            if isinstance(target, str):
                base["target"] = target
            else:
                base.pop("target", None)
            if isinstance(kind, str):
                base["kind"] = kind
            else:
                base.pop("kind", None)
            if isinstance(required_operators, list) and required_operators:
                for operator in required_operators:
                    expanded = dict(base)
                    expanded["operator"] = str(operator)
                    expanded["operators"] = [str(operator)]
                    expanded["mandatory_operator"] = True
                    required.append(expanded)
            else:
                expanded = dict(base)
                expanded.pop("operator", None)
                expanded["operators"] = list(allowed_operators) if isinstance(allowed_operators, list) else []
                expanded["mandatory_operator"] = False
                required.append(expanded)
    result = dict(faults)
    result["required"] = required
    return result


def _obligation_key(obligation: Mapping[str, Any]) -> tuple[str, str, str, str, str]:
    operator = obligation.get("operator")
    return (
        str(obligation.get("family", "")),
        str(obligation.get("subject", "")),
        str(operator) if isinstance(operator, str) else "",
        str(obligation.get("target", "")),
        str(obligation.get("kind", "")),
    )


def _obligation_matches_case(obligation: Mapping[str, Any], case: Mapping[str, Any]) -> bool:
    if obligation.get("family") != case.get("family") or obligation.get("subject") != case.get("subject"):
        return False
    operator = obligation.get("operator")
    if isinstance(operator, str) and case.get("operator") != operator:
        return False
    operators = obligation.get("operators")
    if not isinstance(operator, str) and isinstance(operators, list) and operators and case.get("operator") not in operators:
        return False
    for field in ("target", "kind"):
        expected = obligation.get(field)
        if isinstance(expected, str) and case.get(field) != expected:
            return False
    return True


def _result_matches_obligation(result: Mapping[str, Any], obligation: Mapping[str, Any]) -> bool:
    if result.get("family") != obligation.get("family") or result.get("subject") != obligation.get("subject"):
        return False
    operator = obligation.get("operator")
    if isinstance(operator, str) and result.get("operator") != operator:
        return False
    operators = obligation.get("operators")
    if not isinstance(operator, str) and isinstance(operators, list) and operators and result.get("operator") not in operators:
        return False
    for field in ("target", "kind"):
        expected = obligation.get(field)
        if isinstance(expected, str) and result.get(field) != expected:
            return False
    return True


def _operator_allowed(obligation: Mapping[str, Any], operator: object) -> bool:
    expected = obligation.get("operator")
    if isinstance(expected, str):
        return operator == expected
    allowed = obligation.get("operators")
    if isinstance(allowed, list) and allowed:
        return operator in allowed
    return True


def _campaign_obligations(
    data: Mapping[str, Any],
    faults: Sequence[Mapping[str, Any]],
    selected_cases: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    obligations = enrich_obligations(data, faults)
    for key in sorted(selected_cases):
        case = selected_cases[key]
        if any(_obligation_matches_case(o, case) for o in obligations):
            continue
        obligations.append({
            "family": case.get("family"), "subject": case.get("subject"),
            "operator": case.get("operator"), "target": case.get("target"),
            "kind": case.get("kind"), "path": case.get("path"),
            "operators": [case.get("operator")], "required": True,
            "reason": "selected reviewed case",
        })
    return obligations


def compare_policies(
    old: Mapping[str, Any] | None,
    new: Mapping[str, Any],
    *,
    approvals: Sequence[Mapping[str, Any]] | None = None,
    base_inputs: Mapping[str, str] | None = None,
    after_inputs: Mapping[str, str] | None = None,
    root: Path | None = None,
) -> list[str]:
    errors: list[str] = []
    records: Sequence[Mapping[str, Any]]
    if approvals is not None:
        records = approvals
    else:
        try:
            records = load_approvals(root)
        except (ValueError, OSError) as exc:
            return [str(exc)]
    base_digest = digest(base_inputs) if base_inputs is not None else (
        policy_payload_digest(old) if old is not None else digest({})
    )
    reviewed_digest = digest(after_inputs) if after_inputs is not None else policy_payload_digest(new)

    def approve(kind: str, key: str, old_digest: str, new_digest: str, scope: Mapping[str, Any], label: str) -> None:
        message = _approval_error(
            records, kind, key, old_digest, new_digest,
            base_digest=base_digest, reviewed_digest=reviewed_digest, scope=scope, label=label,
        )
        if message:
            errors.append(message)

    new_cases = new.get("cases", {}) if isinstance(new.get("cases"), dict) else {}
    if old is None:
        for key, value in sorted((new.get("exclusions", {}) or {}).items()):
            approve("exemption", str(key), digest(None), digest(value), {"exclusion": str(key)}, f"bootstrap exemption {key}")
        for key, value in sorted((new.get("dispositions", {}) or {}).items()):
            approve("disposition", str(key), digest(None), digest(value), {"disposition": str(key)}, f"bootstrap disposition {key}")
        for key, case in sorted(new_cases.items()):
            if isinstance(case, dict) and case.get("expected", {}).get("outcome") == "equivalent":
                approve("equivalence", str(key), digest(None), _equivalence_digest(case), {"case": str(key)}, f"bootstrap equivalence {key}")
        for key in sorted((new.get("retirements", {}) or {})):
            approve("retirement", str(key), digest(None), digest((new.get("retirements") or {}).get(key)), {"case": str(key)}, f"bootstrap retirement {key}")
        for key in sorted((new.get("migrations", {}) or {})):
            approve("migration", str(key), digest(None), digest((new.get("migrations") or {}).get(key)), {"case": str(key)}, f"bootstrap migration {key}")
        return errors

    old_cases = old.get("cases", {}) if isinstance(old.get("cases"), dict) else {}
    migrations = new.get("migrations", {}) if isinstance(new.get("migrations"), dict) else {}
    retirements = new.get("retirements", {}) if isinstance(new.get("retirements"), dict) else {}

    if old.get("mutator") != new.get("mutator"):
        approve("plugin", "mutator", digest(old.get("mutator")), digest(new.get("mutator")),
                {"policy": "mutator"}, "plugin replacement")
    if old.get("reviewers") != new.get("reviewers"):
        approve("reviewer", "reviewers", digest(old.get("reviewers")), digest(new.get("reviewers")),
                {"policy": "reviewers"}, "reviewer change")
    ignored_top = {"cases", "families", "exclusions", "dispositions", "retirements", "migrations",
                   "transitions", "approvals", "reviewers", "mutator"}
    for field in sorted((set(old) | set(new)) - ignored_top):
        if old.get(field) != new.get(field):
            approve("policy", field, digest(old.get(field)), digest(new.get(field)),
                    {"policy": field}, f"policy field {field}")

    for key in sorted(set(old_cases) - set(new_cases)):
        old_case = old_cases[key]
        old_meaning = meaning_digest(old_case) if isinstance(old_case, dict) else None
        old_real = realization_digest(old_case) if isinstance(old_case, dict) else None
        approve("retirement", key, _transition_digest(old_meaning, old_real), digest(None),
                {"case": key}, f"retirement of case {key}")
        entry = retirements.get(key)
        if not isinstance(entry, dict) or entry.get("old_meaning") != old_meaning or entry.get("old_realization") != old_real:
            errors.append(f"mutation: retirement of case {key} has wrong old digests")
        elif entry.get("new_meaning") not in (None, "") or entry.get("new_realization") not in (None, ""):
            errors.append(f"mutation: retirement of case {key} must not bind a replacement digest")
        elif not isinstance(entry.get("rationale"), str) or not entry["rationale"].strip():
            errors.append(f"mutation: retirement of case {key} lacks reviewed rationale")

    for key in sorted(set(old_cases) & set(new_cases)):
        old_case, new_case = old_cases[key], new_cases[key]
        if not isinstance(old_case, dict) or not isinstance(new_case, dict):
            continue
        old_meaning, new_meaning = meaning_digest(old_case), meaning_digest(new_case)
        old_real, new_real = realization_digest(old_case), realization_digest(new_case)
        old_transition = _transition_digest(old_meaning, old_real)
        new_transition = _transition_digest(new_meaning, new_real)
        if old_meaning != new_meaning:
            approve("meaning-change", key, old_transition, new_transition, {"case": key}, f"meaning change of case {key}")
            entry = migrations.get(key)
            if not isinstance(entry, dict) or entry.get("kind") != "meaning-change":
                errors.append(f"mutation: meaning change of case {key} must be a reviewed meaning-change migration")
            else:
                expected = {
                    "old_meaning": old_meaning, "new_meaning": new_meaning,
                    "old_realization": old_real, "new_realization": new_real,
                }
                for field, value in expected.items():
                    if entry.get(field) != value:
                        errors.append(f"mutation: meaning change of case {key} has wrong {field}")
        elif old_real != new_real:
            approve("relocation", key, old_transition, new_transition, {"case": key}, f"relocation of case {key}")
            entry = migrations.get(key)
            if not isinstance(entry, dict) or entry.get("kind") != "relocation":
                errors.append(f"mutation: relocation of case {key} must preserve meaning and history")
            else:
                if entry.get("old_meaning") not in (None, old_meaning) or entry.get("new_meaning") not in (None, new_meaning):
                    errors.append(f"mutation: relocation of case {key} must preserve meaning digests")
                if entry.get("old_realization") != old_real or entry.get("new_realization") != new_real:
                    errors.append(f"mutation: relocation of case {key} has wrong realization digests")

    for key in sorted(set(new_cases) - set(old_cases)):
        new_case = new_cases[key]
        if isinstance(new_case, dict) and new_case.get("expected", {}).get("outcome") == "equivalent":
            approve("equivalence", key, digest(None), _equivalence_digest(new_case),
                    {"case": key}, f"equivalence of new case {key}")
    for key in sorted(set(old_cases) & set(new_cases)):
        old_case, new_case = old_cases[key], new_cases[key]
        if not isinstance(old_case, dict) or not isinstance(new_case, dict):
            continue
        if new_case.get("expected", {}).get("outcome") == "equivalent" or old_case.get("expected", {}).get("outcome") == "equivalent":
            old_digest = _equivalence_digest(old_case) if old_case.get("expected", {}).get("outcome") == "equivalent" else digest(None)
            new_digest = _equivalence_digest(new_case) if new_case.get("expected", {}).get("outcome") == "equivalent" else digest(None)
            if old_digest != new_digest:
                approve("equivalence", key, old_digest, new_digest, {"case": key}, f"equivalence of case {key}")

    for field, kind, label, scope_key in (("exclusions", "exemption", "exemption", "exclusion"),
                                          ("dispositions", "disposition", "disposition", "disposition")):
        old_map = old.get(field, {}) if isinstance(old.get(field), dict) else {}
        new_map = new.get(field, {}) if isinstance(new.get(field), dict) else {}
        for key in sorted(set(old_map) | set(new_map)):
            if old_map.get(key) == new_map.get(key):
                continue
            approve(kind, key, digest(old_map.get(key)) if key in old_map else digest(None),
                    digest(new_map.get(key)) if key in new_map else digest(None),
                    {scope_key: key}, f"{label} {key}")
            if key in new_map and not isinstance(new_map[key], dict):
                errors.append(f"mutation: {label} {key} is malformed")

    old_families = {f.get("id"): f for f in old.get("families", []) if isinstance(f, dict)}
    new_families = {f.get("id"): f for f in new.get("families", []) if isinstance(f, dict)}
    for key in sorted(set(old_families) | set(new_families), key=str):
        old_family, new_family = old_families.get(key), new_families.get(key)
        if old_family == new_family:
            continue
        approve("family", str(key), digest(old_family) if old_family is not None else digest(None),
                digest(new_family) if new_family is not None else digest(None),
                {"family": str(key)}, f"family {key}")
    return errors


def _disposition_key(
    family: object,
    subject: object,
    operator: object = None,
    target: object = None,
    kind: object = None,
) -> str:
    if any(isinstance(v, str) and v for v in (target, kind)):
        parts = [str(family), str(subject), str(operator) if isinstance(operator, str) and operator else "",
                 str(target) if isinstance(target, str) and target else "",
                 str(kind) if isinstance(kind, str) and kind else ""]
        return "|".join(parts)
    suffix = f"|{operator}" if isinstance(operator, str) and operator else ""
    return f"{family}|{subject}{suffix}"


def _valid_dispositions(data: Mapping[str, Any], faults: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[str] = []
    used: list[dict[str, Any]] = []
    dispositions = data.get("dispositions", {}) if isinstance(data.get("dispositions"), dict) else {}
    for obligation in faults:
        key = _disposition_key(obligation.get("family"), obligation.get("subject"),
                               obligation.get("operator"), obligation.get("target"), obligation.get("kind"))
        entry = dispositions.get(key)
        if entry is None:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("reason"), str) or not entry["reason"].strip():
            errors.append(f"mutation: disposition {key} lacks rationale")
            continue
        if not isinstance(entry.get("evidence"), str) or not entry["evidence"].strip():
            errors.append(f"mutation: disposition {key} lacks evidence")
            continue
        used.append({"key": key, "family": obligation.get("family"), "subject": obligation.get("subject"),
                     "reason": entry["reason"], "evidence": entry["evidence"]})
    return used, errors


def invoke(argv: list[str], cwd: Path, request: object, timeout: int) -> tuple[object, str]:
    trial_environment = os.environ.copy()
    for key in list(trial_environment):
        upper = key.upper()
        if key == APPROVALS_ENV or any(word in upper for word in (
            "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "APPROVAL"
        )):
            trial_environment.pop(key, None)
    try:
        result = subprocess.run(argv, cwd=cwd, input=json.dumps(request), text=True,
                                capture_output=True, timeout=timeout, check=False,
                                env=trial_environment)
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except OSError as exc:
        return None, f"runner error: {exc}"
    if result.returncode:
        diagnostic = (result.stderr or "").strip()[-500:]
        return None, f"runner error ({result.returncode}){': ' + diagnostic if diagnostic else ''}"
    try:
        return parse_unique(result.stdout, "mutation response"), ""
    except ValueError as exc:
        return None, f"malformed plugin output: {exc}"


def substitute(tree: Path, case: Mapping[str, Any], mutant: object) -> tuple[str, str]:
    if not isinstance(mutant, dict):
        raise ValueError("invalid mutation descriptor")
    required = {"id", "path", "old", "new", "subject", "family", "operator"}
    if not all(isinstance(mutant.get(k), str) and str(mutant.get(k)) for k in required):
        raise ValueError("invalid mutation descriptor")
    if mutant["path"] != case["path"]:
        raise ValueError("invalid mutation descriptor path")
    old, new = mutant["old"], mutant["new"]
    if not isinstance(old, str) or not isinstance(new, str) or not old or old == new:
        raise ValueError("no-op or invalid mutation")
    if old != case["old"] or new != case["new"]:
        raise ValueError("mutation differs from independently required fault")
    if mutant.get("subject") != case["subject"] or mutant.get("family") != case["family"] or mutant.get("operator") != case["operator"]:
        raise ValueError("mutation differs from expected subject, family or operator")
    path = project.local(tree, str(case["path"]))
    source = path.read_bytes().decode("utf8")
    if source.count(old) != 1:
        raise ValueError("mutation must match exactly once")
    changed = source.replace(old, new, 1)
    if changed.encode("utf8") == source.encode("utf8"):
        raise ValueError("no-op mutation")
    path.write_bytes(changed.encode("utf8"))
    return sha256(source.encode("utf8")), sha256(changed.encode("utf8"))


def _mutant_fingerprint(mutant: Mapping[str, Any], root: Path) -> tuple[str, str, str]:
    path = project.local(root, str(mutant["path"]))
    source = path.read_bytes().decode("utf8")
    old = str(mutant["old"])
    new = str(mutant["new"])
    if source.count(old) != 1:
        raise ValueError("mutation must match exactly once")
    changed = source.replace(old, new, 1)
    return str(mutant["path"]), sha256(source.encode("utf8")), sha256(changed.encode("utf8"))


def _subject_span(root: Path, path: str, subject: str) -> tuple[int, int] | None:
    module = _module_subject(path)
    if not subject.startswith(module + "."):
        return None
    qualname = subject[len(module) + 1:]
    if not qualname or not path.endswith(".py"):
        return None
    import ast
    try:
        raw = project.local(root, path).read_bytes()
        tree = ast.parse(raw.decode("utf-8-sig"))
    except (OSError, ValueError, UnicodeDecodeError, SyntaxError):
        return None
    # AST col_offset / end_col_offset count UTF-8 bytes within each physical line.
    line_offsets = [3 if raw.startswith(b"\xef\xbb\xbf") else 0]
    line_offsets.extend(match.end() for match in re.finditer(rb"\r\n?|\n", raw))

    def span(node: ast.AST) -> tuple[int, int]:
        decorators = getattr(node, "decorator_list", None) or []
        first = decorators[0] if decorators else node
        start_line = getattr(first, "lineno", 1)
        start_col = getattr(first, "col_offset", 0)
        line_start = line_offsets[start_line - 1]
        start_byte = line_start + start_col
        if decorators:
            at_pos = raw.rfind(b"@", line_start, start_byte)
            if at_pos != -1:
                start_byte = at_pos
        end_line = getattr(node, "end_lineno", start_line) or start_line
        end_col = getattr(node, "end_col_offset", start_col)
        if end_col is None:
            end_col = start_col
        return (start_byte, line_offsets[end_line - 1] + end_col)

    def find(body: Sequence[ast.stmt], parts: list[str]) -> tuple[int, int] | None:
        if not parts:
            return None
        for node in body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == parts[0]:
                if len(parts) == 1:
                    return span(node)
                return find(node.body, parts[1:])
        return None
    return find(tree.body, qualname.split("."))


def _substitution_in_subject(root: Path, path: str, subject: str, old: str) -> tuple[bool, str]:
    try:
        raw = project.local(root, path).read_bytes()
        raw.decode("utf8")
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        return False, f"cannot read mutant source: {exc}"
    old_bytes = old.encode("utf8")
    if raw.count(old_bytes) != 1:
        return False, "mutation must match exactly once"
    byte_index = raw.index(old_bytes)
    span = _subject_span(root, path, subject)
    if span is None and path.endswith(".py") and subject.startswith(_module_subject(path) + "."):
        return False, f"required subject {subject} is not defined in {path}"
    if span is not None and not (span[0] <= byte_index and byte_index + len(old_bytes) <= span[1]):
        return False, f"mutation is outside the required subject {subject}"
    if path.endswith(".py") and "." in subject and subject != path and not subject.startswith(_module_subject(path) + "."):
        return False, f"subject {subject} does not belong to path {path}"
    return True, ""


def _realizes_operator(operator: str, old: str, new: str) -> bool:
    if operator != "inclusive-boundary":
        return True
    if (old, new) in ((">=", ">"), ("<=", "<")):
        return True
    if len(old) != len(new) + 1:
        return False
    candidate: tuple[int, str, str] | None = None
    for op, repl in ((">=", ">"), ("<=", "<")):
        start = 0
        while True:
            idx = old.find(op, start)
            if idx == -1:
                break
            prev_ok = idx == 0 or old[idx - 1] not in "><!="
            next_ok = idx + 2 == len(old) or old[idx + 2] not in "><="
            if prev_ok and next_ok and old[:idx] + repl + old[idx + 2:] == new:
                candidate = (idx, op, repl)
                break
            start = idx + 1
        if candidate is not None:
            break
    if candidate is None:
        return False
    idx, op, repl = candidate
    line_start = old.rfind("\n", 0, idx) + 1
    old_line_end = old.find("\n", idx)
    old_line = old[line_start:] if old_line_end == -1 else old[line_start:old_line_end]
    new_line_end = new.find("\n", idx)
    new_line = new[line_start:] if new_line_end == -1 else new[line_start:new_line_end]
    for old_text, new_text in ((old, new), (old_line, new_line)):
        pair: list[tuple[list[tuple[int, str]], str | None]] = []
        for text in (old_text, new_text):
            tokens: list[tuple[int, str]] = []
            err: str | None = None
            try:
                for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                    if tok.type != tokenize.ENDMARKER:
                        tokens.append((tok.type, tok.string))
            except IndentationError:
                err = "indent"
            except tokenize.TokenError as exc:
                message = str(exc.args[0]) if exc.args else ""
                if "string" in message:
                    err = "string"
                elif "multi-line statement" not in message:
                    err = "token"
            pair.append((tokens, err))
        (old_tokens, old_err), (new_tokens, new_err) = pair
        if old_err == "string" or new_err == "string":
            return False
        if old_err is None and new_err is None:
            if len(old_tokens) != len(new_tokens):
                return False
            diffs = [
                (old_tok, new_tok)
                for old_tok, new_tok in zip(old_tokens, new_tokens)
                if old_tok != new_tok
            ]
            return len(diffs) == 1 and diffs[0] == ((tokenize.OP, op), (tokenize.OP, repl))
    return True


def _validate_emitted(
    data: Mapping[str, Any],
    request_cases: Mapping[str, Any],
    obligations: Sequence[Mapping[str, Any]],
    emitted: object,
    root: Path,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    errors: list[str] = []
    mutants: dict[str, dict[str, Any]] = {}
    if not isinstance(emitted, dict):
        return {}, ["invalid mutator response"]
    version = emitted.get("version")
    if version not in (1, 2):
        errors.append("unsupported mutator response version")
    raw = emitted.get("mutants")
    if not isinstance(raw, list):
        return {}, errors + ["invalid mutator response"]
    fingerprints: set[tuple[str, str, str]] = set()
    obligation_pairs = {(o.get("family"), o.get("subject")) for o in obligations}
    for item in raw:
        if not isinstance(item, dict):
            errors.append("invalid mutant descriptor")
            continue
        identifier = item.get("id")
        if not isinstance(identifier, str) or not identifier or identifier in mutants:
            errors.append("unknown or duplicate mutant ID")
            continue
        case = _case_for_mutant(data, identifier)
        if case is not None:
            expected_fields = {
                "path": case["path"], "old": case["old"], "new": case["new"],
                "subject": case["subject"], "family": case["family"],
                "operator": case["operator"],
            }
            for field, value in expected_fields.items():
                if item.get(field) != value:
                    errors.append(f"mutant {identifier} has wrong {field}")
            if identifier not in request_cases:
                errors.append(f"unexpected mutant {identifier}")
            ok, reason = _substitution_in_subject(root, str(item["path"]), str(item["subject"]), str(item["old"]))
            if not ok:
                errors.append(f"mutant {identifier}: {reason}")
                continue
            mutant = {"id": identifier, **{k: item.get(k) for k in expected_fields}}
            try:
                fingerprint = _mutant_fingerprint(mutant, root)
            except (OSError, ValueError, UnicodeDecodeError) as exc:
                errors.append(f"mutant {identifier}: {exc}")
                continue
            if fingerprint in fingerprints:
                errors.append(f"duplicate mutation for {identifier}")
                continue
            fingerprints.add(fingerprint)
            mutants[identifier] = mutant
        else:
            family = item.get("family")
            subject = item.get("subject")
            operator = item.get("operator")
            matching = [o for o in obligations
                        if o.get("family") == family and o.get("subject") == subject
                        and _operator_allowed(o, operator)
                        and all(not isinstance(o.get(field), str) or item.get(field) in (None, o.get(field))
                                for field in ("target", "kind"))]
            if not matching:
                errors.append(f"unexpected mutant {identifier} for wrong subject, family or operator")
                continue
            obligation = matching[0]
            for field in ("path", "old", "new", "subject", "family", "operator"):
                if not isinstance(item.get(field), str) or not item[field]:
                    errors.append(f"mutant {identifier} missing {field}")
            if any(not isinstance(item.get(field), str) or not item[field]
                   for field in ("path", "old", "new", "subject", "family", "operator")):
                continue
            expected_path = obligation.get("path")
            if isinstance(expected_path, str) and item.get("path") != expected_path:
                errors.append(f"mutant {identifier} path does not match the required subject")
                continue
            wrong_field = next((field for field in ("target", "kind")
                                if isinstance(obligation.get(field), str)
                                and item.get(field) not in (None, obligation.get(field))), None)
            if wrong_field is not None:
                errors.append(f"mutant {identifier} {wrong_field} does not match the required obligation")
                continue
            ok, reason = _substitution_in_subject(root, str(item["path"]), str(subject), str(item["old"]))
            if not ok:
                errors.append(f"mutant {identifier}: {reason}")
                continue
            if operator == "inclusive-boundary" and not _realizes_operator(operator, str(item["old"]), str(item["new"])):
                errors.append(f"mutant {identifier} does not realize the inclusive-boundary operator")
                continue
            mutant = {k: item.get(k) for k in ("id", "path", "old", "new", "subject", "family", "operator")}
            if isinstance(obligation.get("target"), str):
                mutant["target"] = obligation.get("target")
            if isinstance(obligation.get("kind"), str):
                mutant["kind"] = obligation.get("kind")
            try:
                project.local(root, str(mutant["path"]))
                fingerprint = _mutant_fingerprint(mutant, root)
            except (OSError, ValueError, UnicodeDecodeError) as exc:
                errors.append(f"mutant {identifier}: {exc}")
                continue
            if fingerprint in fingerprints:
                errors.append(f"duplicate mutation for {identifier}")
                continue
            fingerprints.add(fingerprint)
            mutants[identifier] = mutant
    for identifier in request_cases:
        if identifier not in mutants:
            errors.append(f"required mutant omitted: {identifier}")
    return mutants, errors


def _expected_witness_matches(expected: Mapping[str, Any], observation: Mapping[str, Any]) -> tuple[bool, str]:
    witness = observation.get("witness")
    if not isinstance(witness, dict):
        if "witness" in expected and witness != expected.get("witness"):
            return False, "witness differs from expected observation"
        return True, ""
    expected_witness = expected.get("witness")
    if isinstance(expected_witness, str):
        if witness.get("test") != expected_witness and witness.get("label") != expected_witness:
            return False, "witness test differs from expected observation"
    elif isinstance(expected_witness, dict):
        for key in ("test", "property", "input", "observed"):
            if key in expected_witness and witness.get(key) != expected_witness[key]:
                return False, f"witness {key} differs from expected observation"
        failure = witness.get("failure")
        if isinstance(failure, dict):
            if "type" in expected_witness and failure.get("type") != expected_witness["type"]:
                return False, "witness failure type differs from expected observation"
            if "line" in expected_witness:
                location = failure.get("location")
                line = location.get("line") if isinstance(location, dict) else failure.get("line")
                if line != expected_witness["line"]:
                    return False, "witness failure line differs from expected observation"
            if "message_contains" in expected_witness and str(expected_witness["message_contains"]) not in str(failure.get("message", "")):
                return False, "witness failure message differs from expected observation"
    if "property" in expected and observation.get("property") != expected["property"]:
        return False, "observed property differs from expected observation"
    if "input" in expected and observation.get("input") != expected["input"]:
        return False, "observed input differs from expected observation"
    return True, ""


def _execution_receipt_info(
    root: Path,
    receipt: Mapping[str, Any] | None,
    frozen_discovery: Sequence[str],
    *,
    path: str | None = None,
    file_sha256: str | None = None,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "path": path,
        "identity": None,
        "file_sha256": file_sha256,
        "status": "missing",
        "reasons": [],
        "scope": None,
        "discovery_count": 0,
    }
    if receipt is None:
        info["reasons"] = ["no execution receipt supplied"]
        return info
    info["identity"] = digest(receipt)
    validation = ec.validate_receipt(receipt, root)
    if not validation["valid"]:
        info["status"] = "invalid"
        info["reasons"] = list(validation.get("errors", []))[:5]
        return info
    if validation["stale"]:
        info["status"] = "stale"
        info["reasons"] = ["receipt source or test digest does not match the pristine candidate"]
        return info
    if receipt.get("target") != "python":
        info["status"] = "unsupported-target"
        info["reasons"] = [f"receipt target is {receipt.get('target')!r}, not 'python'"]
        return info
    run = receipt.get("run", {}) if isinstance(receipt.get("run"), dict) else {}
    universe = receipt.get("universe", {}) if isinstance(receipt.get("universe"), dict) else {}
    source = receipt.get("source", {}) if isinstance(receipt.get("source"), dict) else {}
    tool = receipt.get("tool", {}) if isinstance(receipt.get("tool"), dict) else {}
    configuration = tool.get("configuration", {}) if isinstance(tool.get("configuration"), dict) else {}
    info["scope"] = run.get("scope")
    discovery = run.get("discovery", {}) if isinstance(run.get("discovery"), dict) else {}
    discovered = discovery.get("discovered", [])
    info["discovery_count"] = len(discovered) if isinstance(discovered, list) else 0
    if universe.get("status") != "complete":
        info["status"] = "partial"
        info["reasons"] = [f"measured universe is {universe.get('status')!r}"]
        return info
    if run.get("scope") != "full-suite":
        info["status"] = "focused"
        info["reasons"] = ["focused execution receipt cannot exclude unrelated tests"]
        return info
    if run.get("complete") is not True:
        info["status"] = "incomplete"
        info["reasons"] = ["execution receipt run is incomplete"]
        return info
    if (discovery.get("complete") is not True or not isinstance(discovered, list)
            or sorted(str(item) for item in discovered) != sorted(frozen_discovery)):
        info["status"] = "changed-discovery"
        info["reasons"] = ["current complete discovery differs from the receipt discovery inventory"]
        return info
    # Validate the receipt against the pristine source, configuration and full discovery.
    if __package__:
        from . import python_coverage as coverage_module
    else:
        import python_coverage as coverage_module
    configured = coverage_module._configured_discovery(root, coverage_module._load_config(root))
    if discovery.get("configured") != configured:
        info["status"] = "changed-configuration"
        info["reasons"] = ["receipt discovery configuration differs from the project configuration"]
        return info
    used = discovery.get("used", {}) if isinstance(discovery.get("used"), dict) else {}
    if used.get("tests_dir") != configured.get("tests_dir") or used.get("pattern") != configured.get("pattern"):
        info["status"] = "focused"
        info["reasons"] = ["receipt discovery settings differ from complete project discovery"]
        return info
    if configuration.get("test_dir") != used.get("tests_dir"):
        info["status"] = "changed-configuration"
        info["reasons"] = ["receipt tool test directory differs from discovery"]
        return info
    if configuration.get("pattern") is not None and configuration.get("pattern") != used.get("pattern"):
        info["status"] = "changed-configuration"
        info["reasons"] = ["receipt tool pattern differs from discovery"]
        return info
    patterns = configuration.get("source")
    if not isinstance(patterns, list) or not patterns or not all(isinstance(p, str) and p for p in patterns):
        info["status"] = "changed-configuration"
        info["reasons"] = ["receipt tool source configuration is missing or malformed"]
        return info
    try:
        expected_files, _excluded, diagnostics = coverage_module._source_files(root, patterns)
    except (OSError, ValueError) as exc:
        info["status"] = "changed-configuration"
        info["reasons"] = [f"receipt source configuration cannot be evaluated: {exc}"]
        return info
    if diagnostics or set(source.get("files", {})) != set(expected_files):
        info["status"] = "changed-configuration"
        info["reasons"] = ["receipt measured source files differ from the declared configuration"]
        return info
    if source.get("digest") != ec.source_digest(source.get("files", {})):
        info["status"] = "changed-configuration"
        info["reasons"] = ["receipt source digest does not match its measured files"]
        return info
    universe_files = universe.get("files", {}) if isinstance(universe.get("files"), dict) else {}
    if set(universe_files) != set(source.get("files", {})):
        info["status"] = "changed-configuration"
        info["reasons"] = ["receipt universe files differ from measured source files"]
        return info
    run_tests = run.get("tests", [])
    observations = receipt.get("observations", {}) if isinstance(receipt.get("observations"), dict) else {}
    observed_tests = observations.get("tests", {}) if isinstance(observations.get("tests"), dict) else {}
    for label, values in (("run.tests", run_tests), ("observations.tests", list(observed_tests)),
                          ("run.selected", run.get("selected")), ("run.started", run.get("started")),
                          ("run.completed", run.get("completed"))):
        if (not isinstance(values, list) or len(values) != len(set(str(v) for v in values))
                or sorted(str(v) for v in values) != sorted(frozen_discovery)):
            info["status"] = "incomplete"
            info["reasons"] = [f"{label} does not cover the complete discovery inventory"]
            return info
    generic = "subprocesses and dynamically loaded code outside the traced interpreter are not measured"
    unmeasured = run.get("unmeasured", [])
    extra_unmeasured = [str(item) for item in unmeasured if isinstance(item, str) and item != generic] if isinstance(unmeasured, list) else []
    if extra_unmeasured:
        info["status"] = "unmeasured"
        info["reasons"] = extra_unmeasured[:3]
        return info
    info["status"] = "fresh-complete"
    return info


def _selection_plan(
    root: Path,
    case: Mapping[str, Any],
    mutant: Mapping[str, Any],
    full_tests: bool,
    frozen_discovery: Sequence[str],
    receipt: Mapping[str, Any] | None,
    receipt_info: Mapping[str, Any],
    *,
    allow_discovery: bool = True,
) -> dict[str, Any]:
    required_tests = [str(t) for t in case.get("tests", [])]
    prioritized: list[str] = []
    fallback_reason: str | None = None
    unresolved = False
    if full_tests:
        mode = "full-tests"
        tests = list(frozen_discovery)
        fallback_reason = "full test replay requested"
    elif receipt_info.get("status") == "fresh-complete" and receipt is not None:
        plan = ec.prioritize_tests(receipt, mutant, root=root, allow_discovery=allow_discovery)
        prioritized = [str(t) for t in plan.get("tests", [])]
        if plan.get("widen") or not prioritized:
            mode = "witness-fallback" if required_tests else "widen-full"
            tests = list(required_tests or frozen_discovery)
            reasons = [str(item) for item in plan.get("widen_reasons", [])
                       if item != "fresh discovery required in explicit trusted execution"]
            fallback_reason = "; ".join(reasons) or "prioritization did not establish a relevant selected test"
            unresolved = True
        else:
            mode = "optimized"
            # A matching independent witness establishes a kill. Sample one
            # extra attributed test, then replay all tests on apparent survival.
            additional = sorted(set(prioritized) - set(required_tests))
            tests = sorted(set(required_tests) | set(additional[:1])) if required_tests else prioritized
    else:
        status = str(receipt_info.get("status", "missing"))
        reason_text = "; ".join(str(item) for item in receipt_info.get("reasons", []))
        detail = f"{status}: {reason_text}" if reason_text else status
        if required_tests:
            mode = "witness-fallback"
            tests = list(required_tests)
            fallback_reason = f"{detail}; required witness tests executed and coverage selection remains unresolved"
            unresolved = True
        else:
            mode = "widen-full"
            tests = list(frozen_discovery)
            fallback_reason = f"{detail}; widened to complete discovery"
            unresolved = True
    return {
        "mode": mode, "required_tests": required_tests,
        "prioritized_tests": prioritized, "fallback_reason": fallback_reason,
        "unresolved": unresolved, "selected_tests": tests,
    }


def _python_case_result(
    root: Path,
    case: Mapping[str, Any],
    mutant: Mapping[str, Any],
    *,
    full: bool,
    full_tests: bool,
    frozen_discovery: list[str],
    receipt: Mapping[str, Any] | None,
    receipt_info: Mapping[str, Any],
) -> dict[str, Any]:
    plan = _selection_plan(root, case, mutant, full_tests, frozen_discovery, receipt, receipt_info)
    mode = plan["mode"]
    required_tests = plan["required_tests"]
    prioritized = plan["prioritized_tests"]
    fallback_reason = plan["fallback_reason"]
    unresolved = plan["unresolved"]
    tests = plan["selected_tests"]
    patterns = case.get("source_patterns") or []
    if not patterns and isinstance(case.get("check_spec"), dict):
        patterns = list(case["check_spec"].get("source_patterns", []))
    missing_selection = sorted(set(tests) - set(frozen_discovery))
    selection: dict[str, Any] = {
        "mode": mode,
        "required_tests": required_tests,
        "prioritized_tests": prioritized,
        "fallback_reason": fallback_reason,
        "replay_reason": fallback_reason,
        "unresolved": unresolved,
        "receipt_identity": receipt_info.get("identity"),
        "receipt_status": receipt_info.get("status"),
        "selected_tests": list(tests),
        "executed_tests": [],
        "launches": 0,
        "seconds": 0.0,
    }
    if missing_selection:
        selection["replay_reason"] = f"selected test absent from discovery: {', '.join(missing_selection)}"
        return {
            "id": mutant["id"], "subject": mutant["subject"], "family": mutant["family"],
            "path": mutant["path"], "outcome": "unknown", "valid": True, "matched": False,
            "reason": f"selected test is absent from complete discovery: {', '.join(missing_selection)}",
            "witness": None, "control": None, "mutant": None, "selection": selection,
            "descriptor": {"id": mutant["id"], "path": mutant["path"], "old": mutant["old"],
                           "new": mutant["new"], "subject": mutant["subject"],
                           "family": mutant["family"], "operator": mutant["operator"]},
        }
    case_start = time.monotonic()
    launches = 2
    result = ec.run_mutant(
        root, mutant, tests=tests,
        source_patterns=list(patterns) if patterns else None,
    )
    discovery = {"scope": "full" if set(tests) == set(frozen_discovery) else "selected",
                 "complete": bool(frozen_discovery), "inventory": list(frozen_discovery)}
    confirmation_info: dict[str, Any] | None = None
    if result.get("outcome") in ("survived", "uncovered"):
        if set(tests) == set(frozen_discovery):
            confirmation_result = result
            confirmation_info = {"widened": False, "reason": "selected tests already cover complete discovery"}
        else:
            confirmation_result = ec.run_mutant(
                root, mutant, tests=list(frozen_discovery),
                source_patterns=list(patterns) if patterns else None,
            )
            launches += 2
            confirmation_info = {"widened": True,
                                 "reason": "apparent survivor confirmed against complete trusted discovery"}
        confirmation = ec._confirmation_from_execution(confirmation_result, list(frozen_discovery), discovery)
        result["confirmation"] = confirmation
        result["confirmation_pending"] = not bool(confirmation.get("completed"))
        if confirmation.get("completed"):
            result["outcome"] = confirmation_result.get("outcome")
            result["witness"] = confirmation_result.get("witness")
            result["source_digests"] = confirmation_result.get("source_digests", result.get("source_digests"))
            result["control"] = confirmation_result.get("control")
            result["mutant"] = confirmation_result.get("mutant")
            result["selected_tests"] = confirmation_result.get("selected_tests", [])
            result["executed_tests"] = confirmation_result.get("executed_tests", [])
            result["reason"] = str(confirmation_result.get("reason") or ("full replay confirmed " + str(result.get("outcome"))))
        else:
            result["apparent_outcome"] = result.get("outcome")
            result["outcome"] = "unknown"
            result["reason"] = "full replay confirmation incomplete"
        result["discovery"] = discovery
    else:
        result["discovery"] = discovery
    selection["selected_tests"] = list(result.get("selected_tests", tests))
    selection["executed_tests"] = list(result.get("executed_tests", []))
    selection["confirmation"] = confirmation_info
    selection["launches"] = launches
    selection["seconds"] = round(time.monotonic() - case_start, 3)
    if confirmation_info is not None:
        selection["replay_reason"] = confirmation_info.get("reason")
    elif fallback_reason is None:
        selection["replay_reason"] = "fresh complete runtime selection"
    result["selection"] = selection
    expected = case["expected"]
    matched, reason = _expected_witness_matches(expected, result)
    if result.get("outcome") == "killed" and expected.get("outcome") == "killed":
        if not matched:
            result["outcome"] = "unknown"
            result["reason"] = reason
    if result.get("outcome") == expected.get("outcome") and matched:
        matched = True
    else:
        matched = False
    result["matched"] = matched
    if not matched and not result.get("reason"):
        result["reason"] = reason or "observation differs from reviewed expectation"
    return result


def _command_case_result(
    root: Path,
    controller: Path,
    case: Mapping[str, Any],
    mutant: Mapping[str, Any],
    *,
    timeout: int,
) -> dict[str, Any]:
    if case.get("target") in ("c", "c++") and shutil.which("cc") is None:
        return {"id": mutant["id"], "subject": mutant["subject"], "family": mutant["family"],
                "path": mutant["path"], "outcome": "unknown", "valid": True, "matched": False,
                "reason": "compiler unavailable", "witness": None, "control": None, "mutant": None}
    request = {
        "version": 2,
        "id": mutant["id"],
        "subject": case["subject"],
        "family": case["family"],
        "operator": case["operator"],
        "kind": case["kind"],
        "target": case["target"],
        "input": case["input"],
        "property": case["property"],
        "expected": case["expected"],
    }
    with tempfile.TemporaryDirectory(prefix="specmake-mutation-trial-") as temp:
        folder = Path(temp)
        control_tree = folder / "control"
        shutil.copytree(root, control_tree)
        control, failure = invoke(command(case["check_spec"]["check"], controller, control_tree),
                                  control_tree, request, timeout)
        shutil.rmtree(control_tree, ignore_errors=True)
        if failure or control != case["control"]:
            return {"id": mutant["id"], "subject": mutant["subject"], "family": mutant["family"],
                    "path": mutant["path"], "outcome": "unknown", "valid": True, "matched": False,
                    "reason": failure or "failed control", "control": control, "actual": None,
                    "witness": None, "mutant": None}
        trial = folder / "trial"
        shutil.copytree(root, trial)
        try:
            old_digest, new_digest = substitute(trial, case, mutant)
        except (ValueError, OSError, UnicodeDecodeError) as exc:
            shutil.rmtree(trial, ignore_errors=True)
            return {"id": mutant["id"], "subject": mutant["subject"], "family": mutant["family"],
                    "path": mutant["path"], "outcome": "invalid", "valid": False, "matched": False,
                    "reason": str(exc), "control": control, "actual": None, "witness": None,
                    "mutant": None, "digests": []}
        actual, failure = invoke(command(case["check_spec"]["check"], controller, trial),
                                 trial, request, timeout)
        shutil.rmtree(trial, ignore_errors=True)
    expected = case["expected"]
    if failure:
        return {"id": mutant["id"], "subject": mutant["subject"], "family": mutant["family"],
                "path": mutant["path"], "outcome": "unknown", "valid": True, "matched": False,
                "reason": failure, "control": control, "actual": None, "witness": None,
                "mutant": mutant, "digests": [old_digest, new_digest]}
    matched = actual == expected
    outcome = expected.get("outcome") if matched else "unknown"
    if not matched and isinstance(actual, dict):
        if expected.get("outcome") == "killed" and actual.get("outcome") in ("pass", "survived"):
            outcome = "survived"
        elif actual.get("outcome") == expected.get("outcome"):
            outcome = "unknown"
        elif actual.get("outcome") in ALLOWED_OUTCOMES:
            outcome = str(actual["outcome"])
        else:
            outcome = "unknown"
    witness: Any = actual.get("witness") if isinstance(actual, dict) else None
    if isinstance(actual, dict) and actual.get("outcome") == "killed" and expected.get("outcome") == "killed":
        failure_record = {
            "kind": "failure",
            "type": "EvaluatorFailure",
            "message": canonical({"input": case["input"], "property": case["property"], "observed": actual}),
            "assertion": True,
        }
        witness = {"test": mutant["id"], "property": case["property"],
                   "input": case["input"], "observed": actual.get("witness"),
                   "control_status": "passed", "mutant_status": "failed",
                   "failure": failure_record}
    source = project.local(root, str(case["path"])).read_bytes()
    test_digest = sha256(source)
    result: dict[str, Any] = {
        "id": mutant["id"], "subject": mutant["subject"], "family": mutant["family"],
        "path": mutant["path"], "outcome": outcome, "valid": outcome != "invalid",
        "matched": matched, "reason": "" if matched else "observation differs from reviewed expectation",
        "control": control, "control_observation": control, "actual": actual, "witness": witness, "mutant": mutant,
        "digests": [old_digest, new_digest],
        "source_digests": {"original": old_digest, "mutant": new_digest,
                           "file_original": old_digest, "file_mutant": new_digest},
        "test_digests": {str(case["path"]): test_digest},
    }
    if outcome in ("killed", "survived"):
        result["control"] = {
            "source_digest": old_digest, "run_complete": True,
            "selected": [mutant["id"]], "started": [mutant["id"]], "completed": [mutant["id"]],
            "results": {mutant["id"]: {"status": "passed"}},
            "test_digests": {str(case["path"]): test_digest},
        }
        result["mutant"] = {
            "source_digest": new_digest, "run_complete": True,
            "selected": [mutant["id"]], "started": [mutant["id"]], "completed": [mutant["id"]],
            "results": {mutant["id"]: (
                {"status": "failed", "failure": witness["failure"]}
                if outcome == "killed" and isinstance(witness, dict) and isinstance(witness.get("failure"), dict)
                else {"status": "passed" if outcome == "survived" else "failed"}
            )},
            "test_digests": {str(case["path"]): test_digest},
        }
        result["selected_tests"] = [mutant["id"]]
        result["executed_tests"] = [mutant["id"]]
    if outcome == "survived":
        result["confirmation"] = {
            "completed": True,
            "inventory": [mutant["id"]],
            "selected_tests": [mutant["id"]],
            "executed_tests": [mutant["id"]],
            "outcome": "survived",
            "run_complete": True,
            "source_digest": old_digest,
            "test_digests": {str(case["path"]): test_digest},
            "control": result["control"],
            "mutant": result["mutant"],
            "discovery": {"scope": "full", "complete": True, "inventory": [mutant["id"]]},
            "witness": None,
            "reason": "independent evaluator observed survival",
        }
        result["descriptor"] = {"id": mutant["id"], "path": mutant["path"], "old": mutant["old"],
                                "new": mutant["new"], "subject": mutant["subject"],
                                "family": mutant["family"], "operator": mutant["operator"]}
    result["descriptor"] = {"id": mutant["id"], "path": mutant["path"], "old": mutant["old"],
                            "new": mutant["new"], "subject": mutant["subject"],
                            "family": mutant["family"], "operator": mutant["operator"]}
    return result


def _observation_from_result(result: Mapping[str, Any], case: Mapping[str, Any]) -> dict[str, Any]:
    outcome = result.get("outcome")
    if outcome == "unknown":
        return {"outcome": "unknown", "valid": True, "reason": result.get("reason", "inconclusive")}
    if outcome == "invalid":
        return {"outcome": "invalid", "valid": False, "reason": result.get("reason", "invalid")}
    if outcome in ("static", "formal", "propagation", "preserved"):
        return {"outcome": outcome, "confirmed": bool(result.get("matched")),
                "witness": result.get("witness"), "reason": result.get("reason", "")}
    if outcome == "survived":
        if "confirmation" in result:
            return {
                "outcome": "survived", "confirmed": bool(result.get("matched")),
                "descriptor": result.get("descriptor"), "confirmation": result.get("confirmation"),
                "control": result.get("control"), "mutant": result.get("mutant"),
                "source_digests": result.get("source_digests"),
                "test_digests": result.get("test_digests"),
                "selected_tests": result.get("selected_tests"),
                "executed_tests": result.get("executed_tests"),
                "witness": result.get("witness"), "reason": result.get("reason", ""),
            }
        return {"outcome": "survived", "confirmed": bool(result.get("matched")),
                "descriptor": result.get("descriptor"), "witness": result.get("witness"),
                "reason": result.get("reason", "")}
    if outcome == "killed":
        if result.get("matched") is False:
            return {"outcome": "unknown", "valid": True,
                    "reason": result.get("reason", "witness did not match expected observation")}
        return {
            "outcome": "killed",
            "descriptor": result.get("descriptor"),
            "witness": result.get("witness"),
            "control": result.get("control"),
            "mutant": result.get("mutant"),
            "source_digests": result.get("source_digests"),
            "test_digests": result.get("test_digests"),
            "selected_tests": result.get("selected_tests"),
            "executed_tests": result.get("executed_tests"),
            "discovery": result.get("discovery"),
            "reason": result.get("reason", "distinguishing check failed on mutant"),
        }
    return {"outcome": str(outcome), "valid": True, "reason": result.get("reason", "")}


def _validate_case_result(
    root: Path,
    data: Mapping[str, Any],
    case: Mapping[str, Any] | None,
    obligation: Mapping[str, Any] | None,
    result: Mapping[str, Any],
    frozen_discovery: Sequence[str],
    execution_info: Mapping[str, Any],
) -> tuple[bool, str, list[str]]:
    errors: list[str] = []
    if not isinstance(result, dict):
        return False, "unknown", ["malformed result"]
    if case is None:
        if not isinstance(obligation, Mapping):
            return False, "unknown", ["generated result has no matching obligation"]
        if result.get("generated") is not True:
            errors.append("unexpected non-generated result")
        if not _result_matches_obligation(result, obligation):
            errors.append("result does not match the required obligation")
        if not isinstance(result.get("path"), str) or result.get("path") != obligation.get("path"):
            errors.append("generated result path does not match the required obligation")
        raw_desc = result.get("descriptor")
        descriptor_obj: Mapping[str, Any] = raw_desc if isinstance(raw_desc, Mapping) else {}
        generated_case = _generated_obligation_case(data, obligation)
        generated_case.update({
            "path": result.get("path"),
            "old": result.get("old") if result.get("old") is not None else descriptor_obj.get("old"),
            "new": result.get("new") if result.get("new") is not None else descriptor_obj.get("new"),
        })
        if isinstance(result.get("operator"), str) and _operator_allowed(obligation, result.get("operator")):
            generated_case["operator"] = result.get("operator")
        case = generated_case
        expected = generated_case["expected"]
        if result.get("expected") != expected:
            errors.append("expected observation differs from reviewed policy family")
        if result.get("meaning") != meaning_digest(generated_case):
            errors.append("meaning digest differs from reviewed policy family")
        if result.get("realization") != realization_digest(generated_case):
            errors.append("realization digest differs from reviewed policy family")
    else:
        expected = case["expected"]
        if result.get("meaning") != meaning_digest(case):
            errors.append("meaning digest differs from reviewed policy")
        if result.get("realization") != realization_digest(case):
            errors.append("realization digest differs from reviewed policy")
        if result.get("expected") != expected:
            errors.append("expected observation differs from reviewed policy")
    for field in ("subject", "family", "operator", "path"):
        if result.get(field) != case.get(field):
            errors.append(f"result {field} differs from reviewed policy")
    if "target" in case and result.get("target") != case.get("target"):
        errors.append("result target differs from reviewed policy")
    if "kind" in case and result.get("kind") != case.get("kind"):
        errors.append("result kind differs from reviewed policy")
    descriptor = result.get("descriptor")
    if not isinstance(descriptor, dict):
        errors.append("missing mutant descriptor")
    else:
        for field in ("id", "path", "old", "new", "subject", "family", "operator"):
            expected_value = result.get(field) if field in ("id", "path", "old", "new", "subject", "family", "operator") else case.get(field)
            if field == "id":
                expected_value = result.get("id")
            elif field in ("path", "old", "new", "subject", "family", "operator"):
                expected_value = case.get(field)
            if descriptor.get(field) != expected_value:
                errors.append(f"descriptor {field} differs from reviewed policy")
    if not all(isinstance(case.get(field), str) and case[field] for field in ("path", "old", "new", "subject")):
        return False, "unknown", errors + ["invalid mutation substitution"]
    ok, reason = _substitution_in_subject(root, case["path"], case["subject"], case["old"])
    if not ok:
        errors.append(reason)
    if obligation is not None and case.get("operator") == "inclusive-boundary":
        if not _realizes_operator("inclusive-boundary", case["old"], case["new"]):
            errors.append("mutation does not realize the inclusive-boundary operator")
    source = project.local(root, str(case["path"])).read_bytes()
    source_digests = result.get("source_digests")
    if not isinstance(source_digests, dict):
        errors.append("missing source digests")
        source_digests = {}
    if sha256(source) != source_digests.get("file_original"):
        errors.append("original source digest does not match current input")
    old_bytes, new_bytes = str(case["old"]).encode("utf8"), str(case["new"]).encode("utf8")
    if source.count(old_bytes) != 1:
        errors.append("mutation substitution no longer matches current source exactly once")
    elif sha256(source.replace(old_bytes, new_bytes, 1)) != source_digests.get("file_mutant"):
        errors.append("mutant source digest does not match current input")
    if not _is_digest(source_digests.get("original")) or not _is_digest(source_digests.get("mutant")):
        errors.append("missing or invalid receipt source digest")
    elif source_digests.get("original") == source_digests.get("mutant"):
        errors.append("original and mutant source digests are identical")
    test_digests = result.get("test_digests")
    if not isinstance(test_digests, dict) or not test_digests:
        errors.append("missing test digests")
        test_digests = {}
    for path, value in test_digests.items():
        if not isinstance(path, str) or not isinstance(value, str):
            errors.append("invalid test digest")
            continue
        target = project.local(root, path)
        if not target.is_file() or sha256(target.read_bytes()) != value:
            errors.append(f"test digest does not match current input {path}")
    if result.get("evaluator") != digest(_command_digests(case.get("check_spec", {}).get("check"), root)):
        errors.append("evaluator digest differs from current input")
    if result.get("plugin") != digest(_command_digests(data.get("mutator"), root)):
        errors.append("plugin digest differs from current input")
    if result.get("config") != digest({"timeout": data.get("timeout"), "policy_version": data.get("version")}):
        errors.append("configuration digest differs from current input")
    expected_outcome = str(expected.get("outcome"))
    stored_outcome = result.get("outcome")
    stored_matched = result.get("matched")
    if "tests" in case:
        discovery = result.get("discovery")
        if not isinstance(discovery, dict) or discovery.get("complete") is not True:
            errors.append("missing complete discovery evidence")
        elif sorted(str(x) for x in discovery.get("inventory", [])) != sorted(frozen_discovery):
            errors.append("recorded discovery inventory differs from current complete discovery")
        selection = result.get("selection")
        if not isinstance(selection, dict):
            errors.append("missing coverage selection evidence")
        else:
            mode = selection.get("mode")
            if mode not in ("optimized", "widen-full", "witness-fallback", "full-tests"):
                errors.append("invalid coverage selection mode")
            required_tests = selection.get("required_tests")
            if not isinstance(required_tests, list) or sorted(str(x) for x in required_tests) != sorted(str(x) for x in case.get("tests", [])):
                errors.append("selection required tests differ from reviewed case")
            if selection.get("selected_tests") != result.get("selected_tests"):
                errors.append("selection selected tests differ from execution record")
            if selection.get("executed_tests") != result.get("executed_tests"):
                errors.append("selection executed tests differ from execution record")
            if selection.get("receipt_status") != execution_info.get("status"):
                errors.append("selection receipt status differs from campaign receipt")
            if selection.get("receipt_identity") != execution_info.get("identity"):
                errors.append("selection receipt identity differs from campaign receipt")
            if mode == "optimized":
                if selection.get("receipt_status") != "fresh-complete" or not _is_digest(selection.get("receipt_identity")):
                    errors.append("optimized selection lacks a fresh complete receipt identity")
                if selection.get("fallback_reason") is not None:
                    errors.append("optimized selection unexpectedly records a fallback reason")
                if selection.get("unresolved") is not False:
                    errors.append("optimized selection marked unresolved")
            elif mode == "full-tests":
                if not isinstance(selection.get("fallback_reason"), str) or not selection["fallback_reason"].strip():
                    errors.append("full-tests selection lacks a reason")
                if sorted(str(x) for x in result.get("selected_tests", [])) != sorted(frozen_discovery):
                    errors.append("full-tests selection did not execute complete discovery")
            elif mode in ("widen-full", "witness-fallback"):
                if not isinstance(selection.get("fallback_reason"), str) or not selection["fallback_reason"].strip():
                    errors.append(f"{mode} selection lacks a fallback reason")
                if selection.get("unresolved") is not True:
                    errors.append(f"{mode} selection must be marked unresolved")
            if selection.get("required_tests"):
                if not set(str(x) for x in selection["required_tests"]) <= set(str(x) for x in result.get("selected_tests", [])):
                    errors.append("selected tests omit a required independent witness")
        selected = result.get("selected_tests")
        executed = result.get("executed_tests")
        if not isinstance(selected, list) or not selected or not all(isinstance(x, str) for x in selected):
            errors.append("missing selected test IDs")
        if not isinstance(executed, list) or not all(isinstance(x, str) for x in executed):
            errors.append("missing executed test IDs")
        control = result.get("control")
        mutant_record = result.get("mutant")
        if not isinstance(control, dict) or not isinstance(mutant_record, dict):
            errors.append("missing control or mutant execution record")
        if stored_outcome == "killed":
            observation = _observation_from_result(dict(result, matched=True), case)
            mutant_descriptor = {
                "id": result.get("id"), "subject": case.get("subject"), "family": case.get("family"),
                "operator": case.get("operator"), "path": case.get("path"),
                "old": case.get("old"), "new": case.get("new"),
            }
            valid, reason = ec._validate_kill(None, mutant_descriptor, observation, root)
            if not valid:
                errors.append(f"kill evidence is invalid: {reason}")
            witness_ok, witness_reason = _expected_witness_matches(expected, result)
            if not witness_ok:
                errors.append(witness_reason)
            if expected_outcome != "killed":
                errors.append("Python result outcome differs from expected observation")
            recomputed_outcome = "killed" if valid and witness_ok and expected_outcome == "killed" else "unknown"
            recomputed_matched = bool(recomputed_outcome == expected_outcome)
            if stored_outcome != recomputed_outcome:
                errors.append("stored outcome differs from recomputed outcome")
            if stored_matched is not recomputed_matched:
                errors.append("stored matched flag differs from recomputed decision")
            return recomputed_matched, recomputed_outcome, errors
        if stored_outcome == "survived":
            observation = _observation_from_result(dict(result, matched=True), case)
            mutant_descriptor = {
                "id": result.get("id"), "subject": case.get("subject"), "family": case.get("family"),
                "operator": case.get("operator"), "path": case.get("path"),
                "old": case.get("old"), "new": case.get("new"),
            }
            status, reason = ec._validate_confirmation(None, mutant_descriptor, observation, root)
            if status != "valid":
                errors.append(f"survivor confirmation is invalid: {reason}")
            if expected_outcome != "survived":
                errors.append("Python result outcome differs from expected observation")
            recomputed_outcome = "survived" if status == "valid" and expected_outcome == "survived" else "unknown"
            recomputed_matched = bool(recomputed_outcome == expected_outcome)
            if stored_outcome != recomputed_outcome:
                errors.append("stored outcome differs from recomputed outcome")
            if stored_matched is not recomputed_matched:
                errors.append("stored matched flag differs from recomputed decision")
            return recomputed_matched, recomputed_outcome, errors
        if stored_outcome in ("unknown", "invalid", "uncovered"):
            recomputed_outcome = str(stored_outcome)
            recomputed_matched = False
            if stored_matched is not False:
                errors.append("inconclusive result cannot be marked matched")
            return recomputed_matched, recomputed_outcome, errors
        # Non-dynamic Python outcomes are not used by this policy.
        witness_ok, witness_reason = _expected_witness_matches(expected, result)
        if not witness_ok:
            errors.append(witness_reason)
        recomputed_outcome = expected_outcome if witness_ok and stored_outcome == expected_outcome else "unknown"
        recomputed_matched = bool(recomputed_outcome == expected_outcome)
        if stored_outcome != recomputed_outcome:
            errors.append("stored outcome differs from recomputed outcome")
        if stored_matched is not recomputed_matched:
            errors.append("stored matched flag differs from recomputed decision")
        return recomputed_matched, recomputed_outcome, errors
    # Command/project-owned cases: control and actual observations must match the reviewed policy exactly.
    control = result.get("control_observation", result.get("control"))
    actual = result.get("actual")
    if control != case.get("control"):
        errors.append("control observation differs from reviewed policy")
    if expected_outcome != "killed" and result.get("control") != case.get("control"):
        errors.append("stored control record differs from reviewed policy")
    if actual != expected:
        errors.append("actual observation differs from reviewed expected observation")
    if expected_outcome != "killed" and "witness" in expected and result.get("witness") != expected.get("witness"):
        errors.append("witness differs from reviewed expected observation")
    matched = control == case.get("control") and actual == expected
    outcome = expected_outcome if matched else "unknown"
    if stored_outcome != outcome:
        errors.append("stored outcome differs from recomputed outcome")
    if stored_matched is not matched:
        errors.append("stored matched flag differs from recomputed decision")
    if expected_outcome == "killed" and matched:
        witness = result.get("witness")
        if isinstance(witness, dict) and "witness" in expected and witness.get("observed") != expected.get("witness"):
            errors.append("witness observation differs from reviewed expected observation")
            matched = False
            outcome = "unknown"
        if matched:
            observation = _observation_from_result(result, case)
            mutant_descriptor = {
                "id": result.get("id"), "subject": case.get("subject"), "family": case.get("family"),
                "operator": case.get("operator"), "path": case.get("path"),
                "old": case.get("old"), "new": case.get("new"),
            }
            valid, reason = ec._validate_kill(None, mutant_descriptor, observation, root)
            if not valid:
                errors.append(f"kill evidence is invalid: {reason}")
                matched = False
                outcome = "unknown"
    return matched, outcome, errors


def _is_digest(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(ch in "0123456789abcdef" for ch in value)


def _validate_execution_binding(
    root: Path,
    receipt: Mapping[str, Any],
    results: Mapping[str, Any],
    frozen_discovery: Sequence[str],
) -> list[str]:
    errors: list[str] = []
    info = receipt.get("execution_receipt")
    if not isinstance(info, dict):
        return ["mutation: missing execution receipt binding"]
    status = info.get("status")
    if status not in ("missing", "invalid", "stale", "focused", "partial", "incomplete",
                      "changed-discovery", "changed-configuration", "unmeasured",
                      "unsupported-target", "fresh-complete"):
        errors.append("mutation: invalid execution receipt status")
    identity = info.get("identity")
    if identity is not None and not _is_digest(identity):
        errors.append("mutation: invalid execution receipt identity")
    path_value = info.get("path")
    parsed_receipt = None
    if isinstance(path_value, str) and path_value:
        # Never resolve an arbitrary host path supplied by a candidate receipt.
        external = os.environ.get("SPECMAKE_MUTATION_EXECUTION_RECEIPT")
        candidate = None if Path(path_value).is_absolute() else project.local(root, path_value)
        if (candidate is None or not candidate.is_file()) and external:
            candidate = Path(external)
        if candidate is not None and candidate.is_file():
            raw = candidate.read_bytes()
            if info.get("file_sha256") != sha256(raw):
                errors.append("mutation: execution receipt file digest differs")
            try:
                parsed = parse_unique(raw.decode("utf8"), "execution receipt")
                if not isinstance(parsed, dict):
                    raise ValueError("expected an object")
            except (ValueError, UnicodeDecodeError):
                errors.append("mutation: execution receipt file is malformed")
            else:
                parsed_receipt = parsed
                recomputed = _execution_receipt_info(
                    root, parsed, frozen_discovery, path=path_value, file_sha256=sha256(raw),
                )
                if info != recomputed:
                    errors.append("mutation: execution receipt binding differs from recomputed evidence")
                    parsed_receipt = None
        elif status == "fresh-complete" or not path_value.startswith(".build/"):
            errors.append(f"mutation: execution receipt file is missing: {path_value}")
    if status == "fresh-complete" and (
        not isinstance(path_value, str) or not path_value.strip()
        or not _is_digest(identity) or not _is_digest(info.get("file_sha256"))
    ):
        errors.append("mutation: fresh execution receipt lacks location or digest")
    for identifier, result in results.items():
        if not isinstance(result, dict):
            continue
        selection = result.get("selection")
        if not isinstance(selection, dict) or selection.get("mode") not in (
            "optimized", "widen-full", "witness-fallback", "full-tests",
        ):
            continue
        descriptor = result.get("descriptor")
        if not isinstance(descriptor, dict):
            continue
        if status == "fresh-complete" and parsed_receipt is None:
            continue
        required = selection.get("required_tests")
        if not isinstance(required, list):
            continue
        plan = _selection_plan(
            root, {"tests": required}, descriptor, receipt.get("full_tests") is True, frozen_discovery,
            parsed_receipt, info, allow_discovery=False,
        )
        for field in ("mode", "prioritized_tests", "fallback_reason", "unresolved"):
            if selection.get(field) != plan[field]:
                errors.append(f"mutation: result {identifier} selection {field} differs from recomputed plan")
        expected_tests = plan["selected_tests"]
        confirmation = result.get("confirmation")
        if isinstance(confirmation, dict) and confirmation.get("completed"):
            expected_tests = list(frozen_discovery)
        selected = selection.get("selected_tests")
        if not isinstance(selected, list) or sorted(selected) != sorted(expected_tests):
            errors.append(f"mutation: result {identifier} selected tests differ from recomputed plan")
    return errors


def _uses_compiled_target(
    data: Mapping[str, Any] | None,
    required: Sequence[str],
    obligations: Sequence[Mapping[str, Any]],
    receipt: Mapping[str, Any],
) -> bool:
    cases = data.get("cases", {}) if isinstance(data, Mapping) else {}
    for identifier in required:
        case = cases.get(identifier) if isinstance(cases, Mapping) else None
        if isinstance(case, Mapping) and case.get("target") in ("c", "c++"):
            return True
    for obligation in obligations:
        if isinstance(obligation, Mapping) and obligation.get("target") in ("c", "c++"):
            return True
    results = receipt.get("results")
    if isinstance(results, Mapping):
        for result in results.values():
            if isinstance(result, Mapping) and result.get("target") in ("c", "c++"):
                return True
    return False


def _admission_environment(
    receipt: Mapping[str, Any],
    current: Mapping[str, Any],
    *,
    compiled_active: bool | None = None,
) -> list[str]:
    environment = receipt.get("environment")
    if not isinstance(environment, dict):
        return ["mutation: missing environment provenance"]
    errors: list[str] = []
    if str(environment.get("python_major")) != str(current.get("python_major")):
        errors.append("mutation: stale environment (Python major version changed)")
    if compiled_active is None:
        compiled_active = _uses_compiled_target(None, (), (), receipt)
    if compiled_active:
        recorded_cc = (environment.get("toolchain") or {}).get("cc") if isinstance(environment.get("toolchain"), dict) else None
        current_cc = (current.get("toolchain") or {}).get("cc") if isinstance(current.get("toolchain"), dict) else None
        if recorded_cc is None or recorded_cc != current_cc:
            errors.append("mutation: stale environment (compiler toolchain changed)")
    return errors


def campaign(
    root: Path,
    data: dict[str, Any],
    required: list[str],
    uncovered: list[str],
    *,
    base: Path | None = None,
    obligations: Sequence[Mapping[str, Any]] | None = None,
    faults_complete: bool = True,
    unmapped_subjects: Sequence[str] | None = None,
    full: bool = False,
    full_tests: bool = False,
    base_revision: str | None = None,
    base_inputs: Mapping[str, str] | None = None,
    receipt: Mapping[str, Any] | None = None,
    execution_receipt: Mapping[str, Any] | None = None,
    execution_receipt_path: str | None = None,
    execution_receipt_file_sha256: str | None = None,
) -> dict[str, Any]:
    start = time.monotonic()
    original = inputs(root)
    selected_cases = {key: data["cases"][key] for key in required if key in data["cases"]}
    obligation_list = _campaign_obligations(data, obligations or [], selected_cases)
    dispositions, disposition_errors = _valid_dispositions(data, obligation_list)
    disposition_keys = {d["key"] for d in dispositions}
    active_obligations: list[dict[str, Any]] = []
    seen_active: set[tuple[str, str, str, str, str]] = set()
    for obligation in obligation_list:
        if _disposition_key(obligation.get("family"), obligation.get("subject"),
                            obligation.get("operator"), obligation.get("target"), obligation.get("kind")) in disposition_keys:
            continue
        key = _obligation_key(obligation)
        if key in seen_active:
            continue
        seen_active.add(key)
        active_obligations.append(obligation)
    results: dict[str, dict[str, Any]] = {}
    errors: list[str] = list(disposition_errors)
    with tempfile.TemporaryDirectory(prefix="specmake-mutation-") as temp:
        folder = Path(temp)
        controller = folder / "controller"
        shutil.copytree(root, controller)
        plugin = folder / "plugin"
        shutil.copytree(root, plugin)
        request = {
            "version": 2,
            "cases": {key: {k: v for k, v in case.items() if k != "check_spec"}
                      for key, case in selected_cases.items()},
            "obligations": active_obligations,
            "subjects": sorted({str(o.get("subject")) for o in active_obligations}),
        }
        emitted, error = invoke(command(data["mutator"], plugin, plugin), plugin, request, data["timeout"])
        if error:
            errors.append(error)
            mutants: dict[str, dict[str, Any]] = {}
        else:
            mutants, emit_errors = _validate_emitted(data, selected_cases, active_obligations, emitted, root)
            errors.extend(emit_errors)
        if __package__:
            from . import python_coverage
        else:
            import python_coverage
        discovered = python_coverage.discover(root)
        frozen_discovery = [str(t) for t in discovered.get("tests", [])] if not discovered.get("error") else []
        if discovered.get("error"):
            errors.append(f"complete discovery unavailable: {discovered.get('error')}")
        receipt_info = _execution_receipt_info(
            root, execution_receipt, frozen_discovery,
            path=execution_receipt_path, file_sha256=execution_receipt_file_sha256,
        )
        plugin_digest = digest(_command_digests(data["mutator"], root))
        config_digest = digest({"timeout": data["timeout"], "policy_version": data["version"]})
        for identifier in sorted(required):
            case = selected_cases.get(identifier)
            if case is None:
                errors.append(f"required case {identifier} is missing from policy")
                continue
            mutant = mutants.get(identifier)
            if mutant is None:
                results[identifier] = {
                    "id": identifier, "subject": case["subject"], "family": case["family"],
                    "outcome": "missing", "valid": False, "matched": False,
                    "reason": "required mutant omitted or invalid", "expected": case["expected"],
                    "meaning": meaning_digest(case), "realization": realization_digest(case),
                    "plugin": plugin_digest, "config": config_digest,
                    "evaluator": digest(_command_digests(case.get("check_spec", {}).get("check"), root)),
                }
                continue
            if "tests" in case:
                result = _python_case_result(root, case, mutant, full=full, full_tests=full_tests,
                                             frozen_discovery=frozen_discovery, receipt=execution_receipt,
                                             receipt_info=receipt_info)
            else:
                result = _command_case_result(root, controller, case, mutant, timeout=data["timeout"])
                result.setdefault("selection", {"mode": "command", "required_tests": [],
                                                "prioritized_tests": [], "fallback_reason": None,
                                                "unresolved": False, "receipt_identity": None,
                                                "receipt_status": None, "selected_tests": [],
                                                "executed_tests": []})
            result.update({
                "id": identifier, "subject": case["subject"], "family": case["family"],
                "operator": case["operator"], "path": case["path"], "expected": case["expected"],
                "target": case.get("target"), "kind": case.get("kind"),
                "meaning": meaning_digest(case), "realization": realization_digest(case),
                "plugin": plugin_digest, "config": config_digest,
                "evaluator": digest(_command_digests(case.get("check_spec", {}).get("check"), root)),
            })
            raw_descriptor = result.get("descriptor")
            descriptor: dict[str, Any] = dict(raw_descriptor) if isinstance(raw_descriptor, dict) else {}
            descriptor.update({"id": identifier, "path": case["path"],
                               "old": case["old"], "new": case["new"],
                               "subject": case["subject"], "family": case["family"],
                               "operator": case["operator"]})
            result["descriptor"] = descriptor
            results[identifier] = result
        # Execute generated mutants for obligations not represented by a case.
        for identifier, mutant in sorted(mutants.items()):
            if identifier in results or _case_for_mutant(data, identifier) is not None:
                continue
            matching = next((o for o in active_obligations
                             if o.get("family") == mutant.get("family")
                             and o.get("subject") == mutant.get("subject")
                             and _operator_allowed(o, mutant.get("operator"))
                             and all(not isinstance(o.get(field), str)
                                     or mutant.get(field) in (None, o.get(field))
                                     for field in ("target", "kind"))), None)
            if matching is None:
                continue
            generated_case = _generated_obligation_case(data, matching)
            generated_case.update({"path": mutant["path"], "old": mutant["old"],
                                   "new": mutant["new"]})
            if isinstance(mutant.get("operator"), str):
                generated_case["operator"] = mutant["operator"]
            if "tests" in generated_case:
                result = _python_case_result(root, generated_case, mutant, full=full, full_tests=full_tests,
                                             frozen_discovery=frozen_discovery, receipt=execution_receipt,
                                             receipt_info=receipt_info)
            else:
                result = _command_case_result(root, controller, generated_case, mutant,
                                              timeout=data["timeout"])
                result.setdefault("selection", {"mode": "command", "required_tests": [],
                                                "prioritized_tests": [], "fallback_reason": None,
                                                "unresolved": False, "receipt_identity": None,
                                                "receipt_status": None, "selected_tests": [],
                                                "executed_tests": []})
            result.update({
                "id": identifier, "subject": mutant["subject"], "family": mutant["family"],
                "operator": mutant["operator"], "path": mutant["path"],
                "old": mutant["old"], "new": mutant["new"],
                "target": mutant.get("target") or matching.get("target") or generated_case.get("target"),
                "kind": mutant.get("kind") or matching.get("kind") or generated_case.get("kind"),
                "expected": generated_case["expected"],
                "meaning": meaning_digest(generated_case),
                "realization": realization_digest(generated_case),
                "plugin": plugin_digest, "config": config_digest,
                "evaluator": digest(_command_digests(generated_case.get("check_spec", {}).get("check"), root)),
                "generated": True,
            })
            raw_descriptor = result.get("descriptor")
            descriptor = dict(raw_descriptor) if isinstance(raw_descriptor, dict) else {}
            descriptor.update({"id": identifier, "path": mutant["path"],
                               "old": mutant["old"], "new": mutant["new"],
                               "subject": mutant["subject"], "family": mutant["family"],
                               "operator": mutant["operator"]})
            result["descriptor"] = descriptor
            results[identifier] = result
    # Build a single execution_coverage report over the compatible observations.
    mutant_list: list[dict[str, Any]] = []
    observation_map: dict[str, dict[str, Any]] = {}
    for identifier, result in sorted(results.items()):
        if result.get("outcome") == "missing":
            continue
        mutant_list.append({
            "id": identifier, "subject": result.get("subject"),
            "family": result.get("family"), "operator": result.get("operator"),
            "target": result.get("target"), "kind": result.get("kind"),
            "path": result.get("path"),
        })
        case = selected_cases.get(identifier) or (
            _generated_obligation_case(data, next(
                (o for o in active_obligations if _result_matches_obligation(result, o)), {}))
        )
        observation_map[identifier] = _observation_from_result(result, case)
    required_for_report: list[dict[str, Any]] = []
    seen_obligations: set[tuple[str, str, str, str, str]] = set()
    for obligation in active_obligations:
        key = _obligation_key(obligation)
        if key in seen_obligations:
            continue
        seen_obligations.add(key)
        required_for_report.append(dict(obligation))
    report = ec.mutation_report(None, required_for_report, mutant_list, observation_map,  # type: ignore[arg-type]
                                full_replay=full, root=root)
    summary = _campaign_summary(
        data, required, results, active_obligations, dispositions, report,
        errors=errors, uncovered=uncovered, faults_complete=faults_complete,
        unmapped_subjects=unmapped_subjects,
    )
    environment_value = environment()
    base_snapshot = dict(base_inputs) if base_inputs is not None else (inputs(base) if base is not None else {})
    receipt_data: dict[str, Any] = {
        "version": 2,
        "inputs": original,
        "base": {"revision": base_revision, "inputs_digest": digest(base_snapshot)} if (base is not None or base_inputs is not None) else None,
        "policy_digest": sha256(project.local(root, str(project.config(root)[0]["mutation"]["policy"])).read_bytes())
        if isinstance(project.config(root)[0].get("mutation"), dict)
        and isinstance(project.config(root)[0]["mutation"].get("policy"), str) else None,
        "required": sorted(required),
        "obligations": active_obligations,
        "dispositions": dispositions,
        "results": results,
        "required_faults": report.get("required_faults", []),
        "mutants": report.get("mutants", []),
        "classifications": report.get("classifications", []),
        "relations": report.get("relations", []),
        "summary": summary,
        "environment": environment_value,
        "environment_fields": {
            "python_major": "invalidating",
            "python_minor": "informational",
            "implementation": "informational",
            "platform": "informational",
            "toolchain.cc": "invalidating for c/c++ targets; informational otherwise",
        },
        "full": bool(full),
        "full_tests": bool(full_tests),
        "execution_receipt": receipt_info,
        "seconds": round(time.monotonic() - start, 3),
    }
    return receipt_data


def _campaign_summary(
    data: Mapping[str, Any],
    required: Sequence[str],
    results: Mapping[str, Mapping[str, Any]],
    obligations: Sequence[Mapping[str, Any]],
    dispositions: Sequence[Mapping[str, Any]],
    report: Mapping[str, Any],
    *,
    errors: Sequence[str],
    uncovered: Sequence[str],
    faults_complete: bool,
    unmapped_subjects: Sequence[str] | None,
) -> dict[str, Any]:
    obligation_errors: list[str] = []
    for obligation in obligations:
        satisfied = any(
            _result_matches_obligation(result, obligation)
            and result.get("matched") is True
            and result.get("outcome") in ALLOWED_OUTCOMES
            and result.get("outcome") not in ("invalid", "unknown", "uncovered", "missing")
            for result in results.values()
        )
        if not satisfied:
            operator = obligation.get("operator")
            label = f"{obligation.get('family')} on {obligation.get('subject')}"
            if isinstance(operator, str):
                label += f" operator {operator}"
            obligation_errors.append(f"required fault obligation {label} was not matched by an exercised trial")
    all_matched = all(result.get("matched") is True for result in results.values())
    passed = (
        not errors and not obligation_errors and not uncovered and bool(faults_complete)
        and not (unmapped_subjects or []) and all_matched
        and not any(result.get("outcome") in ("missing", "unknown", "invalid", "uncovered")
                    for result in results.values())
    )
    summary = dict(report.get("summary", {}))
    summary.update({
        "passed": passed,
        "matched": all_matched,
        "cases": len(required),
        "results": len(results),
        "obligations": len(obligations),
        "dispositions": len(dispositions),
        "uncovered": list(uncovered),
        "unmapped_subjects": sorted(set(unmapped_subjects or [])),
        "plan_complete": bool(faults_complete),
        "errors": list(errors) + obligation_errors,
        "kinds": _kind_summary({key: data["cases"][key] for key in required if key in data["cases"]}, results),
    })
    return summary


def _kind_summary(cases: Mapping[str, Mapping[str, Any]], results: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    kinds: dict[str, dict[str, int]] = {}
    for identifier, result in results.items():
        case = cases.get(identifier)
        kind = str(case.get("kind")) if case else str(result.get("kind", "generated"))
        group = kinds.setdefault(kind, {"required": 0, "executed": 0, "matched": 0})
        group["required"] += 1
        group["executed"] += 1
        group["matched"] += int(result.get("matched") is True)
    return kinds


def summarize(
    data: dict[str, Any],
    required: list[str],
    results: dict[str, Any],
    uncovered: list[str],
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    kinds: dict[str, dict[str, int]] = {}
    for key in required:
        result = results.get(key, {})
        outcome = result.get("outcome", "missing")
        counts[outcome] = counts.get(outcome, 0) + 1
        kind = data["cases"][key]["kind"]
        group = kinds.setdefault(kind, {"required": 0, "executed": 0, "matched": 0})
        group["required"] += 1
        group["executed"] += int("actual" in result)
        group["matched"] += int(result.get("matched") is True)
    kills = counts.get("killed", 0)
    survivors = counts.get("survived", 0) + counts.get("uncovered", 0)
    score = kills / (kills + survivors) if kills + survivors else None
    passed = not uncovered and all(results.get(key, {}).get("matched") is True for key in required)
    return {"counts": counts, "kinds": kinds, "dynamic_score": score, "passed": passed, "uncovered": uncovered}


def admission_scope(
    data: dict[str, Any] | None,
    old: dict[str, Any] | None,
    before: dict[str, str],
    after: dict[str, str],
    *,
    root: Path | None = None,
    approvals: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[list[str], list[str]]:
    """Require evidence for enrolled projects; preserve ordinary unenrolled consumers."""
    if data is None:
        if old is not None:
            return [], ["mutation: existing policy removed"]
        return [], []
    errors: list[str] = []
    errors.extend(compare_policies(old, data, approvals=approvals, base_inputs=before, after_inputs=after, root=root))
    required, uncovered = selected(data, before, after)
    if old != data:
        required = sorted(data["cases"])
    return required, errors + [f"mutation: no required case or reviewed exclusion for {path}" for path in uncovered]


def _admission_policy_errors(
    old: dict[str, Any] | None,
    data: dict[str, Any],
    *,
    before: Mapping[str, str] | None = None,
    after: Mapping[str, str] | None = None,
    root: Path | None = None,
) -> list[str]:
    return compare_policies(old, data, base_inputs=before, after_inputs=after, root=root)


def violations(root: Path, base: Path | None) -> list[str]:
    try:
        data = policy(root)
    except (ValueError, OSError) as exc:
        return [str(exc)]
    old: dict[str, Any] | None = None
    if base is not None and (base / "specmake.toml").is_file():
        try:
            old = policy(base, strict=False)
        except (ValueError, OSError):
            old = None
    if data is None:
        if old is not None:
            return ["mutation: existing policy removed"]
        return []
    before = inputs(base) if base is not None else {}
    after = inputs(root)
    errors = _admission_policy_errors(old, data, before=before, after=after, root=root)
    required, uncovered = selected(data, before, after)
    if old != data:
        required = sorted(data["cases"])
    # Derive changed semantic subjects and reviewed family obligations before reading hits.
    faults, _subjects = _derive_faults(base, root, data)
    dispositions, disposition_errors = _valid_dispositions(data, faults.get("required", []))
    errors.extend(disposition_errors)
    if faults.get("unmapped_subjects"):
        for subject in faults["unmapped_subjects"]:
            errors.append(f"mutation: unmapped changed subject {subject}")
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    exclusions = data.get("exclusions", {})
    for path in sorted(changed):
        matched_family = any(
            isinstance(o.get("path"), str) and o.get("path") == path for o in faults.get("required", [])
        )
        if matched_family:
            continue
        if any(fnmatch.fnmatchcase(path, pattern) for pattern in exclusions):
            continue
        if not any(fnmatch.fnmatchcase(path, pattern) for case in data["cases"].values()
                   for pattern in case["covers"]):
            errors.append(f"mutation: no required case or reviewed exclusion for {path}")
    # Receipt-only changes still require re-evaluation.
    receipt_path = root / RECEIPT
    prior_path = base / RECEIPT if base is not None else None
    prior_bytes = prior_path.read_bytes() if prior_path is not None and prior_path.is_file() else None
    current_bytes = receipt_path.read_bytes() if receipt_path.is_file() else None
    if current_bytes != prior_bytes and not required:
        if prior_bytes is None:
            required = sorted(data["cases"])
        else:
            try:
                prior = parse_unique(prior_bytes.decode("utf8"), RECEIPT)
                recorded = prior.get("required") if isinstance(prior, dict) else None
                required = sorted(set(recorded) & set(data["cases"])) if isinstance(recorded, list) else sorted(data["cases"])
            except (ValueError, UnicodeDecodeError):
                errors.append("mutation: malformed prior evidence")
                required = sorted(data["cases"])
    selected_cases = {key: data["cases"][key] for key in required if key in data["cases"]}
    obligation_list = _campaign_obligations(data, faults.get("required", []), selected_cases)
    dispositions, disposition_errors = _valid_dispositions(data, obligation_list)
    errors.extend(disposition_errors)
    disposition_keys = {d["key"] for d in dispositions}
    active_obligations: list[dict[str, Any]] = []
    seen_active: set[tuple[str, str, str, str, str]] = set()
    for obligation in obligation_list:
        if _disposition_key(obligation.get("family"), obligation.get("subject"),
                            obligation.get("operator"), obligation.get("target"), obligation.get("kind")) in disposition_keys:
            continue
        key = _obligation_key(obligation)
        if key in seen_active:
            continue
        seen_active.add(key)
        active_obligations.append(obligation)
    if errors:
        return errors
    if not required and not active_obligations:
        return []
    if current_bytes is None:
        return ["mutation: missing evidence; run specmake mutation run"]
    try:
        receipt = parse_unique(current_bytes.decode("utf8"), RECEIPT)
    except (ValueError, UnicodeDecodeError):
        return ["mutation: malformed evidence"]
    if not isinstance(receipt, dict) or type(receipt.get("version")) is not int or receipt.get("version") != 2:
        return ["mutation: stale or incomplete evidence"]
    recorded = receipt.get("required")
    results = receipt.get("results")
    if (not isinstance(recorded, list) or not all(isinstance(k, str) for k in recorded)
            or len(recorded) != len(set(recorded)) or not set(required) <= set(recorded)
            or not isinstance(results, dict) or not set(recorded) <= set(results)):
        return ["mutation: stale or incomplete evidence"]
    if receipt.get("inputs") != after:
        return ["mutation: stale or incomplete evidence"]
    if (prior_bytes is not None and current_bytes != prior_bytes and before == after
            and receipt.get("full") is not True):
        return ["mutation: receipt-only edit requires a full campaign"]
    if base is not None:
        bound_base = receipt.get("base")
        if not isinstance(bound_base, dict) or bound_base.get("inputs_digest") != digest(before):
            return ["mutation: stale base binding"]
    compiled_active = _uses_compiled_target(data, required, active_obligations, receipt)
    environment_errors = _admission_environment(receipt, environment(), compiled_active=compiled_active)
    if environment_errors:
        return environment_errors
    errors.extend(_validate_receipt_evidence(
        root, receipt, data, required, active_obligations, dispositions, results,
        faults_complete=bool(faults.get("complete", True)),
        unmapped_subjects=faults.get("unmapped_subjects", []),
    ))
    if errors:
        return errors
    summary = receipt.get("summary")
    if not isinstance(summary, dict) or summary.get("passed") is not True:
        return ["mutation: inconsistent or failing campaign summary"]
    return []


def _validate_receipt_evidence(
    root: Path,
    receipt: Mapping[str, Any],
    data: Mapping[str, Any],
    required: Sequence[str],
    obligations: Sequence[Mapping[str, Any]],
    dispositions: Sequence[Mapping[str, Any]],
    results: Mapping[str, Any],
    *,
    faults_complete: bool = True,
    unmapped_subjects: Sequence[str] | None = None,
) -> list[str]:
    errors: list[str] = []
    try:
        config = project.config(root)[0]
    except (OSError, ValueError, KeyError):
        config = {}
    options = config.get("mutation") if isinstance(config, dict) else None
    if isinstance(options, dict) and isinstance(options.get("policy"), str):
        try:
            expected_policy_digest = sha256(project.local(root, options["policy"]).read_bytes())
        except (OSError, ValueError):
            expected_policy_digest = None
        if receipt.get("policy_digest") != expected_policy_digest:
            errors.append("mutation: policy digest differs from current policy input")
    if receipt.get("obligations") != list(obligations):
        errors.append("mutation: stale or incomplete evidence (obligations differ)")
    if receipt.get("dispositions") != list(dispositions):
        errors.append("mutation: stale or incomplete evidence (dispositions differ)")
    if __package__:
        from . import python_coverage as python_coverage_module
    else:
        import python_coverage as python_coverage_module
    discovered = python_coverage_module.discover(root)
    frozen_discovery = [str(t) for t in discovered.get("tests", [])] if not discovered.get("error") else []
    if discovered.get("error"):
        errors.append(f"mutation: current complete discovery unavailable: {discovered.get('error')}")
    raw_execution_info = receipt.get("execution_receipt")
    execution_info: dict[str, Any] = dict(raw_execution_info) if isinstance(raw_execution_info, dict) else {}
    validated_results: dict[str, dict[str, Any]] = {}
    for identifier, raw_result in sorted(results.items()):
        if not isinstance(raw_result, dict):
            errors.append(f"mutation: result {identifier} is malformed")
            continue
        case = data["cases"].get(identifier) if isinstance(data.get("cases"), dict) else None
        obligation = None
        if case is None:
            obligation = next((o for o in obligations if _result_matches_obligation(raw_result, o)), None)
            if obligation is None:
                errors.append(f"mutation: result {identifier} does not match a required obligation")
                continue
        matched, outcome, result_errors = _validate_case_result(
            root, data, case, obligation, raw_result, frozen_discovery, execution_info,
        )
        if result_errors:
            for message in result_errors:
                errors.append(f"mutation: result {identifier} {message}")
        if identifier in required and matched is not True:
            errors.append(f"mutation: required case {identifier} did not match its expected observation")
        if identifier in required and outcome != (case or {}).get("expected", {}).get("outcome"):
            errors.append(f"mutation: required case {identifier} outcome differs from expected observation")
        validated = dict(raw_result)
        validated["matched"] = matched
        validated["outcome"] = outcome
        validated_results[identifier] = validated
    errors.extend(_validate_execution_binding(root, receipt, validated_results, frozen_discovery))
    mutant_list: list[dict[str, Any]] = []
    observation_map: dict[str, dict[str, Any]] = {}
    for identifier, result in sorted(validated_results.items()):
        if result.get("outcome") == "missing":
            continue
        mutant_list.append({
            "id": identifier, "subject": result.get("subject"),
            "family": result.get("family"), "operator": result.get("operator"),
            "target": result.get("target"), "kind": result.get("kind"),
            "path": result.get("path"),
        })
        case = data["cases"].get(identifier)
        if case is None:
            obligation = next((o for o in obligations if _result_matches_obligation(result, o)), {})
            raw_desc = result.get("descriptor")
            descriptor_obj: Mapping[str, Any] = raw_desc if isinstance(raw_desc, Mapping) else {}
            case = _generated_obligation_case(data, obligation)
            case.update({
                "path": result.get("path"),
                "old": result.get("old") if result.get("old") is not None else descriptor_obj.get("old"),
                "new": result.get("new") if result.get("new") is not None else descriptor_obj.get("new"),
            })
        observation_map[identifier] = _observation_from_result(result, case)
    required_for_report: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    for obligation in obligations:
        key = _obligation_key(obligation)
        if key in seen:
            continue
        seen.add(key)
        required_for_report.append(dict(obligation))
    try:
        report = ec.mutation_report(
            None, required_for_report, mutant_list, observation_map,  # type: ignore[arg-type]
            full_replay=bool(receipt.get("full")), root=root,
        )
    except Exception as exc:
        errors.append(f"mutation: evidence cannot be recomputed: {exc}")
        return errors
    if receipt.get("required_faults") != report.get("required_faults"):
        errors.append("mutation: required fault obligations differ from recomputed report")
    if receipt.get("mutants") != report.get("mutants"):
        errors.append("mutation: mutant descriptors differ from recomputed report")
    if receipt.get("classifications") != report.get("classifications"):
        errors.append("mutation: classifications differ from recomputed decision")
    if receipt.get("relations") != report.get("relations"):
        errors.append("mutation: relations differ from recomputed decision")
    recomputed_summary = _campaign_summary(
        data, required, validated_results, obligations, dispositions, report,
        errors=[], uncovered=[], faults_complete=faults_complete,
        unmapped_subjects=unmapped_subjects,
    )
    if receipt.get("summary") != recomputed_summary:
        errors.append("mutation: inconsistent or failing campaign summary")
    return errors


def run(
    root: Path,
    base: str | None,
    full: bool,
    *,
    execution_receipt: str | None = None,
    full_tests: bool = False,
) -> int:
    """Execute a trusted campaign on the staged index, excluding the receipt."""
    with tempfile.TemporaryDirectory(prefix="specmake-mutation-index-") as tmp:
        snapshot = Path(tmp).resolve()
        tree = hook_activation.git(root, "write-tree")
        entries = hook_activation.git(root, "ls-tree", "-rz", tree).split("\0")
        if any(not entry.startswith(("100644 blob ", "100755 blob ")) for entry in entries if entry):
            raise ValueError("mutation: expected regular tracked files")
        hook_activation.git(root, "checkout-index", "--all", "--prefix=" + str(snapshot) + "/")
        data = policy(snapshot)
        if data is None:
            raise ValueError("mutation: missing project policy")
        if base is None and subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"],
                                           cwd=root, stdout=subprocess.DEVNULL).returncode == 0:
            base = "HEAD"
        previous: Path | None = None
        base_revision: str | None = None
        old: dict[str, Any] | None = None
        before: dict[str, str] = {}
        faults: dict[str, Any] = {"required": [], "unmapped_subjects": [], "complete": True}
        prior_receipt: Path | None = None
        prior_bytes: bytes | None = None
        if base is not None:
            with revisions.tree(root, base) as (prev, commit):
                previous = prev
                base_revision = commit
                old = policy(previous, strict=False) if (previous / "specmake.toml").is_file() else None
                before = inputs(previous)
                after = inputs(snapshot)
                required, scope_errors = admission_scope(data, old, before, after, root=root)
                if scope_errors:
                    raise ValueError("\n".join(scope_errors))
                faults, _ = _derive_faults(previous, snapshot, data)
                prior_receipt = previous / RECEIPT if previous is not None else None
                prior_bytes = prior_receipt.read_bytes() if prior_receipt is not None and prior_receipt.is_file() else None
        else:
            after = inputs(snapshot)
            required, scope_errors = admission_scope(data, old, before, after, root=root)
            if scope_errors:
                raise ValueError("\n".join(scope_errors))
            faults, _ = _derive_faults(previous, snapshot, data)
        if faults.get("unmapped_subjects"):
            raise ValueError("\n".join(f"mutation: unmapped changed subject {s}" for s in faults["unmapped_subjects"]))
        dispositions, disposition_errors = _valid_dispositions(data, faults.get("required", []))
        if disposition_errors:
            raise ValueError("\n".join(disposition_errors))
        disposition_keys = {d["key"] for d in dispositions}
        active = []
        seen_active: set[tuple[str, str, str, str, str]] = set()
        for obligation in enrich_obligations(data, faults.get("required", [])):
            if _disposition_key(obligation.get("family"), obligation.get("subject"),
                            obligation.get("operator"), obligation.get("target"), obligation.get("kind")) in disposition_keys:
                continue
            key = _obligation_key(obligation)
            if key in seen_active:
                continue
            seen_active.add(key)
            active.append(obligation)
        current_receipt = snapshot / RECEIPT
        current_bytes = current_receipt.read_bytes() if current_receipt.is_file() else None
        full = full or (old != data) or (not required and not active and prior_bytes != current_bytes)
        if full:
            required = sorted(data["cases"])
        if not required and not active:
            print("mutation: no applicable staged changes; existing evidence retained")
            return 0
        execution_data: Mapping[str, Any] | None = None
        execution_path: str | None = None
        execution_sha: str | None = None
        candidate_receipt: Path | None = None
        if execution_receipt is not None:
            given = Path(execution_receipt)
            if given.is_absolute():
                candidate_receipt = given
            else:
                in_snapshot = snapshot / given
                candidate_receipt = in_snapshot if in_snapshot.is_file() else root / given
        else:
            for default_receipt in (
                snapshot / "metadata/provenance/execution.json",
                root / "metadata/provenance/execution.json",
                root / ".build/execution.json",
                root / ".build/receipt.json",
            ):
                if default_receipt.is_file():
                    candidate_receipt = default_receipt
                    break
        if candidate_receipt is not None and candidate_receipt.is_file():
            raw_receipt = candidate_receipt.read_bytes()
            execution_sha = sha256(raw_receipt)
            try:
                parsed_receipt = parse_unique(raw_receipt.decode("utf8"), "execution receipt")
            except (ValueError, UnicodeDecodeError) as exc:
                raise ValueError(f"mutation: invalid execution receipt: {exc}") from exc
            if not isinstance(parsed_receipt, dict):
                raise ValueError("mutation: invalid execution receipt: expected an object")
            execution_data = parsed_receipt
            if execution_receipt is not None:
                execution_path = execution_receipt
            elif candidate_receipt.is_relative_to(snapshot):
                execution_path = candidate_receipt.relative_to(snapshot).as_posix()
            elif candidate_receipt.is_relative_to(root):
                execution_path = candidate_receipt.relative_to(root).as_posix()
        receipt = campaign(
            snapshot, data, required, [],
            base=previous, obligations=faults.get("required", []),
            faults_complete=bool(faults.get("complete", True)),
            unmapped_subjects=faults.get("unmapped_subjects", []),
            full=full, full_tests=full_tests, base_revision=base_revision, base_inputs=before,
            execution_receipt=execution_data,
            execution_receipt_path=execution_path,
            execution_receipt_file_sha256=execution_sha,
        )
        if hook_activation.git(root, "write-tree") != tree:
            raise ValueError("mutation: index changed during campaign")
        path = project.local(root, RECEIPT)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as output:
                temp_path = Path(output.name)
                json.dump(receipt, output, indent=2, sort_keys=True)
                output.write("\n")
            temp_path.replace(path)
        except BaseException:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            raise
        print(json.dumps(receipt["summary"], indent=2, sort_keys=True))
        return int(not receipt["summary"]["passed"])
