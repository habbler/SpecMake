"""FR-72 through FR-74. Behavioural readiness decision, repeated-review signal and pre-PR summary."""
from __future__ import annotations

import ast
import contextlib
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from . import contracts as t
    from . import development, evidence_guidance, outputs, project, records, specmake
    from .incremental import canonical
else:
    import contracts as t
    import development
    import evidence_guidance
    import outputs
    import project
    import records
    import specmake
    from incremental import canonical


# Trial advisory thresholds. They trigger inspection, not rejection or test deletion.
GROWTH_LIMITS = {
    "implementation_added_per_change": 1000,
    "implementation_added_per_file": 500,
}
SCHEMA_VERSION = 1
DELIVERED_STAGES = frozenset({"implemented", "verified", "released"})
CATEGORY_ORDER = (
    "implementation",
    "tools",
    "tests",
    "fixtures",
    "metadata",
    "generated",
    "receipts",
    "docs",
    "other",
)
GENERATED_PATTERNS = (
    "docs/*",
    "docs/**",
    "documentation/status.md",
    "documentation/catalog.md",
    "documentation/inventory.json",
    "documentation/system-views.md",
    "implementations/python/coverage.html",
    "implementations/python/handbook.html",
    "metadata/provenance/reports.json",
    "metadata/semantic.json",
    "metadata/relevance.json",
    "metadata/relevance-decisions.json",
    "metadata/relevance-evidence.json",
    "metadata/context-compilation.json",
    "ontology/semantic-index.json",
    "generated/*",
    "generated/**",
    "*.generated.*",
    "*.generated",
)
FIXTURE_PATTERNS = (
    "tests/fixtures/*",
    "tests/fixtures/**",
    "fixtures/*",
    "fixtures/**",
    "*/fixtures/*",
    "*/fixtures/**",
)
PROTECTED_VERIFIER_PATHS = (
    "implementations/python/readiness.py",
    "implementations/python/evidence_guidance.py",
    "implementations/python/change_gate.py",
    "implementations/python/mutation.py",
    "implementations/python/hook_activation.py",
    ".githooks/pre-commit",
    "tools/readiness_evidence.py",
)


def _git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    proc = subprocess.run(["git", *args], cwd=root, capture_output=True)
    if check and proc.returncode != 0:
        raise ValueError(proc.stderr.decode("utf-8", "replace").strip() or f"git {' '.join(args)} failed")
    return proc


def _resolve_commit(root: Path, ref: str) -> str:
    proc = _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    return proc.stdout.decode().strip()


def _resolve_tree(root: Path, ref: str) -> str:
    proc = _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{tree}}")
    return proc.stdout.decode().strip()


def staged_tree(root: Path) -> str:
    proc = _git(root, "write-tree")
    return proc.stdout.decode().strip()


