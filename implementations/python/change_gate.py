"""FR-28. Compare a staged framework snapshot with a Git base (FM-12)."""
from __future__ import annotations

import ast
import json
import os
import sys
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import development, function_coverage, guidance, project, python_facts, readiness, records, relevance_gate, revisions, semantic, specmake
else:
    import contracts as t
    import development
    import function_coverage
    import guidance
    import project
    import python_facts
    import readiness
    import records
    import relevance_gate
    import revisions
    import semantic
    import specmake


def syntax(path: str, raw: bytes) -> t.Strings:
    facts = python_facts.extract(path, raw)
    if facts["diagnostics"]:
        raise ValueError(f"{path}: {facts['diagnostics']}")
    return {name.removeprefix("implementations.python."): node["syntax"]
            for name, node in facts["nodes"].items() if node["kind"] == "Function"}


def changed(path: str, old: bytes | None, new: bytes | None) -> list[str]:
    if old == new:
        return []
    before, after = syntax(path, old or b""), syntax(path, new or b"")
    names = sorted(name for name, value in after.items() if before.get(name) != value)
    if names:
        return names
    if python_facts.canonical_ast(ast.parse(old or b"")) == python_facts.canonical_ast(ast.parse(new or b"")):
        return []
    return [path]


def eligible(edge: t.Record) -> bool:
    return edge["standing"] == "accepted" and edge["context"].get("target", "*") in ("python", "*")


def missing(key: str, claim: t.Record, rows: t.Rows, tested: set[str], untracked: set[str]) -> list[str]:
    errors = []
    if claim.get("stage") not in ("accepted", "in progress", "implemented", "verified", "released"):
        errors.append("active development mapping")
    if key in untracked:
        errors.append("local obligation for new requirement")
    if not any(key in project.closure(rows, [fm])
               for case in claim.get("cases", [])
               for fm in project.closure(rows, [case]) if fm.startswith("FM-")):
        errors.append("mapped AC -> FM -> requirement trace")
    if key not in tested:
        errors.append("accepted Python verifies link")
    if claim.get("evidence") != "passed":
        errors.append("current passing evidence")
    return errors


def subjects(base: Path, root: Path) -> list[str]:
    paths = {file.relative_to(folder).as_posix() for folder in (base, root)
             for file in (folder / "implementations/python").rglob("*.py")}
    result = []
    for path in sorted(paths):
        old, new = project.local(base, path), project.local(root, path)
        result.extend(changed(path, old.read_bytes() if old.exists() else None,
                              new.read_bytes() if new.exists() else None))
    return result


def violations(base: Path, root: Path, changes: list[str]) -> list[str]:
    groups: t.Records = {}
    locations: t.Records = {}
    rows = specmake.index(root, interventions=groups, locations=locations)
    graph = semantic.snapshot(root, rows, locations=locations, audit=True)
    graph["edges"] = {k: e for k, e in graph["edges"].items() if eligible(e)}
    audit = function_coverage.audit(root, graph)
    errors: list[str] = list(audit["errors"])
    assessment = development.assess(root, rows, groups, graph=graph)
    inventory = function_coverage.test_inventory(root, graph)
    tested = {key for test in inventory.values() for key in test["requirements"]}
    old = {row["id"] for row in specmake.index(base)}
    tracked = {k for group in groups.values() for ids in group["links"].values() for k in ids}
    claims = assessment["requirements"]
    untracked = set(claims) - old - tracked
    mapping = project.local(root, "metadata/module-requirements.json")
    files = records.load(mapping) if mapping.exists() else {}
    for subject in changes:
        if subject.startswith("implementations/python/"):
            keys = [files[subject]] if subject in files else []
            need = "assignment in metadata/module-requirements.json"
        else:
            keys = audit["functions"][subject]["requirements"]
            need = "accepted Python implements binding"
        if not keys:
            errors.append(f"{subject}: missing {need}")
            continue
        reasons = []
        for key in keys:
            if not isinstance(key, str) or key not in claims:
                raise ValueError(f"{subject}: unknown requirement {key}")
            gaps = missing(key, claims[key], rows, tested, untracked)
            if not gaps:
                break
            reasons.append(f"{key} needs {', '.join(gaps)}")
        else:
            errors.append(f"{subject}: {' or '.join(reasons)}")
    return sorted(errors)


def run(root: Path, repo: Path, revision: str) -> int:
    with revisions.tree(repo, revision) as (base, commit):
        if __package__:
            from . import mutation
        else:
            import mutation
        # Verify the exact staged inputs before other checks populate disposable indexes.
        errors = mutation.violations(root, base)
        changes = subjects(base, root)
        if changes:
            errors.extend(violations(base, root, changes))
        errors.extend(guidance.violations(root))
        try:
            errors.extend(relevance_gate.violations(root, specmake.index, base, framework=True))
        except (ValueError, KeyError, OSError) as exc:
            errors.append(f"Relevance: {exc}")
        # Bootstrap: the trusted base must already contain the readiness verifier.
        # This prevents an initial introducing change from certifying itself while
        # ensuring every subsequent framework change is enforced by the base engine.
        if (base / "implementations/python/readiness.py").is_file():
            try:
                candidate_tree = readiness.staged_tree(repo)
                decision_env = os.environ.get("SPECMAKE_READINESS_DECISION")
                controller_verifier_digests = None
                if decision_env is not None:
                    if not decision_env:
                        errors.append("Readiness: controller readiness decision path is empty")
                    else:
                        decision_path = Path(decision_env)
                        if not decision_path.is_absolute():
                            decision_path = repo / decision_path
                        decision_path = decision_path.resolve()
                        decision_error = None
                        if decision_path.is_relative_to(repo.resolve()):
                            decision_error = "controller readiness decision must be outside the candidate checkout"
                        elif not decision_path.is_file():
                            decision_error = "controller readiness decision file is missing"
                        else:
                            try:
                                decision = json.loads(decision_path.read_text(encoding="utf-8"))
                            except Exception as exc:
                                decision_error = f"controller readiness decision is invalid: {exc}"
                            else:
                                decision_error = readiness.controller_decision_error(
                                    decision, base=commit, candidate_tree=candidate_tree
                                )
                                if decision_error is None and isinstance(decision, dict):
                                    approved = decision.get("authorized_verifier_paths", {})
                                    if not isinstance(approved, dict) or any(
                                        not isinstance(k, str) or not isinstance(v, str)
                                        for k, v in approved.items()
                                    ):
                                        decision_error = "controller readiness decision has malformed authorized_verifier_paths"
                                    else:
                                        controller_verifier_digests = dict(approved)
                        if decision_error:
                            errors.append(f"Readiness: {decision_error}")
                # A controller decision never replaces admission: it must be valid for the
                # exact objects, and readiness is still recomputed from controller evidence
                # (the external ledger when supplied). Normal local hooks have no handoff
                # and perform the same offline verification.
                errors.extend(readiness.admission_errors(
                    base, root, repo=repo, baseline=revision, candidate_tree=candidate_tree,
                    index_fn=specmake.index,
                    controller_verifier_digests=controller_verifier_digests,
                ))
            except (ValueError, KeyError, OSError) as exc:
                errors.append(f"Readiness: {exc}")
    print(f"FR-28 against {commit[:12]}: {len(changes)} changed subjects")
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    try:
        sys.exit(run(Path(__file__).resolve().parents[2], Path.cwd(), sys.argv[1]))
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"FR-28/FR-34: {exc}")
