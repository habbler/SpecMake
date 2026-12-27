"""Compare two projections. No permission to skip mandatory validation."""

from __future__ import annotations

import json
from collections import defaultdict, deque

if __package__:
    from . import contracts as t
    from . import vocabulary
    from .vocabulary import check
else:
    import contracts as t
    import vocabulary
    from vocabulary import check


def same(left: object, right: object) -> bool:
    # A Boolean is not a count. Python's structural equality conflates True and 1.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def projection(node: t.Record | None, selector: str) -> object:
    if not node or node.get("resolution", "resolved") != "resolved":
        return None
    if selector == "whole@1":
        return node
    if selector == "location@1":
        if "regions" in node:
            return [
                (s["selected"]["path"], s["selected"]["start"], s["selected"]["end"])
                for s in node["regions"]
            ]
        return {k: v for k, v in node.get("location", {}).items() if k != "digest"} or None
    field = {"content@1": "digest", "title@1": "title", "signature@1": "signature"}.get(selector)
    if field:
        return node.get(field)
    props = node.get("properties", {})
    if selector in props:
        return props[selector]
    return None


def compare(
    before: t.Record,
    after: t.Record,
    schema: t.Record,
    target: str | None = None,
) -> t.Record:
    """Use both generations. Do not equate missing observations or circular support."""
    for g in (before, after):
        check(
            isinstance(g, dict)
            and g.get("version") == "1"
            and isinstance(g.get("nodes"), dict)
            and isinstance(g.get("edges"), dict),
            "expected a version 1 graph snapshot",
        )
        check(isinstance(g.get("reads", {}), dict), "malformed snapshot reads")
        for q in g.get("reads", {}).values():
            check(
                isinstance(q, dict)
                and isinstance(q.get("definition"), dict)
                and all(
                    isinstance(q["definition"].get(k), str)
                    for k in ("consumer", "target", "version")
                )
                and isinstance(q.get("active"), list)
                and isinstance(q.get("output"), dict)
                and q["output"].get("state") in ("known", "unknown"),
                "malformed snapshot read",
            )
        evidence = g.get("evidence", {})
        check(
            isinstance(evidence, dict)
            and all(
                isinstance(evidence.get(k, {}), dict)
                for k in ("validators", "requirements", "obligations")
            )
            and all(
                isinstance(v, dict) and "state" in v
                for v in evidence.get("obligations", {}).values()
            )
            and all(
                isinstance(v, dict) and {"stage", "evidence"} <= v.keys()
                for v in evidence.get("requirements", {}).values()
            ),
            "invalid snapshot evidence",
        )
    before_reg = before.get("registry")
    after_reg = after.get("registry")
    has_registry = (
        isinstance(before_reg, dict)
        and isinstance(after_reg, dict)
        and isinstance(before_reg.get("nodes"), dict)
        and isinstance(after_reg.get("nodes"), dict)
        and before_reg.get("ontology") == after_reg.get("ontology")
        and before_reg.get("version") == after_reg.get("version")
    )
    old_reg: t.Records = before_reg["nodes"] if has_registry else {}
    new_reg: t.Records = after_reg["nodes"] if has_registry else {}
    old = {**old_reg, **before["nodes"]} if has_registry else before["nodes"]
    new = {**new_reg, **after["nodes"]} if has_registry else after["nodes"]
    left, right = before["edges"], after["edges"]
    delta = {}
    pending: dict[str, t.Rows] = {}
    reads = defaultdict(list)
    retained = []
    uncertain = (before.get("vocabulary") != after.get("vocabulary")) and not has_registry
    changed_defs = (
        {
            k
            for k in old_reg.keys() | new_reg.keys()
            if not same(old_reg.get(k), new_reg.get(k))
        }
        if has_registry
        else set()
    )
    reg_ontology = before_reg["ontology"] if has_registry else vocabulary.ONTOLOGY
    reg_version = before_reg["version"] if has_registry else "1"

    def kind_lineage(reg_nodes: t.Records, kind_name: str | None) -> set[str]:
        seen: set[str] = set()
        current = kind_name
        while isinstance(current, str):
            nid = vocabulary.kind_id(current, reg_version, reg_ontology)
            if nid in seen:
                break
            seen.add(nid)
            node = reg_nodes.get(nid)
            if not node:
                break
            current = node.get("properties", {}).get("parent@1")
        return seen

    def schema_affected(e: t.Record) -> bool:
        if not changed_defs:
            return False
        rel_nid = vocabulary.relation_id(e["relation"], reg_version, reg_ontology)
        if rel_nid in changed_defs:
            return True
        for side in (e["source"], e["target"]):
            for reg_nodes, node_map in ((old_reg, old), (new_reg, new)):
                node = node_map.get(side)
                if node and (kind_lineage(reg_nodes, node.get("kind")) & changed_defs):
                    return True
        return False
    for key in sorted(old.keys() | new.keys()):
        if key not in old or key not in new:
            delta[key] = ["added" if key in new else "removed"]
        elif not same(old[key], new[key]):
            delta[key] = sorted(
                k
                for k in old[key].keys() | new[key].keys()
                if not same(old[key].get(k), new[key].get(k))
            ) or ["metadata"]

    def scoped(e: t.Record | None) -> bool:
        check(
            e is None or (isinstance(e, dict) and isinstance(e.get("context"), dict)),
            "malformed snapshot edge",
        )
        return bool(e and (not target or e.get("context", {}).get("target", "*") in ("*", target)))

    def observe(edges: t.Records, nodes: t.Records, eid: str) -> t.Record | None:
        e = edges.get(eid)
        if not e:
            return None
        return dict(
            selector=e["property"],
            subject=e["target"],
            target=e["context"].get("target", "*"),
            value=projection(nodes.get(e["target"]), e["property"]),
        )

    def mark(key: str, edge: str, reason: str) -> None:
        item = dict(
            edge=edge,
            reason=reason,
            target=target or (right.get(edge) or left[edge])["context"].get("target", "*"),
            before=observe(left, old, edge),
            after=observe(right, new, edge),
        )
        if item not in pending.setdefault(key, []):
            pending[key].append(item)

    decisions = {}
    orphaned = set()
    unknown = False
    changes = {}

    def applicable(q: t.Record | None) -> bool:
        return bool(q and (not target or q["definition"]["target"] in ("*", target)))

    for name in sorted(before.get("reads", {}).keys() | after.get("reads", {}).keys()):
        a, b = [g.get("reads", {}).get(name) for g in (before, after)]
        if not (applicable(a) or applicable(b)):
            continue
        if not a or not b or not same(a["definition"], b["definition"]):
            reason = "read definition changed"
        elif uncertain or any(q["output"]["state"] != "known" for q in (a, b)):
            reason = "unknown observation"
        elif not same(a["output"], b["output"]):
            reason = "observed value changed"
        elif not same(a["active"], b["active"]):
            reason = "replaced reads with equal output"
        else:
            continue
        unknown |= any(q and q["output"]["state"] != "known" for q in (a, b) if q)
        changes[name] = dict(before=a, after=b, reason=reason)
        if reason != "replaced reads with equal output":
            for consumer, scope in sorted(
                {
                    (q["definition"]["consumer"], q["definition"]["target"])
                    for q in (a, b)
                    if applicable(q)
                }
            ):
                pending.setdefault(consumer, []).append(
                    dict(edge="query:" + name, reason=reason, target=scope, before=a, after=b)
                )

    for eid in sorted(left.keys() | right.keys()):
        a, b = left.get(eid), right.get(eid)
        if not (scoped(a) or scoped(b)):
            continue
        if not same(a, b):
            decisions[eid] = dict(before=a, after=b)
            if (
                scoped(a)
                and a["standing"] == "accepted"
                and (
                    not b
                    or b["standing"] != "accepted"
                    or any(a[k] != b[k] for k in ("source", "target", "relation", "context"))
                )
            ):
                orphaned.add(eid)
        for e in [a, b] if not same(a, b) else [b]:
            if not scoped(e):
                continue
            check(
                all(
                    isinstance(e.get(k), str)
                    for k in ("standing", "source", "target", "relation", "property")
                ),
                f"malformed edge {eid}",
            )
            role = schema["relations"].get(e["relation"], {}).get("role")
            if e["standing"] in ("rejected", "superseded", "deferred"):
                continue
            if role in ("history", "context", "symmetric", "support"):
                if (
                    not same(a, b)
                    or e["source"] in delta
                    or e["target"] in delta
                    or schema_affected(e)
                ):
                    for key in (e["source"], e["target"]):
                        mark(key, eid, "schema definition changed" if schema_affected(e) else "review relationship")
                continue
            u, v = e["source"], e["target"]
            reads[v].append((u, eid))
            if role is None or projection((old if e is a else new).get(v), e["property"]) is None:
                unknown = True
            if not same(a, b):
                mark(u, eid, "read set changed")
            elif uncertain or role is None:
                mark(u, eid, "vocabulary changed or unknown")
            elif schema_affected(e):
                mark(u, eid, "schema definition changed")
            else:
                x, y = (projection(g.get(v), e["property"]) for g in (old, new))
                if x is None or y is None:
                    unknown = True
                    mark(u, eid, "unknown observation")
                elif not same(x, y):
                    mark(u, eid, "observed value changed")
                elif v in delta:
                    retained.append(eid)
    queue = deque(sorted(pending))
    while queue:
        v = queue.popleft()
        for u, eid in reads[v]:
            if u not in pending:
                mark(u, eid, f"pending prerequisite {v}")
                queue.append(u)
    evidence_changes, pending_evidence = compare_evidence(before, after)
    orphaned.update(g["edge"] for g in after.get("gaps", []) if scoped(right.get(g["edge"])))
    incomplete = (
        unknown
        or uncertain
        or (("evidence" in before) != ("evidence" in after))
        or any(g.get("diagnostics") or g.get("gaps") for g in (before, after))
    )
    return dict(
        categories=categories(old, new, delta),
        evidence_changes=evidence_changes,
        pending_evidence=pending_evidence,
        baseline=before.get("revision", "snapshot"),
        target=target,
        query_changes=changes,
        decisions=decisions,
        orphaned_links=sorted(orphaned),
        removed_assertions=sorted(
            k
            for k, n in old.items()
            if n["kind"] == "Assertion" and new.get(k, {}).get("kind") != "Assertion"
        ),
        changed=delta,
        recheck=pending,
        unchanged_observations=sorted(set(retained)),
        wider_check_required=bool(incomplete),
        advisory=True,
    )