@contextlib.contextmanager
def materialize_tree(root: Path, ref: str) -> t.Iterator[tuple[Path, str, str]]:
    """Materialize a Git tree without checkout, filters, or worktree changes."""
    tree = _resolve_tree(root, ref)
    commit_proc = _git(root, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}", check=False)
    commit = commit_proc.stdout.decode().strip() if commit_proc.returncode == 0 else tree
    entries = _git(root, "ls-tree", "-rz", tree).stdout.split(b"\0")
    with tempfile.TemporaryDirectory(prefix="specmake-readiness-") as tmp:
        base = Path(tmp).resolve()
        with subprocess.Popen(
            ["git", "cat-file", "--batch"], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as blobs:
            assert blobs.stdin is not None and blobs.stdout is not None
            try:
                for entry in entries:
                    if not entry:
                        continue
                    header, raw_path = entry.split(b"\t", 1)
                    mode, kind, oid = header.split()
                    path = Path(raw_path.decode())
                    if mode not in (b"100644", b"100755") or kind != b"blob":
                        raise ValueError(f"unsupported symlink or submodule in candidate tree: {path}")
                    if path.is_absolute() or ".." in path.parts or ".git" in path.parts:
                        raise ValueError(f"unexpected tracked path {path}")
                    blobs.stdin.write(oid + b"\n")
                    blobs.stdin.flush()
                    response = blobs.stdout.readline().split()
                    if len(response) != 3 or response[:2] != [oid, b"blob"]:
                        raise ValueError(f"unavailable blob for {path}")
                    dest = base / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with dest.open("xb") as out:
                        remaining = int(response[2])
                        while remaining:
                            chunk = blobs.stdout.read(min(remaining, 1024 * 1024))
                            if not chunk:
                                raise ValueError(f"missing bytes for {path}")
                            out.write(chunk)
                            remaining -= len(chunk)
                    if blobs.stdout.read(1) != b"\n":
                        raise ValueError(f"invalid Git object for {path}")
            finally:
                blobs.stdin.close()
                blobs.stdout.close()
            if blobs.wait() != 0:
                raise ValueError("Git object reader failed")
        yield base, commit, tree


def _load_json(snapshot: Path, rel: str) -> t.Record | None:
    path = project.local(snapshot, rel)
    if not path.is_file():
        return None
    return records.load(path)


def _area_rel(snapshot: Path) -> Path:
    _, area = project.config(snapshot)
    return area.relative_to(snapshot)


def _framework_settings(snapshot: Path) -> t.Record:
    data, _ = project.config(snapshot)
    raw_project = data.get("project")
    project_cfg: t.Record = raw_project if isinstance(raw_project, dict) else {}
    raw_framework = data.get("framework")
    framework_cfg: t.Record = raw_framework if isinstance(raw_framework, dict) else {}
    raw_readiness = data.get("readiness")
    readiness_cfg: t.Record = raw_readiness if isinstance(raw_readiness, dict) else {}
    raw_trust = data.get("trust")
    trust_cfg: t.Record = raw_trust if isinstance(raw_trust, dict) else {}
    raw_github = data.get("github")
    github_cfg: t.Record = raw_github if isinstance(raw_github, dict) else {}
    repository = str(github_cfg.get("repository", ""))
    name = str(project_cfg.get("name", ""))
    enabled = bool(project_cfg.get("framework"))
    if framework_cfg:
        enabled = enabled or bool(framework_cfg.get("enabled", True))
    if readiness_cfg.get("enabled") is True:
        enabled = True
    if readiness_cfg.get("enabled") is False:
        enabled = False
    if name.lower() == "specmake" or repository.lower().endswith("/specmake"):
        enabled = True
    rollout = (
        readiness_cfg.get("first_enforcing_revision")
        or readiness_cfg.get("enforce_from")
        or framework_cfg.get("first_enforcing_revision")
        or framework_cfg.get("enforce_from")
    )
    return {
        "enabled": bool(enabled),
        "name": name,
        "repository": repository,
        "rollout": rollout,
        "trust_policy": {
            "name": name,
            "repository": repository,
            "project_framework": project_cfg.get("framework"),
            "framework": framework_cfg,
            "readiness": readiness_cfg,
            "trust": trust_cfg,
        },
    }


def _stage_and_cases(dev: t.Record | None, fr: str) -> tuple[str | None, list[str]]:
    if not isinstance(dev, dict):
        return None, []
    reqs = dev.get("requirements", {})
    if not isinstance(reqs, dict) or fr not in reqs:
        return None, []
    row = reqs[fr]
    if not isinstance(row, list) or not row:
        return None, []
    stage = str(row[0]) if row[0] is not None else None
    cases = list(row[2]) if len(row) >= 3 and isinstance(row[2], list) else []
    return stage, [str(c) for c in cases]


def _trace_ac_to_frs(trace: t.Record, rows: t.Rows) -> dict[str, set[str]]:
    """Return FRs reachable from each AC through the accepted trace (prerequisite closure)."""
    graph: dict[str, list[str]] = {}
    for key, deps in trace.items():
        if isinstance(key, str) and isinstance(deps, list):
            graph[key] = [str(d) for d in deps]
    row_ids = {str(r["id"]) for r in rows}
    result: dict[str, set[str]] = {}
    ac_ids = {rid for rid in row_ids if rid.startswith("AC-")} | {k for k in graph if k.startswith("AC-")}
    for ac in sorted(ac_ids):
        seen: set[str] = set()
        stack = list(graph.get(ac, []))
        frs: set[str] = set()
        while stack:
            node = stack.pop()
            if node in seen:
                continue
            seen.add(node)
            if node.startswith("FR-"):
                frs.add(node)
            else:
                stack.extend(graph.get(node, []))
        if frs:
            result[ac] = frs
    return result


def _trace_direct_ac_to_frs(trace: t.Record, rows: t.Rows) -> dict[str, set[str]]:
    """Return unambiguous direct owning FRs through AC -> FM -> FR links."""
    graph: dict[str, list[str]] = {}
    for key, deps in trace.items():
        if isinstance(key, str) and isinstance(deps, list):
            graph[key] = [str(d) for d in deps]
    row_ids = {str(r["id"]) for r in rows}
    result: dict[str, set[str]] = {}
    ac_ids = {rid for rid in row_ids if rid.startswith("AC-")} | {k for k in graph if k.startswith("AC-")}
    for ac in sorted(ac_ids):
        frs: set[str] = set()
        for dep in graph.get(ac, []):
            if dep.startswith("FR-"):
                frs.add(dep)
            elif dep.startswith("FM-"):
                fm_frs = {d for d in graph.get(dep, []) if d.startswith("FR-")}
                if len(fm_frs) == 1:
                    frs.update(fm_frs)
        if frs:
            result[ac] = frs
    return result

def _declared_targets(snapshot: Path) -> list[str]:
    impl = _load_json(snapshot, "metadata/implementations.json")
    if isinstance(impl, dict) and isinstance(impl.get("targets"), dict) and impl["targets"]:
        return sorted(str(k) for k in impl["targets"])
    return ["python"]


def _claims_list(raw: t.Record | None) -> list[t.Record]:
    if not isinstance(raw, dict) or not isinstance(raw.get("claims"), list):
        return []
    return [c for c in raw["claims"] if isinstance(c, dict)]


def _claim_key(claim: t.Record) -> tuple[str, str, str]:
    return (
        str(claim.get("requirement", "")),
        str(claim.get("case", claim.get("acceptance", ""))),
        str(claim.get("target", "python")),
    )


PROMISE_FIELDS = (
    "expected_outcome", "expected_result", "expected", "observable_outcome",
    "observations", "faulty_control", "faulty_controls", "control", "controls",
    "mapped_check", "check", "checks", "prerequisites",
)


def _claim_promise(claim: t.Record) -> t.Record:
    return {key: claim[key] for key in PROMISE_FIELDS if key in claim}


def _claim_promise_changes(base_claim: t.Record, candidate_claim: t.Record) -> list[str]:
    before = _claim_promise(base_claim)
    after = _claim_promise(candidate_claim)
    keys = sorted(set(before) | set(after))
    return [key for key in keys if canonical(before.get(key)) != canonical(after.get(key))]


def _has_explicit_expected_outcome(claim: t.Record) -> bool:
    for field in ("expected_outcome", "expected_result", "expected", "observable_outcome"):
        value = claim.get(field)
        if value not in (None, "", [], {}):
            return True
    observations = claim.get("observations", [])
    if isinstance(observations, list):
        for obs in observations:
            if isinstance(obs, dict):
                for field in ("expected_outcome", "expected_result", "expected_counts", "expected_baseline"):
                    value = obs.get(field)
                    if value not in (None, "", [], {}):
                        return True
    return False


def _entry_key(entry: t.Record) -> tuple[str, str, str]:
    return (str(entry["requirement"]), str(entry["ac"]), str(entry["target"]))


def _expected_outcome(claim: t.Record) -> object:
    for field in ("expected_outcome", "expected_result", "expected", "observable_outcome"):
        if field in claim:
            return claim[field]
    observations = claim.get("observations", [])
    if isinstance(observations, list):
        for obs in observations:
            if not isinstance(obs, dict):
                continue
            for field in ("expected_outcome", "expected_result", "expected_counts", "expected_baseline"):
                if field in obs:
                    return obs[field]
    return claim.get("title", claim.get("id"))


def _mapped_checks(claim: t.Record, assessed_req: t.Record | None) -> list[str]:
    checks: list[str] = []
    for field in ("mapped_check", "check", "checks"):
        value = claim.get(field)
        if isinstance(value, str) and value.strip():
            checks.append(value)
        elif isinstance(value, list):
            checks.extend(str(v) for v in value if isinstance(v, str))
    observations = claim.get("observations", [])
    if isinstance(observations, list):
        for obs in observations:
            if not isinstance(obs, dict):
                continue
            test = obs.get("test") or obs.get("check")
            if isinstance(test, str) and test not in checks:
                checks.append(test)
            for tp in obs.get("test_paths", []) if isinstance(obs.get("test_paths"), list) else []:
                if isinstance(tp, str) and tp not in checks:
                    checks.append(tp)
    if assessed_req:
        for test in assessed_req.get("tests", []):
            if isinstance(test, str) and test not in checks:
                checks.append(test)
    return checks


def _control_specs(claim: t.Record) -> list[object]:
    raw = claim.get("faulty_control", claim.get("faulty_controls", claim.get("control", claim.get("controls"))))
    if raw is None:
        return []
    if isinstance(raw, list):
        return list(raw)
    return [raw]


def _evaluate_claim_control(
    claim: t.Record,
    eval_entry: t.Record,
    *,
    passed_tests: set[str],
    mapped_tests: set[str],
    producers: t.Records,
    ledger: t.Strings,
    ledger_available: bool,
    candidate_root: Path,
    ledger_path: Path | None,
    loaded_observations: list[t.Record] | None = None,
    requirement: str = "",
) -> t.Record:
    _loaded_observations = loaded_observations or []
    fr = str(requirement or claim.get("requirement") or "this requirement")
    cid = str(claim.get("id") or "")
    observations = claim.get("observations", [])
    obs_list = [o for o in observations if isinstance(o, dict)] if isinstance(observations, list) else []
    kinds = {str(o.get("kind")) for o in obs_list}
    if eval_entry.get("status") != "supported":
        return {
            "status": eval_entry.get("status", "pending"),
            "reason": eval_entry.get("reason", "claim is not supported"),
            "next_action": eval_entry.get("next_action"),
        }
    control_obs = [
        o for o in obs_list
        if str(o.get("kind")) in evidence_guidance.CONTROL_KINDS
        or ("faulty_control" in o and "good" in str(o)) or "expected_outcome" in o
    ]
    declared_checks: list[str] = []
    for key in ("mapped_check", "check"):
        val = claim.get(key)
        if isinstance(val, str) and val.strip():
            declared_checks.append(val.strip())
    raw_checks = claim.get("checks")
    if isinstance(raw_checks, list):
        for item in raw_checks:
            if isinstance(item, str) and item.strip():
                declared_checks.append(item.strip())
    for obs in obs_list:
        for key in ("check", "test"):
            val = obs.get(key)
            if isinstance(val, str) and val.strip():
                declared_checks.append(val.strip())
    specs = _control_specs(claim)
    for control in specs:
        if isinstance(control, str):
            if control.strip():
                declared_checks.append(control.strip())
        elif isinstance(control, dict):
            test = control.get("test") or control.get("check") or control.get("mapped_check") or control.get("name")
            if isinstance(test, str) and test.strip():
                declared_checks.append(test.strip())
            intended = control.get("intended_reason") or control.get("expected_failure") or control.get("reason")
            if not isinstance(intended, str) or not intended.strip():
                return {
                    "status": "incomplete",
                    "reason": "faulty control lacks an explicit intended failure reason",
                    "next_action": None,
                }
        else:
            return {"status": "incomplete", "reason": "malformed faulty control declaration", "next_action": None}
    if control_obs or (kinds & {"classifier_check", "unit_test"}) or specs:
        for check_name in declared_checks:
            if check_name not in mapped_tests:
                return {
                    "status": "stale",
                    "reason": f"check {check_name} is not a current mapped check for {fr}",
                    "next_action": None,
                }
    if control_obs:
        if not mapped_tests:
            return {
                "status": "pending",
                "reason": f"{fr} lacks a mapped check for behavioural claim {cid}",
                "next_action": None,
            }
        if specs and len(control_obs) < len(specs):
            return {
                "status": "pending",
                "reason": "not all declared faulty controls have independent good/faulty observations",
                "next_action": None,
            }
        # Every observation was evaluated as supported above, including producer authority and digests.
        return {"status": "supported", "reason": "good and faulty control observations verified with bound checks and authority", "next_action": None}
    if "mutation_execution" in kinds:
        counts = eval_entry.get("counts", {}) if isinstance(eval_entry.get("counts"), dict) else {}
        if counts.get("killed", 0) >= 1 and counts.get("confirmed_survivors", 0) == 0:
            return {"status": "supported", "reason": "baseline passed and mutant faulty control failed for the intended reason", "next_action": None}
        return {
            "status": "incomplete",
            "reason": "mutation execution did not include a rejected distinguishing faulty control",
            "next_action": eval_entry.get("next_action"),
        }
    if specs:
        return {
            "status": "pending",
            "reason": "faulty control declaration lacks an independently verified good/faulty observation with trusted authority",
            "next_action": {
                "summary": f"supply a trusted good/faulty control observation for {claim.get('id')}",
                "command": None,
                "effects": ["read"],
            },
        }
    return {
        "status": "incomplete",
        "reason": "missing distinguishing faulty control observation for behavioural promise",
        "next_action": {
            "summary": f"add a frozen good/faulty control observation for {claim.get('id')}",
            "command": None,
            "effects": ["read"],
        },
    }

def _exclusion_matches(
    exclusion: object,
    entry: t.Record,
    scope_digest: str,
    candidate_tree: str | None = None,
) -> tuple[bool, str]:
    if not isinstance(exclusion, dict):
        return False, "malformed exclusion"
    fr = exclusion.get("requirement", exclusion.get("fr"))
    ac = exclusion.get("case", exclusion.get("ac"))
    target = exclusion.get("target", entry["target"])
    if str(fr) != entry["requirement"] or str(ac) != entry["ac"] or str(target) not in (entry["target"], "*"):
        return False, "exclusion scope differs from required acceptance item"
    reason = exclusion.get("reason")
    authority = exclusion.get("authority", exclusion.get("approved_by", exclusion.get("approved")))
    if not isinstance(reason, str) or not reason.strip():
        return False, "exclusion lacks an approved reason"
    if not isinstance(authority, str) or not authority.strip() or authority.strip().lower() in (
        "implementer", "candidate", "self", "author", "agent"
    ):
        return False, "exclusion lacks independent approval authority"
    key_digest = outputs.sha(canonical({
        "requirement": entry["requirement"], "ac": entry["ac"], "target": entry["target"],
    }).encode("utf-8"))
    path_digest = outputs.sha(f"{entry['requirement']}/{entry['ac']}/{entry['target']}".encode("utf-8"))
    accepted_digests = {scope_digest, key_digest, path_digest}
    if candidate_tree:
        accepted_digests.add(candidate_tree)
    scope = exclusion.get("scope")
    scope_ok = False
    if isinstance(scope, dict):
        scope_ok = all(str(scope.get(k, "")) in (str(entry[k]), "*") for k in ("requirement", "ac", "target") if k in scope) and (
            str(scope.get("requirement", scope.get("fr"))) == str(entry["requirement"])
            and str(scope.get("ac", scope.get("case"))) == str(entry["ac"])
            and str(scope.get("target", entry["target"])) in (str(entry["target"]), "*")
        )
    elif isinstance(scope, str):
        scope_ok = scope in (
            f"{entry['requirement']}/{entry['ac']}/{entry['target']}",
            f"{entry['requirement']}/{entry['ac']}",
        )
    elif isinstance(scope, list):
        values = {str(x) for x in scope}
        scope_ok = str(entry["requirement"]) in values and str(entry["ac"]) in values
    supplied_digest = exclusion.get("scope_digest", exclusion.get("inputs", exclusion.get("inputs_digest")))
    if isinstance(supplied_digest, dict):
        digest_ok = (
            str(supplied_digest.get("requirement", supplied_digest.get("fr"))) == str(entry["requirement"])
            and str(supplied_digest.get("ac", supplied_digest.get("case"))) == str(entry["ac"])
            and str(supplied_digest.get("target", entry["target"])) in (str(entry["target"]), "*")
        )
        if not digest_ok:
            return False, "exclusion does not bind the exact current scope and inputs"
    elif isinstance(supplied_digest, str) and supplied_digest.strip():
        if supplied_digest not in accepted_digests:
            return False, "exclusion does not bind the exact current scope and inputs"
        scope_ok = True
    elif not scope_ok:
        return False, "exclusion lacks exact scope and input binding"
    return True, "independently approved scoped exclusion"


def _load_exclusions(snapshot: Path, area_rel: Path) -> list[object]:
    result: list[object] = []
    for rel in (
        (area_rel / "metadata/claims.json").as_posix(),
        (area_rel / "metadata/readiness-exclusions.json").as_posix(),
    ):
        try:
            raw = _load_json(snapshot, rel)
        except Exception:
            raw = None
        if isinstance(raw, dict):
            items = raw.get("exclusions", [])
            if isinstance(items, list):
                result.extend(items)
        elif isinstance(raw, list):
            result.extend(raw)
    return result


def _category_for(path: str) -> str:
    posix = path.replace("\\", "/")
    for pattern in GENERATED_PATTERNS:
        if fnmatch.fnmatchcase(posix, pattern):
            return "generated"
    if (
        "/generated/" in posix
        or posix.startswith("generated/")
        or any(part.startswith("generated") for part in posix.split("/"))
        or "generated" in posix.rsplit("/", 1)[-1].lower()
    ):
        return "generated"
    for pattern in FIXTURE_PATTERNS:
        if fnmatch.fnmatchcase(posix, pattern):
            return "fixtures"
    if posix.startswith("metadata/provenance/"):
        return "receipts"
    if posix.startswith("tools/"):
        return "tools"
    if posix.startswith("tests/"):
        return "tests"
    if posix.startswith("implementations/") or posix.startswith("src/"):
        return "implementation"
    if posix.startswith("metadata/") or posix.startswith(".agents/"):
        return "metadata"
    if (
        posix.endswith(".md")
        or posix.startswith(("documentation/", "docs/", "specifications/", "architecture/", "tests/abstract/"))
    ):
        return "docs"
    return "other"


def _parse_numstat(raw: bytes) -> list[t.Record]:
    tokens = raw.split(b"\0")
    records: list[t.Record] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if not token:
            continue
        parts = token.split(b"\t")
        if len(parts) < 3:
            continue
        added_s, deleted_s = parts[0], parts[1]
        path_bytes = parts[2]
        old_path = None
        if not path_bytes and i + 1 < len(tokens):
            old_path = tokens[i].decode("utf-8", "replace")
            path_bytes = tokens[i + 1]
            i += 2
        path = path_bytes.decode("utf-8", "replace")
        binary = added_s == b"-" or deleted_s == b"-"
        records.append({
            "path": path,
            "old_path": old_path,
            "added": 0 if binary else int(added_s),
            "deleted": 0 if binary else int(deleted_s),
            "binary": binary,
        })
    return records


def growth_summary(root: Path, base_tree: str | None, candidate_tree: str | None) -> t.Record:
    categories: dict[str, t.Record] = {
        name: {"added": 0, "deleted": 0, "files": 0, "binary_files": []} for name in CATEGORY_ORDER
    }
    largest: list[t.Record] = []
    unavailable: list[t.Record] = []
    if not base_tree or not candidate_tree:
        return {
            "available": False,
            "reason": "base and candidate trees are required for growth accounting",
            "categories": categories,
            "total": {"added": 0, "deleted": 0, "files": 0},
            "largest_implementation_files": [],
            "thresholds": dict(GROWTH_LIMITS),
            "warnings": [],
            "binary_or_unavailable": [],
        }
    proc = _git(
        root, "diff", "--numstat", "-z", "--find-renames", "--find-copies", "--no-color", "--no-ext-diff",
        base_tree, candidate_tree,
    )
    seen_paths: set[str] = set()
    binary_files: list[t.Record] = []
    for rec in _parse_numstat(proc.stdout):
        path = str(rec["path"])
        if path in seen_paths:
            continue
        seen_paths.add(path)
        category = _category_for(path)
        bucket = categories[category]
        bucket["files"] += 1
        if rec["binary"]:
            bucket["binary_files"].append(path)
            binary_files.append({"path": path, "category": category, "reason": "binary file line counts unavailable"})
        else:
            bucket["added"] += int(rec["added"])
            bucket["deleted"] += int(rec["deleted"])
        if category == "implementation" and not rec["binary"]:
            largest.append({
                "path": path,
                "added": int(rec["added"]),
                "deleted": int(rec["deleted"]),
                "renamed_from": rec.get("old_path"),
            })
    largest.sort(key=lambda item: (-item["added"], -item["deleted"], item["path"]))
    total = {
        "added": sum(int(v["added"]) for v in categories.values()),
        "deleted": sum(int(v["deleted"]) for v in categories.values()),
        "files": sum(int(v["files"]) for v in categories.values()),
    }
    warnings: list[t.Record] = []
    impl_added = int(categories["implementation"]["added"])
    if impl_added > GROWTH_LIMITS["implementation_added_per_change"]:
        warnings.append({
            "kind": "implementation_change_growth",
            "advisory": True,
            "category": "implementation",
            "added": impl_added,
            "threshold": GROWTH_LIMITS["implementation_added_per_change"],
            "message": (
                f"Implementation added {impl_added} lines across the change "
                f"(trial advisory threshold {GROWTH_LIMITS['implementation_added_per_change']})."
            ),
            "suggestion": "Consider a concrete split or reuse opportunity, or explain why one change is necessary. Never delete tests to meet a budget.",
        })
    for item in largest:
        if int(item["added"]) > GROWTH_LIMITS["implementation_added_per_file"]:
            warnings.append({
                "kind": "implementation_file_growth",
                "advisory": True,
                "category": "implementation",
                "path": item["path"],
                "added": int(item["added"]),
                "threshold": GROWTH_LIMITS["implementation_added_per_file"],
                "message": (
                    f"{item['path']} added {item['added']} implementation lines "
                    f"(trial advisory threshold {GROWTH_LIMITS['implementation_added_per_file']} per file)."
                ),
                "suggestion": "Consider splitting this file along cohesive responsibilities or reusing existing helpers. Never delete tests to meet a budget.",
            })
    return {
        "available": True,
        "categories": categories,
        "by_category": categories,
        "total": total,
        "largest_implementation_files": largest[:10],
        "largest_files": largest[:10],
        "thresholds": dict(GROWTH_LIMITS),
        "warnings": warnings,
        "binary_or_unavailable": binary_files,
        "unavailable": binary_files,
    }


def _trusted_ledger_path(root: Path, candidate_snapshot: Path, ledger_path: Path | None) -> tuple[Path | None, list[t.Record]]:
    gaps: list[t.Record] = []
    configured = ledger_path
    if configured is None:
        env = os.environ.get("SPECMAKE_TRUSTED_LEDGER")
        if env:
            configured = Path(env)
    if configured is None:
        return None, gaps
    if not configured.is_absolute():
        configured = (root / configured).resolve()
    try:
        rel = configured.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = None
    if rel is not None:
        if (candidate_snapshot / rel).exists():
            gaps.append({
                "kind": "untrusted_ledger",
                "disposition": "unverifiable",
                "reason": "candidate supplies its own producer ledger; an external trusted ledger is required",
                "path": rel,
            })
            return Path("/nonexistent-specmake-trusted-ledger"), gaps
        if rel.startswith(".build/"):
            return configured, gaps
    return configured, gaps


def _ordered_gap(gap: t.Record) -> t.Record:
    out = dict(gap)
    out.setdefault("disposition", "missing")
    out.setdefault("reason", "missing required behavioural evidence")
    out.setdefault("next_action", None)
    return out


def _scope_digest(entry: t.Record, candidate_tree: str | None, expected: object, checks: list[str]) -> str:
    return outputs.sha(canonical({
        "requirement": entry["requirement"],
        "ac": entry["ac"],
        "target": entry["target"],
        "expected_outcome": expected,
        "mapped_checks": checks,
        "candidate_tree": candidate_tree,
    }).encode("utf-8"))


def decide(state: t.Record) -> t.Record:
    """One pure decision used by guidance and admission."""
    gaps = [_ordered_gap(g) for g in state.get("blocking_gaps", [])]
    gaps.sort(key=lambda g: (
        str(g.get("requirement", "")),
        str(g.get("ac", "")),
        str(g.get("target", "")),
        str(g.get("claim", "")),
        str(g.get("kind", "")),
        str(g.get("reason", "")),
    ))
    invalid = bool(state.get("invalid"))
    overall = "invalid" if invalid else ("blocked" if gaps else "ready")
    actions: list[t.Record] = []
    seen_actions: set[str] = set()
    for gap in gaps:
        nxt = gap.get("next_action")
        if isinstance(nxt, dict):
            summary = str(nxt.get("summary", "")).strip()
            command = nxt.get("command")
        elif isinstance(nxt, str):
            summary = nxt
            command = None
        else:
            summary = ""
            command = None
        if not summary:
            target = gap.get("claim") or gap.get("ac") or gap.get("requirement") or "readiness gap"
            summary = f"resolve {gap.get('kind', 'gap')} for {target}: {gap.get('reason', '')}"
        key = canonical([summary, command, gap.get("requirement"), gap.get("ac"), gap.get("claim")])
        if key in seen_actions:
            continue
        seen_actions.add(key)
        actions.append({
            "summary": summary,
            "command": command,
            "requirement": gap.get("requirement"),
            "ac": gap.get("ac"),
            "target": gap.get("target"),
            "claim": gap.get("claim"),
            "kind": gap.get("kind"),
            "priority": "blocking",
        })
    for group in state.get("advisory_groups", []):
        route = group.get("shared_review_route") if isinstance(group, dict) else None
        if isinstance(route, dict):
            key = canonical(["shared-review", route.get("group")])
            if key not in seen_actions:
                seen_actions.add(key)
                actions.append({
                    "summary": f"inspect repeated review addition group ({group.get('kind', 'advisory')})",
                    "command": f"{route.get('command')} --group {route.get('group')}",
                    "group": group.get("kind"),
                    "priority": "advisory",
                })
    for warning in state.get("growth", {}).get("warnings", []) if isinstance(state.get("growth"), dict) else []:
        actions.append({
            "summary": warning.get("message"),
            "command": None,
            "kind": warning.get("kind"),
            "priority": "advisory",
            "suggestion": warning.get("suggestion"),
        })
    actions.sort(key=lambda a: (0 if a.get("priority") == "blocking" else 1, str(a.get("requirement") or ""), str(a.get("ac") or ""), str(a.get("summary") or "")))
    result = dict(state)
    result["overall"] = overall
    result["result"] = overall
    result["blocking_gaps"] = gaps
    result["next_actions"] = actions
    result["ready"] = overall == "ready"
    return result


def _trusted_authorization_path(
    root: Path, candidate_snapshot: Path, authorization_path: Path | None
) -> tuple[Path | None, list[t.Record]]:
    gaps: list[t.Record] = []
    configured = authorization_path
    if configured is None:
        env = os.environ.get("SPECMAKE_READINESS_AUTHORIZATION")
        if env:
            configured = Path(env)
    if configured is None:
        return None, gaps
    if not configured.is_absolute():
        configured = (root / configured).resolve()
    try:
        rel = configured.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = None
    if rel is not None and (candidate_snapshot / rel).exists():
        gaps.append({
            "kind": "untrusted_authorization",
            "disposition": "blocked",
            "reason": "candidate supplies its own readiness authorization; an external trusted controller authorization is required",
            "path": rel,
        })
        return None, gaps
    return configured, gaps


def _authorization_entries(path: Path | None) -> tuple[list[t.Record], str]:
    if path is None:
        return [], "no independent authorization was supplied"
    if not path.is_file():
        return [], "authorization file is missing"
    try:
        raw = records.load(path)
    except Exception as exc:
        return [], f"authorization file is invalid: {exc}"
    if isinstance(raw, dict):
        if raw.get("version") == 1 and isinstance(raw.get("authorizations"), list):
            items = [item for item in raw["authorizations"] if isinstance(item, dict)]
            return items, "" if items else "authorization list is empty"
        if "authority" in raw:
            return [raw], ""
        return [], "authorization file lacks versioned authorizations"
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)], ""
    return [], "authorization file has invalid shape"


