"""Plan property checks using current observations. No project command runs here."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from graphlib import CycleError, TopologicalSorter

if __package__:
    from . import contracts as t
    from . import observations, reads, receipts
    from .incremental import canonical
    from .outputs import sha
    from .vocabulary import check, name
else:
    import contracts as t
    import observations
    import reads
    import receipts
    from incremental import canonical
    from outputs import sha
    from vocabulary import check, name


FIELDS = {"claim", "assumptions", "target"}
VERSION = "property-1"
PYTHON_FLOOR = (3, 10)


def digest(value: object) -> str:
    return sha(canonical(value).encode())


def runtime_policy(
    c: t.Check,
    target: str,
    problems: list[str],
) -> tuple[object, list[str] | None]:
    spec = c["spec"]
    uses_python = (
        target == "python"
        or "{python}" in spec.get("command", [])
        or any(
            "{python}" in a.get("command", [])
            for a in c.get("comparison", {}).get("targets", {}).values()
            if not a.get("reference")
        )
    )
    if not uses_python:
        return f"target:{target}:{spec['version']}", None
    impl_name = sys.implementation.name
    cache_tag = sys.implementation.cache_tag or impl_name
    major, minor = sys.version_info[0], sys.version_info[1]
    recorded = [cache_tag, sys.version, sys.platform]
    if (major, minor) < PYTHON_FLOOR:
        problems.append("unsupported Python runtime (<3.10)")
    policy = spec.get("runtime", "compatible")
    if policy == "compatible":
        descriptor: object = "python>=3.10"
    elif policy == "minor":
        descriptor = [impl_name, f"{major}.{minor}"]
    elif policy == "exact":
        descriptor = list(recorded)
    else:
        raise ValueError(f"invalid runtime policy: {policy}")
    return descriptor, recorded


def format_runtime(rt: object) -> str:
    if isinstance(rt, list):
        if len(rt) == 3 and all(isinstance(s, str) for s in rt):
            tag, ver, plat = rt
            short_ver = ver.split()[0] if ver.strip() else ""
            return f"{tag} ({short_ver}, {plat})" if short_ver else f"{tag} ({plat})"
        if len(rt) == 2 and all(isinstance(s, str) for s in rt):
            return f"{rt[0]} {rt[1]}"
    if isinstance(rt, str):
        return rt
    return str(rt)


def read_basis(
    graph: t.Record,
    claim: str,
    target: str,
    schema: t.Record,
    problems: list[str],
) -> tuple[t.Strings, t.Record, dict[str, t.Rows]]:
    """Fingerprint query semantics and output. Active inputs are separately refreshed."""
    queries: dict[str, t.Query] = graph["reads"]
    selected = {
        k: q
        for k, q in queries.items()
        if q["definition"]["consumer"] == claim and q["definition"]["target"] in ("*", target)
    }
    check(selected, f"{claim}: declare a named read for {target}")
    definitions = {}
    pending = list(selected)
    while pending:
        k = pending.pop()
        if k not in definitions:
            definition = queries[k]["definition"]
            definitions[k] = digest(definition)
            pending.extend(reads.dependencies(definition["select"], schema))
    values = {}
    active: dict[str, t.Rows] = {}
    for k, q in sorted(selected.items()):
        if q["output"]["state"] != "known":
            problems.append(f"{k}: {q['output']['reason']}")
        else:
            values[k] = q["output"]["value"]
    pending = list(selected)
    while pending:
        k = pending.pop()
        if k in active:
            continue
        pending.extend(
            a["selector"]["query"] for a in queries[k]["active"] if "query" in a["selector"]
        )
        active[k] = [
            dict(selector=a["selector"], observation=digest(a["observation"]))
            for a in queries[k]["active"]
        ]
    return definitions, values, active


def claim_vocabulary(graph: t.Record, schema: t.Record, claim: str, target: str) -> str:
    """Bind the same definition closure that a reviewer can inspect with explain --schema."""
    if __package__:
        from . import semantic, vocabulary
    else:
        import semantic
        import vocabulary

    registry = graph["registry"]
    policy = {k: v for k, v in schema.items() if k not in ("parents", "relations")}
    interpreter = [registry["ontology"], registry["profile"]["semantic_version"],
                   vocabulary.ROLES, policy]
    trace = semantic.query(graph, claim, target=target, include_schema=True)
    if graph["generation"] != "complete" or trace["status"] != "complete":
        return digest([interpreter, "incomplete", graph["vocabulary"]])
    definitions = registry["nodes"]
    used = {k: definitions[k]["digest"] for k in trace["paths"] if k in definitions}
    return digest([interpreter, "scoped", used])


def bind(root: t.Path, rows: t.Rows, checks: t.Checks, saved: t.Records) -> t.Checks:
    """Preserve each validator's existing file and transitive subject boundary."""
    if __package__:
        from . import project, semantic, specmake, vocabulary
    else:
        import project
        import semantic
        import specmake
        import vocabulary
    locations: t.Records = {}
    groups: t.Records = {}
    check(
        rows == specmake.index(root, locations=locations, interventions=groups),
        "index changed during assessment",
    )
    graph = semantic.snapshot(root, rows, locations=locations, audit=True)
    _, area = project.config(root)
    base_spec, _ = vocabulary.resolve_profile(root)
    schema = vocabulary.registry(semantic.read_config(area).get("vocabulary"), base_spec=base_spec)
    all_nodes, _ = vocabulary.view(graph)
    owners = {}
    for key, c in checks.items():
        spec = c["spec"]
        if not FIELDS.intersection(spec):
            continue
        claim = spec.get("claim")
        if (
            not isinstance(claim, str)
            or not name(claim)
            or claim in owners
            or graph["nodes"].get(claim, {}).get("kind") != "Claim"
        ):
            raise ValueError(f"{key}: expected one checker per declared Claim")
        req = graph["nodes"][claim].get("properties", {}).get("requirement")
        check(
            isinstance(req, str) and req.startswith("FR-") and req in c["scope"],
            f"{key}: Claim needs a requirement in validator scope",
        )
        check(
            all(
                isinstance(spec.get(k), str) and spec[k].strip()
                for k in ("target", "kind", "version")
            )
            and spec.get("inputs")
            and isinstance(spec.get("assumptions"), list)
            and all(isinstance(a, str) and a.strip() for a in spec["assumptions"]),
            f"{key}: declare target, kind, version, checker inputs and assumptions",
        )
        owners[claim] = key
        c["claim"] = claim
        c["requirement"] = req
        c["premises"] = {}
        c["problems"] = []
    for claim, key in owners.items():
        c = checks[key]
        target = c["spec"]["target"]
        problems = c["problems"]
        node = graph["nodes"][claim]
        if node.get("resolution", "resolved") != "resolved":
            problems.append("unresolved claim")
        if graph["generation"] != "complete":
            problems.append("incomplete semantic scope")
        if c["unmatched"]:
            problems.append("missing checker inputs " + str(c["unmatched"]))
        definitions, values, active = read_basis(graph, claim, target, schema, problems)
        c["active"] = active
        c["values"] = values
        related = set(c["scope"]) | {claim}
        links = {}
        for eid, e in graph["edges"].items():
            if e["context"].get("target", "*") not in ("*", target) or e["standing"] in (
                "rejected",
                "deferred",
                "superseded",
            ):
                continue
            u, v = e["source"], e["target"]
            if e["relation"] == "conflicts_with" and related.intersection((u, v)):
                problems.append(f"disputed via {eid}")
            elif e["relation"] == "assumes" and u in related:
                links[eid] = digest(e)
                parent = owners.get(v)
                if (
                    e["standing"] != "accepted"
                    or not parent
                    or checks[parent]["spec"]["target"] not in ("*", target)
                ):
                    problems.append(f"unsupported premise {eid} -> {v}")
                else:
                    c["premises"][eid] = parent
            elif u == claim:
                value = observations.projection(all_nodes.get(v), e["property"])
                links[eid] = digest([e, value])
                if value is None or e["standing"] != "accepted":
                    problems.append(f"uncertain edge {eid}")
        for oid, g in groups.items():
            if (
                g["state"] != "resolved"
                and related.intersection(g["depends"])
                and (not g["targets"] or target in g["targets"])
            ):
                problems.append(f"{oid} {g['state']}")
        descriptor, recorded = runtime_policy(c, target, problems)
        c["recorded_runtime"] = recorded
        c["basis"] = dict(
            protocol=VERSION,
            validator=c["fingerprint"],
            claim=claim,
            subject=digest(node),
            target=target,
            vocabulary=claim_vocabulary(graph, schema, claim, target),
            links=links,
            runtime=descriptor,
            definitions=definitions,
            observations={k: digest(v) for k, v in values.items()},
        )
    order = TopologicalSorter({k: set(c.get("premises", {}).values()) for k, c in checks.items()})
    try:
        order.prepare()
    except CycleError:
        pass
    ordered: t.Checks = {}
    while order.is_active():
        batch = order.get_ready()
        for key in sorted(batch):
            c = checks[key]
            if "claim" in c:
                c["basis"]["premises"] = {
                    eid: checks[parent]["fingerprint"] for eid, parent in c["premises"].items()
                }
                c["fingerprint"] = digest(c["basis"])
                static_basis = {k: v for k, v in c["basis"].items() if k != "runtime"}
                static_basis["validator"] = c.get("claim_fingerprint", c["basis"]["validator"])
                static_basis["premises"] = {
                    eid: checks[parent].get("claim_fingerprint", checks[parent]["fingerprint"])
                    for eid, parent in c["premises"].items()
                }
                c["claim_fingerprint"] = digest(static_basis)
                c["own"] = receipt_state(c, saved.get(key))
                c["state"] = "blocked" if blocked(c, ordered) else c["own"]
                if c["state"] == "stale":
                    prior = saved.get(key, {})
                    prior_basis = prior.get("basis") if isinstance(prior, dict) else None
                    if (
                        isinstance(prior_basis, dict)
                        and {k: v for k, v in prior_basis.items() if k != "runtime"}
                        == {k: v for k, v in c["basis"].items() if k != "runtime"}
                        and prior_basis.get("runtime") != c["basis"].get("runtime")
                    ):
                        old_label = format_runtime(
                            prior.get("recorded_runtime") or prior_basis.get("runtime")
                        )
                        new_label = format_runtime(
                            c.get("recorded_runtime") or c["basis"].get("runtime")
                        )
                        c["runtime_note"] = (
                            f"runtime mismatch: recorded {old_label}, active {new_label}"
                        )
            ordered[key] = c
        order.done(*batch)
    for key in sorted(checks.keys() - ordered.keys()):
        c = checks[key]
        c["problems"].append("circular or blocked support")
        c["state"] = c["own"] = "blocked"
        ordered[key] = c
    return ordered


