"""Compare two projections. No permission to skip mandatory validation."""

from collections import defaultdict, deque

if __package__:
    from .vocabulary import check
else:
    from vocabulary import check


def projection(node, selector):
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


def compare(before, after, schema):
    """Use both generations. Do not equate missing observations or circular support."""
    for g in (before, after):
        check(
            isinstance(g, dict)
            and g.get("version") == "1"
            and isinstance(g.get("nodes"), dict)
            and isinstance(g.get("edges"), dict),
            "expected a version 1 graph snapshot",
        )
    old, new = before["nodes"], after["nodes"]
    left, right = before["edges"], after["edges"]
    delta = {}
    pending = {}
    reads = defaultdict(list)
    retained = []
    uncertain = before.get("vocabulary") != after.get("vocabulary")
    for key in sorted(old.keys() | new.keys()):
        if key not in old or key not in new:
            delta[key] = ["added" if key in new else "removed"]
        elif old[key] != new[key]:
            delta[key] = sorted(
                k for k in old[key].keys() | new[key].keys() if old[key].get(k) != new[key].get(k)
            ) or ["metadata"]

    def mark(key, edge, reason):
        pending.setdefault(key, []).append(dict(edge=edge, reason=reason))

    for eid in sorted(left.keys() | right.keys()):
        a, b = left.get(eid), right.get(eid)
        for e in [a, b] if a != b else [b]:
            if not isinstance(e, dict):
                continue
            check(
                all(
                    isinstance(e.get(k), str)
                    for k in ("standing", "source", "target", "relation", "property")
                ),
                f"malformed edge {eid}",
            )
            role = schema["relations"].get(e["relation"], {}).get("role")
            if e["standing"] in ("rejected", "superseded"):
                continue
            if role in ("history", "context", "symmetric", "support"):
                if a != b or e["source"] in delta or e["target"] in delta:
                    for key in (e["source"], e["target"]):
                        mark(key, eid, "review relationship")
                continue
            u, v = e["source"], e["target"]
            reads[v].append((u, eid))
            if a != b:
                mark(u, eid, "read set changed")
            elif uncertain or role is None:
                mark(u, eid, "vocabulary changed or unknown")
            else:
                x, y = (projection(g.get(v), e["property"]) for g in (old, new))
                if x is None or y is None:
                    mark(u, eid, "unknown observation")
                elif x != y:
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
    incomplete = uncertain or any(g.get("diagnostics") or g.get("gaps") for g in (before, after))
    return dict(
        changed=delta,
        recheck=pending,
        unchanged_observations=sorted(set(retained)),
        wider_check_required=bool(incomplete),
        advisory=True,
    )


def assurance(graph, requirements):
    """Report support for recorded claims without conferring new review authority."""
    from graphlib import TopologicalSorter

    support = defaultdict(set)
    conflicts = set()
    incomplete = {gap["edge"] for gap in graph["gaps"]}
    unknown = set()
    for eid, e in graph["edges"].items():
        if e["standing"] in ("rejected", "superseded"):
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
    states = {}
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