def _valid_verifier_authorization(
    entries: list[t.Record],
    *,
    base_commit: str | None,
    base_tree: str | None,
    candidate_tree: str | None,
    changed_digests: dict[str, str],
) -> tuple[bool, str]:
    reasons: list[str] = []
    for entry in entries:
        authority = entry.get("authority", entry.get("approved_by", entry.get("approved")))
        reason = entry.get("reason")
        if (
            not isinstance(authority, str) or not authority.strip()
            or authority.strip().lower() in ("implementer", "candidate", "self", "author", "agent")
            or not isinstance(reason, str) or not reason.strip()
        ):
            reasons.append("authorization lacks independent authority or reason")
            continue
        entry_base = entry.get("base", entry.get("base_commit", entry.get("baseline")))
        if entry_base not in (base_commit, base_tree):
            reasons.append("authorization is stale for this base")
            continue
        entry_tree = entry.get("candidate_tree", entry.get("tree", entry.get("candidate")))
        tree_matches = bool(entry_tree) and entry_tree == candidate_tree
        raw_paths = entry.get("paths", entry.get("digests"))
        paths_match = (
            isinstance(raw_paths, dict)
            and set(str(k) for k in raw_paths) == set(changed_digests)
            and all(raw_paths.get(path) == digest for path, digest in changed_digests.items())
        )
        if not (tree_matches or paths_match):
            reasons.append("authorization does not bind the exact current candidate inputs")
            continue
        return True, "independent authorization binds exact base and candidate verifier inputs"
    return False, "; ".join(sorted(set(reasons))) or "no matching independent authorization"