def receipt_state(c: t.Check, receipt: t.Record | None) -> t.Receipt:
    if not receipt:
        return "missing"
    if receipt.get("inputs") != c["fingerprint"] or receipt.get("basis") != c["basis"]:
        return "stale"
    if receipt.get("validator") != c["spec"] or not isinstance(receipt.get("active"), dict):
        return "unknown"
    if c.get("recorded_runtime") is None:
        if receipt.get("recorded_runtime") is not None:
            return "unknown"
    elif "recorded_runtime" in receipt:
        rec = receipt["recorded_runtime"]
        if not (
            isinstance(rec, list)
            and len(rec) == 3
            and all(isinstance(s, str) and s.strip() for s in rec)
        ):
            return "unknown"
        parts = rec[1].split()[0].split(".")[:2]
        try:
            if len(parts) != 2 or (int(parts[0]), int(parts[1])) < PYTHON_FLOOR:
                return "unknown"
        except ValueError:
            return "unknown"
    if (
        any(
            not isinstance(items, list)
            or not items
            or any(
                not isinstance(a, dict)
                or not isinstance(a.get("selector"), dict)
                or not isinstance(a.get("observation"), str)
                or len(a["observation"]) != 64
                for a in items
            )
            for items in receipt["active"].values()
        )
        or not c["values"].keys() <= receipt["active"].keys()
    ):
        return "unknown"
    verdict = receipts.decide("claim", receipt.get("result"), receipt.get("exit_code")).state
    if "comparison" in c:
        summary = receipt.get("comparison")
        if (
            not isinstance(summary, dict)
            or summary.get("inputs") != c["fingerprint"]
            or summary.get("result") != verdict
            or summary.get("errors") != []
            or not isinstance(summary.get("cases"), dict)
            or not c["comparison"]["examples"].keys() <= summary["cases"].keys()
        ):
            return "unknown"
        if verdict == "passed" and any(
            not isinstance(row, dict)
            or row.get("failed") != []
            or not isinstance(row.get("actual"), dict)
            or row["actual"].keys() != c["comparison"]["targets"].keys()
            for row in summary["cases"].values()
        ):
            return "unknown"
    if verdict == "failed" and not isinstance(receipt.get("witness"), dict):
        return "unknown"
    return verdict


