"""One offline assessment shared by the terminal, Markdown and Pages."""

from __future__ import annotations

import fnmatch
import hashlib
import json
import sqlite3
import time
from collections import Counter
from contextlib import contextmanager, nullcontext
from html import escape
from urllib.parse import quote

if __package__:
    from . import contracts as t
    from . import github_issues, outputs, project, records, revisions, verification, workflow_effort
else:
    import contracts as t
    import github_issues
    import outputs
    import project
    import records
    import revisions
    import verification
    import workflow_effort


STAGES = ("proposed", "accepted", "in progress", "implemented", "verified", "released")


def evidence_files(root: t.Path, config: t.Record) -> t.Strings:
    observed = {}
    patterns = set(config.get("evidence_inputs", []))
    if config.get("test_links") == "semantic":
        cfg, area = project.config(root)
        patterns.update(["tests/python/test*.py", (area / "metadata/semantic.json").relative_to(root).as_posix()])
        # A declared source outside the project globs still affects both receipts.
        for name in ("specmake.toml", "ontology/semantic-index.json", "tools/record_checks.py"):
            if project.local(root, name).is_file():
                patterns.add(name)
        for frel in cfg.get("files", {}).values():
            if isinstance(frel, str):
                fpath = project.local(root, frel)
                if fpath.is_file():
                    name = fpath.relative_to(root).as_posix()
                    if name not in observed:
                        observed[name] = outputs.sha(fpath.read_bytes())
        semantic_path = project.local(area, "metadata/semantic.json")
        if semantic_path.is_file():
            for node in records.load(semantic_path).get("nodes", {}).values():
                for region in node.get("regions", []):
                    name = region["path"]
                    if name not in observed and project.local(root, name).is_file():
                        observed[name] = outputs.sha(project.local(root, name).read_bytes())
    for pattern in sorted(patterns):
        project.local(root, pattern)
        for file in sorted(root.glob(pattern)):
            name = file.relative_to(root).as_posix()
            if name not in observed:
                observed[name] = outputs.sha(project.local(root, name).read_bytes())
    # Decisions are verified separately and must never invalidate their own evidence.
    _, area = project.config(root)
    for name in ("reviews.json", "preservation.json"):
        observed.pop((area / "metadata/provenance" / name).relative_to(root).as_posix(), None)
    return observed