def _snapshot_file_digest(snapshot: Path, rel: str) -> str | None:
    try:
        path = project.local(snapshot, rel)
    except ValueError:
        return None
    return outputs.sha(path.read_bytes()) if path.is_file() else None


def _test_file_for_name(snapshot: Path, test_name: str) -> str | None:
    module = test_name.split(".", 1)[0]
    if not module:
        return None
    for rel in (f"tests/python/{module}.py",):
        if project.local(snapshot, rel).is_file():
            return rel
    return None


def _claim_supporting_records(snapshot: Path, area_rel: Path, claim: t.Record) -> list[t.Record]:
    raw = _load_json(snapshot, (area_rel / "metadata/provenance/claims.json").as_posix())
    if not isinstance(raw, dict) or not isinstance(raw.get("observations"), list):
        return []
    cid = str(claim.get("id", ""))
    obs_ids = {
        str(o.get("id")) for o in claim.get("observations", [])
        if isinstance(o, dict) and o.get("id") is not None
    }
    matched = []
    for item in raw["observations"]:
        if not isinstance(item, dict):
            continue
        if str(item.get("claim_id")) == cid or str(item.get("observation_id")) in obs_ids:
            matched.append(item)
    return sorted(matched, key=lambda r: (str(r.get("observation_id")), str(r.get("run_id")), canonical(r)))


def _claim_supporting_inputs_changed(
    base_claim: t.Record,
    base_snap: Path,
    cand_snap: Path,
    base_area_rel: Path,
    cand_area_rel: Path,
) -> bool:
    if canonical(_claim_supporting_records(base_snap, base_area_rel, base_claim)) != canonical(
        _claim_supporting_records(cand_snap, cand_area_rel, base_claim)
    ):
        return True
    observations = base_claim.get("observations", [])
    if not isinstance(observations, list):
        return False
    for obs in observations:
        if not isinstance(obs, dict):
            continue
        if evidence_guidance.observation_binding_digests(
            base_snap, obs, str(base_claim.get("case", ""))
        ) != evidence_guidance.observation_binding_digests(
            cand_snap, obs, str(base_claim.get("case", ""))
        ):
            return True
        rel = obs.get("evaluator_path")
        if isinstance(rel, str) and rel:
            if _snapshot_file_digest(base_snap, rel) != _snapshot_file_digest(cand_snap, rel):
                return True
        for rel in obs.get("test_paths", []) if isinstance(obs.get("test_paths"), list) else []:
            if isinstance(rel, str) and rel:
                if _snapshot_file_digest(base_snap, rel) != _snapshot_file_digest(cand_snap, rel):
                    return True
        if obs.get("kind") in ("classifier_check", "unit_test") and isinstance(obs.get("test"), str):
            base_rel = _test_file_for_name(base_snap, str(obs["test"]))
            cand_rel = _test_file_for_name(cand_snap, str(obs["test"]))
            if base_rel != cand_rel:
                return True
            if base_rel and cand_rel and _snapshot_file_digest(base_snap, base_rel) != _snapshot_file_digest(cand_snap, cand_rel):
                return True
    return False


