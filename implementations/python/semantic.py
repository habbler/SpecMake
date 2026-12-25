"""Build a typed projection without weakening the existing validation boundary."""

from collections import defaultdict, deque
import json
import sqlite3

if __package__:
    from . import (
        project,
        outputs,
        vocabulary,
        regions,
        python_facts,
        explorer,
        observations,
        development,
    )
    from .vocabulary import check
else:
    import project, outputs, vocabulary, regions, python_facts, explorer, observations, development
    from vocabulary import check

KINDS = dict(
    BR="BusinessRule",
    FR="Requirement",
    NFR="Constraint",
    FM="Predicate",
    AC="Example",
    INV="Invariant",
    SRC="Implementation",
    TEST="Test",
    DOC="Documentation",
    ADR="Decision",
    ARCH="Design",
    RULE="Rule",
    UC="Intent",
    EX="Example",
)
VERSION = "1"


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value):
    return outputs.sha(canonical(value).encode())


def legacy(rows):
    for row in rows:
        for dep in row["depends"]:
            yield dict(
                id=f"legacy:{row['id']}:{dep}",
                source=row["id"],
                target=dep,
                relation="depends_on",
                property="whole@1",
                context={},
                origin="authored",
                standing="accepted",
                basis={"import": "bootstrap"},
            )


def import_nodes(root, rows, declarations):
    nodes = {
        r["id"]: dict(
            kind=KINDS.get(r["id"].partition("-")[0], "Artifact"),
            title=r["title"],
            path=r["path"],
            digest=r["digest"],
            location=r.get("location", {"path": r["path"]}),
        )
        for r in rows
    }
    for key, desc in declarations.items():
        check(
            isinstance(desc, dict)
            and not set(desc) - {"kind", "regions", "title", "properties", "retired"},
            f"nodes.{key}: invalid declaration",
        )
        check(isinstance(desc.get("properties", {}), dict), f"nodes.{key}: invalid properties")
        if key in nodes:
            check(not set(desc) - {"kind", "properties"}, f"cannot replace indexed identity {key}")
            nodes[key].update(desc)
        else:
            check(
                "kind" in desc and isinstance(desc.get("title", key), str),
                f"nodes.{key}: kind/title",
            )
            node = dict(
                kind=desc["kind"],
                title=desc.get("title", key),
                properties=desc.get("properties", {}),
            )
            if desc.get("retired") is True:
                node["resolution"] = "retired"
            elif "regions" in desc:
                node.update(regions.resolve(root, desc["regions"]))
                node["digest"] = digest(
                    [s["selected"]["digest"] for s in node["regions"] if s["selected"]]
                )
            else:
                node["digest"] = digest(desc)
            nodes[key] = node
    return nodes


def build(root, rows, data, files, schema):
    nodes = import_nodes(root, rows, data.get("nodes", {}))
    diagnostics = []
    calls = list(python_facts.link(files, nodes, diagnostics))
    edges = data.get("edges", []) + list(legacy(rows))
    for e in data.get("edges", []):
        if isinstance(e, dict) and str(e.get("id", "")).startswith("legacy:"):
            raise ValueError("legacy: is reserved for imported edges")
    # Retain a prior disposition only for the identical provider observation.
    decided = {e["id"]: e for e in edges if isinstance(e, dict) and isinstance(e.get("id"), str)}
    for call in calls:
        old = decided.get(call["id"])
        if old and dict(old, standing="proposed") == call:
            continue
        if old:
            call["id"] += ":" + digest(call)
            old = decided.get(call["id"])
            if old and dict(old, standing="proposed") == call:
                continue
        edges.append(call)
    gaps = vocabulary.validate(schema, nodes, edges)
    # A provider observation cannot authorize a different revision or target.
    for e in data.get("edges", []):
        if (
            e["origin"] == "extracted"
            and e["standing"] == "accepted"
            and e["basis"]["provider"] == "python"
        ):
            if not any(dict(e, standing="proposed") == c for c in calls):
                gaps.append(dict(edge=e["id"], endpoint=e["source"], reason="stale extraction"))
    for k, node in nodes.items():
        if node.get("resolution", "resolved") not in ("resolved", "retired"):
            diagnostics.append(f"{k}: {node['resolution']}")
    return dict(
        version=VERSION,
        vocabulary=digest(schema),
        nodes=nodes,
        edges={e["id"]: e for e in sorted(edges, key=lambda e: e["id"])},
        gaps=gaps,
        diagnostics=sorted(diagnostics),
    )


