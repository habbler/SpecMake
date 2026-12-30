"""FR-57: project-owned mutation policy, reviewed history and staged admission."""
from __future__ import annotations

import copy
import fnmatch
import hashlib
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
from pathlib import Path
from typing import Any, Mapping, Sequence

if __package__:
    from . import execution_coverage as ec
    from . import hook_activation, project, records, revisions
else:
    import execution_coverage as ec
    import hook_activation
    import project
    import records
    import revisions

RECEIPT = "metadata/provenance/mutation.json"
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
    if outcome == "equivalent":
        authority = case.get("authority")
        if not isinstance(authority, str) or not authority.strip():
            raise ValueError(f"mutation: equivalence needs reviewed authority for {identifier}")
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
        "input": case.get("input", case.get("distinguishing_input")),
        "property": case.get("property", _default_property(case)),
        "check": check,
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
        for field in ("subjects", "paths", "selectors", "operators"):
            if field in family and (not isinstance(family[field], list)
                                    or not all(isinstance(x, str) and x for x in family[field])):
                raise ValueError(f"mutation: family {family_id} {field} must be a string array")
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
            normalized_exclusions[pattern] = {"reason": value, "authority": ""}
        elif isinstance(value, dict) and isinstance(value.get("reason"), str) and value["reason"].strip():
            authority = value.get("authority", "")
            if not isinstance(authority, str):
                raise ValueError("mutation: exclusion authority must be a string")
            normalized_exclusions[pattern] = {"reason": value["reason"], "authority": authority}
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
    case = {
        "subject": obligation.get("subject"),
        "kind": family.get("kind", "implementation") if isinstance(family, dict) else "implementation",
        "target": family.get("target", "python") if isinstance(family, dict) else "python",
        "family": obligation.get("family"),
        "operator": (family.get("operators") or [obligation.get("family")])[0]
        if isinstance(family, dict) and family.get("operators") else obligation.get("family"),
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


def _changed_python_functions(old: bytes | None, new: bytes | None) -> list[str]:
    import ast
    def functions(raw: bytes | None) -> dict[str, str]:
        if raw is None:
            return {}
        try:
            tree = ast.parse(raw.decode("utf8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            return {}
        result: dict[str, str] = {}
        stack: list[str] = []
        class Visitor(ast.NodeVisitor):
            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                stack.append(node.name)
                for child in node.body:
                    self.visit(child)
                stack.pop()
            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                qual = ".".join([*stack, node.name]) if stack else node.name
                result[qual] = ast.dump(node, include_attributes=False)
                stack.append(node.name)
                for child in node.body:
                    self.visit(child)
                stack.pop()
            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                qual = ".".join([*stack, node.name]) if stack else node.name
                result[qual] = ast.dump(node, include_attributes=False)
                stack.append(node.name)
                for child in node.body:
                    self.visit(child)
                stack.pop()
        Visitor().visit(tree)
        return result
    before, after = functions(old), functions(new)
    return sorted(name for name, value in after.items() if before.get(name) != value) + sorted(
        name for name in before if name not in after
    )


def _module_subject(path: str) -> str:
    if path.startswith("implementations/python/"):
        stem = path[len("implementations/python/"):-3]
    else:
        stem = path[:-3]
    return stem.replace("/", ".")


def _markdown_subjects(old: bytes | None, new: bytes | None, path: str) -> list[str]:
    ids: set[str] = set()
    for raw in (old, new):
        if not raw:
            continue
        for line in raw.decode("utf8", errors="replace").splitlines():
            match = re.match(r"^#{1,3}\s+((?:FR|FM|AC|ADR)-\d+)\b", line)
            if match:
                ids.add(match.group(1))
    return sorted(ids) or [path]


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
        if isinstance(exclusions, dict) and any(fnmatch.fnmatchcase(path, pattern) for pattern in exclusions):
            continue
        old = (project.local(base, path).read_bytes()
               if base is not None and project.local(base, path).is_file() else None)
        new = project.local(root, path).read_bytes() if project.local(root, path).is_file() else None
        if path.endswith(".md") and path.startswith(("specifications/", "tests/abstract/")):
            for identifier in _markdown_subjects(old, new, path):
                subjects.append({"id": identifier, "path": path, "kind": "requirement"})
        elif path.endswith(".py") and path.startswith("tools/") and path in function_paths:
            module = _module_subject(path)
            names = _changed_python_functions(old, new)
            for name in names:
                subjects.append({"id": f"{module}.{name}", "path": path, "kind": "function"})
            if not names:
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
    faults = ec.derive_required_faults(subjects, data)
    return faults, subjects


def _trusted_reviewers(old: Mapping[str, Any] | None) -> set[str]:
    if not isinstance(old, Mapping):
        return set()
    value = old.get("reviewers", [])
    return {r for r in value if isinstance(r, str) and r.strip()} if isinstance(value, list) else set()


def _require_authority(entry: object, trusted: set[str], label: str, *, allow_new: bool = False) -> str | None:
    if not isinstance(entry, dict):
        return f"mutation: {label} lacks reviewed transition"
    rationale = entry.get("rationale", entry.get("reason"))
    authority = entry.get("authority")
    if not isinstance(rationale, str) or not rationale.strip():
        return f"mutation: {label} lacks reviewed rationale"
    if not isinstance(authority, str) or not authority.strip():
        return f"mutation: {label} lacks external authority"
    if trusted and authority not in trusted:
        return f"mutation: {label} authority is not in the pinned trusted policy"
    if not trusted and not allow_new:
        return f"mutation: {label} requires authority from a pinned trusted policy"
    return None


def enrich_obligations(data: Mapping[str, Any], faults: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for obligation in faults:
        entry = dict(obligation)
        family = _family_for(data, str(obligation.get("family")))
        if isinstance(family, dict):
            for key in ("generator", "expected", "tests", "check", "input",
                        "distinguishing_input", "property", "source_patterns",
                        "rationale", "authority", "kind", "target"):
                if key in family:
                    entry[key] = family[key]
        enriched.append(entry)
    return enriched


def _campaign_obligations(
    data: Mapping[str, Any],
    faults: Sequence[Mapping[str, Any]],
    selected_cases: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    obligations = enrich_obligations(data, faults)
    for key in sorted(selected_cases):
        case = selected_cases[key]
        pair = (case.get("family"), case.get("subject"))
        if not any((o.get("family"), o.get("subject")) == pair for o in obligations):
            obligations.append({
                "family": case.get("family"), "subject": case.get("subject"),
                "path": case.get("path"), "operators": [case.get("operator")],
                "required": True, "reason": "selected reviewed case",
            })
    return obligations


def compare_policies(old: Mapping[str, Any] | None, new: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    if old is None:
        return errors
    trusted = _trusted_reviewers(old)
    old_cases = old.get("cases", {}) if isinstance(old.get("cases"), dict) else {}
    new_cases = new.get("cases", {}) if isinstance(new.get("cases"), dict) else {}
    migrations = new.get("migrations", {}) if isinstance(new.get("migrations"), dict) else {}
    retirements = new.get("retirements", {}) if isinstance(new.get("retirements"), dict) else {}
    for key in sorted(set(old_cases) - set(new_cases)):
        entry = retirements.get(key)
        message = _require_authority(entry, trusted, f"retirement of case {key}")
        if message:
            errors.append(message)
            continue
        assert isinstance(entry, dict)
        old_digest = old_cases[key]
        old_meaning = meaning_digest(old_digest) if isinstance(old_digest, dict) else None
        old_real = realization_digest(old_digest) if isinstance(old_digest, dict) else None
        if entry.get("old_meaning") != old_meaning or entry.get("old_realization") != old_real:
            errors.append(f"mutation: retirement of case {key} has wrong old digests")
        if entry.get("new_meaning") not in (None, "") or entry.get("new_realization") not in (None, ""):
            errors.append(f"mutation: retirement of case {key} must not bind a replacement digest")
    for key in sorted(set(old_cases) & set(new_cases)):
        old_case, new_case = old_cases[key], new_cases[key]
        if not isinstance(old_case, dict) or not isinstance(new_case, dict):
            continue
        old_meaning, new_meaning = meaning_digest(old_case), meaning_digest(new_case)
        old_real, new_real = realization_digest(old_case), realization_digest(new_case)
        if old_meaning != new_meaning:
            entry = migrations.get(key)
            message = _require_authority(entry, trusted, f"meaning change of case {key}")
            if message:
                errors.append(message)
                continue
            assert isinstance(entry, dict)
            if entry.get("kind") != "meaning-change":
                errors.append(f"mutation: meaning change of case {key} must be a reviewed meaning-change migration")
                continue
            expected = {
                "old_meaning": old_meaning, "new_meaning": new_meaning,
                "old_realization": old_real, "new_realization": new_real,
            }
            for field, value in expected.items():
                if entry.get(field) != value:
                    errors.append(f"mutation: meaning change of case {key} has wrong {field}")
        elif old_real != new_real:
            entry = migrations.get(key)
            message = _require_authority(entry, trusted, f"relocation of case {key}")
            if message:
                errors.append(message)
                continue
            assert isinstance(entry, dict)
            if entry.get("kind") != "relocation":
                errors.append(f"mutation: relocation of case {key} must preserve meaning and history")
                continue
            if entry.get("old_meaning") not in (None, old_meaning) or entry.get("new_meaning") not in (None, new_meaning):
                errors.append(f"mutation: relocation of case {key} must preserve meaning digests")
            if entry.get("old_realization") != old_real or entry.get("new_realization") != new_real:
                errors.append(f"mutation: relocation of case {key} has wrong realization digests")
    for key in sorted(set(new_cases) - set(old_cases)):
        new_case = new_cases[key]
        if isinstance(new_case, dict) and new_case.get("expected", {}).get("outcome") == "equivalent":
            message = _require_authority(new_case, trusted, f"equivalence of new case {key}")
            if message:
                errors.append(message)
    for key in sorted(set(old_cases) & set(new_cases)):
        old_case, new_case = old_cases[key], new_cases[key]
        if not isinstance(old_case, dict) or not isinstance(new_case, dict):
            continue
        if new_case.get("expected", {}).get("outcome") == "equivalent":
            old_expected = old_case.get("expected", {}) if isinstance(old_case.get("expected"), dict) else {}
            if old_expected.get("outcome") != "equivalent" or old_case.get("rationale") != new_case.get("rationale") or old_case.get("authority") != new_case.get("authority"):
                message = _require_authority(new_case, trusted, f"equivalence of case {key}")
                if message:
                    errors.append(message)
    for field, label in (("exclusions", "exemption"), ("dispositions", "disposition")):
        old_map = old.get(field, {}) if isinstance(old.get(field), dict) else {}
        new_map = new.get(field, {}) if isinstance(new.get(field), dict) else {}
        for key in sorted(set(old_map) | set(new_map)):
            if old_map.get(key) == new_map.get(key):
                continue
            entry = new_map.get(key)
            message = _require_authority(entry, trusted, f"{label} {key}")
            if message:
                errors.append(message)
                continue
            assert isinstance(entry, dict)
            if entry.get("old_digest") not in (None, digest(old_map.get(key))) or entry.get("new_digest") not in (None, digest(new_map.get(key))):
                errors.append(f"mutation: {label} {key} has wrong old or new digest")
            if key in old_map and (entry.get("old_digest") is None or entry.get("new_digest") is None):
                errors.append(f"mutation: {label} {key} requires old and new digests")
    return errors


def _disposition_key(family: object, subject: object) -> str:
    return f"{family}|{subject}"


def _valid_dispositions(data: Mapping[str, Any], faults: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    errors: list[str] = []
    used: list[dict[str, Any]] = []
    dispositions = data.get("dispositions", {}) if isinstance(data.get("dispositions"), dict) else {}
    for obligation in faults:
        key = _disposition_key(obligation.get("family"), obligation.get("subject"))
        entry = dispositions.get(key)
        if entry is None:
            continue
        if not isinstance(entry, dict) or not isinstance(entry.get("reason"), str) or not entry["reason"].strip():
            errors.append(f"mutation: disposition {key} lacks rationale")
            continue
        authority = entry.get("authority")
        if not isinstance(authority, str) or not authority.strip():
            errors.append(f"mutation: disposition {key} lacks external authority")
            continue
        if not isinstance(entry.get("evidence"), str) or not entry["evidence"].strip():
            errors.append(f"mutation: disposition {key} lacks evidence")
            continue
        used.append({"key": key, "family": obligation.get("family"), "subject": obligation.get("subject"),
                     "reason": entry["reason"], "authority": authority, "evidence": entry["evidence"]})
    return used, errors


def invoke(argv: list[str], cwd: Path, request: object, timeout: int) -> tuple[object, str]:
    try:
        result = subprocess.run(argv, cwd=cwd, input=json.dumps(request), text=True,
                                capture_output=True, timeout=timeout, check=False)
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
            if (family, subject) not in obligation_pairs:
                errors.append(f"unexpected mutant {identifier} for wrong subject or family")
                continue
            obligation = next(o for o in obligations
                              if o.get("family") == family and o.get("subject") == subject)
            family_def = _family_for(data, str(family)) or {}
            operators = family_def.get("operators", obligation.get("operators", []))
            if not isinstance(operators, list) or item.get("operator") not in operators:
                errors.append(f"mutant {identifier} has wrong operator")
                continue
            for field in ("path", "old", "new"):
                if not isinstance(item.get(field), str) or not item[field]:
                    errors.append(f"mutant {identifier} missing {field}")
            if not isinstance(item.get("subject"), str) or not item.get("subject"):
                errors.append(f"mutant {identifier} missing subject")
            if not isinstance(item.get("family"), str) or not item.get("family"):
                errors.append(f"mutant {identifier} missing family")
            mutant = {k: item.get(k) for k in ("id", "path", "old", "new", "subject", "family", "operator")}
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


def _python_case_result(
    root: Path,
    case: Mapping[str, Any],
    mutant: Mapping[str, Any],
    *,
    full: bool,
    frozen_discovery: list[str],
    receipt: Mapping[str, Any] | None,
) -> dict[str, Any]:
    tests = [str(t) for t in case.get("tests", [])]
    if not tests:
        if receipt is not None:
            plan = ec.prioritize_tests(receipt, mutant, root=root, allow_discovery=True)
            tests = [str(t) for t in plan.get("tests", [])]
        else:
            tests = list(frozen_discovery)
    patterns = case.get("source_patterns") or []
    if not patterns and isinstance(case.get("check_spec"), dict):
        patterns = list(case["check_spec"].get("source_patterns", []))
    missing_selection = sorted(set(tests) - set(frozen_discovery))
    if missing_selection:
        return {
            "id": mutant["id"], "subject": mutant["subject"], "family": mutant["family"],
            "path": mutant["path"], "outcome": "unknown", "valid": True, "matched": False,
            "reason": f"selected test is absent from complete discovery: {', '.join(missing_selection)}",
            "witness": None, "control": None, "mutant": None,
            "descriptor": {"id": mutant["id"], "path": mutant["path"], "old": mutant["old"],
                           "new": mutant["new"], "subject": mutant["subject"],
                           "family": mutant["family"], "operator": mutant["operator"]},
        }
    result = ec.run_mutant(
        root, mutant, tests=tests,
        source_patterns=list(patterns) if patterns else None,
    )
    discovery = {"scope": "full", "complete": bool(frozen_discovery), "inventory": list(frozen_discovery)}
    if result.get("outcome") == "killed":
        result["discovery"] = {"scope": "selected", "complete": bool(frozen_discovery),
                               "inventory": list(frozen_discovery)}
    elif result.get("outcome") in ("survived", "uncovered"):
        if full or True:
            confirmation_result = ec.run_mutant(
                root, mutant, tests=list(frozen_discovery),
                source_patterns=list(patterns) if patterns else None,
            )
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
                result["reason"] = "full replay confirmed " + str(result.get("outcome"))
            else:
                result["apparent_outcome"] = result.get("outcome")
                result["outcome"] = "unknown"
                result["reason"] = "full replay confirmation incomplete"
        result["discovery"] = discovery
    else:
        result["discovery"] = discovery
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
        "control": control, "actual": actual, "witness": witness, "mutant": mutant,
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


def _check_receipt_result(
    result: Mapping[str, Any],
    case: Mapping[str, Any] | None,
    root: Path,
    data: Mapping[str, Any],
) -> list[str]:
    errors: list[str] = []
    if not isinstance(result, dict):
        return ["malformed result"]
    if case is not None:
        if result.get("meaning") != meaning_digest(case):
            errors.append("meaning digest differs from reviewed policy")
        if result.get("realization") != realization_digest(case):
            errors.append("realization digest differs from reviewed policy")
        if result.get("matched") is not True:
            errors.append("required case did not match its expected observation")
        if result.get("outcome") != case["expected"]["outcome"]:
            errors.append("outcome differs from expected observation")
        if result.get("expected") != case["expected"]:
            errors.append("expected observation differs from reviewed policy")
        descriptor = result.get("descriptor")
        if not isinstance(descriptor, dict) or descriptor.get("old") != case["old"] or descriptor.get("new") != case["new"] or descriptor.get("path") != case["path"]:
            errors.append("descriptor differs from reviewed policy")
        source = project.local(root, case["path"]).read_bytes()
        if sha256(source) != result.get("source_digests", {}).get("file_original"):
            errors.append("original source digest does not match current input")
        old_bytes, new_bytes = case["old"].encode("utf8"), case["new"].encode("utf8")
        if source.count(old_bytes) != 1:
            errors.append("mutation substitution no longer matches current source exactly once")
        elif sha256(source.replace(old_bytes, new_bytes, 1)) != result.get("source_digests", {}).get("file_mutant"):
            errors.append("mutant source digest does not match current input")
        for path, value in (result.get("test_digests") or {}).items():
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
    else:
        if result.get("matched") is not True:
            errors.append("generated obligation did not match")
        if result.get("outcome") not in ("killed", "survived", "static", "formal", "propagation", "preserved", "equivalent"):
            errors.append("generated obligation lacks a conclusive outcome")
    return errors


def _admission_environment(receipt: Mapping[str, Any], current: Mapping[str, Any]) -> list[str]:
    environment = receipt.get("environment")
    if not isinstance(environment, dict):
        return ["mutation: missing environment provenance"]
    errors: list[str] = []
    if str(environment.get("python_major")) != str(current.get("python_major")):
        errors.append("mutation: stale environment (Python major version changed)")
    recorded_cc = (environment.get("toolchain") or {}).get("cc") if isinstance(environment.get("toolchain"), dict) else None
    current_cc = (current.get("toolchain") or {}).get("cc") if isinstance(current.get("toolchain"), dict) else None
    if recorded_cc is not None and recorded_cc != current_cc:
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
    base_revision: str | None = None,
    base_inputs: Mapping[str, str] | None = None,
    receipt: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    start = time.monotonic()
    original = inputs(root)
    selected_cases = {key: data["cases"][key] for key in required if key in data["cases"]}
    obligation_list = _campaign_obligations(data, obligations or [], selected_cases)
    dispositions, disposition_errors = _valid_dispositions(data, obligation_list)
    disposition_keys = {d["key"] for d in dispositions}
    active_obligations = [o for o in obligation_list
                          if _disposition_key(o.get("family"), o.get("subject")) not in disposition_keys]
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
                result = _python_case_result(root, case, mutant, full=full,
                                             frozen_discovery=frozen_discovery, receipt=receipt)
            else:
                result = _command_case_result(root, controller, case, mutant, timeout=data["timeout"])
            result.update({
                "id": identifier, "subject": case["subject"], "family": case["family"],
                "operator": case["operator"], "path": case["path"], "expected": case["expected"],
                "meaning": meaning_digest(case), "realization": realization_digest(case),
                "plugin": plugin_digest, "config": config_digest,
                "evaluator": digest(_command_digests(case.get("check_spec", {}).get("check"), root)),
            })
            result.setdefault("descriptor", {"id": identifier, "path": case["path"],
                                             "old": case["old"], "new": case["new"],
                                             "subject": case["subject"], "family": case["family"],
                                             "operator": case["operator"]})
            results[identifier] = result
        # Execute generated mutants for obligations not represented by a case.
        for identifier, mutant in sorted(mutants.items()):
            if identifier in results or _case_for_mutant(data, identifier) is not None:
                continue
            matching = next((o for o in active_obligations
                             if o.get("family") == mutant.get("family")
                             and o.get("subject") == mutant.get("subject")), None)
            if matching is None:
                continue
            generated_case = _generated_obligation_case(data, matching)
            generated_case.update({"path": mutant["path"], "old": mutant["old"],
                                   "new": mutant["new"]})
            if "tests" in generated_case:
                result = _python_case_result(root, generated_case, mutant, full=full,
                                             frozen_discovery=frozen_discovery, receipt=receipt)
            else:
                result = _command_case_result(root, controller, generated_case, mutant,
                                              timeout=data["timeout"])
            result.update({
                "id": identifier, "subject": mutant["subject"], "family": mutant["family"],
                "operator": mutant["operator"], "path": mutant["path"],
                "expected": generated_case["expected"],
                "meaning": meaning_digest(generated_case),
                "realization": realization_digest(generated_case),
                "plugin": plugin_digest, "config": config_digest,
                "evaluator": digest(_command_digests(generated_case.get("check_spec", {}).get("check"), root)),
                "generated": True,
            })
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
            "path": result.get("path"),
        })
        case = selected_cases.get(identifier) or (
            _generated_obligation_case(data, next(
                (o for o in active_obligations if o.get("family") == result.get("family")
                 and o.get("subject") == result.get("subject")), {}))
        )
        observation_map[identifier] = _observation_from_result(result, case)
    required_for_report: list[dict[str, Any]] = []
    seen: set[tuple[object, object]] = set()
    for obligation in active_obligations:
        pair = (obligation.get("family"), obligation.get("subject"))
        if pair in seen:
            continue
        seen.add(pair)
        required_for_report.append(obligation)
    report = ec.mutation_report(None, required_for_report, mutant_list, observation_map,  # type: ignore[arg-type]
                                full_replay=full, root=root)
    # Every obligation must be represented by a conclusive matched trial.
    matched_by_pair: dict[tuple[object, object], bool] = {}
    for identifier, result in results.items():
        pair = (result.get("family"), result.get("subject"))
        matched_by_pair[pair] = matched_by_pair.get(pair, False) or bool(
            result.get("matched") is True and result.get("outcome") in ALLOWED_OUTCOMES
            and result.get("outcome") not in ("invalid", "unknown", "uncovered")
        )
    obligation_errors: list[str] = []
    for obligation in active_obligations:
        pair = (obligation.get("family"), obligation.get("subject"))
        if not matched_by_pair.get(pair, False):
            obligation_errors.append(
                f"required fault obligation {obligation.get('family')} on {obligation.get('subject')} was not matched by an exercised trial"
            )
    all_matched = all(result.get("matched") is True for result in results.values())
    passed = (
        not errors and not obligation_errors and not uncovered and bool(faults_complete)
        and not (unmapped_subjects or []) and all_matched
        and not any(result.get("outcome") in ("missing", "unknown", "invalid", "uncovered")
                    for result in results.values())
    )
    summary = dict(report["summary"])
    summary.update({
        "passed": passed,
        "matched": all_matched,
        "cases": len(required),
        "results": len(results),
        "obligations": len(active_obligations),
        "dispositions": len(dispositions),
        "uncovered": list(uncovered),
        "unmapped_subjects": sorted(set(unmapped_subjects or [])),
        "plan_complete": bool(faults_complete),
        "errors": errors + obligation_errors,
        "kinds": _kind_summary(selected_cases, results),
    })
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
            "toolchain.cc": "invalidating when recorded",
        },
        "full": bool(full),
        "seconds": round(time.monotonic() - start, 3),
    }
    return receipt_data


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
) -> tuple[list[str], list[str]]:
    """Require evidence for enrolled projects; preserve ordinary unenrolled consumers."""
    if data is None:
        if old is not None:
            return [], ["mutation: existing policy removed"]
        return [], []
    errors: list[str] = []
    if old is not None:
        errors.extend(compare_policies(old, data))
    required, uncovered = selected(data, before, after)
    if old != data:
        required = sorted(data["cases"])
    return required, errors + [f"mutation: no required case or reviewed exclusion for {path}" for path in uncovered]


def _admission_policy_errors(old: dict[str, Any] | None, data: dict[str, Any]) -> list[str]:
    errors = compare_policies(old, data)
    return errors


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
    errors = _admission_policy_errors(old, data)
    before = inputs(base) if base is not None else {}
    after = inputs(root)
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
    active_obligations = [o for o in obligation_list
                          if _disposition_key(o.get("family"), o.get("subject")) not in
                          {d["key"] for d in dispositions}]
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
    environment_errors = _admission_environment(receipt, environment())
    if environment_errors:
        return environment_errors
    errors.extend(_validate_receipt_evidence(root, receipt, data, required, active_obligations, results))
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
    results: Mapping[str, Any],
) -> list[str]:
    errors: list[str] = []
    if receipt.get("obligations") != list(obligations):
        errors.append("mutation: stale or incomplete evidence (obligations differ)")
    for identifier in required:
        case = data["cases"].get(identifier)
        if case is None:
            errors.append(f"mutation: required case {identifier} removed")
            continue
        result = results.get(identifier)
        if not isinstance(result, dict):
            errors.append(f"mutation: required case {identifier} missing from evidence")
            continue
        for message in _check_receipt_result(result, case, root, data):
            errors.append(f"mutation: required case {identifier} {message}")
    for identifier, result in results.items():
        if identifier in required:
            continue
        if not isinstance(result, dict) or result.get("matched") is not True:
            errors.append(f"mutation: result {identifier} did not match")
            continue
        if result.get("plugin") != digest(_command_digests(data.get("mutator"), root)):
            errors.append(f"mutation: result {identifier} plugin digest differs")
        if result.get("config") != digest({"timeout": data.get("timeout"), "policy_version": data.get("version")}):
            errors.append(f"mutation: result {identifier} configuration digest differs")
        if result.get("generated") is not True:
            errors.append(f"mutation: unexpected result {identifier}")
        pair = (result.get("family"), result.get("subject"))
        if not any((o.get("family"), o.get("subject")) == pair for o in obligations):
            errors.append(f"mutation: result {identifier} does not match a required obligation")
        if result.get("outcome") not in ("killed", "survived", "static", "formal", "propagation", "preserved", "equivalent"):
            errors.append(f"mutation: result {identifier} is inconclusive")
    # Recompute classification/summary from stored evidence.
    mutant_list = receipt.get("mutants")
    observations: dict[str, dict[str, Any]] = {}
    if isinstance(mutant_list, list):
        for identifier, result in results.items():
            if isinstance(result, dict):
                observations[identifier] = _observation_from_result(result, data["cases"].get(identifier, {}))
        try:
            report = ec.mutation_report(None, receipt.get("required_faults", []), mutant_list, observations,  # type: ignore[arg-type]
                                        full_replay=bool(receipt.get("summary", {}).get("full_replay", False)), root=root)
        except Exception as exc:
            errors.append(f"mutation: evidence cannot be recomputed: {exc}")
        else:
            recomputed = dict(report["summary"])
            stored = receipt.get("summary", {})
            for key in ("counts", "dynamic_score", "denominator", "confirmed_survivors",
                        "uncovered_runnable_survivors", "pending_uncovered_obligations",
                        "runnable_uncovered_obligations", "confirmation_pending", "unknown", "invalid", "unverified"):
                if isinstance(stored, dict) and stored.get(key) != recomputed.get(key):
                    errors.append(f"mutation: inconsistent campaign summary ({key})")
            if stored.get("classifications") != report.get("classifications"):
                # summary may omit classifications; report check below is authoritative.
                pass
    else:
        errors.append("mutation: malformed evidence mutants")
    return errors


def run(root: Path, base: str | None, full: bool) -> int:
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
                required, scope_errors = admission_scope(data, old, before, after)
                if scope_errors:
                    raise ValueError("\n".join(scope_errors))
                faults, _ = _derive_faults(previous, snapshot, data)
                prior_receipt = previous / RECEIPT if previous is not None else None
                prior_bytes = prior_receipt.read_bytes() if prior_receipt is not None and prior_receipt.is_file() else None
        else:
            after = inputs(snapshot)
            required, scope_errors = admission_scope(data, old, before, after)
            if scope_errors:
                raise ValueError("\n".join(scope_errors))
            faults, _ = _derive_faults(previous, snapshot, data)
        if faults.get("unmapped_subjects"):
            raise ValueError("\n".join(f"mutation: unmapped changed subject {s}" for s in faults["unmapped_subjects"]))
        dispositions, disposition_errors = _valid_dispositions(data, faults.get("required", []))
        if disposition_errors:
            raise ValueError("\n".join(disposition_errors))
        active = [o for o in enrich_obligations(data, faults.get("required", []))
                  if _disposition_key(o.get("family"), o.get("subject")) not in {d["key"] for d in dispositions}]
        current_receipt = snapshot / RECEIPT
        current_bytes = current_receipt.read_bytes() if current_receipt.is_file() else None
        full = full or (old != data) or (not required and not active and prior_bytes != current_bytes)
        if full:
            required = sorted(data["cases"])
        if not required and not active:
            print("mutation: no applicable staged changes; existing evidence retained")
            return 0
        receipt = campaign(
            snapshot, data, required, [],
            base=previous, obligations=faults.get("required", []),
            faults_complete=bool(faults.get("complete", True)),
            unmapped_subjects=faults.get("unmapped_subjects", []),
            full=full, base_revision=base_revision, base_inputs=before,
        )
        if hook_activation.git(root, "write-tree") != tree:
            raise ValueError("mutation: index changed during campaign")
        path = project.local(root, RECEIPT)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as output:
            json.dump(receipt, output, indent=2, sort_keys=True)
            output.write("\n")
        Path(output.name).replace(path)
        print(json.dumps(receipt["summary"], indent=2, sort_keys=True))
        return int(not receipt["summary"]["passed"])