def assurance(graph: t.Record, requirements: t.Records) -> t.Records:
    """Report support for recorded claims without conferring new review authority."""
    from graphlib import TopologicalSorter

    support = defaultdict(set)
    conflicts: set[str] = set()
    incomplete = {gap["edge"] for gap in graph["gaps"]}
    unknown = set()
    for eid, e in graph["edges"].items():
        if e["standing"] in ("rejected", "superseded", "deferred"):
            continue
        a, b = e["source"], e["target"]
        if e["relation"] == "conflicts_with":
            conflicts.update((a, b))
        if eid in incomplete:
            unknown.add(a)
        if e["standing"] == "accepted" and e["relation"] == "assumes":
            support[a].add(b)
    # Existing evidence can be referenced, but a mapping alone does not establish a claim.
    claims = {k: n for k, n in graph["nodes"].items() if n["kind"] == "Claim" or k in requirements}
    for key, node in claims.items():
        name = node.get("properties", {}).get("requirement")
        if key not in requirements and isinstance(name, str) and name in requirements:
            support[key].add(name)
    sort = TopologicalSorter({k: support[k] for k in claims})
    from graphlib import CycleError

    try:
        sort.prepare()
    except CycleError:
        pass  # Evaluate independent branches. The unready remainder stays unknown.
    states: t.Strings = {}
    while sort.is_active():
        batch = sort.get_ready()
        for key in batch:
            claim = claims.get(key, {})
            req = requirements.get(key)
            basis = claim.get("properties", {}).get("requirement")
            if key in conflicts:
                result = "disputed"
            elif key in unknown or claim.get("resolution", "resolved") != "resolved":
                result = "unresolved"
            elif any(states.get(k) != "current" for k in support[key]):
                result = "unsupported premise"
            elif req:
                result = "current" if req["stage"] in ("verified", "released") else req["stage"]
            elif isinstance(basis, str) and basis in requirements:
                result = "mapped evidence only"
            else:
                result = "missing evidence"
            states[key] = result
        sort.done(*batch)
    return {
        k: dict(
            status=states.get(k, "circular or blocked"),
            premises=sorted(support[k]),
            execution=requirements.get(k, {}).get("evidence"),
            review=requirements.get(k, {}).get("review"),
        )
        for k in sorted(claims)
    }