def blocked(c: t.Check, checks: Mapping[str, t.Status]) -> list[str]:
    if c.get("problems"):
        return list(c["problems"])
    return [
        f"{eid}: prerequisite {parent} {checks[parent]['state']}"
        for eid, parent in c.get("premises", {}).items()
        if checks[parent]["state"] != "passed"
    ]


def report(checks: t.Checks, saved: t.Records, assessment: t.Record) -> t.Record:
    decisions = {}
    for key, c in checks.items():
        prior = saved.get(key, {})
        state = c["state"]
        reasons = blocked(c, checks)
        if reasons:
            action = (
                "request decision"
                if any(
                    r.startswith(("disputed", "OBL-", "circular", "unsupported")) for r in reasons
                )
                else "recheck"
            )
        elif state == "passed":
            action = "retain"
            reasons = ["current execution evidence for declared inputs"]
        elif state == "failed" and "claim" in c:
            action = "repair"
            reasons = ["checker reported disagreement"]
        else:
            action = "recheck"
            reasons = (
                [f"stale execution evidence ({c['runtime_note']})"]
                if state == "stale" and c.get("runtime_note")
                else [f"{state} execution evidence"]
            )
        old = prior.get("basis", {"validator": prior.get("inputs")})
        if not isinstance(old, dict):
            old = {}
        new = c.get("basis", {"validator": c["fingerprint"]})
        delta = {
            k: dict(before=old.get(k), after=new.get(k))
            for k in sorted(old.keys() | new.keys())
            if old.get(k) != new.get(k)
        }
        decisions[key] = dict(
            action=action,
            state=state,
            claim=c.get("claim"),
            reasons=reasons,
            premises=c.get("premises", {}),
            before=prior.get("inputs"),
            after=c["fingerprint"],
            changes=delta,
            witness=prior.get("witness") if state == "failed" else None,
            recorded_runtime=prior.get("recorded_runtime"),
            active_runtime=c.get("recorded_runtime"),
            read_changes=dict(before=prior.get("active"), after=c.get("active"))
            if c.get("active") != prior.get("active")
            else {},
            active_changed=c.get("active") != prior.get("active"),
        )
    reviews = {}
    for key, r in assessment["requirements"].items():
        if not r["token"]:
            continue
        reviews[key] = dict(
            blocked_by=r.get("blocked_by", []),
            review=r["review"],
            evidence=r["evidence"],
            eligible=r["stage"] in ("verified", "released"),
            action="retain"
            if r["stage"] in ("verified", "released")
            else "repair"
            if any(
                decisions[n]["action"] == "repair"
                for n, c in checks.items()
                if c.get("requirement") == key
            )
            else "request decision"
            if r["evidence"] == "passed" or r.get("blocked_by")
            else "recheck",
        )
    return dict(
        validators=decisions,
        requirements=reviews,
        removed_validators=sorted(saved.keys() - checks.keys()),
        pending_obligations={
            k: g["state"] for k, g in assessment["work"].items() if g["state"] != "resolved"
        },
    )