def inspect_readiness(
    root: Path,
    index: t.Index,
    *,
    baseline: str | None,
    candidate: str | None = None,
    candidate_tree: str | None = None,
    staged: bool | None = None,
    ledger_path: Path | None = None,
    authorization: Path | None = None,
    controller_verifier_digests: dict[str, str] | None = None,
    public: bool = False,
) -> t.Record:
    """Compute the pre-PR readiness summary without executing candidate code."""
    root = root.resolve()
    staged_mode = (
        (candidate is None and candidate_tree is None)
        if staged is None
        else bool(staged and candidate is None and candidate_tree is None)
    )
    invalid_reason: str | None = None
    base_commit: str | None = None
    base_tree: str | None = None
    candidate_commit: str | None = None
    resolved_tree: str | None = None
    unstaged_differences = False
    if candidate and candidate_tree:
        invalid_reason = "ambiguous comparison: choose one candidate revision or tree"
    if not baseline:
        invalid_reason = invalid_reason or "baseline revision is required for readiness comparison"
    elif staged is True and (candidate or candidate_tree):
        invalid_reason = invalid_reason or "ambiguous comparison: choose staged snapshot or candidate revision, not both"
    elif staged is False and not (candidate or candidate_tree):
        invalid_reason = invalid_reason or "ambiguous comparison: supply a candidate revision or tree when staged mode is disabled"
    if invalid_reason is None:
        try:
            base_commit = _resolve_commit(root, str(baseline))
            base_tree = _resolve_tree(root, str(baseline))
            if candidate_tree:
                resolved_tree = _resolve_tree(root, str(candidate_tree))
                try:
                    candidate_commit = _resolve_commit(root, str(candidate_tree))
                except Exception:
                    candidate_commit = resolved_tree
            elif candidate:
                try:
                    candidate_commit = _resolve_commit(root, str(candidate))
                except Exception:
                    candidate_commit = _resolve_tree(root, str(candidate))
                resolved_tree = _resolve_tree(root, str(candidate))
            else:
                resolved_tree = staged_tree(root)
                head_proc = _git(root, "rev-parse", "--verify", "HEAD", check=False)
                candidate_commit = head_proc.stdout.decode().strip() or resolved_tree
                diff_proc = _git(root, "diff", "--name-only", "--no-ext-diff", check=False)
                unstaged_differences = bool(diff_proc.stdout.strip())
        except Exception as exc:
            invalid_reason = str(exc)
    candidate_tree = resolved_tree
    if invalid_reason is not None:
        report = decide({
            "_root": str(root),
            "schema_version": SCHEMA_VERSION,
            "version": SCHEMA_VERSION,
            "base": base_commit,
            "candidate_tree": candidate_tree,
            "candidate_revision": candidate_commit,
            "staged": staged_mode,
            "unstaged_differences": unstaged_differences,
            "framework": False,
            "scope": {"required": [], "targets": [], "removed_obligations": [], "contradictions": []},
            "coverage": [],
            "blocking_gaps": [{
                "kind": "invalid_comparison",
                "disposition": "invalid",
                "reason": invalid_reason,
                "next_action": {"summary": "supply a pinned --baseline and one unambiguous candidate snapshot", "command": None},
            }],
            "advisory_groups": [],
            "growth": growth_summary(root, None, None),
            "unavailable_measurements": _unavailable_measurements(),
            "invalid": True,
            "invalid_reason": invalid_reason,
            "compared": {"base": base_commit, "candidate_tree": candidate_tree, "staged": staged_mode, "unstaged_differences": unstaged_differences},
        })
        return public_readiness(report, root=root) if public else report

    assert base_tree is not None and candidate_tree is not None
    blocking_gaps: list[t.Record] = []
    contradictions: list[t.Record] = []
    removed_obligations: list[t.Record] = []
    scope_entries: list[t.Record] = []
    coverage_items: list[t.Record] = []
    exclusions_applied: list[t.Record] = []
    trusted_gaps: list[t.Record] = []

    with materialize_tree(root, base_tree) as (base_snap, _bc, _bt), \
            materialize_tree(root, candidate_tree) as (cand_snap, _cc, _ct):
        try:
            base_cfg_data, _ = project.config(base_snap)
            cand_cfg_data, _ = project.config(cand_snap)
            base_fw = _framework_settings(base_snap)
            cand_fw = _framework_settings(cand_snap)
        except Exception as exc:
            return decide({
                "schema_version": SCHEMA_VERSION,
                "version": SCHEMA_VERSION,
                "base": base_commit,
                "candidate_tree": candidate_tree,
                "candidate_revision": candidate_commit,
                "staged": staged_mode,
                "unstaged_differences": unstaged_differences,
                "framework": False,
                "scope": {"required": [], "targets": [], "removed_obligations": [], "contradictions": []},
                "coverage": [],
                "blocking_gaps": [{
                    "kind": "missing_scope_input",
                    "disposition": "blocked",
                    "reason": f"cannot read project configuration: {exc}",
                    "next_action": {"summary": "repair the trusted project configuration", "command": None},
                }],
                "advisory_groups": [],
                "growth": growth_summary(root, base_tree, candidate_tree),
                "unavailable_measurements": _unavailable_measurements(),
                "compared": {"base": base_commit, "candidate_tree": candidate_tree, "staged": staged_mode, "unstaged_differences": unstaged_differences},
            })

        framework_enabled = bool(base_fw["enabled"] or cand_fw["enabled"])
        if base_fw["trust_policy"] != cand_fw["trust_policy"] and base_fw["enabled"]:
            blocking_gaps.append({
                "kind": "trust_policy_changed",
                "disposition": "blocked",
                "reason": "candidate changes framework readiness or trust configuration; trusted base policy remains controlling",
                "next_action": {"summary": "resolve the trust policy change independently before relying on candidate evidence", "command": None},
            })
        if (base_snap / "implementations/python/readiness.py").is_file():
            changed_verifier = []
            changed_verifier_digests: dict[str, str] = {}
            for rel in PROTECTED_VERIFIER_PATHS:
                b = base_snap / rel
                c = cand_snap / rel
                if b.is_file() != c.is_file() or (b.is_file() and b.read_bytes() != c.read_bytes()):
                    changed_verifier.append(rel)
                    changed_verifier_digests[rel] = outputs.sha(c.read_bytes()) if c.is_file() else "missing"
            if changed_verifier:
                base_protected: frozenset[str] | None = None
                try:
                    base_tree_ast = ast.parse((base_snap / "implementations/python/readiness.py").read_text(encoding="utf-8"))
                except (OSError, SyntaxError, UnicodeDecodeError):
                    base_tree_ast = None
                if base_tree_ast is not None:
                    for stmt in base_tree_ast.body:
                        if not isinstance(stmt, ast.Assign):
                            continue
                        if not any(
                            isinstance(target, ast.Name) and target.id == "PROTECTED_VERIFIER_PATHS"
                            for target in stmt.targets
                        ):
                            continue
                        if isinstance(stmt.value, (ast.Tuple, ast.List)) and all(
                            isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            for elt in stmt.value.elts
                        ):
                            base_protected = frozenset(
                                elt.value
                                for elt in stmt.value.elts
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            )
                            break
                readiness_approved = (
                    isinstance(controller_verifier_digests, dict)
                    and "implementations/python/readiness.py" in changed_verifier_digests
                    and controller_verifier_digests.get("implementations/python/readiness.py")
                    == changed_verifier_digests["implementations/python/readiness.py"]
                )
                required_controller_paths = (
                    [rel for rel in changed_verifier if rel in base_protected]
                    if readiness_approved and base_protected is not None
                    else changed_verifier
                )
                controller_approved = (
                    isinstance(controller_verifier_digests, dict)
                    and bool(required_controller_paths)
                    and all(
                        isinstance(controller_verifier_digests.get(rel), str)
                        and controller_verifier_digests.get(rel) == changed_verifier_digests[rel]
                        for rel in required_controller_paths
                    )
                )
                if not controller_approved:
                    auth_path, auth_gaps = _trusted_authorization_path(root, cand_snap, authorization)
                    blocking_gaps.extend(auth_gaps)
                    if not auth_gaps:
                        entries, auth_problem = _authorization_entries(auth_path)
                        if not entries:
                            blocking_gaps.append({
                                "kind": "verifier_self_authorization",
                                "disposition": "blocked",
                                "reason": "candidate modifies trusted readiness verifier inputs without independent authority: "
                                          + ", ".join(changed_verifier) + f" ({auth_problem})",
                                "next_action": {"summary": "obtain an independent trusted authorization bound to the exact verifier change", "command": None},
                                "paths": changed_verifier,
                            })
                        else:
                            valid_auth, auth_reason = _valid_verifier_authorization(
                                entries,
                                base_commit=base_commit,
                                base_tree=base_tree,
                                candidate_tree=candidate_tree,
                                changed_digests=changed_verifier_digests,
                            )
                            if not valid_auth:
                                blocking_gaps.append({
                                    "kind": "stale_verifier_authorization",
                                    "disposition": "stale",
                                    "reason": "verifier change authorization is missing, self-authored or stale: "
                                              + auth_reason + " (" + ", ".join(changed_verifier) + ")",
                                    "next_action": {"summary": "supply independent authorization bound to the exact current verifier inputs", "command": None},
                                    "paths": changed_verifier,
                                })

        base_area_rel = _area_rel(base_snap)
        cand_area_rel = _area_rel(cand_snap)
        try:
            base_dev = _load_json(base_snap, (base_area_rel / "metadata/development.json").as_posix())
            cand_dev = _load_json(cand_snap, (cand_area_rel / "metadata/development.json").as_posix())
            base_trace = _load_json(base_snap, (base_area_rel / "metadata/dependencies/trace.json").as_posix())
            cand_trace = _load_json(cand_snap, (cand_area_rel / "metadata/dependencies/trace.json").as_posix())
        except Exception as exc:
            blocking_gaps.append({
                "kind": "missing_scope_input",
                "disposition": "blocked",
                "reason": f"invalid development map or trace input: {exc}",
                "next_action": {"summary": "repair development mapping and accepted trace inputs", "command": None},
            })
            base_dev = base_dev if isinstance(locals().get("base_dev"), dict) else {}
            cand_dev = cand_dev if isinstance(locals().get("cand_dev"), dict) else {}
            base_trace = base_trace if isinstance(locals().get("base_trace"), dict) else {}
            cand_trace = cand_trace if isinstance(locals().get("cand_trace"), dict) else {}

        if not isinstance(cand_dev, dict):
            blocking_gaps.append({
                "kind": "missing_scope_input",
                "disposition": "blocked",
                "reason": "candidate metadata/development.json is missing or invalid",
                "next_action": {"summary": "restore the development mapping before delivery", "command": None},
            })
            cand_dev = {}
        if not isinstance(cand_trace, dict):
            blocking_gaps.append({
                "kind": "missing_scope_input",
                "disposition": "blocked",
                "reason": "candidate metadata/dependencies/trace.json is missing or invalid",
                "next_action": {"summary": "restore the accepted trace before delivery", "command": None},
            })
            cand_trace = {}
        if not isinstance(base_dev, dict):
            blocking_gaps.append({
                "kind": "missing_scope_input",
                "disposition": "blocked",
                "reason": "trusted base metadata/development.json is missing or invalid",
                "next_action": {"summary": "restore the trusted base development mapping before comparison", "command": None},
            })
            base_dev = {}
        if not isinstance(base_trace, dict):
            blocking_gaps.append({
                "kind": "missing_scope_input",
                "disposition": "blocked",
                "reason": "trusted base metadata/dependencies/trace.json is missing or invalid",
                "next_action": {"summary": "restore the trusted base accepted trace before comparison", "command": None},
            })
            base_trace = {}

        try:
            with evidence_guidance._inspection():
                base_rows = specmake.index(base_snap) if base_trace else []
                cand_rows = specmake.index(cand_snap) if cand_trace else []
        except Exception as exc:
            blocking_gaps.append({
                "kind": "missing_scope_input",
                "disposition": "blocked",
                "reason": f"cannot index candidate scope inputs: {exc}",
                "next_action": {"summary": "repair clauses, trace links or metadata before readiness", "command": None},
            })
            base_rows, cand_rows = [], []
        base_ac_map = _trace_ac_to_frs(base_trace, base_rows)
        cand_ac_map = _trace_ac_to_frs(cand_trace, cand_rows)
        base_direct_map = _trace_direct_ac_to_frs(base_trace, base_rows)
        cand_direct_map = _trace_direct_ac_to_frs(cand_trace, cand_rows)
        cand_row_ids = {str(r["id"]) for r in cand_rows}
        base_row_ids = {str(r["id"]) for r in base_rows}

        base_claims_raw = _load_json(base_snap, (base_area_rel / "metadata/claims.json").as_posix())
        cand_claims_raw = _load_json(cand_snap, (cand_area_rel / "metadata/claims.json").as_posix())
        base_claims = _claims_list(base_claims_raw)
        cand_claims = _claims_list(cand_claims_raw)
        cand_claim_by_id = {str(c.get("id")): c for c in cand_claims if isinstance(c.get("id"), str)}
        base_claim_by_id = {str(c.get("id")): c for c in base_claims if isinstance(c.get("id"), str)}

        targets = sorted(set(_declared_targets(cand_snap)) | {str(c.get("target", "python")) for c in base_claims} | {str(c.get("target", "python")) for c in cand_claims})

        # Resolve trusted authority early so base and candidate claims can be compared.
        effective_ledger, ledger_gaps = _trusted_ledger_path(root, cand_snap, ledger_path)
        trusted_gaps.extend(ledger_gaps)
        blocking_gaps.extend(ledger_gaps)
        base_eval_by_id: t.Records = {}
        cand_eval_by_id: t.Records = {}
        if base_claims:
            try:
                base_eval = evidence_guidance.evaluate_claims(
                    base_snap, base_rows, ledger_path=effective_ledger
                )
                base_eval_by_id = {str(c.get("claim")): c for c in base_eval.get("claims", []) if isinstance(c, dict)}
            except Exception:
                base_eval_by_id = {}
        if cand_claims:
            try:
                cand_eval = evidence_guidance.evaluate_claims(
                    cand_snap, cand_rows, ledger_path=effective_ledger
                )
                cand_eval_by_id = {str(c.get("claim")): c for c in cand_eval.get("claims", []) if isinstance(c, dict)}
            except Exception:
                cand_eval_by_id = {}

        if framework_enabled:
            base_req_keys = set(base_dev.get("requirements", {})) if isinstance(base_dev.get("requirements"), dict) else set()
            cand_req_keys = set(cand_dev.get("requirements", {})) if isinstance(cand_dev.get("requirements"), dict) else set()
            all_frs = sorted(k for k in (base_req_keys | cand_req_keys) if str(k).startswith("FR-"))
            required_map: dict[tuple[str, str], t.Record] = {}

            def add_required(fr: str, ac: str, origin: str, base_stage: str | None = None, cand_stage: str | None = None) -> None:
                key = (fr, ac)
                if key not in required_map:
                    required_map[key] = {
                        "requirement": fr,
                        "ac": ac,
                        "origin": origin,
                        "base_stage": base_stage,
                        "candidate_stage": cand_stage,
                    }
                else:
                    # Preserve earliest/newly delivered origin but record enrolled status.
                    if origin == "enrolled" and required_map[key]["origin"] != "enrolled":
                        required_map[key]["enrolled"] = True

            for fr in all_frs:
                base_stage, base_cases = _stage_and_cases(base_dev, fr)
                cand_stage, cand_cases = _stage_and_cases(cand_dev, fr)
                base_trace_acs = {ac for ac, frs in base_direct_map.items() if fr in frs}
                cand_trace_acs = {ac for ac, frs in cand_direct_map.items() if fr in frs}
                base_acs = set(base_cases) | base_trace_acs
                cand_acs = set(cand_cases) | cand_trace_acs
                delivered_now = cand_stage in DELIVERED_STAGES
                delivered_before = base_stage in DELIVERED_STAGES
                scoped_fr = (
                    (delivered_now and (fr not in base_req_keys or not delivered_before))
                    or (delivered_now and delivered_before and bool(cand_acs - base_acs))
                    or any(_claim_key(c)[0] == fr for c in base_claims + cand_claims)
                )
                if fr in cand_req_keys and scoped_fr:
                    if len(cand_cases) != len(set(cand_cases)):
                        dup = sorted({c for c in cand_cases if cand_cases.count(c) > 1})
                        contradictions.append({
                            "requirement": fr,
                            "kind": "duplicate_acceptance_mapping",
                            "reason": f"{fr} development mapping contains duplicate acceptance IDs: {', '.join(dup)}",
                        })
                    for ac in cand_cases:
                        if ac not in cand_row_ids:
                            contradictions.append({
                                "requirement": fr, "ac": ac, "kind": "unknown_acceptance",
                                "reason": f"{fr} maps unknown acceptance ID {ac}",
                            })
                        frs = cand_ac_map.get(ac)
                        if frs is None or fr not in frs:
                            contradictions.append({
                                "requirement": fr, "ac": ac, "kind": "contradictory_mapping",
                                "reason": f"{fr} development mapping claims {ac}, but accepted trace does not reach {fr}",
                            })
                    for ac in cand_trace_acs - set(cand_cases):
                        contradictions.append({
                            "requirement": fr, "ac": ac, "kind": "missing_development_mapping",
                            "reason": f"accepted trace directly maps {ac} to {fr}, but the development map does not list it",
                        })
                if delivered_now and (fr not in base_req_keys or not delivered_before):
                    origin = "new_fr" if fr not in base_req_keys else "entering_implemented"
                    if not cand_acs:
                        blocking_gaps.append({
                            "requirement": fr,
                            "kind": "empty_acceptance_scope",
                            "disposition": "missing",
                            "reason": f"{fr} is delivered without any applicable acceptance case",
                            "next_action": {"summary": f"declare acceptance cases for {fr}", "command": None},
                        })
                    for ac in sorted(cand_acs):
                        add_required(fr, ac, origin, base_stage, cand_stage)
                elif delivered_now and delivered_before:
                    for ac in sorted(cand_acs - base_acs):
                        add_required(fr, ac, "new_ac", base_stage, cand_stage)

            # Carry forward enrolled claims in current scope or with changed/removed obligations.
            # Unchanged legacy claims on unchanged delivered FRs are grandfathered.
            for base_claim in base_claims:
                fr, ac, target = _claim_key(base_claim)
                claim_id = str(base_claim.get("id"))
                if not fr or not ac or not claim_id:
                    continue
                candidate_claim = cand_claim_by_id.get(claim_id)
                changed_definition = (
                    candidate_claim is None
                    or _claim_key(candidate_claim) != _claim_key(base_claim)
                    or bool(_claim_promise_changes(base_claim, candidate_claim))
                )
                removed_parts: list[str] = []
                if ac not in cand_row_ids:
                    removed_parts.append("specification clause")
                if fr not in cand_req_keys:
                    removed_parts.append("development requirement mapping")
                else:
                    _st, cand_cases = _stage_and_cases(cand_dev, fr)
                    if ac not in cand_cases:
                        removed_parts.append("development acceptance mapping")
                    if fr not in cand_ac_map.get(ac, set()):
                        removed_parts.append("accepted trace link")
                in_scope = (fr, ac) in required_map
                base_result = base_eval_by_id.get(claim_id)
                cand_result = cand_eval_by_id.get(claim_id)
                evidence_changed = (
                    canonical(base_result) != canonical(cand_result)
                    or _claim_supporting_inputs_changed(
                        base_claim, base_snap, cand_snap, base_area_rel, cand_area_rel
                    )
                )
                if in_scope or changed_definition or removed_parts or evidence_changed:
                    if (fr, ac) not in required_map:
                        origin = "enrolled_evidence" if evidence_changed and not (changed_definition or removed_parts) else "enrolled"
                        add_required(fr, ac, origin, None, None)
                    required_map[(fr, ac)].setdefault("enrolled_claim_ids", set())
                    required_map[(fr, ac)]["enrolled_claim_ids"].add(claim_id)

            # Candidate claim removals and removed dev/trace/spec obligations.
            for claim_id, base_claim in sorted(base_claim_by_id.items()):
                if claim_id not in cand_claim_by_id:
                    fr, ac, target = _claim_key(base_claim)
                    removed_obligations.append({
                        "requirement": fr, "ac": ac, "target": target, "claim": claim_id,
                        "reason": f"enrolled claim {claim_id} was removed from candidate configuration",
                    })
                else:
                    candidate_claim = cand_claim_by_id[claim_id]
                    if _claim_key(base_claim) != _claim_key(candidate_claim):
                        fr, ac, target = _claim_key(base_claim)
                        removed_obligations.append({
                            "requirement": fr, "ac": ac, "target": target, "claim": claim_id,
                            "reason": f"enrolled claim {claim_id} changed its requirement, acceptance case or target",
                        })
                    else:
                        changed_fields = _claim_promise_changes(base_claim, candidate_claim)
                        if changed_fields:
                            fr, ac, target = _claim_key(base_claim)
                            removed_obligations.append({
                                "requirement": fr, "ac": ac, "target": target, "claim": claim_id,
                                "kind": "stale_claim_definition",
                                "reason": f"enrolled claim {claim_id} changed {', '.join(changed_fields)} without independent review",
                            })
            for (fr, ac), meta in sorted(required_map.items()):
                if meta.get("origin") == "enrolled" or meta.get("enrolled_claim_ids"):
                    missing_parts = []
                    if ac not in cand_row_ids:
                        missing_parts.append("specification clause")
                    if fr not in cand_req_keys:
                        missing_parts.append("development requirement mapping")
                    else:
                        _st, cand_cases = _stage_and_cases(cand_dev, fr)
                        if ac not in cand_cases:
                            missing_parts.append("development acceptance mapping")
                        if fr not in cand_ac_map.get(ac, set()):
                            missing_parts.append("accepted trace link")
                    if missing_parts:
                        removed_obligations.append({
                            "requirement": fr, "ac": ac,
                            "reason": f"enrolled obligation {fr}/{ac} lost its {' and '.join(missing_parts)}",
                        })
            if removed_obligations:
                for item in removed_obligations:
                    blocking_gaps.append({
                        "requirement": item.get("requirement"),
                        "ac": item.get("ac"),
                        "target": item.get("target"),
                        "claim": item.get("claim"),
                        "kind": item.get("kind", "removed_obligation"),
                        "disposition": "stale" if item.get("kind") == "stale_claim_definition" else "missing",
                        "reason": item["reason"],
                        "next_action": {"summary": f"restore or independently retire {item.get('requirement')}/{item.get('ac')}", "command": None},
                    })
            for contradiction in contradictions:
                blocking_gaps.append({
                    "requirement": contradiction.get("requirement"),
                    "ac": contradiction.get("ac"),
                    "kind": contradiction["kind"],
                    "disposition": "blocked",
                    "reason": contradiction["reason"],
                    "next_action": {"summary": "reconcile development mapping with accepted trace", "command": None},
                })

            # Expand required entries over targets.
            for (fr, ac), meta in sorted(required_map.items()):
                for target in targets:
                    scope_entries.append({
                        "requirement": fr,
                        "ac": ac,
                        "target": target,
                        "origin": meta.get("origin"),
                        "base_stage": meta.get("base_stage"),
                        "candidate_stage": meta.get("candidate_stage"),
                        "enrolled_claim_ids": sorted(meta.get("enrolled_claim_ids", [])),
                    })

        # Claims evaluation on candidate snapshot; unstaged edits cannot participate.
        evaluated: t.Record = {"configured": False, "claims": [], "by_requirement": {}, "definitions": {}}
        assessed_reqs: t.Records = {}
        passed_tests: set[str] = set()
        if cand_claims_raw is not None or (cand_snap / (cand_area_rel / "metadata/claims.json")).exists():
            try:
                groups: t.Records = {}
                with evidence_guidance._inspection():
                    cand_rows = specmake.index(cand_snap, interventions=groups)
                    holder: t.Record = {}
                    assessed = development.assess(
                        cand_snap, cand_rows, groups, claim_ledger=effective_ledger, claim_results=holder
                    )
                    evaluated = holder if holder else evidence_guidance.evaluate_claims(
                        cand_snap, cand_rows, ledger_path=effective_ledger
                    )
                    assessed_reqs = assessed.get("requirements", {})
                    receipt_path = project.local(cand_snap, (cand_area_rel / "metadata/provenance/tests.json").as_posix())
                    test_record = records.load(receipt_path) if receipt_path.is_file() else {}
                    dev_path = project.local(cand_snap, (cand_area_rel / "metadata/development.json").as_posix())
                    dev_cfg = records.load(dev_path) if dev_path.is_file() else {}
                    current_receipt = test_record.get("inputs") == development.inputs(cand_snap, dev_cfg, cand_rows)
                    if current_receipt and test_record.get("result") == "passed":
                        passed_tests = set(test_record.get("passed", []))
            except Exception as exc:
                blocking_gaps.append({
                    "kind": "invalid_claims_configuration",
                    "disposition": "blocked",
                    "reason": f"invalid behavioural claims configuration: {exc}",
                    "next_action": {"summary": "repair metadata/claims.json", "command": None},
                })
        if cand_claims_raw is None and base_claims:
            blocking_gaps.append({
                "kind": "removed_claims_configuration",
                "disposition": "missing",
                "reason": "candidate removed metadata/claims.json while enrolled obligations existed at the trusted base",
                "next_action": {"summary": "restore the enrolled claims configuration", "command": None},
            })

        eval_by_id = {str(c.get("claim")): c for c in evaluated.get("claims", []) if isinstance(c, dict)}
        cand_defs = evaluated.get("definitions", {}) if isinstance(evaluated.get("definitions"), dict) else {}
        if not cand_defs:
            cand_defs = {str(c.get("id")): c for c in cand_claims if isinstance(c.get("id"), str)}

        base_exclusions = _load_exclusions(base_snap, base_area_rel)
        cand_exclusions = _load_exclusions(cand_snap, cand_area_rel)
        # Candidate-authored exclusions are never trusted; only baseline-approved records apply.
        for exc_item in cand_exclusions:
            if isinstance(exc_item, dict):
                key_fr = exc_item.get("requirement", exc_item.get("fr"))
                key_ac = exc_item.get("case", exc_item.get("ac"))
                if not any(
                    isinstance(b, dict)
                    and str(b.get("requirement", b.get("fr"))) == str(key_fr)
                    and str(b.get("case", b.get("ac"))) == str(key_ac)
                    and canonical(b) == canonical(exc_item)
                    for b in base_exclusions
                ):
                    blocking_gaps.append({
                        "requirement": key_fr,
                        "ac": key_ac,
                        "kind": "unapproved_exclusion",
                        "disposition": "blocked",
                        "reason": "candidate-authored exclusion lacks independent baseline approval",
                        "next_action": {"summary": f"obtain independent approval for excluding {key_fr}/{key_ac}", "command": None},
                    })

        producers = {}
        if isinstance(cand_claims_raw, dict) and isinstance(cand_claims_raw.get("producers"), dict):
            producers = cand_claims_raw["producers"]
        observations, ledger_map, ledger_available = evidence_guidance.load_observations(cand_snap, ledger_path=effective_ledger)

        for entry in scope_entries:
            fr, ac, target = entry["requirement"], entry["ac"], entry["target"]
            expected_for_entry = None
            checks_for_entry: list[str] = []
            scope_digest = _scope_digest(entry, candidate_tree, expected_for_entry, checks_for_entry)
            excluded = False
            for base_exc in base_exclusions:
                ok, why = _exclusion_matches(base_exc, entry, scope_digest, candidate_tree)
                if ok:
                    excluded = True
                    exclusions_applied.append({
                        "requirement": fr, "ac": ac, "target": target,
                        "reason": base_exc.get("reason") if isinstance(base_exc, dict) else why,
                        "authority": base_exc.get("authority", base_exc.get("approved_by")) if isinstance(base_exc, dict) else None,
                    })
                    coverage_items.append({
                        "claim": None,
                        "requirement": fr,
                        "ac": ac,
                        "target": target,
                        "expected_outcome": None,
                        "mapped_check": None,
                        "evidence_reference": None,
                        "disposition": "excluded",
                        "reason": f"independently approved exclusion: {why}",
                        "next_action": None,
                    })
                    break
            if excluded:
                continue

            matching_claims = [
                c for c in cand_defs.values()
                if isinstance(c, dict)
                and str(c.get("requirement")) == fr
                and str(c.get("case")) == ac
                and str(c.get("target", "python")) in (target, "*")
            ]
            matching_claims.sort(key=lambda c: str(c.get("id")))
            enrolled_ids = entry.get("enrolled_claim_ids", [])
            for enrolled_id in enrolled_ids:
                if enrolled_id not in cand_defs:
                    blocking_gaps.append({
                        "requirement": fr, "ac": ac, "target": target, "claim": enrolled_id,
                        "kind": "removed_enrolled_claim",
                        "disposition": "missing",
                        "reason": f"enrolled claim {enrolled_id} for {fr}/{ac} is absent from candidate coverage",
                        "next_action": {"summary": f"restore enrolled claim {enrolled_id} for {fr}/{ac}", "command": None},
                    })
            if not matching_claims:
                reason = f"no behavioural claim covers {fr}/{ac} for target {target}"
                blocking_gaps.append({
                    "requirement": fr,
                    "ac": ac,
                    "target": target,
                    "claim": None,
                    "kind": "uncovered_acceptance",
                    "disposition": "missing",
                    "reason": reason,
                    "next_action": {
                        "summary": f"add an explicit behavioural claim with expectation and faulty control for {fr}/{ac} ({target})",
                        "command": None,
                    },
                })
                coverage_items.append({
                    "claim": None,
                    "requirement": fr,
                    "ac": ac,
                    "target": target,
                    "expected_outcome": None,
                    "mapped_check": None,
                    "evidence_reference": None,
                    "disposition": "missing",
                    "reason": reason,
                    "next_action": f"declare a behavioural claim for {fr}/{ac}",
                })
                continue
            for claim in matching_claims:
                cid = str(claim.get("id"))
                eval_entry = eval_by_id.get(cid, {
                    "claim": cid,
                    "status": "unverifiable",
                    "reason": "claim was not evaluated",
                    "evidence_references": [],
                    "next_action": None,
                })
                expected = _expected_outcome(claim)
                mapped = _mapped_checks(claim, assessed_reqs.get(fr))
                checks_for_entry = mapped
                disposition = str(eval_entry.get("status", "pending"))
                reason = str(eval_entry.get("reason", ""))
                next_action = eval_entry.get("next_action")
                enrolled_claim = base_claim_by_id.get(cid)
                raw_candidate_claim = cand_claim_by_id.get(cid, claim)
                if enrolled_claim is not None:
                    changed_fields = _claim_promise_changes(enrolled_claim, raw_candidate_claim)
                    if changed_fields:
                        disposition = "stale"
                        reason = f"enrolled claim {cid} changed {', '.join(changed_fields)} without independent review"
                        next_action = {"summary": f"obtain independent review for the changed {cid} expectation or control", "command": None}
                if not _has_explicit_expected_outcome(claim):
                    disposition = "pending" if disposition == "supported" else disposition
                    if disposition == "pending":
                        reason = "claim lacks an explicit frozen expected observable outcome"
                        next_action = {"summary": f"freeze expected_outcome for {cid}", "command": None}
                missing_bindings: list[str] = []
                for obs in claim.get("observations", []) if isinstance(claim.get("observations"), list) else []:
                    if isinstance(obs, dict):
                        absent = evidence_guidance.missing_required_bindings(obs, str(claim.get("case", "")))
                        if absent:
                            missing_bindings.append(f"{obs.get('id', 'observation')} lacks {', '.join(absent)}")
                if missing_bindings:
                    disposition = "pending" if disposition == "supported" else disposition
                    reason = "claim lacks required clause/implementation bindings: " + "; ".join(missing_bindings)
                    next_action = {"summary": f"bind {cid} to its governing clause and implementation inputs", "command": None}
                # Reject unrelated passing tests used as classifier evidence.
                for obs in claim.get("observations", []) if isinstance(claim.get("observations"), list) else []:
                    if isinstance(obs, dict) and obs.get("kind") in ("classifier_check", "unit_test"):
                        test_name = obs.get("test") or obs.get("check")
                        mapped_fr_tests = set(assessed_reqs.get(fr, {}).get("tests", []))
                        if isinstance(test_name, str) and test_name.strip() and test_name.strip() not in mapped_fr_tests:
                            disposition = "unverifiable"
                            reason = f"check {test_name.strip()} is not a current mapped check for {fr}"
                            next_action = {"summary": f"bind {cid} to a mapped check for {fr}/{ac}", "command": None}
                            break
                if disposition == "supported":
                    control = _evaluate_claim_control(
                        claim,
                        eval_entry,
                        passed_tests=passed_tests,
                        mapped_tests=set(assessed_reqs.get(fr, {}).get("tests", [])),
                        producers=producers,
                        ledger=ledger_map,
                        ledger_available=ledger_available,
                        candidate_root=cand_snap,
                        ledger_path=effective_ledger,
                        loaded_observations=observations,
                        requirement=fr,
                    )
                    if control.get("status") != "supported":
                        raw_control_status = str(control.get("status", "incomplete"))
                        disposition = {
                            "inconclusive": "unverifiable",
                            "incomplete": "pending",
                        }.get(raw_control_status, raw_control_status)
                        reason = str(control.get("reason", "faulty control not verified"))
                        next_action = control.get("next_action") or next_action
                evidence_refs = eval_entry.get("evidence_references", [])
                if not evidence_refs:
                    evidence_refs = [f"claims:{cid}"] if disposition != "missing" else []
                item = {
                    "claim": cid,
                    "requirement": fr,
                    "ac": ac,
                    "target": target,
                    "expected_outcome": expected,
                    "mapped_check": mapped[0] if mapped else None,
                    "mapped_checks": mapped,
                    "evidence_reference": evidence_refs[0] if evidence_refs else None,
                    "evidence_references": list(evidence_refs),
                    "disposition": disposition,
                    "status": disposition,
                    "reason": reason or ("all required observations and controls verified" if disposition == "supported" else "evidence incomplete"),
                    "next_action": next_action,
                }
                coverage_items.append(item)
                if disposition != "supported":
                    blocking_gaps.append({
                        "requirement": fr,
                        "ac": ac,
                        "target": target,
                        "claim": cid,
                        "kind": "claim_gap",
                        "disposition": disposition,
                        "expected_outcome": expected,
                        "mapped_check": item["mapped_check"],
                        "evidence_reference": item["evidence_reference"],
                        "reason": item["reason"],
                        "next_action": next_action or {
                            "summary": f"supply current trusted evidence and a rejected faulty control for {cid}",
                            "command": None,
                        },
                    })

        # Renewal/advisory signal against trusted baseline snapshot.
        try:
            renewal_report = evidence_guidance.inspect_renewals(
                root,
                index,
                baseline=str(baseline),
                ledger_path=effective_ledger,
                candidate_root=cand_snap,
                baseline_root=base_snap,
                revision=candidate_commit or candidate_tree,
                dirty=unstaged_differences,
            )
            advisory_groups = renewal_report.get("advisory_groups", [])
            renewal_coverage = renewal_report.get("comparison_coverage", {})
            baseline_status = renewal_report.get("baseline_status", "ok")
        except Exception as exc:
            advisory_groups = []
            renewal_coverage = {"status": "unknown", "reason": f"renewal inspection unavailable: {exc}", "unknown": True}
            baseline_status = "unavailable"

        growth = growth_summary(root, base_tree, candidate_tree)
        unavailable = _unavailable_measurements()
        if not framework_enabled:
            # Ordinary consumer projects preserve existing behaviour without invented obligations.
            blocking_gaps = [g for g in blocking_gaps if g.get("kind") in ("invalid_comparison",)]
            if not base_fw["enabled"] and cand_fw["enabled"]:
                blocking_gaps.append({
                    "kind": "trust_policy_changed",
                    "disposition": "blocked",
                    "reason": "candidate enables framework readiness enforcement; trusted base policy controls",
                    "next_action": {"summary": "resolve framework enablement independently", "command": None},
                })

        state = {
            "_root": str(root),
            "schema_version": SCHEMA_VERSION,
            "version": SCHEMA_VERSION,
            "base": base_commit,
            "candidate_tree": candidate_tree,
            "candidate_revision": candidate_commit,
            "staged": staged_mode,
            "unstaged_differences": unstaged_differences,
            "framework": framework_enabled,
            "rollout": base_fw.get("rollout") or cand_fw.get("rollout"),
            "scope": {
                "required": scope_entries,
                "targets": targets if framework_enabled else [],
                "removed_obligations": removed_obligations,
                "contradictions": contradictions,
                "exclusions": exclusions_applied,
            },
            "coverage": coverage_items,
            "blocking_gaps": blocking_gaps,
            "advisory_groups": advisory_groups,
            "renewal_comparison_coverage": renewal_coverage,
            "baseline_status": baseline_status,
            "growth": growth,
            "measurements": {
                "workflow_steps": None,
                "repeated_commands": None,
                "test_count": None,
                "verification_time": None,
                "timing": None,
            },
            "unavailable_measurements": unavailable,
            "compared": {
                "base": base_commit,
                "candidate_tree": candidate_tree,
                "candidate_revision": candidate_commit,
                "staged": staged_mode,
                "unstaged_differences": unstaged_differences,
            },
            "summary_cost": {
                "changed_files": growth.get("total", {}).get("files", 0),
                "scope_items": len(scope_entries),
                "claims_evaluated": len(evaluated.get("claims", [])),
            },
        }
        result = decide(state)
        return public_readiness(result, root=root) if public else result


