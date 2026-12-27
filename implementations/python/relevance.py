"""Compile a change against a finite set of declared operating contexts."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from graphlib import TopologicalSorter

if __package__:
    from . import contracts as t
    from . import project, records, semantic
    from .vocabulary import check
else:
    import contracts as t
    import project
    import records
    import semantic
    from vocabulary import check

AXES = ("requirement", "component", "process")


class Lattice:
    """Represent scopes by sets of context IDs. Meet is intersection, join is union."""

    def __init__(self, model: t.Record, nodes: t.Records):
        check(set(model) == {*AXES, "contexts", "flows", "steps"}, "invalid relevance model keys")
        contexts = model["contexts"]
        check(isinstance(contexts, dict) and contexts, "expected named contexts")
        self.universe = set(contexts)
        self.members: dict[str, dict[str, set[str]]] = {}
        for axis in AXES:
            tree = model[axis]
            check(isinstance(tree, dict) and tree, f"expected {axis} hierarchy")
            for key, parent in tree.items():
                check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_. -]*", key), f"invalid label {key}")
                check(parent is None or isinstance(parent, str) and parent in tree,
                      f"unknown parent {parent} in {axis}")
                if axis == "requirement":
                    check(key in nodes and nodes[key]["kind"] == "Requirement",
                          f"unknown requirement {key}")
            TopologicalSorter({k: [] if v is None else [v] for k, v in tree.items()}).prepare()
            members: dict[str, set[str]] = {k: set() for k in tree}
            for name, row in contexts.items():
                check(isinstance(row, dict) and set(row) == set(AXES), f"invalid context {name}")
                value = row[axis]
                check(isinstance(value, str) and value in tree, f"unknown {axis} for {name}")
                while value is not None:
                    members[value].add(name)
                    value = tree[value]
            self.members[axis] = members

    def scope(self, clauses: object, owner: str) -> set[str]:
        if not isinstance(clauses, list) or not clauses:
            raise ValueError(f"{owner}: expected nonempty scope array")
        result: set[str] = set()
        for clause in clauses:
            check(isinstance(clause, dict) and set(clause) <= set(AXES),
                  f"{owner}: invalid selector {clause}")
            selected = self.universe.copy()
            for axis, key in clause.items():
                check(isinstance(key, str) and key in self.members[axis],
                      f"{owner}: unknown {axis} {key}")
                selected &= self.members[axis][key]
            check(selected, f"{owner}: no declared context matches {clause}")
            result |= selected
        return result


def diagram(model: t.Record, axis: str, selected: set[str]) -> str:
    """Use opaque Mermaid identifiers. Only validated labels enter the diagram."""
    tree = model[axis]
    ids = {key: f"n{i}" for i, key in enumerate(sorted(tree))}
    children: dict[str | None, list[str]] = defaultdict(list)
    for key in ids:
        children[tree[key]].append(key)
    blocks = axis == "component"
    lines = ["flowchart LR" if blocks else "flowchart TD"]

    def visit(key: str, indent: str) -> None:
        label = key
        if not blocks:
            owners = sorted({c["component"] for c in model["contexts"].values()
                             if c["process"] == key})
            if owners:
                label += " / " + ", ".join(owners)
        node = f'{ids[key]}["{label}"]'
        if children[key]:
            lines.append(indent + "subgraph " + node)
            for child in children[key]:
                visit(child, indent + "  ")
            lines.append(indent + "end")
        else:
            lines.append(indent + node)

    for root in children[None]:
        visit(root, "  ")
    edges = model["flows" if blocks else "steps"]
    check(isinstance(edges, list), "expected an edge array")
    for edge in edges:
        check(isinstance(edge, list) and len(edge) == (4 if blocks else 3)
              and all(isinstance(s, str) for s in edge), f"invalid edge {edge}")
        src, dst, *labels = edge
        check(src in ids and dst in ids and all(re.fullmatch(r"[A-Za-z0-9_./ +:-]+", s)
                                                for s in labels), f"invalid edge {edge}")
        lines.append(f'  {ids[src]} -->|{" / ".join(labels)}| {ids[dst]}')
    for key in sorted({model["contexts"][k][axis] for k in selected}):
        lines.append(f"  style {ids[key]} fill:#ccfbf1,stroke:#0f766e,color:#134e4a")
    return "\n".join(lines)


def compile_context(model: t.Record, change: t.Record, graph: t.Record, texts: t.Strings) -> t.Record:
    nodes = graph["nodes"]
    lattice = Lattice(model, nodes)
    check(set(change) == {"scope"}, "change requires only scope")
    selected = lattice.scope(change["scope"], "change")
    entries: t.Records = {}
    unknown = []
    for key, node in sorted(nodes.items()):
        props = node.get("properties", {})
        if "relevancy" not in props:
            if key in texts:
                unknown.append(key)
            continue
        scope = lattice.scope(props["relevancy"], key)
        matches = selected & scope
        if matches:
            entries[key] = dict(status="throughout" if selected <= scope else "partial",
                                matches=sorted(matches), selectors=props["relevancy"])

    # Keep prerequisite evidence separate from applicability. Never use flow for inheritance.
    deps: dict[str, list[str]] = defaultdict(list)
    links: dict[str, list[str]] = defaultdict(list)
    for eid, edge in sorted(graph["edges"].items()):
        if edge["standing"] != "accepted":
            continue
        if edge["relation"] == "depends_on":
            deps[edge["source"]].append(eid)
        elif edge["relation"] in ("implements", "verifies", "formalizes"):
            links[edge["target"]].append(eid)
    pending = list(entries)
    evidence: t.Records = {}
    for key in pending:
        for eid in deps[key]:
            target = graph["edges"][eid]["target"]
            if target in nodes and target not in entries:
                entries[target] = dict(status="prerequisite", via=eid)
                pending.append(target)
        for eid in links[key]:
            edge = graph["edges"][eid]
            source = nodes.get(edge["source"], {})
            evidence[eid] = dict(edge=edge, locations=locations(source))
        entries[key].update(title=nodes[key]["title"], locations=locations(nodes[key]),
                            text=texts.get(key, ""), dependencies=deps[key])
    return dict(scope=change["scope"], contexts={i: model["contexts"][i] for i in sorted(selected)},
                entries=entries, evidence=evidence, unclassified=unknown,
                diagnostics=graph["diagnostics"], gaps=graph["gaps"],
                diagrams={axis: diagram(model, axis, selected) for axis in ("component", "process")})


def locations(node: t.Record) -> t.Rows:
    if "location" in node:
        return [node["location"]]
    if node.get("resolution") != "resolved":
        return []
    return [r["selected"] for r in node.get("regions", []) if r.get("selected")]


def markdown(result: t.Record) -> str:
    lines = ["# Change context", "", "Coverage is limited to declared contexts.", ""]
    for key, row in result["contexts"].items():
        lines.append(f'- **{key}** — ' + " / ".join(row[a] for a in AXES))
    for key, item in result["entries"].items():
        reason = item.get("via") or ", ".join(item["matches"])
        lines.extend(["", f'### {key} · {item["status"]} ({reason})', ""])
        for loc in item["locations"]:
            lines.append(f'`{loc["path"]}#{loc.get("line", "?")}`')
        lines.extend(["", item["text"].strip() or item["title"]])
    lines.extend(["", "## Related evidence", ""])
    for eid, record in result["evidence"].items():
        e = record["edge"]
        paths = ", ".join(f'{loc["path"]}#{loc.get("line", "?")}' for loc in record["locations"])
        lines.append(f'- {eid} · {e["source"]} {e["relation"]} {e["target"]} · {paths or "no resolved location"}')
    lines.extend(["", "## Review before relying on this scope", "",
                  "Unclassified artifacts — " + (", ".join(result["unclassified"]) or "none")])
    for gap in result["gaps"] + result["diagnostics"]:
        lines.append(f"- {gap}")
    for axis, source in result["diagrams"].items():
        lines.extend(["", f"## {axis.title()} diagram", "", "```mermaid", source, "```"])
    return "\n".join(lines)


def snapshot(root: t.Path, index: t.Index) -> tuple[t.Record, t.Strings]:
    texts: t.Strings = {}
    locs: t.Records = {}
    rows = index(root, texts=texts, locations=locs)
    graph = semantic.snapshot(root, rows, locations=locs)
    return graph, texts


def brief(root: t.Path, path: str, graph: t.Record, texts: t.Strings) -> t.Record:
    _, area = project.config(root)
    model = records.load(project.local(area, "metadata/relevance.json"))
    change = records.load(project.local(root, path))
    return compile_context(model, change, graph, texts)


def run(root: t.Path, index: t.Index, args: t.Namespace) -> int:
    graph, texts = snapshot(root, index)
    if args.views:
        if args.json:
            raise ValueError("--views produces Markdown only")
        if __package__:
            from . import relevance_gate
        else:
            import relevance_gate
        _, area = project.config(root)
        model = records.load(project.local(area, "metadata/relevance.json"))
        print(relevance_gate.views(model, Lattice(model, graph["nodes"])), end="")
        return 0
    result = brief(root, args.change, graph, texts)
    print(json.dumps(result, indent=2, sort_keys=True) if args.json else markdown(result))
    return 0