def verdict(process: t.CompletedProcess[bytes]) -> tuple[t.Verdict, t.Record | None]:
    """Distinguish a reported counterexample from an arbitrary process failure."""
    if __package__:
        from . import records
    else:
        import records
    try:
        answer = records.parse("checker output", process.stdout)
        json.dumps(answer, allow_nan=False).encode()
    except (ValueError, RecursionError):
        return "unknown", None
    if process.returncode == 0 and answer == {"verdict": "pass"}:
        return "passed", None
    witness = answer.get("witness")
    if (
        process.returncode == 1
        and answer.get("verdict") == "disagreement"
        and isinstance(witness, dict)
        and {"input", "expected", "actual"} <= witness.keys()
        and not observations.same(witness["expected"], witness["actual"])
    ):
        return "failed", witness
    return "unknown", None


def gate(requirements: t.Records, checks: t.Checks) -> None:
    """Execution can finish before review. No dependent promotion on unreviewed premises."""
    dependencies: dict[str, set[str]] = {}
    for c in checks.values():
        if "claim" in c:
            key = c["requirement"]
            parents = dependencies.setdefault(key, set())
            parents.update(
                checks[p]["requirement"]
                for p in c["premises"].values()
                if checks[p]["requirement"] != key
            )
    # Derive grounded requirements. A cycle of reviews cannot bootstrap itself.
    current = {k for k, r in requirements.items() if r["stage"] in ("verified", "released")}
    grounded = current - dependencies.keys()
    while True:
        ready = {k for k in current - grounded if dependencies[k] <= grounded}
        if not ready:
            break
        grounded.update(ready)
    for k, parents in dependencies.items():
        r = requirements[k]
        if parents - grounded:
            r["ready"] = False
            r["blocked_by"] = sorted(parents - grounded)
            if r["stage"] in ("verified", "released"):
                r["stage"] = "review required"