def _unavailable_measurements() -> list[t.Record]:
    reason = "comparable workflow-effort observations from #46/#47 are unavailable in this checkout or have no matched base/candidate sessions"
    return [
        {"measurement": "workflow_steps", "value": None, "status": "unavailable", "reason": reason},
        {"measurement": "repeated_commands", "value": None, "status": "unavailable", "reason": reason},
        {"measurement": "test_count", "value": None, "status": "unavailable", "reason": reason},
        {"measurement": "verification_time", "value": None, "status": "unavailable", "reason": reason},
        {"measurement": "timing", "value": None, "status": "unavailable", "reason": reason},
    ]


def _sanitize_text(value: object, root_strings: list[str]) -> str:
    text = str(value)
    for raw in sorted((r for r in root_strings if r), key=len, reverse=True):
        text = re.sub(re.escape(raw) + r"[^\s:'\")\]]*", "<path>", text)
    text = re.sub(
        r"(?:^|(?<=[\s('\":=\[]))/(?:tmp|var|home|Users|private|opt|usr|etc|mnt|root|run|srv|proc|sys|dev)(?:/[^\s:'\")\]]*)*",
        "<path>",
        text,
    )
    text = re.sub(r"[A-Za-z]:\\[^\s:'\")\]]+", "<path>", text)
    return text


