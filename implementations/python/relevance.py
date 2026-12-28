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
        self.legacy = "dimensions" not in model
        if self.legacy:
            check(set(model) == {*AXES, "contexts", "flows", "steps"}, "invalid relevance model keys")
            self.dimensions = {axis: model[axis] for axis in AXES}
        else:
            check(set(model) == {"dimensions", "contexts"}, "invalid relevance model keys")
            self.dimensions = model["dimensions"]
            check(isinstance(self.dimensions, dict) and self.dimensions, "expected named dimensions")
        contexts = model["contexts"]
        check(isinstance(contexts, dict) and contexts, "expected named contexts")
        self.universe = set(contexts)
        self.members: dict[str, dict[str, set[str]]] = {}
        for axis, tree in self.dimensions.items():
            check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_. -]*", axis), f"invalid dimension {axis}")
            check(isinstance(tree, dict) and tree, f"expected {axis} hierarchy")
            for key, parent in tree.items():
                check(re.fullmatch(r"[A-Za-z][A-Za-z0-9_. -]*", key), f"invalid label {key}")
                check(parent is None or isinstance(parent, str) and parent in tree,
                      f"unknown parent {parent} in {axis}")
                if self.legacy and axis == "requirement":
                    check(key in nodes and nodes[key]["kind"] == "Requirement",
                          f"unknown requirement {key}")
            TopologicalSorter({k: [] if v is None else [v] for k, v in tree.items()}).prepare()
            members: dict[str, set[str]] = {k: set() for k in tree}
            for name, row in contexts.items():
                check(isinstance(row, dict) and set(row) == set(self.dimensions), f"invalid context {name}")
                check(name.strip(), "contexts: empty context ID")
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
            check(isinstance(clause, dict) and set(clause) <= set(self.dimensions),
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
    for src, dst, *labels in connections(model, axis):
        lines.append(f'  {ids[src]} -->|{" / ".join(labels)}| {ids[dst]}')
    for key in sorted({model["contexts"][k][axis] for k in selected}):
        lines.append(f"  style {ids[key]} fill:#ccfbf1,stroke:#0f766e,color:#134e4a")
    return "\n".join(lines)


def connections(model: t.Record, axis: str) -> list[list[str]]:
    blocks = axis == "component"
    ids = model[axis]
    edges: list[list[str]] = model["flows" if blocks else "steps"]
    check(isinstance(edges, list), "expected an edge array")
    for edge in edges:
        check(isinstance(edge, list) and len(edge) == (4 if blocks else 3)
              and all(isinstance(s, str) for s in edge), f"invalid edge {edge}")
        src, dst, *labels = edge
        check(src in ids and dst in ids and all(re.fullmatch(r"[A-Za-z0-9_./ +:-]+", s)
                                                for s in labels), f"invalid edge {edge}")
    return edges


def model_id(role: str, *parts: str) -> str:
    """Keep simple names readable and encode all other tuples without separator collisions."""
    if len(parts) == 1 and re.fullmatch(r"[A-Za-z0-9_.-]+", parts[0]):
        return f"model:{role}:{parts[0]}"
    return f"model:{role}:x:" + ":".join(p.encode().hex() for p in parts)


class ModelView:
    """Build a disposable query overlay. Never feed model links into prerequisite selection."""

    def __init__(self, model: t.Record, graph: t.Record):
        self.nodes: t.Records = {}
        self.edges: t.Records = {}
        self.revision = semantic.digest([model, {
            k: n["properties"]["relevancy"] for k, n in graph["nodes"].items()
            if "relevancy" in n.get("properties", {})}])
        lattice = Lattice(model, graph["nodes"])
        for axis, tree in lattice.dimensions.items():
            for value, parent in tree.items():
                role = axis if lattice.legacy else "value"
                key = model_id(role, value) if lattice.legacy else model_id(role, axis, value)
                pointer = ("" if lattice.legacy else "/dimensions") + f"/{axis}/{value}"
                self.node(key, "Design", role, value, pointer, dimension=axis, parent=parent)
                for name in sorted(lattice.members[axis][value]):
                    self.link(key, model_id("context", name), "participates", pointer)
        for name, row in model["contexts"].items():
            pointer = "/contexts/" + name.replace("~", "~0").replace("/", "~1")
            key = model_id("context", name)
            self.node(key, "Entity", "context", name, pointer, dimensions=row)
            if lattice.legacy:
                self.link(key, row["requirement"], "requirement", pointer)
        for subject, node in graph["nodes"].items():
            props = node.get("properties", {})
            if "relevancy" in props:
                for name in sorted(lattice.scope(props["relevancy"], subject)):
                    self.link(model_id("context", name), subject, "applies",
                              f"/nodes/{subject}/properties/relevancy")
        if lattice.legacy:
            for axis, field in (("component", "flows"), ("process", "steps")):
                for i, edge in enumerate(connections(model, axis)):
                    self.connection(axis, edge, f"/{field}/{i}")
        check(not self.nodes.keys() & semantic.all_nodes(graph).keys(), "model identity collision")
        check(not self.edges.keys() & semantic.all_edges(graph).keys(), "model edge collision")

    def node(self, key: str, kind: str, role: str, title: str, pointer: str, **props: object) -> None:
        check(key not in self.nodes, f"duplicate model identity {key}")
        self.nodes[key] = dict(kind=kind, title=title, resolution="resolved",
                               location=dict(path="metadata/relevance.json", pointer=pointer),
                               properties=dict(role=role, **props))

    def link(self, source: str, target: str, role: str, pointer: str) -> None:
        path = "metadata/semantic.json" if role == "applies" else "metadata/relevance.json"
        eid = "model:link:" + semantic.digest([source, target, role])
        self.edges[eid] = dict(id=eid, source=source, target=target, relation="depends_on",
                               property="whole@1", context={}, standing="accepted", origin="extracted",
                               basis=dict(provider="relevance", version="1", revision=self.revision,
                                          role=role, locator=path + "#" + pointer))

    def connection(self, axis: str, edge: list[str], pointer: str) -> None:
        flow = axis == "component"
        role = "interface" if flow else "transition"
        key = model_id(role, *edge)
        title = f"{edge[0]} → {edge[1]} · " + " / ".join(edge[2:])
        if flow:
            self.node(key, "Interface", role, title, pointer, contract="unverified")
            for i, label in enumerate(("protocol", "payload"), 2):
                target = model_id(label, *edge)
                self.node(target, "Type" if label == "payload" else "Design", label,
                          edge[i], f"{pointer}/{i}", contract="unverified")
                self.link(key, target, label, f"{pointer}/{i}")
        else:
            self.node(key, "Design", role, title, pointer, guard=edge[2])
        for i, endpoint in enumerate(("source", "target")):
            self.link(key, model_id(axis, edge[i]), endpoint, f"{pointer}/{i}")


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
                diagrams={axis: diagram(model, axis, selected) for axis in ("component", "process")}
                if lattice.legacy else {})


def locations(node: t.Record) -> t.Rows:
    if "location" in node:
        return [node["location"]]
    if node.get("resolution") != "resolved":
        return []
    return [r["selected"] for r in node.get("regions", []) if r.get("selected")]


def markdown(result: t.Record) -> str:
    lines = ["# Change context", "", "Coverage is limited to declared contexts.", ""]
    for key, row in result["contexts"].items():
        labels = [row[a] for a in AXES] if result["diagrams"] else [f"{a}={row[a]}" for a in sorted(row)]
        lines.append(f'- **{key}** — ' + " / ".join(labels))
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