def read_config(area):
    path = project.local(area, "metadata/semantic.json")
    data = vocabulary.load(path) if path.exists() else {"version": "1"}
    check(
        data.get("version") == VERSION
        and not set(data) - {"version", "vocabulary", "nodes", "edges", "python"},
        f"{path}: unsupported schema or field",
    )
    check(
        isinstance(data.get("nodes", {}), dict)
        and isinstance(data.get("edges", []), list)
        and isinstance(data.get("python", []), list),
        f"{path}: invalid nodes, edges or python",
    )
    return data


def synchronize(db, table, records):
    previous = dict(db.execute(f"SELECT id, value FROM {table}"))
    db.executemany(
        f"DELETE FROM {table} WHERE id=?", [(key,) for key in previous.keys() - records.keys()]
    )
    changed = []
    for key, record in records.items():
        text = canonical(record)
        if previous.get(key) != text:
            changed.append((key, text))
    db.executemany(f"INSERT OR REPLACE INTO {table} VALUES (?,?)", changed)


def snapshot(root, rows, *, cold=False, audit=False, locations=None):
    """Publish facts, nodes and edges in one transaction. Never trust a cached edge."""
    if locations is not None:
        rows = [dict(row, location=locations[row["id"]]) for row in rows]
    _, area = project.config(root)
    data = read_config(area)
    schema = vocabulary.registry(data.get("vocabulary"))
    path = project.local(area, ".build/semantic.sqlite")
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS meta (id TEXT PRIMARY KEY,value TEXT)")
        version = VERSION + "/" + python_facts.VERSION
        reset = cold or db.execute("SELECT value FROM meta WHERE id='version'").fetchone() != (
            version,
        )
        for table in ("nodes", "edges", "facts"):
            if reset:
                db.execute(f"DROP TABLE IF EXISTS {table}")
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY,value TEXT NOT NULL)"
            )
        files, clean = {}, {}
        for pattern in data.get("python", []):
            check(isinstance(pattern, str) and pattern, "invalid Python pattern")
            project.local(root, pattern)
            for file in sorted(root.glob(pattern)):
                if not file.is_file() or file.suffix != ".py":
                    continue
                rel = file.relative_to(root).as_posix()
                raw = project.local(root, rel).read_bytes()
                cached = db.execute("SELECT value FROM facts WHERE id=?", (rel,)).fetchone()
                record = json.loads(cached[0]) if cached else {}
                if record.get("digest") != outputs.sha(raw):
                    record = python_facts.extract(rel, raw)
                files[rel] = record
                if audit:
                    clean[rel] = python_facts.extract(rel, raw)
        result = build(root, rows, data, files, schema)
        synchronize(db, "facts", files)
        for table in ("nodes", "edges"):
            synchronize(db, table, result[table])
            if audit:
                result[table] = {
                    k: json.loads(v) for k, v in db.execute(f"SELECT id,value FROM {table}")
                }
        if audit:
            check(
                canonical(result) == canonical(build(root, rows, data, clean, schema)),
                "warm and cold graph differ, retry with --cold",
            )
        db.execute("INSERT OR REPLACE INTO meta VALUES ('version',?)", (version,))
        db.execute(
            "INSERT OR REPLACE INTO meta VALUES ('snapshot',?)",
            (canonical({k: v for k, v in result.items() if k not in ("nodes", "edges")}),),
        )
        db.commit()
        return json.loads(canonical(result))
    finally:
        db.close()