def categories(
    before: t.Records,
    after: t.Records,
    delta: dict[str, list[str]],
) -> dict[str, list[str]]:
    """Classify observable differences. Syntax can suggest but cannot prove behavior."""
    result = {}
    for key, fields in delta.items():
        a, b = before.get(key), after.get(key)
        if not a or not b:
            result[key] = fields
            continue
        kinds = set()
        if not same(projection(a, "location@1"), projection(b, "location@1")):
            kinds.add("location")
        if "signature" in fields:
            kinds.add("interface")
        if "syntax" in fields:
            kinds.update(("syntax", "possible behavior"))
        if "digest" in fields:
            kinds.add("content")
            if "syntax" not in b and b["kind"] in (
                "Predicate",
                "Implementation",
                "Function",
                "BusinessRule",
            ):
                kinds.add("possible behavior")
        if b["kind"] in (
            "Evidence",
            "Assertion",
            "Test",
            "Result",
            "Proof",
            "Review",
            "Counterexample",
        ):
            kinds.add("evidence")
        if "properties" in fields:
            kinds.add("properties")
            for prop in a.get("properties", {}).keys() | b.get("properties", {}).keys():
                if prop.startswith("behavior@") and not same(
                    projection(a, prop), projection(b, prop)
                ):
                    kinds.add("declared behavior")
        if "resolution" in fields:
            kinds.add("binding")
        result[key] = sorted(kinds or {"metadata"})
    return result


def compare_evidence(before: t.Record, after: t.Record) -> tuple[t.Record, t.Record]:
    changes: t.Record = {}
    pending: t.Record = {}
    for section in ("obligations", "validators", "requirements", "suite"):

        def values(graph: t.Record) -> t.Record:
            evidence: t.Records = graph.get("evidence", {})
            if section == "suite":
                return {"suite": evidence["suite"]} if section in evidence else {}
            return evidence.get(section, {})

        old, new = values(before), values(after)
        for key in sorted(old.keys() | new.keys()):
            a, b = old.get(key), new.get(key)
            if not same(a, b):
                changes.setdefault(section, {})[key] = dict(before=a, after=b)
            if not b:
                continue
            if section == "obligations":
                state = b["state"]
            elif section == "requirements":
                if b["stage"] != "review required" and b["evidence"] != "stale":
                    continue
                state = b["stage"] if b["stage"] == "review required" else "stale"
            else:
                state = b
            if state not in ("passed", "resolved") and not (
                section == "suite" and state == "missing"
            ):
                pending.setdefault(section, {})[key] = state
    return changes, pending