def inputs(root: t.Path, config: t.Record, rows: t.Rows, files: t.Strings | None = None) -> str:
    """Fingerprint the declared verification boundary, excluding derived reports."""
    roots = [r["id"] for r in rows if r["id"].startswith(("FR-", "AC-"))]
    observed: t.Record = project.closure(rows, roots)
    observed.update(evidence_files(root, config) if files is None else files)
    data = json.dumps([config, observed], sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def is_bootstrap_input(path: str, workspace: str = "") -> bool:
    """Return whether a path is bootstrap or verification configuration."""
    if path in ("specmake.toml", "pyproject.toml", "__init__.py", "documentation/system-views.md"):
        return True
    if path.endswith(("/specmake.toml", "/__init__.py")):
        return True
    if path.startswith(("tools/", "ontology/", ".githooks/", "metadata/", "targets/")):
        return True
    if workspace and workspace != ".":
        if path.startswith((workspace + "/metadata/", workspace + "/targets/")):
            return True
        if path == workspace + "/documentation/system-views.md":
            return True
    return False


def review_digest(value: object) -> str:
    return outputs.sha(verification.encode(value))


def review_boundary(
    root: t.Path, area: t.Path, graph: t.Record, files: t.Strings
) -> t.Record:
    """Index the declared evidence once per assessment, without executing project code."""
    workspace = area.relative_to(root)
    semantic_path = (workspace / "metadata/semantic.json").as_posix()
    declarations = records.load(project.local(root, semantic_path)) if semantic_path in files else {}
    owners_path = (workspace / "metadata/relevance-evidence.json").as_posix()
    ownership = records.load(project.local(root, owners_path)) if owners_path in files else {}
    owners = ownership.get("owners", {})
    paths: dict[str, set[str]] = {}
    for key, node in graph["nodes"].items():
        selected = {r["selected"]["path"] for r in node.get("regions", []) if r.get("selected")}
        if node.get("location", {}).get("path") and node["kind"] in ("Function", "Module", "Test"):
            selected.add(node["location"]["path"])
        if selected and node.get("resolution", "resolved") == "resolved":
            paths[key] = selected
    links = [e for e in graph["edges"].values()
             if e["standing"] == "accepted" and e["relation"] in ("implements", "verifies", "calls", "imports")]
    linked = {p for e in links if e["relation"] in ("implements", "verifies")
              for p in paths.get(e["source"], set())}
    implements_paths = {p for e in links if e["relation"] == "implements"
                        for p in paths.get(e["source"], set())}
    test_paths = {p for e in links if e["relation"] == "verifies"
                  for p in paths.get(e["source"], set())}
    test_paths.update(p for key, node in graph["nodes"].items()
                      if node.get("kind") == "Test" for p in paths.get(key, set()))
    shared = dict(files)
    shared.pop(semantic_path, None)
    if owners_path in shared:
        shared[owners_path] = review_digest({k: v for k, v in ownership.items() if k != "owners"})
    shared[semantic_path] = review_digest({k: v for k, v in declarations.items() if k not in ("nodes", "edges")})
    coverage: t.Record = {}
    decisions: t.Record = {}
    coverage_path = (workspace / "targets/coverage.json").as_posix()
    if coverage_path in shared:
        data = records.load(project.local(root, coverage_path))
        if data.get("format") == "specification-coverage":
            coverage = {k: data.get(k, []) for k in ("modules", "tests")}
            shared[coverage_path] = review_digest({k: v for k, v in data.items() if k not in coverage})
    decision_path = (workspace / "metadata/relevance-decisions.json").as_posix()
    if decision_path in shared:
        shared.pop(decision_path)
        decisions = records.load(project.local(root, decision_path))
    return dict(paths=paths, linked=linked, implements_paths=implements_paths, test_paths=test_paths,
                edges=links, owners=owners, shared=shared, coverage=coverage, decisions=decisions,
                declarations=declarations, incomplete=bool(graph["diagnostics"] or graph["gaps"]),
                workspace="" if workspace.as_posix() == "." else workspace.as_posix())


def scoped_files(
    boundary: t.Record, contract: t.Records, files: t.Strings,
    binding_details: t.Records | None = None,
) -> tuple[t.Strings, list[str]]:
    """Close over implementation components and accepted dependencies. Tests use verifies."""
    edges: t.Rows = boundary["edges"]
    paths: dict[str, set[str]] = boundary["paths"]
    owners: t.Strings = boundary["owners"]
    test_paths: set[str] = boundary.get("test_paths", set())
    protected: set[str] = boundary.get("protected_paths", test_paths)
    selected = set(contract)
    problems = set()
    if boundary["incomplete"]:
        problems.add("unresolved semantic bindings")
    for key in contract:
        if key.startswith("FR-"):
            for relation in ("implements", "verifies"):
                sources = {e["source"] for e in edges if e["target"] == key and e["relation"] == relation}
                if not sources:
                    problems.add(f"{key} lacks accepted {relation}")
                selected.update(sources)
    while True:
        before = len(selected)
        included = {p for k in selected for p in paths.get(k, set())}
        components = {
            owners[p] for p in included
            if p in owners and not p.startswith("tests/") and p not in test_paths and p not in protected
        }
        included.update(
            p for p, owner in owners.items()
            if owner in components and not p.startswith("tests/") and p not in test_paths and p not in protected
        )
        selected.update(k for k, ps in paths.items() if ps & included)
        for e in edges:
            if e["relation"] in ("calls", "imports") and e["source"] in selected:
                selected.add(e["target"])
        if len(selected) == before:
            break
    for key in selected - contract.keys():
        if key not in paths:
            problems.add(f"{key} lacks a resolved file")
    for p in included - files.keys():
        problems.add(f"{p} outside evidence_inputs")
    if problems:
        wide = {"shared:" + p: h for p, h in files.items()}
        wide["shared:fallback"] = review_digest(sorted(problems))
        return wide, sorted(problems)

    result: t.Strings = {}
    workspace_prefix = str(boundary.get("workspace", ""))
    for p, digest in boundary["shared"].items():
        if is_bootstrap_input(p, workspace_prefix):
            category = "shared"
        elif p.startswith("tests/") or p in test_paths:
            if p in boundary["linked"]:
                if p not in included:
                    continue
                category = "test"
            else:
                category = "shared"
        elif p in boundary["linked"] or p in owners:
            if p not in included:
                continue
            category = "implementation"
        else:
            category = "shared"
        result[category + ":" + p] = digest
    declarations = boundary["declarations"]
    # Group declaration hashes by source file to keep the stored comparison compact.
    slices: dict[str, t.Record] = {}
    for key, node in declarations.get("nodes", {}).items():
        if key in selected:
            group = min(paths[key]) if paths.get(key) else "clauses"
            slices.setdefault(group, {})["node:" + key] = node
    for edge in declarations.get("edges", []):
        src = edge["source"]
        if src in selected or edge["target"] in contract:
            group = min(paths[src]) if paths.get(src) else "clauses"
            slices.setdefault(group, {})["edge:" + edge["id"]] = edge
    for group, entries in slices.items():
        entry = "binding:metadata/semantic.json#" + group
        result[entry] = review_digest(entries)
        if binding_details is not None:
            binding_details[entry] = entries
    result["component:owners"] = review_digest({p: owners[p] for p in included if p in owners})
    result["component:coverage"] = review_digest({
        k: sorted(included.intersection(v)) for k, v in boundary["coverage"].items()})
    result["component:relevance-decisions"] = review_digest({
        k: v for k, v in boundary["decisions"].items() if k.partition(":")[0] in contract})
    return result, []


def review_citations(reason: str, cases: list[str], checks: list[str]) -> bool:
    words = {word.strip(".,:;()[]`") for word in reason.split()}
    return bool(words.intersection(cases) and words.intersection(checks))


def review_checklist(key: str, claim: t.Record, prior: t.Record) -> None:
    manifest = claim["manifest"]
    previous = prior.get("manifest")
    if not isinstance(previous, dict) or review_digest(previous) != prior.get("inputs"):
        print("No comparable accepted manifest. Review the full claim and all mapped checks.")
        previous = {}
    changes = {k for k in manifest.keys() | previous.keys() if previous.get(k) != manifest.get(k)}
    for item in sorted(changes) if previous else []:
        action = "removed" if item not in manifest else "added" if item not in previous else "changed"
        print(action, item, str(previous.get(item, "-"))[:12], "->", str(manifest.get(item, "-"))[:12])
    if not previous:
        print("Source and test files:", *(k for k in sorted(manifest) if k.startswith(("implementation:", "test:"))))
    if claim["fallback"]:
        print("Wider check required:", *claim["fallback"], sep="\n  ")
    if claim["review"] == "current":
        print("Review current. Check execution evidence separately.")
        return
    if claim["review"] == "retained":
        print("Review retained via shared preservation. Check execution evidence separately.")
        return
    print("Review checklist for", key)
    categories = {k.partition(":")[0] for k in changes}
    if not previous or categories & {"contract", "mapping"}:
        print("- Compare old and new rules and expected boundary results. Explain unchanged meaning.")
    if not previous or categories & {"implementation", "binding", "node", "component"}:
        print("- Trace changed dependencies. Reproduce the defect before and after, or compare equivalent outputs.")
    if not previous or categories & {"test", "validator", "binding"}:
        print("- Inspect changed or removed checks. Confirm an independent case detects a representative fault.")
    if not previous or "shared" in categories or claim["fallback"]:
        print("- Check shared inputs and runtime. Run full verification when independence is uncertain.")
    print("Acceptance cases:", *claim["cases"])
    if claim["suite_checks"]:
        print(f"- Preview and run: specmake test {key} --list, specmake test {key}. Refresh the full suite receipt.")
    if any(n.startswith("validator:") for n in claim["tests"]):
        print(f"- Run specmake verify {key} and inspect validator scope and inputs.")
    print("Open blockers:", *claim["blockers"] or ["none"])
    print("- Leave unresolved claims pending. Explain the observed result and cite a case and a mapped check.")


def review_store(area: t.Path) -> tuple[t.Path, bytes | None, t.Records]:
    path = project.local(area, "metadata/provenance/reviews.json")
    original = outputs.read(path)
    saved = records.parse(path,original) if original is not None else {}
    if not isinstance(saved, dict):
        raise ValueError("invalid review store")
    return path, original, saved


@contextmanager
def review_write_lock(area: t.Path) -> t.Iterator[None]:
    """Serialize review commands; SQLite releases the workspace lock on process exit."""
    cache = project.local(area, ".build")
    cache.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(project.local(cache, "review-writes.sqlite"), timeout=30)
    try:
        connection.execute("BEGIN IMMEDIATE")
        yield
    finally:
        connection.close()


def require_review_snapshot(root: t.Path, index: t.Index, area: t.Path, basis: str,
                            groups: t.Records, original_review: bytes | None,
                            original_shared: bytes | None) -> None:
    """Recheck snapshot inputs and both stores without recomputing every claim."""
    _, current_area = project.config(root)
    if current_area != area:
        raise ValueError("review workspace changed during planning")
    fresh_groups: t.Records = {}
    rows = index(root, interventions=fresh_groups)
    config_path = project.local(area, "metadata/development.json")
    config = records.load(config_path) if config_path.exists() else {}
    receipt_path = project.local(area, "metadata/provenance/tests.json")
    record = records.load(receipt_path) if receipt_path.exists() else {}
    checks = verification.inspect(root, rows)[0]
    current_basis = review_digest([inputs(root, config, rows), record, checks])
    if (current_basis != basis or fresh_groups != groups or review_store(area)[1] != original_review
            or preservation_store(area)[1] != original_shared):
        raise ValueError("review inputs changed during planning")


def review(
    root: t.Path,
    index: t.Index,
    key: str,
    accept: t.ReviewToken | None = None,
    reason: str | None = None,
) -> int:
    """Preview a claim or record a decision for exactly the previewed inputs."""
    _, area = project.config(root)
    with (review_write_lock(area) if accept is not None or reason is not None else nullcontext()):
        path, original, saved = review_store(area)
        original_shared = preservation_store(area)[1]
        groups: t.Records = {}
        rows = index(root, interventions=groups)
        data = assess(root, rows, groups)
        claim = data["requirements"].get(key)
        if not claim or not claim["token"]:
            raise ValueError("select a requirement declared verified or released")
        print(key, claim["title"], "·", claim["scope"])
        print("Review inputs:", *claim["subjects"])
        print("Checks:", *claim["tests"], "·", claim["evidence"])
        print("Review:", claim["review"], "·", claim["token"])
        if key in saved:
            print("Previous decision:", saved[key].get("reason", "missing"))
        if claim["manifest"]:
            review_checklist(key, claim, saved.get(key, {}))
            preservation = data["preservation"]["consumers"].get(key, {})
            print("Shared preservation:", *preservation.get("support", []))
            print("Remaining differences:", *sorted(preservation.get("residual", {})))
        if accept is None and reason is None:
            return 0
        if accept != claim["token"] or not reason or not reason.strip():
            raise ValueError("review requires the current --accept digest and a nonempty --reason")
        if not claim["ready"]:
            raise ValueError("review requires acceptance cases, passing evidence and no open blockers")
        saved[key] = dict(inputs=accept, reason=reason.strip())
        if claim["manifest"]:
            if not review_citations(reason, claim["cases"], claim["tests"]):
                raise ValueError("cite a mapped acceptance ID and exact check name in the reason")
            saved[key]["manifest"] = claim["manifest"]
        require_review_snapshot(root, index, area, data["execution_basis"], groups, original, original_shared)
        batch = outputs.Batch()
        batch.add(path, verification.encode(saved), original)
        batch.apply()
        print("Recorded review for", key)
        return 0


def preservation_delta(prior: t.Record, claim: t.Record) -> t.Record:
    old = prior.get("manifest")
    new = claim["manifest"]
    if (not isinstance(old, dict) or not old or review_digest(old) != prior.get("inputs")
            or not isinstance(prior.get("reason"), str)
            or not review_citations(prior["reason"], claim["cases"], claim["tests"])
            or old.get("format:semantic-review") != "1" or new.get("format:semantic-review") != "1"):
        return {}
    return {entry: [old.get(entry), new.get(entry)] for entry in sorted(old.keys() | new.keys())
            if old.get(entry) != new.get(entry)}


def is_protected_test_path(path: str, claim: t.Record, workspace: str = "") -> bool:
    """Classify test and validator oracle paths from declared roles, coverage and checks."""
    ws = workspace or str(claim.get("workspace", ""))
    if path.startswith("tests/") or (ws and ws != "." and path.startswith(ws + "/tests/")):
        return True
    if path in claim.get("test_paths", ()) or path in claim.get("protected_paths", ()):
        return True
    if "test:" + path in claim.get("manifest", {}):
        return True
    for pattern in claim.get("coverage_tests", ()):
        if isinstance(pattern, str) and fnmatch.fnmatchcase(path, pattern):
            return True
    return False


def binding_proofs(
    delta: t.Record,
    claim: t.Record,
    baselines: t.Record | t.Sequence[t.Record] | None,
    saved: t.Records,
) -> t.Records:
    """Authenticate additive declaration transitions against the original manifest."""
    if baselines is None:
        baseline_list: list[t.Record] = []
    elif isinstance(baselines, dict):
        baseline_list = [baselines] if baselines else []
    else:
        baseline_list = [base for base in baselines if isinstance(base, dict) and base]
    proofs: t.Records = {}
    for entry, current in claim.get("binding_details", {}).items():
        if entry not in delta or None in delta[entry]:
            continue
        path = entry.partition("#")[2]
        if is_protected_test_path(path, claim):
            continue
        before, after = delta[entry]
        prior = saved.get(entry, {}).get(before)
        if not (isinstance(prior, dict) and review_digest(prior) == before):
            prior = None
            for base_map in baseline_list:
                candidate = {key: base_map[key] for key in current if key in base_map}
                if review_digest(candidate) == before:
                    prior = candidate
                    break
        if (isinstance(prior, dict) and review_digest(prior) == before
                and review_digest(current) == after
                and all(current.get(key) == value for key, value in prior.items())):
            # Keep changed or removed declarations, tests and links outside shared review.
            added = [value for key, value in current.items() if key not in prior]
            if all(value.get("kind") != "Test" and value.get("relation") != "verifies"
                   for value in added):
                proofs[entry] = prior
    return proofs


def preservation_groups(delta: t.Record, claim: t.Record,
                        bindings: t.Records | None = None) -> list[t.Record]:
    """Keep role-specific changes distinct; offer explicit cumulative review too."""
    if claim["fallback"]:
        return []
    roles: t.Records = {}
    for entry, transition in delta.items():
        if None in transition:
            continue
        role, _, path = entry.partition(":")
        if role in ("shared", "implementation") and not is_protected_test_path(path, claim):
            roles[entry] = {entry: transition}
        elif role == "binding" and entry in (bindings or {}):
            roles[entry] = {entry: transition}
        elif role == "validator":
            name, _, subject = path.partition(":")
            validator = "validator:" + name
            # A changed contract subject remains an individual obligation even when a
            # validator also reads it. Validator-only subjects have a distinct role.
            if "contract:" + subject in delta or is_protected_test_path(subject, claim):
                continue
            if validator in claim["tests"]:
                roles.setdefault(validator, {})[entry] = transition
    combined = {entry: transition for entries in roles.values() for entry, transition in entries.items()}
    groups = list(roles.values())
    if len(groups) > 1:
        groups.append(combined)
    return groups


def preservation_witness(prior: t.Record, claim: t.Record, entries: t.Record) -> t.Record:
    return dict(original=review_digest(prior), entries=entries,
                cases=claim["cases"], checks=claim["tests"])


def _preservation_input_digest(
    requirements: t.Records,
    reviews: t.Records,
    decisions: t.Record,
    baseline: t.Record | t.Sequence[t.Record] | None,
    store_bindings: dict[str, t.Records] | None,
) -> str:
    normalized_requirements = {
        key: {
            "manifest": review_digest(claim.get("manifest", {})),
            "token": claim.get("token"),
            "review": claim.get("review"),
            "evidence": claim.get("evidence"),
            "ready": claim.get("ready"),
            "cases": claim.get("cases", []),
            "tests": claim.get("tests", []),
            "fallback": claim.get("fallback", []),
            "blockers": claim.get("blockers", []),
        }
        for key, claim in sorted(requirements.items())
    }
    normalized_reviews = {
        key: {
            "inputs": value.get("inputs"),
            "manifest": review_digest(value.get("manifest", {}))
            if isinstance(value.get("manifest"), dict) else None,
        }
        for key, value in sorted(reviews.items()) if isinstance(value, dict)
    }
    normalized_baseline: object = baseline
    if isinstance(baseline, dict):
        normalized_baseline = review_digest(baseline)
    elif isinstance(baseline, (list, tuple)):
        normalized_baseline = [review_digest(item) for item in baseline]
    return review_digest({
        "requirements": normalized_requirements,
        "reviews": normalized_reviews,
        "decisions": review_digest(decisions),
        "baseline": normalized_baseline,
        "store_bindings": review_digest(store_bindings or {}),
    })


def preservation_plan(
    requirements: t.Records,
    reviews: t.Records,
    decisions: t.Record,
    baseline: t.Record | t.Sequence[t.Record] | None = None,
    store_bindings: dict[str, t.Records] | None = None,
    active_decisions: set[str] | None = None,
) -> t.Record:
    tracking = workflow_effort.active()
    started = time.monotonic_ns() if tracking else 0
    if (store_bindings is None and "version" in decisions and decisions.get("version") == 2
            and isinstance(decisions.get("decisions"), dict)
            and isinstance(decisions.get("bindings"), dict)):
        store_bindings = decisions["bindings"]
        decisions = decisions["decisions"]
    planner_input = _preservation_input_digest(
        requirements, reviews, decisions, baseline, store_bindings
    ) if tracking else None
    table_bindings = store_bindings or {}
    groups: t.Records = {}
    consumers: t.Records = {}
    by_consumer: dict[str, t.Records] = {}
    saved_bindings: t.Records = {}
    for entry, digests in table_bindings.items():
        if isinstance(digests, dict):
            for digest, payload in digests.items():
                if isinstance(digest, str) and isinstance(payload, dict) and review_digest(payload) == digest:
                    saved_bindings.setdefault(entry, {})[digest] = payload
    for identifier, decision in decisions.items():
        if not isinstance(decision, dict) or decision.get("revoked") or decision.get("compacted"):
            continue
        version = decision.get("version")
        required = ("authority", "reason", "evidence", "plan") + (("execution",) if version == 2 else ())
        raw_before = decision.get("binding_before", {})
        if (identifier != review_digest(decision) or version not in (1, 2)
                or not all(isinstance(decision.get(field), str) and decision[field].strip() for field in required)
                or not isinstance(decision.get("entries"), dict)
                or not isinstance(decision.get("consumers"), dict)
                or not isinstance(raw_before, dict)):
            continue
        if version == 1:
            if any(not isinstance(payload, dict) for payload in raw_before.values()):
                continue
            for entry, payload in raw_before.items():
                saved_bindings.setdefault(entry, {})[review_digest(payload)] = payload
        elif any(not isinstance(digest, str) for digest in raw_before.values()):
            continue
        for key in decision["consumers"]:
            by_consumer.setdefault(key, {})[identifier] = decision
    visited = 0
    for key, claim in sorted(requirements.items()):
        visited += 1
        if not claim["token"]:
            continue
        prior = reviews.get(key, {})
        delta = preservation_delta(prior, claim)
        bindings = binding_proofs(delta, claim, baseline, saved_bindings)
        candidates = preservation_groups(delta, claim, bindings)
        allowed = {entry for entries in candidates for entry in entries}
        support: list[str] = []
        covered: set[str] = set()
        for entries in candidates:
            group = review_digest(entries)
            proposal = groups.setdefault(group, dict(entries=entries, consumers={}))
            proofs = {entry: bindings[entry] for entry in entries if entry in bindings}
            if proofs:
                proposal["binding_before"] = proofs
            proposal["consumers"][key] = preservation_witness(prior, claim, entries)
        for identifier, decision in by_consumer.get(key, {}).items():
            entries = decision["entries"]
            if (not entries or entries.keys() - allowed
                    or any(delta[entry] != value for entry, value in entries.items())
                    or decision["consumers"].get(key) != preservation_witness(prior, claim, entries)):
                continue
            expected_bindings = {entry: bindings[entry] for entry in entries if entry in bindings}
            if decision["version"] == 1:
                if decision.get("binding_before", {}) != expected_bindings:
                    continue
            else:
                expected_refs = {entry: review_digest(payload) for entry, payload in expected_bindings.items()}
                if decision.get("binding_before", {}) != expected_refs or any(
                        table_bindings.get(entry, {}).get(digest) != expected_bindings[entry]
                        for entry, digest in expected_refs.items()):
                    continue
            if active_decisions is not None and delta:
                active_decisions.add(identifier)
            covered.update(entries)
            if entries == delta:
                support.append(identifier)
        residual = {entry: value for entry, value in delta.items() if entry not in covered}
        consumers[key] = dict(candidate=claim["token"], changes=delta, residual=residual, support=sorted(support),
                              review=claim["review"], evidence=claim["evidence"],
                              ready=claim["ready"], cases=claim["cases"], checks=claim["tests"],
                              fallback=claim["fallback"], blockers=claim.get("blockers", []),
                              individual=(not delta and claim["review"] != "current") or bool(set(delta) - allowed),
                              joint_required=bool(delta and not residual and not support))
    plan = dict(groups=groups, consumers=consumers)
    if tracking:
        changed_consumers = sorted(
            key for key, entry in consumers.items() if entry.get("changes")
        )
        changed = len(changed_consumers)
        preserved = sum(1 for entry in consumers.values() if entry.get("support"))
        individual = sum(1 for entry in consumers.values() if entry.get("individual"))
        unknown = sum(1 for entry in consumers.values() if entry.get("fallback"))
        workflow_effort.record_internal(
            "preservation_plan",
            planner_input,
            "completed",
            (time.monotonic_ns() - started) // 1_000_000,
            None,
            {
                "consumer_visits": visited,
                "changed_digests": changed,
                "eligible_groups": len(groups),
                "preserved_consumers": preserved,
                "individual_consumers": individual,
                "unknown_ownership": unknown,
                "distinct_consumers": len(consumers),
            },
            affected_consumers=changed_consumers,
        )
    return plan


def preservation_store(area: t.Path) -> tuple[t.Path, bytes | None, t.Records, dict[str, t.Records]]:
    path = project.local(area, "metadata/provenance/preservation.json")
    original = outputs.read(path)
    store = records.parse(path, original) if original is not None else {}
    if not isinstance(store, dict):
        raise ValueError("invalid preservation store")
    if "version" in store:
        if (type(store.get("version")) is not int or store["version"] != 2
                or set(store) != {"version", "bindings", "decisions"}):
            raise ValueError("invalid preservation store")
        bindings = store["bindings"]
        decisions = store["decisions"]
        if (not isinstance(bindings, dict) or not isinstance(decisions, dict)
                or any(not isinstance(entry, str) or not isinstance(digests, dict)
                       or any(not isinstance(digest, str) or not isinstance(payload, dict)
                              for digest, payload in digests.items())
                       for entry, digests in bindings.items())
                or any(not isinstance(key, str) or not isinstance(value, dict)
                       for key, value in decisions.items())):
            raise ValueError("invalid preservation store")
        return path, original, decisions, bindings
    if any(not isinstance(key, str) or not isinstance(value, dict) for key, value in store.items()):
        raise ValueError("invalid preservation store")
    return path, original, store, {}


def shared_review(root: t.Path, index: t.Index, args: t.Record) -> int:
    _, area = project.config(root)
    writing = bool(args.get("accept") or args.get("revoke") or args.get("compact"))
    with (review_write_lock(area) if writing else nullcontext()):
        path, original, saved_decisions, store_bindings = preservation_store(area)
        original_review = review_store(area)[1]
        groups: t.Records = {}
        rows = index(root, interventions=groups)
        raw_baselines = args.get("baseline")
        if not raw_baselines:
            requested_baselines: list[str] = []
        elif isinstance(raw_baselines, str):
            requested_baselines = [raw_baselines]
        else:
            requested_baselines = [ref for ref in raw_baselines if isinstance(ref, str) and ref]
        baselines: list[t.Record] = []
        revisions_list: list[str] = []
        seen_revisions: set[str] = set()
        for ref in requested_baselines:
            with revisions.tree(root, ref) as (snapshot, revision):
                if revision in seen_revisions:
                    continue
                seen_revisions.add(revision)
                revisions_list.append(revision)
                path_in_tree = (area.relative_to(root) / "metadata/semantic.json").as_posix()
                declarations = records.load(project.local(snapshot, path_in_tree))
                base_map = {"node:" + key: node for key, node in declarations.get("nodes", {}).items()}
                base_map.update({"edge:" + edge["id"]: edge for edge in declarations.get("edges", [])})
                baselines.append(base_map)
        data = assess(root, rows, groups, binding_baseline=baselines)
        plan = data["preservation"]
        if len(revisions_list) == 1:
            plan["baseline"] = revisions_list[0]
        elif len(revisions_list) > 1:
            plan["baselines"] = revisions_list
        store_state = {"version": 2, "bindings": store_bindings, "decisions": saved_decisions}
        token = review_digest([plan, data["execution_basis"], store_state])
        if args.get("compact"):
            if args.get("group") or args.get("revoke"):
                raise ValueError("compaction cannot be combined with --group or --revoke")
            if args.get("accept") != token:
                raise ValueError("compaction requires the current plan --accept token")
            active = set(data["active_preservation"])
            for identifier, decision in saved_decisions.items():
                if identifier in active:
                    continue
                if decision.get("version") == 1 and not decision.get("compacted"):
                    raw_before = decision.get("binding_before")
                    if isinstance(raw_before, dict) and any(isinstance(v, dict) for v in raw_before.values()):
                        decision["binding_digests"] = {
                            entry: review_digest(payload)
                            for entry, payload in raw_before.items()
                            if isinstance(payload, dict)
                        }
                        decision.pop("binding_before", None)
                        decision["compacted"] = token
            referenced: set[tuple[str, str]] = set()
            for identifier in active:
                decision = saved_decisions.get(identifier, {})
                raw_before = decision.get("binding_before", {})
                if isinstance(raw_before, dict):
                    for entry, ref in raw_before.items():
                        if isinstance(ref, str):
                            referenced.add((entry, ref))
                        elif isinstance(ref, dict):
                            referenced.add((entry, review_digest(ref)))
            pruned_bindings: dict[str, t.Records] = {}
            for entry, digests in store_bindings.items():
                kept = {digest: payload for digest, payload in digests.items()
                        if (entry, digest) in referenced}
                if kept:
                    pruned_bindings[entry] = kept
            store_bindings = pruned_bindings
        elif args.get("revoke"):
            if args.get("group"):
                raise ValueError("revocation cannot be combined with --group")
            if args["revoke"] not in saved_decisions or args.get("accept") != token:
                raise ValueError("revocation requires an existing decision and current plan token")
            if saved_decisions[args["revoke"]].get("revoked"):
                raise ValueError("decision already revoked")
            saved_decisions[args["revoke"]]["revoked"] = token
        elif args.get("accept"):
            proposal = plan["groups"].get(args.get("group"))
            if (args["accept"] != token or not proposal or not all(
                    isinstance(args.get(field), str) and args[field].strip()
                    for field in ("authority", "reason", "evidence"))):
                raise ValueError("acceptance requires a named group, current plan, authority, rationale and independent evidence")
            if not all(plan["consumers"][key]["ready"] for key in proposal["consumers"]):
                raise ValueError("all consumers require current passing evidence and no open blockers")
            new_decision: t.Record = dict(
                version=2,
                plan=token,
                authority=args["authority"],
                reason=args["reason"],
                evidence=args["evidence"],
                execution=data["execution_basis"],
                entries=proposal["entries"],
                consumers=proposal["consumers"],
            )
            proposal_bindings = proposal.get("binding_before")
            if proposal_bindings:
                binding_refs: t.Strings = {}
                for entry, payload in proposal_bindings.items():
                    digest = review_digest(payload)
                    binding_refs[entry] = digest
                    store_bindings.setdefault(entry, {})[digest] = payload
                new_decision["binding_before"] = binding_refs
            if len(revisions_list) == 1:
                new_decision["baseline"] = revisions_list[0]
            elif len(revisions_list) > 1:
                new_decision["baselines"] = revisions_list
            saved_decisions[review_digest(new_decision)] = new_decision
        else:
            if args.get("requirement"):
                key = args["requirement"]
                if key not in plan["consumers"]:
                    raise ValueError("unknown review consumer")
                plan = {**plan, "consumers": {key: plan["consumers"][key]}, "groups": {
                    identifier: group for identifier, group in plan["groups"].items()
                    if key in group["consumers"]}}
            if args.get("summary"):
                print("Plan:", token)
                for identifier, proposal in sorted(plan["groups"].items()):
                    print(identifier, *sorted(proposal["entries"]), "·", len(proposal["consumers"]), "consumers")
                for key, consumer in sorted(plan["consumers"].items()):
                    print(key, consumer["review"], consumer["evidence"], "· residual:",
                          *sorted(consumer["residual"]))
            else:
                print(json.dumps(dict(token=token, **plan), sort_keys=True, indent=2))
            return 0
        require_review_snapshot(root, index, area, data["execution_basis"], groups, original_review, original)
        envelope = {"version": 2, "bindings": store_bindings, "decisions": saved_decisions}
        batch = outputs.Batch()
        batch.add(path, verification.encode(envelope), original)
        batch.apply()
        return 0


def review_state(decision: object, token: t.ReviewToken) -> t.Review:
    if decision is None:
        return "missing"
    if not isinstance(decision, dict):
        raise ValueError("invalid review decision")
    reason = decision.get("reason")
    if decision.get("inputs") == token and isinstance(reason, str) and reason.strip():
        return "current"
    return "stale"


def assess(
    root: t.Path,
    rows: t.Rows,
    groups: t.Records,
    checks: t.Checks | None = None,
    *,
    graph: t.Record | None = None,
    binding_baseline: t.Record | t.Sequence[t.Record] | None = None,
    claim_ledger: t.Path | None = None,
    claim_results: t.Record | None = None,
    trusted_root: t.Path | None = None,
) -> t.Record:
    cfg, area = project.config(root)
    repo, bindings = github_issues.settings(cfg, area, groups)
    path = project.local(area, "metadata/development.json")
    config = records.load(path) if path.exists() else {}
    receipt = project.local(area, "metadata/provenance/tests.json")
    record = records.load(receipt) if receipt.exists() else {}
    files = evidence_files(root, config)
    input_digest = inputs(root, config, rows, files)
    current = record.get("inputs") == input_digest
    reviews = review_store(area)[2]
    passed = set(record.get("passed", [])) if current else set()
    if checks is None:
        checks = verification.inspect(root, rows)[0]
    ids = {r["id"]: r for r in rows}
    claim_inputs: t.Records = {}
    claim_evaluation = None
    if project.local(area, "metadata/claims.json").exists():
        if __package__:
            from . import evidence_guidance
        else:
            import evidence_guidance
        claim_evaluation = evidence_guidance.evaluate_claims(
            root, rows, ledger_path=claim_ledger,
            passed_tests=passed if record.get("result") == "passed" else set(),
            trusted_root=trusted_root,
        )
        claim_inputs = claim_evaluation["review_inputs"]
        if claim_results is not None:
            claim_results.update(claim_evaluation)
    keys = sorted(k for k in ids if k.startswith("FR-"))
    specs = config.get("requirements", {})
    inventory = None
    boundary = None
    by_requirement: dict[str, list[str]] = {key: [] for key in keys}
    if "test_links" in config:
        if config["test_links"] != "semantic" or any(len(v) != 3 for v in specs.values()):
            raise ValueError("semantic test links require stage, scope and cases only")
        if __package__:
            from . import function_coverage, semantic
        else:
            import function_coverage
            import semantic
        if graph is None:
            graph = semantic.snapshot(root, rows)
        inventory = function_coverage.test_inventory(root, graph)
        boundary = review_boundary(root, area, graph, files)
        for name, entry in sorted(inventory.items()):
            for key in entry["requirements"]:
                by_requirement[key].append(name)
        specs = {key: [*value, by_requirement[key]] for key, value in specs.items()}
    if specs.keys() - set(keys):
        raise ValueError(f"unknown requirements {sorted(specs.keys() - set(keys))}")
    workspace_name = str(boundary["workspace"]) if boundary is not None else (
        "" if area.relative_to(root).as_posix() == "." else area.relative_to(root).as_posix()
    )
    protected_paths: set[str] = set(boundary["test_paths"]) if boundary is not None else set()
    for c in checks.values():
        protected_paths.update(c.get("protected", []))
        if c.get("spec", {}).get("kind") == "test":
            for p in c.get("input_files", {}):
                if is_bootstrap_input(p, workspace_name):
                    continue
                if boundary is not None:
                    if p in boundary["implements_paths"]:
                        continue
                    if (p in boundary["owners"] and p not in boundary["test_paths"]
                            and not p.startswith("tests/")
                            and not (workspace_name and p.startswith(workspace_name + "/tests/"))):
                        continue
                protected_paths.add(p)
    if boundary is not None:
        boundary["protected_paths"] = set(protected_paths)
    sorted_protected = sorted(protected_paths)
    sorted_test_paths = sorted(boundary["test_paths"]) if boundary is not None else []
    coverage_tests = list(boundary["coverage"].get("tests", [])) if boundary is not None else []
    requirements = {}
    for key in keys:
        stage, scope, cases, tests = specs.get(key, ("unmapped", "Needs review", [], by_requirement[key]))
        if (key in specs and stage not in STAGES) or any(
                k not in ids or not k.startswith("AC-") for k in cases):
            raise ValueError(f"invalid stage or acceptance reference for {key}")
        related = [k for k, g in groups.items() if key in g["depends"]]
        active = [k for k in related if groups[k]["state"] != "resolved"]
        suite_tests = list(tests)
        mapped = [n for n, c in checks.items() if key in c["scope"] and c.get("requirement", key) == key]
        if not suite_tests:
            evidence = "unmapped"
        elif inventory is not None:
            inv = inventory

            def validator_covers(test_name: str, check_name: str) -> bool:
                if test_name not in inv:
                    return False
                check = checks[check_name]
                return (
                    inv[test_name]["path"] in check.get("input_files", {})
                    or test_name in check["scope"]
                )

            def test_passed(test_name: str) -> bool:
                if record and current and record.get("result") == "passed" and test_name in passed:
                    return True
                return any(
                    checks[n]["state"] == "passed" and validator_covers(test_name, n)
                    for n in mapped
                )

            if all(test_passed(t_name) for t_name in suite_tests):
                evidence = "passed"
            elif record:
                evidence = "stale" if not current else "incomplete"
            else:
                cov_states = [
                    checks[n]["state"]
                    for t_name in suite_tests
                    if not test_passed(t_name)
                    for n in mapped
                    if validator_covers(t_name, n)
                ]
                evidence = next((s for s in cov_states if s != "passed"), "missing") if cov_states else "missing"
        else:
            evidence = (
                "missing" if not record
                else "stale" if not current
                else "passed" if record.get("result") == "passed" and set(suite_tests) <= passed
                else "incomplete"
            )
        if mapped:
            validator_states = [checks[n]["state"] for n in mapped]
            verdict = next((v for v in validator_states if v != "passed"), "passed")
            if not suite_tests or verdict != "passed":
                evidence = verdict
            tests = list(suite_tests) + ["validator:" + n for n in mapped]
        ready = evidence == "passed" and not active and bool(cases)
        token, subjects = None, []
        decision: t.EffectiveReview = "—"
        manifest: t.Strings = {}
        fallback: list[str] = []
        binding_details: t.Records = {}
        if stage in ("verified", "released"):
            # Independent of the execution receipt. A rerun cannot update a decision.
            contract = project.closure(rows, [key, *cases])
            validators = {n: str(checks[n].get("claim_fingerprint") or checks[n]["fingerprint"]) for n in mapped}
            subjects = sorted(set(contract).union(*(checks[n]["scope"] for n in mapped)))
            if boundary is not None and specs[key][3]:
                manifest, fallback = scoped_files(boundary, contract, files, binding_details)
                manifest["format:semantic-review"] = "1"
                manifest["mapping:" + key] = review_digest(specs[key])
                manifest["shared:evidence_inputs"] = review_digest(sorted(config.get("evidence_inputs", [])))
                manifest.update({"contract:" + k: review_digest(v) for k, v in contract.items()})
                manifest.update({"validator:" + n: v for n, v in validators.items()})
                for n in mapped:
                    for filename, digest in checks[n].get("input_files", {}).items():
                        manifest[f"validator:{n}:{filename}"] = digest
                    for subject, value in checks[n]["scope"].items():
                        manifest[f"validator:{n}:{subject}"] = review_digest(value)
                if key in claim_inputs:
                    manifest["claims:" + key] = review_digest(claim_inputs[key])
                token = t.ReviewToken(review_digest(manifest))
            else:
                token = t.ReviewToken(review_digest([specs[key], contract, validators,
                                                     files if specs[key][3] else {}]))
                if key in claim_inputs:
                    token = t.ReviewToken(review_digest([token, claim_inputs[key]]))
            prior = reviews.get(key)
            decision = review_state(prior, token)
            if manifest and decision == "current" and prior is not None:
                if prior.get("manifest") != manifest or not review_citations(prior["reason"], cases, tests):
                    decision = "stale"
            if not ready or decision != "current":
                stage = "review required"
        requirements[key] = dict(title=ids[key]["title"], stage=stage, scope=scope,
                                 cases=cases, tests=tests, evidence=evidence, related=related,
                                 review=decision, token=token, subjects=subjects, ready=ready,
                                 manifest=manifest, binding_details=binding_details,
                                 test_paths=sorted_test_paths,
                                 protected_paths=sorted_protected,
                                 coverage_tests=coverage_tests,
                                 workspace=workspace_name,
                                 fallback=fallback, wider_check_required=bool(fallback),
                                 blockers=active, suite_checks=by_requirement[key])
    _, _, saved_decisions, saved_bindings = preservation_store(area)
    active_preservation: set[str] = set()
    shared = preservation_plan(requirements, reviews, saved_decisions, binding_baseline,
                               saved_bindings, active_preservation)
    for key, entry in shared["consumers"].items():
        claim = requirements[key]
        if claim["review"] == "stale" and entry["support"]:
            claim["review"] = "retained"
            if claim["ready"]:
                claim["stage"] = specs[key][0]
        entry["review"] = claim["review"]
    verification.revalidation.gate(requirements, checks)
    if claim_evaluation is not None:
        evidence_guidance.apply_claim_gate(root, area, rows, requirements, evaluated=claim_evaluation)
    for key, entry in shared["consumers"].items():
        entry["ready"] = requirements[key]["ready"]
        entry["blockers"] = requirements[key]["blockers"] + requirements[key].get("blocked_by", [])
    milestones = []
    deferred = config.get("deferred_milestones", [])
    if not isinstance(deferred, list) or not all(isinstance(t, str) for t in deferred):
        raise ValueError("deferred_milestones must list milestone titles")
    if set(deferred) - {m[0] for m in config.get("milestones", [])}:
        raise ValueError("unknown deferred milestone")
    for title, exit_test, work, criteria in config.get("milestones", []):
        states = [groups[k]["state"] for k in work]
        done = sum(s == "resolved" for s in states) + sum(
            requirements[k]["stage"] in ("verified", "released") for k in criteria)
        total = len(work) + len(criteria)
        state = ("complete" if total and done == total else "blocked" if "blocked" in states
                 else "review required" if any(requirements[k]["stage"] == "review required" for k in criteria)
                 else "in progress" if done or any(r["stage"] == "in progress" and
                 set(r["related"]).intersection(work) for r in requirements.values()) else "planned")
        if title in deferred and state in ("planned", "in progress"):
            state = "deferred"
        milestones.append([title, state, f"{done}/{total}", exit_test, work + criteria])
    decisions = {k: v for k, v in config.get("decisions", {}).items() if groups[k]["state"] != "resolved"}
    validator_notes = {
        n: str(note)
        for n, c in checks.items()
        if (note := c.get("runtime_note"))
    }
    return dict(preservation=shared, active_preservation=sorted(active_preservation),
                execution_basis=review_digest([input_digest, record, checks]),
                test_inventory=inventory, validator_subjects={n: sorted(c["scope"]) for n,c in checks.items()},
                validators={n: c["state"] for n, c in checks.items()}, validator_notes=validator_notes,
                name=cfg["project"]["name"], repo=repo, bindings=bindings, requirements=requirements,
                work=groups, milestones=milestones, decisions=decisions, history=config.get("history", {}),
                suite=("missing" if not record else "stale" if not current else record["result"]),
                passes=len(passed), paths={k: v["path"] for k, v in ids.items()})


def summary(data: t.Record) -> list[str]:
    req, work = data["requirements"], data["work"]
    stages = Counter(v["stage"] for v in req.values())
    states = Counter(v["state"] for v in work.values())
    counts = ", ".join(f"{n} {s}" for s, n in sorted(stages.items()))
    notes = data.get("validator_notes", {})
    return [f"{len(req)} requirements" + (f" · {counts}" if counts else ""),
            f"{states['open']} open · {states['blocked']} blocked · {states['stale']} stale · "
            f"{states['resolved']} resolved obligations",
            *([f"Test record {data['suite']} · {data['passes']} passing tests on current inputs"]
              if data["suite"] != "missing" or not data["validators"] else []),
            *(f"Validator {name} · {state}" + (f" ({notes[name]})" if state == "stale" and notes.get(name) else "")
              for name, state in data["validators"].items()),
            *(f"{key} · contract review {r['review']}" for key, r in req.items()
              if r["review"] in ("missing", "stale"))]


def tables(data: t.Record) -> t.Iterator[tuple[str, list[str], list[t.Sequence[str]]]]:
    req = data["requirements"]
    yield "Milestones", ["Milestone", "State", "Gates", "Exit criterion", "Work"], [
        [title, state, gates, criterion, " ".join(keys)]
        for title, state, gates, criterion, keys in data["milestones"]]
    yield "Requirements", ["Requirement", "Stage", "Implemented scope and gaps", "Work"], [
        [k + " " + r["title"], r["stage"], r["scope"], " ".join(r["related"])] for k, r in req.items()]
    for closed in [False, True]:
        yield ("Resolved work" if closed else "Outstanding work"), [
            "ID", "Obligation", "State", "Blocked by", "Issue"], [
            [k, g["title"], g["state"], " ".join(b for b in g["blocked_by"]
                                                if data["work"][b]["state"] != "resolved"),
             f"#{data['bindings'][k]}" if k in data["bindings"] else "internal"]
            for k, g in data["work"].items() if (g["state"] == "resolved") == closed]
    yield "Decisions needed", ["Work", "Question"], list(data["decisions"].items())
    yield "Test coverage", ["ID", "Scenarios", "Evidence", "Contract review", "Mapped checks"], [
        [k, " ".join(r["cases"]), r["evidence"], r["review"], " ".join(r["tests"])] for k, r in req.items()]
    yield "Delivered changes", ["Commit", "Capability"], list(data["history"].items())


def console(data: t.Record, command: str) -> None:
    print(*summary(data), sep="\n")
    for title, headers, rows in tables(data):
        if command == "coverage" and title != "Test coverage":
            continue
        if command == "roadmap" and title in ("Test coverage", "Requirements", "Delivered changes"):
            continue
        if command == "progress" and title not in ("Requirements", "Milestones"):
            continue
        if rows and command != "status":
            print(title)
            for row in rows:
                print(" | ".join(row))


def report(data: t.Record, html: bool = False) -> str:
    base = f"https://github.com/{data['repo']}" if data["repo"] else ""
    def clean(s: str) -> str:
        return escape(s).replace("|", "&#124;").replace("\n", " ")

    def link(token: str) -> str:
        url = ""
        label = token
        if token in data["paths"]:
            url = "#" + token if html else base + "/blob/main/" + quote(data["paths"][token])
        elif token.startswith("#") and token[1:].isdigit():
            url = base + "/issues/" + token[1:]
        elif token in data["bindings"]:
            url = base + "/issues/" + str(data["bindings"][token])
        elif token in data["history"]:
            url, label = base + "/commit/" + quote(token), token[:8]
        elif token.startswith("test_") and token.count(".") == 2:
            url = base + "/blob/main/tests/python/" + quote(token.split(".")[0]) + ".py"
            label = token.split(".")[-1]
        if not url or not base:
            return clean(label)
        if html:
            return f'<a href="{escape(url)}">{clean(label)}</a>'
        return f"[{clean(label)}]({url})"

    title = clean(data["name"]) + " development status"
    lines = [f'<section id="development"><h2>{title}</h2>' if html else "# " + title]
    mapped = sum(bool(r["tests"]) for r in data["requirements"].values())
    notes = summary(data) + [
        f"{mapped} of {len(data['requirements'])} requirements have mapped tests. "
        "Coverage counts links to tests, not lines of code or proof of completeness.",
        "Gates count resolved obligations or verified requirements. States come from Git. "
        "GitHub discussions may change independently."]
    for note in notes:
        lines.append(f"<p>{clean(note)}</p>" if html else "\n" + clean(note))
    if base:
        links = [(base + "/issues?q=is%3Aissue+is%3A" + state, state.title() + " issues")
                 for state in ("open", "closed")]
        lines.append(" · ".join(f'<a href="{url}">{label}</a>' if html else
                                f'[{label}]({url})' for url, label in links))
    for section, headers, rows in tables(data):
        lines.append(f"<h3>{section}</h3>" if html else f"\n## {section}\n")
        if not rows:
            lines.append("<p>None recorded.</p>" if html else "None recorded.")
            continue
        if html:
            lines.append('<div class="scroll"><table><tr>' +
                         "".join(f"<th>{h}</th>" for h in headers) + "</tr>")
        else:
            lines.extend(["| " + " | ".join(headers) + " |", "|---" * len(headers) + "|"])
        for row in rows:
            cells = [" ".join(link(t) for t in s.split()) or "—" for s in row]
            lines.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
                         if html else "| " + " | ".join(cells) + " |")
        if html:
            lines.append("</table></div>")
    if html:
        lines.append("</section>")
    return "\n".join(lines) + "\n"
