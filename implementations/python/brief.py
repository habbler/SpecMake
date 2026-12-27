"""Bounded, local evidence for a question. Graph traversal stays in semantic.query."""

from __future__ import annotations

from collections import Counter

if __package__:
    from . import contracts as t
    from . import vocabulary
    from .vocabulary import check
else:
    import contracts as t
    import vocabulary
    from vocabulary import check


def describe(node: t.Record) -> t.Record:
    item: t.Record = {k: node[k] for k in ("kind", "title", "resolution") if k in node}
    locations = [node.get("location")] + [r.get("selected") for r in node.get("regions", [])]
    item["locations"] = [
        {k: loc[k] for k in ("path", "line", "start", "end", "pointer") if k in loc}
        for loc in locations
        if loc
    ]
    return item


def _nodes(graph: t.Record, *, include_schema: bool = False) -> t.Records:
    return vocabulary.view(graph, include_schema=include_schema)[0]


def find(graph: t.Record, words: str, limit: int) -> t.Record:
    check(words and words.strip(), "supply an ID or title fragment")
    term = words.casefold().strip()
    nodes = _nodes(graph)
    hits = []
    for key, node in nodes.items():
        fields = [
            ("exact ID", key if key.casefold() == term else ""),
            ("ID", key),
            ("title", node.get("title", "")),
            ("path", node.get("path", node.get("location", {}).get("path", ""))),
            ("content", graph["search_texts"].get(key, "")),
        ]
        for rank, (label, value) in enumerate(fields):
            if term in value.casefold():
                hits.append((rank, key, label))
                break
    hits.sort()
    return dict(
        matches={k: dict(describe(nodes[k]), matched=field) for _, k, field in hits[:limit]},
        omitted=max(0, len(hits) - limit),
        generation=graph["generation"],
        diagnostics=len(graph["diagnostics"]),
        scope="IDs, titles, paths and indexed project text",
    )


def summarize(
    graph: t.Record,
    key: str,
    query: t.Callable[..., t.Record],
    *,
    depth: int | None,
    relations: t.Iterable[str],
    standing: str,
    target: str | None,
    limit: int,
    include_schema: bool = False,
) -> t.Record:
    depth = 1 if depth is None else depth
    visible = {key}
    witnesses = {}
    directions = {}
    reasons = set()
    for name in ("prerequisites", "impact"):
        trace = query(
            graph,
            key,
            reverse=name == "impact",
            depth=depth,
            relations=relations,
            standing=standing,
            target=target,
            include_schema=include_schema,
        )
        paths = trace["paths"]
        # A breadth-first prefix includes every intermediate vertex of a retained path.
        ids = [k for k in paths if k != key][:limit]
        visible.update(ids)
        omitted = len(paths) - 1 - len(ids)
        if omitted:
            reasons.add("result limit")
        reasons.update(trace["reasons"])
        hidden = Counter(i["reason"] for items in trace["excluded"].values() for i in items)
        directions[name] = dict(
            paths={k: paths[k] for k in ids}, omitted=omitted, excluded=dict(hidden)
        )
        for k in ids:
            for eid in paths[k]:
                e = trace["witnesses"][eid]
                witnesses[eid] = {
                    f: e[f]
                    for f in ("source", "relation", "target", "property", "origin", "standing")
                }
                witnesses[eid]["scope"] = e["context"].get("target", "*")
    evidence = graph["brief_evidence"]
    all_graph_nodes = _nodes(graph, include_schema=include_schema)
    nodes = {k: describe(all_graph_nodes[k]) for k in sorted(visible)}
    for k, item in nodes.items():
        req = evidence["requirements"].get(k)
        if req:
            item["requirement"] = {
                f: req[f] for f in ("stage", "evidence", "review", "cases", "tests")
            }
    obligations = {}
    for oid, g in evidence["work"].items():
        linked = sorted(visible.intersection(g["depends"]))
        if linked and (not target or not g["targets"] or target in g["targets"]):
            obligations[oid] = dict(
                state=g["state"], linked=linked, targets=g["targets"], title=g["title"]
            )
    validators = {}
    for name, scope in evidence["validator_subjects"].items():
        subjects = sorted(visible.intersection(scope))
        if subjects:
            validators[name] = dict(state=evidence["validators"][name], subjects=subjects)
    if graph["generation"] == "partial":
        reasons.add("partial generation")
    limits = sorted(reasons)
    return dict(
        seed=key,
        scope=dict(
            depth=depth,
            limit_per_direction=limit,
            relations=relations,
            standing=standing,
            target=target,
        ),
        nodes=nodes,
        edges=witnesses,
        **directions,
        obligations=obligations,
        validators=validators,
        status="partial" if limits else "complete",
        reasons=limits[:limit],
        omitted_reasons=max(0, len(limits) - limit),
    )
