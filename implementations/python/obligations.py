"""Offline obligations. External tracker bindings live in separate adapters."""

from __future__ import annotations

import hashlib
import json
import re
from graphlib import TopologicalSorter

if __package__:
    from . import contracts as t
    from . import records
    from .project import closure, local
else:
    import contracts as t
    import records
    from project import closure, local


def require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def observation(rows: t.Rows, key: str) -> str:
    value = json.dumps(closure(rows, [key]), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode()).hexdigest()


def load(area: t.Path, rows: t.Rows) -> t.Records:
    """One intervention per file. Cases share its resolution and blockers."""
    artifacts = {row["id"]: row["digest"] for row in rows}
    groups = {}
    seen = set()
    for path in sorted(local(area, "metadata/obligations").glob("*.json")):
        key = path.stem
        require(re.fullmatch(r"OBL-[0-9]+", key) and key not in artifacts,
                f"invalid or conflicting obligation ID {key}")
        group = records.load(local(path.parent,path.name))
        allowed = {"title", "kind", "question", "cases", "links", "targets", "blocked_by",
                   "resolution", "escalate"}
        require(isinstance(group, dict) and group.keys() <= allowed, f"invalid fields in {key}")
        for field in ("title", "kind", "question"):
            require(isinstance(group.get(field), str) and group[field].strip(), f"{key} needs {field}")
        require(type(group.get("escalate")) is bool, f"{key} needs boolean escalate")
        cases = group.get("cases")
        if not isinstance(cases, dict) or not cases:
            raise ValueError(f"{key} needs cases")
        for case, description in cases.items():
            require(re.fullmatch(r"[a-z0-9-]+", case) and case not in seen
                    and isinstance(description, str) and description.strip(),
                    f"invalid or duplicate case {case}")
            seen.add(case)
        refs = set()
        links = group.get("links")
        if not isinstance(links, dict) or not links:
            raise ValueError(f"{key} needs typed links")
        for relation, ids in links.items():
            require(re.fullmatch(r"[a-z_]+", relation) and isinstance(ids, list) and ids
                    and all(isinstance(x, str) and x in artifacts for x in ids),
                    f"invalid artifact link in {key} {relation}")
            refs.update(ids)
        for field in ("targets", "blocked_by"):
            values = group.setdefault(field, [])
            require(isinstance(values, list) and all(isinstance(v, str) and v for v in values),
                    f"invalid {field} in {key}")
        resolution = group.pop("resolution", {})
        group["fingerprint"] = hashlib.sha256(json.dumps(
            group, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        group["resolution"] = resolution
        require(isinstance(resolution, dict) and all((k in artifacts or k == key) and isinstance(v, str)
                and re.fullmatch(r"[a-f0-9]{64}", v) for k, v in resolution.items()),
                f"invalid resolution in {key}")
        if resolution:
            require(refs | {key} <= resolution.keys() and resolution.keys() - refs - {key},
                    f"{key} needs observed inputs and independent resolution evidence")
        group["id"] = key
        group["depends"] = sorted(refs | (resolution.keys() - {key}) | set(group["blocked_by"]))
        groups[key] = group
    order = TopologicalSorter({k: g["blocked_by"] for k, g in groups.items()})
    for key in order.static_order():
        require(key in groups, f"unknown blocker {key}")
        group = groups[key]
        evidence = group["resolution"]
        artifacts[key] = group["fingerprint"]
        if any(groups[b]["state"] != "resolved" for b in group["blocked_by"]):
            state = "blocked"
        elif not evidence:
            state = "open"
        elif any((artifacts[k] if k == key else observation(rows, k)) != value for k, value in evidence.items()):
            state = "stale"
        else:
            state = "resolved"
        group["state"] = state
    return groups


def receipt(group: t.Record, rows: t.Rows, evidence: t.Iterable[str]) -> t.Strings:
    """Preview an attestation for human review, never approve it implicitly."""
    digests = {row["id"]: row["digest"] for row in rows}
    refs = {ref for refs in group["links"].values() for ref in refs}
    require(group["state"] != "blocked", "resolve blockers first")
    require(set(evidence) <= digests.keys() and set(evidence) - refs,
            "supply independent indexed decision or evidence IDs")
    return {group["id"]: group["fingerprint"],
            **{k: observation(rows, k) for k in sorted(refs | set(evidence))}}