def public_readiness(report: t.Record, *, root: Path | str | None = None) -> t.Record:
    """Allowlisted public projection with no private rationale or machine paths."""
    roots: list[str] = []
    if root is not None and str(root):
        roots.append(str(Path(root).resolve()))
        roots.append(str(root))
    if report.get("_root"):
        roots.append(str(report.get("_root")))
    tmp_dir = tempfile.gettempdir()
    if tmp_dir:
        roots.append(tmp_dir)
        roots.append(str(Path(tmp_dir).resolve()))
    roots = list(dict.fromkeys(r for r in roots if r))
    public_gaps = []
    for gap in report.get("blocking_gaps", []):
        item: t.Record = {
            "requirement": gap.get("requirement"),
            "ac": gap.get("ac"),
            "target": gap.get("target"),
            "claim": gap.get("claim"),
            "kind": gap.get("kind"),
            "disposition": gap.get("disposition"),
            "reason": _sanitize_text(gap.get("reason", ""), roots),
            "next_action": None,
        }
        gap_check = gap.get("mapped_check")
        if gap_check is not None:
            item["mapped_check"] = (
                evidence_guidance.sanitize_public_id(gap_check)
                if isinstance(gap_check, str) and gap_check
                else None
            )
        gap_ref = gap.get("evidence_reference")
        if gap_ref is not None:
            item["evidence_reference"] = (
                evidence_guidance.sanitize_public_id(gap_ref)
                if isinstance(gap_ref, str) and gap_ref
                else None
            )
        nxt = gap.get("next_action")
        if isinstance(nxt, dict):
            item["next_action"] = {
                "summary": _sanitize_text(nxt.get("summary", ""), roots),
                "command": nxt.get("command"),
                "effects": list(nxt.get("effects", [])),
            }
        public_gaps.append(item)
    public_groups = []
    for group in report.get("advisory_groups", []):
        if not isinstance(group, dict):
            continue
        entry = {
            "kind": group.get("kind"),
            "advisory": True,
            "count": group.get("count", len(group.get("members", []))),
            "affected_ids": group.get("affected_ids", sorted(str(m.get("requirement") or m.get("decision_id")) for m in group.get("members", []))),
            "requirements": group.get("requirements", []),
            "manifest_origin": group.get("manifest_origin", group.get("origin")),
            "fingerprint": group.get("fingerprint"),
            "common_changes": group.get("common_changes", []),
            "note": "Advisory similarity only; inspect individual evidence and witnesses.",
        }
        if group.get("shared_review_route"):
            entry["shared_review_route"] = group["shared_review_route"]
        public_groups.append(entry)
    growth = report.get("growth", {})
    public_growth = {
        "available": growth.get("available", False),
        "categories": growth.get("categories", {}),
        "total": growth.get("total", {}),
        "largest_implementation_files": growth.get("largest_implementation_files", []),
        "thresholds": growth.get("thresholds", dict(GROWTH_LIMITS)),
        "warnings": growth.get("warnings", []),
        "binary_or_unavailable": growth.get("binary_or_unavailable", []),
    }
    coverage = []
    for item in report.get("coverage", []):
        cov_check = item.get("mapped_check")
        cov_ref = item.get("evidence_reference")
        coverage.append({
            "claim": item.get("claim"),
            "requirement": item.get("requirement"),
            "ac": item.get("ac"),
            "target": item.get("target"),
            "mapped_check": (
                evidence_guidance.sanitize_public_id(cov_check)
                if isinstance(cov_check, str) and cov_check
                else None
            ),
            "evidence_reference": (
                evidence_guidance.sanitize_public_id(cov_ref)
                if isinstance(cov_ref, str) and cov_ref
                else None
            ),
            "disposition": item.get("disposition"),
            "reason": _sanitize_text(item.get("reason", ""), roots),
            "next_action": item.get("next_action") if not isinstance(item.get("next_action"), dict) else {
                "summary": _sanitize_text(item["next_action"].get("summary", ""), roots),
                "command": item["next_action"].get("command"),
            },
        })
    scope = report.get("scope", {})
    public_scope = {
        "required": [
            {k: item.get(k) for k in ("requirement", "ac", "target", "origin")}
            for item in scope.get("required", [])
        ],
        "targets": scope.get("targets", []),
        "removed_obligations": [
            {**{k: item.get(k) for k in ("requirement", "ac", "target", "claim")},
             "reason": _sanitize_text(item.get("reason", ""), roots)}
            for item in scope.get("removed_obligations", [])
        ],
        "contradictions": [
            {**{k: item.get(k) for k in ("requirement", "ac", "kind")},
             "reason": _sanitize_text(item.get("reason", ""), roots)}
            for item in scope.get("contradictions", [])
        ],
        "exclusions": [
            {k: item.get(k) for k in ("requirement", "ac", "target", "authority")}
            for item in scope.get("exclusions", [])
        ],
    }
    return {
        "schema_version": report.get("schema_version", SCHEMA_VERSION),
        "version": report.get("version", SCHEMA_VERSION),
        "base": report.get("base"),
        "candidate_tree": report.get("candidate_tree"),
        "candidate_revision": report.get("candidate_revision"),
        "staged": report.get("staged"),
        "unstaged_differences": report.get("unstaged_differences"),
        "framework": report.get("framework"),
        "rollout": report.get("rollout"),
        "compared": report.get("compared"),
        "overall": report.get("overall"),
        "result": report.get("result"),
        "ready": report.get("ready"),
        "blocking_gaps": public_gaps,
        "advisory_groups": public_groups,
        "growth": public_growth,
        "scope": public_scope,
        "coverage": coverage,
        "measurements": report.get("measurements", {}),
        "unavailable_measurements": report.get("unavailable_measurements", []),
        "next_actions": [
            {
                **{k: a.get(k) for k in ("command", "requirement", "ac", "target", "claim", "kind", "priority", "group") if a.get(k) is not None},
                **({"summary": _sanitize_text(a.get("summary", ""), roots)} if a.get("summary") is not None else {}),
                **({"suggestion": _sanitize_text(a.get("suggestion", ""), roots)} if a.get("suggestion") is not None else {}),
            }
            for a in report.get("next_actions", [])
        ],
        "renewal_comparison_coverage": {
            **report.get("renewal_comparison_coverage", {}),
            **({"reason": _sanitize_text(report["renewal_comparison_coverage"].get("reason", ""), roots)}
               if isinstance(report.get("renewal_comparison_coverage"), dict) and report["renewal_comparison_coverage"].get("reason") else {}),
        },
        "baseline_status": report.get("baseline_status"),
        "summary_cost": report.get("summary_cost", {}),
        "invalid_reason": _sanitize_text(report.get("invalid_reason", ""), roots) if report.get("invalid_reason") else None,
    }