def query(graph, key, *, reverse=False, depth=None, relations=(), standing="accepted", target=None):
    check(key in graph["nodes"], f"unknown identity {key}")
    check(depth is None or depth >= 0, "negative depth")
    adjacency = defaultdict(list)
    incomplete = {g["edge"] for g in graph["gaps"]}
    reasons = set(graph["diagnostics"])
    if graph["nodes"][key].get("resolution", "resolved") in ("missing", "conflicting", "ambiguous"):
        reasons.add("unresolved seed")
    for eid, e in sorted(graph["edges"].items()):
        if standing != "all" and e["standing"] != standing:
            continue
        if relations and e["relation"] not in relations:
            continue
        if target and e["context"].get("target", "*") not in ("*", target):
            continue
        a, b = e["source"], e["target"]
        if reverse:
            a, b = b, a
        adjacency[a].append((eid, b))
        if e["relation"] == "conflicts_with":
            adjacency[b].append((eid, a))
    if any(g["endpoint"] == key for g in graph["gaps"]):
        reasons.add("unresolved endpoint")
    paths = {key: []}
    queue = deque([key])
    while queue:
        node = queue.popleft()
        for edge, other in adjacency[node]:
            if edge in incomplete:
                reasons.add(f"unresolved edge {edge}")
            elif other not in paths:
                if depth is not None and len(paths[node]) >= depth:
                    reasons.add("depth limit")
                else:
                    paths[other] = paths[node] + [edge]
                    queue.append(other)
    return dict(
        seed=key,
        paths=paths,
        status="partial" if reasons else "complete",
        reasons=sorted(reasons),
        reverse=reverse,
        depth=depth,
        relations=relations,
        standing=standing,
        target=target,
    )


def run(root, index, args):
    _, area = project.config(root)
    schema = vocabulary.registry(read_config(area).get("vocabulary"))
    key = args.key
    action = args.action
    if action == "schema":
        print(canonical(schema))
        return
    locations = {}
    groups = {}
    rows = index(root, locations=locations, interventions=groups)
    graph = snapshot(root, rows, cold=args.cold, audit=args.audit, locations=locations)
    if action in ("assess", "explore"):
        assessment = development.assess(root, rows, groups)
        graph["assurance"] = observations.assurance(graph, assessment["requirements"])
    if action == "assess":
        result = graph["assurance"]
    elif action in ("changes", "explore"):
        check(
            isinstance(key, str) and key,
            "provide a project-relative snapshot or publication manifest",
        )
        source = vocabulary.load(project.local(root, key))
        if action == "explore":
            print("\n".join(explorer.render(graph, source)))
            return
        result = observations.compare(source, graph, schema)
    elif action == "snapshot":
        result = graph
    elif action == "pairs":
        result = sorted(
            [e["source"], e["target"]]
            for eid, e in graph["edges"].items()
            if eid.startswith("legacy:")
        )
    elif action == "show":
        check(key in graph["nodes"], f"unknown identity {key}")
        result = dict(
            node=graph["nodes"][key],
            edges=[e for e in graph["edges"].values() if key in (e["source"], e["target"])],
        )
    elif action in ("impact", "explain"):
        check(set(args.relation) <= schema["relations"].keys(), "unknown relation")
        result = query(
            graph,
            key,
            reverse=action == "impact",
            depth=args.depth,
            relations=args.relation,
            target=args.target,
            standing=args.standing,
        )
    elif action == "gaps":
        accepted = [
            e
            for e in graph["edges"].values()
            if e["standing"] == "accepted" and not any(g["edge"] == e["id"] for g in graph["gaps"])
        ]
        covered = {e["target"] for e in accepted if e["relation"] == "implements"}
        linked = {e["source"] for e in accepted if e["relation"] == "implements"}
        result = dict(
            gaps=graph["gaps"],
            obligations={
                k: dict(state=g["state"], question=g["question"], links=g["links"])
                for k, g in groups.items()
                if g["state"] != "resolved"
            },
            diagnostics=graph["diagnostics"],
            conflicts=[e for e in graph["edges"].values() if e["relation"] == "conflicts_with"],
            without_direct_implementation=sorted(
                k
                for k, n in graph["nodes"].items()
                if vocabulary.subtype(schema, n["kind"], "Requirement") and k not in covered
            ),
            without_direct_contract=sorted(
                k
                for k, n in graph["nodes"].items()
                if vocabulary.subtype(schema, n["kind"], "Implementation") and k not in linked
            ),
        )
    else:
        raise ValueError("unsupported operation")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