def format_readiness_text(report: t.Record) -> str:
    lines = [
        f"Readiness {report.get('overall', 'invalid')} · base {str(report.get('base') or 'missing')[:12]} · candidate tree {str(report.get('candidate_tree') or 'missing')[:12]}",
        f"Staged snapshot: {'yes' if report.get('staged') else 'no'} · unstaged differences: {'yes' if report.get('unstaged_differences') else 'no'}",
        f"Framework enforcement: {'yes' if report.get('framework') else 'no'} · blocking gaps: {len(report.get('blocking_gaps', []))} · advisory groups: {len(report.get('advisory_groups', []))}",
    ]
    if report.get("invalid_reason"):
        lines.append(f"Invalid comparison: {report['invalid_reason']}")
    for gap in report.get("blocking_gaps", []):
        ids = "/".join(x for x in (gap.get("requirement"), gap.get("ac"), gap.get("claim")) if x)
        lines.append(f"Blocking {gap.get('kind')} {ids}: {gap.get('reason')}")
    for group in report.get("advisory_groups", []):
        lines.append(
            f"Advisory {group.get('kind')} ({group.get('count', len(group.get('members', [])))}): "
            f"{', '.join(str(x) for x in group.get('affected_ids', []))}"
        )
    growth = report.get("growth", {})
    if isinstance(growth, dict) and growth.get("available"):
        total = growth.get("total", {})
        lines.append(f"Growth: {total.get('files', 0)} files, +{total.get('added', 0)} -{total.get('deleted', 0)}")
        for warning in growth.get("warnings", []):
            lines.append(f"Advisory growth: {warning.get('message')} {warning.get('suggestion', '')}")
    for item in report.get("unavailable_measurements", []):
        lines.append(f"Unavailable {item.get('measurement')}: {item.get('reason')}")
    for action in report.get("next_actions", []):
        command = f" · {action['command']}" if action.get("command") else ""
        lines.append(f"Next ({action.get('priority', 'advisory')}): {action.get('summary')}{command}")
    return "\n".join(lines) + "\n"


# Intuitive aliases for callers/tests.
inspect = inspect_readiness
evaluate_readiness = inspect_readiness
readiness_report = inspect_readiness
decide_readiness = decide


def controller_decision_error(data: object, *, base: str, candidate_tree: str) -> str | None:
    """Validate the controller's minimal readiness decision handoff strictly."""
    if not isinstance(data, dict):
        return "controller readiness decision must be a JSON object"
    version = data.get("version")
    if type(version) is not int or version != 1:
        return "controller readiness decision requires integer version 1"
    decision_base = data.get("base")
    if not isinstance(decision_base, str) or decision_base != base:
        return "controller readiness decision base does not match the exact base commit"
    decision_tree = data.get("candidate_tree")
    if not isinstance(decision_tree, str) or decision_tree != candidate_tree:
        return "controller readiness decision candidate_tree does not match the exact staged tree"
    overall = data.get("overall")
    if not isinstance(overall, str) or overall != "ready":
        return "controller readiness decision is not ready"
    gaps = data.get("blocking_gaps")
    if type(gaps) is not int:
        return "controller readiness decision requires an integer blocking_gaps count"
    if gaps != 0:
        return "controller readiness decision reports blocking gaps"
    return None


def write_controller_handoff(
    decision_path: Path,
    handoff_path: Path,
    *,
    base: str,
    candidate_tree: str,
    repo: Path,
) -> t.Record:
    """Validate a controller readiness decision and write the minimal handoff file."""
    decision = json.loads(decision_path.read_text(encoding="utf-8"))
    if not isinstance(decision, dict):
        raise SystemExit("controller decision must be a JSON object")
    version = decision.get("version")
    if type(version) is not int or version != 1:
        raise SystemExit("controller decision requires integer version 1")
    if decision.get("base") != base or decision.get("candidate_tree") != candidate_tree:
        raise SystemExit("controller decision does not match the exact base and candidate tree")
    if decision.get("overall") != "ready":
        raise SystemExit("controller decision is not ready")
    gaps = decision.get("blocking_gaps")
    if not isinstance(gaps, list):
        raise SystemExit("controller decision lacks a blocking_gaps list")
    if gaps:
        raise SystemExit("controller decision reports blocking gaps")
    handoff: t.Record = {
        "version": 1,
        "base": base,
        "candidate_tree": candidate_tree,
        "overall": "ready",
        "blocking_gaps": len(gaps),
    }
    authorized: dict[str, str] = {}
    for rel in PROTECTED_VERIFIER_PATHS:
        base_blob = _git(repo, "rev-parse", f"{base}:{rel}", check=False)
        cand_blob = _git(repo, "rev-parse", f"{candidate_tree}:{rel}", check=False)
        base_exists = base_blob.returncode == 0
        cand_exists = cand_blob.returncode == 0
        if base_exists != cand_exists or (base_exists and base_blob.stdout != cand_blob.stdout):
            if cand_exists:
                content = _git(repo, "show", f"{candidate_tree}:{rel}").stdout
                authorized[rel] = hashlib.sha256(content).hexdigest()
            else:
                authorized[rel] = "missing"
    if authorized:
        handoff["authorized_verifier_paths"] = authorized
    handoff_path.write_text(json.dumps(handoff, sort_keys=True) + "\n", encoding="utf-8")
    return handoff


def admission_errors(base_root: Path, candidate_root: Path, *, baseline: str | None = None,
                     ledger_path: Path | None = None, index_fn: t.Index | None = None,
                     repo: Path | None = None, candidate_tree: str | None = None,
                     authorization: Path | None = None,
                     controller_verifier_digests: dict[str, str] | None = None) -> list[str]:
    """Offline admission wrapper using the same pure decision as guidance."""
    index_fn = index_fn or specmake.index
    try:
        if repo is not None and baseline is not None and repo.is_dir():
            effective_tree = candidate_tree or staged_tree(repo)
            report = inspect_readiness(
                repo,
                index_fn,
                baseline=baseline,
                candidate_tree=effective_tree,
                ledger_path=ledger_path,
                authorization=authorization,
                controller_verifier_digests=controller_verifier_digests,
            )
        elif base_root.is_dir() and candidate_root.is_dir():
            if baseline is not None:
                report = inspect_readiness(candidate_root, index_fn, baseline=baseline, ledger_path=ledger_path)
            else:
                report = _admission_from_snapshots(base_root, candidate_root, index_fn, ledger_path)
        else:
            return []
    except Exception as exc:
        return [f"Readiness: {exc}"]
    errors = []
    for gap in report.get("blocking_gaps", []):
        ids = "/".join(str(x) for x in (gap.get("requirement"), gap.get("ac"), gap.get("claim")) if x)
        errors.append(f"Readiness {gap.get('kind')} {ids}: {gap.get('reason')}".strip())
    return errors


def _admission_from_snapshots(base_snap: Path, cand_snap: Path, index: t.Index, ledger_path: Path | None) -> t.Record:
    """Run scope evaluation for materialized snapshots without requiring a candidate Git object."""
    # Reuse inspect_readiness by creating a disposable Git repository? Simpler: temporary git repo from snapshots.
    with tempfile.TemporaryDirectory(prefix="specmake-admission-") as tmp:
        repo = Path(tmp) / "repo"
        repo.mkdir()
        _git(repo, "init", "-q")
        _git(repo, "config", "user.name", "SpecMake")
        _git(repo, "config", "user.email", "specmake@example.invalid")

        def copy_tree(src: Path, dest: Path) -> None:
            for item in src.rglob("*"):
                rel = item.relative_to(src)
                if any(part in (".git", ".build", "__pycache__") for part in rel.parts):
                    continue
                target = dest / rel
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                elif item.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(item.read_bytes())

        copy_tree(base_snap, repo)
        _git(repo, "add", ".")
        _git(repo, "commit", "-qm", "base")
        base_commit = _git(repo, "rev-parse", "HEAD").stdout.decode().strip()
        # Replace tracked files with candidate snapshot content.
        for item in list(repo.rglob("*")):
            rel = item.relative_to(repo)
            if any(part == ".git" for part in rel.parts):
                continue
            if item.is_file():
                item.unlink()
        copy_tree(cand_snap, repo)
        _git(repo, "add", "-A")
        return inspect_readiness(repo, index, baseline=base_commit, ledger_path=ledger_path)
