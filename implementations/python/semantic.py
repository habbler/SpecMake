"""Build a typed projection without weakening the existing validation boundary."""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import defaultdict, deque

if __package__:
    from . import (
        brief,
        development,
        incremental,
        outputs,
        project,
        python_facts,
        reads,
        records,
        regions,
        revisions,
    )
    from . import contracts as t
    from . import explorer as explorer
    from . import observations as observations
    from . import vocabulary as vocabulary
    from .vocabulary import check
else:
    import brief
    import contracts as t
    import explorer
    import incremental
    import observations
    import outputs
    import project
    import python_facts
    import reads
    import records
    import regions
    import revisions
    import vocabulary
    from vocabulary import check

    import development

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


canonical = incremental.canonical


def digest(value: object) -> str:
    return outputs.sha(canonical(value).encode())


def legacy(rows: t.Rows) -> t.Iterator[t.Record]:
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


def import_nodes(root: t.Path, rows: t.Rows, declarations: t.Records) -> t.Records:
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
            not key.startswith("ontology:"),
            f"nodes.{key}: ontology: is reserved for registry definitions",
        )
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


def all_nodes(graph: t.Record, *, include_schema: bool = False) -> t.Records:
    return vocabulary.view(graph, include_schema=include_schema)[0]


def all_edges(graph: t.Record, *, include_schema: bool = False) -> t.Records:
    return vocabulary.view(graph, include_schema=include_schema)[1]


def build(
    root: t.Path,
    rows: t.Rows,
    data: t.Record,
    files: t.Records,
    schema: t.Record,
    memo: incremental.Memo | None = None,
    unmatched: t.Iterable[str] = (),
    extension_path: str = "metadata/semantic.json",
    base_spec: t.Record | None = None,
    profile_meta: t.Record | None = None,
) -> t.Record:
    declarations = data.get("nodes", {})
    nodes = (
        incremental.declared(root, rows, declarations, import_nodes, memo)
        if memo
        else import_nodes(root, rows, declarations)
    )
    registry = vocabulary.project(
        schema,
        base_spec=base_spec,
        profile_meta=profile_meta,
        extension_path=extension_path,
    )
    diagnostics = [f"no Python files matched {pattern}" for pattern in unmatched]
    coverage: t.Record = {}
    suggestions = list(python_facts.link(files, nodes, diagnostics, coverage))
    edges = data.get("edges", []) + list(legacy(rows))
    for e in data.get("edges", []):
        if isinstance(e, dict) and str(e.get("id", "")).startswith("legacy:"):
            raise ValueError("legacy: is reserved for imported edges")
        if isinstance(e, dict) and str(e.get("id", "")).startswith("ontology:"):
            raise ValueError("ontology: is reserved for registry edges")
    # Retain a prior disposition only for the identical provider observation.
    decided = {e["id"]: e for e in edges if isinstance(e, dict) and isinstance(e.get("id"), str)}
    for call in suggestions:
        old = decided.get(call["id"])
        if old and dict(old, standing="proposed") == call:
            continue
        if old:
            call["id"] += ":" + digest(call)
            old = decided.get(call["id"])
            if old and dict(old, standing="proposed") == call:
                continue
        edges.append(call)
    for call in suggestions:
        coverage[call["basis"]["locator"]["path"]]["edges"].append(call["id"])
    for report in coverage.values():
        report["edges"].sort()
    gaps = vocabulary.validate(schema, {**registry["nodes"], **nodes}, edges)
    # A provider observation cannot authorize a different revision or target.
    for e in data.get("edges", []):
        if (
            e["origin"] == "extracted"
            and e["standing"] == "accepted"
            and e["basis"]["provider"] == "python"
        ):
            if not any(dict(e, standing="proposed") == c for c in suggestions):
                gaps.append(dict(edge=e["id"], endpoint=e["source"], reason="stale extraction"))
    for k, node in nodes.items():
        if node.get("resolution", "resolved") not in ("resolved", "retired"):
            diagnostics.append(f"{k}: {node['resolution']}")
    graph: t.Record = dict(
        version=VERSION,
        vocabulary=digest(schema),
        registry=registry,
        nodes=nodes,
        edges={e["id"]: e for e in sorted(edges, key=lambda e: e["id"])},
        gaps=gaps,
        diagnostics=sorted(diagnostics),
    )
    if data.get("python"):
        graph["python"] = dict(
            provider="python",
            version=python_facts.VERSION,
            files=coverage,
            patterns=data["python"],
            status="partial" if diagnostics or gaps else "complete",
        )
    graph["reads"] = reads.evaluate(data, graph, schema)
    graph["generation"] = (
        "partial"
        if diagnostics
        or gaps
        or any(q["output"]["state"] != "known" for q in graph["reads"].values())
        else "complete"
    )
    return graph


def read_config(area: t.Path) -> t.Record:
    path = project.local(area, "metadata/semantic.json")
    data = vocabulary.load(path) if path.exists() else {"version": "1"}
    check(
        data.get("version") == VERSION
        and not set(data)
        - {"version", "vocabulary", "nodes", "edges", "python", "reads", "environment"},
        f"{path}: unsupported schema or field",
    )
    check(
        isinstance(data.get("nodes", {}), dict)
        and isinstance(data.get("edges", []), list)
        and isinstance(data.get("python", []), list),
        f"{path}: invalid nodes, edges or python",
    )
    return data


def synchronize(db: t.Connection, table: str, records: t.Records) -> None:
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


def snapshot(
    root: t.Path,
    rows: t.Rows,
    *,
    cold: bool = False,
    audit: bool = False,
    locations: t.Records | None = None,
    stats: dict[str, int] | None = None,
    historical: bool = False,
) -> t.Record:
    """Publish facts, nodes and edges in one transaction. Never trust a cached edge."""
    if stats is None:
        stats = {}
    stats.update(recomputed=0, reused=0)
    if locations is not None:
        rows = [dict(row, location=locations[row["id"]]) for row in rows]
    _, area = project.config(root)
    data = read_config(area)
    base_spec, profile_meta = vocabulary.resolve_profile(root, historical=historical)
    schema = vocabulary.registry(data.get("vocabulary"), base_spec=base_spec)
    extension_path = project.local(area, "metadata/semantic.json").relative_to(root).as_posix()
    if project.inspection.get():
        db = sqlite3.connect(":memory:")
    else:
        path = project.local(area, ".build/semantic.sqlite")
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS meta (id TEXT PRIMARY KEY,value TEXT)")
        version = digest(
            ["projection-5", VERSION, python_facts.VERSION, schema, KINDS, extension_path, profile_meta]
        )
        reset = cold or db.execute("SELECT value FROM meta WHERE id='version'").fetchone() != (
            version,
        )
        memo = incremental.Memo(db, version, reset, stats)
        for table in ("nodes", "edges", "facts"):
            db.execute(
                f"CREATE TABLE IF NOT EXISTS {table}(id TEXT PRIMARY KEY,value TEXT NOT NULL)"
            )
        files, clean = {}, {}
        unmatched = []
        for pattern in data.get("python", []):
            check(isinstance(pattern, str) and pattern, "invalid Python pattern")
            project.local(root, pattern)
            matched = False
            for file in sorted(root.glob(pattern)):
                if not file.is_file() or file.suffix != ".py":
                    continue
                rel = file.relative_to(root).as_posix()
                matched = True
                if rel in files:
                    continue
                raw = project.local(root, rel).read_bytes()
                files[rel] = memo.get(
                    "python:" + rel, outputs.sha(raw), lambda: python_facts.extract(rel, raw)
                )
                if audit:
                    clean[rel] = python_facts.extract(rel, raw)
            if not matched:
                unmatched.append(pattern)
        result = build(
            root,
            rows,
            data,
            files,
            schema,
            memo,
            unmatched,
            extension_path=extension_path,
            base_spec=base_spec,
            profile_meta=profile_meta,
        )
        memo.finish()
        db.executemany(
            "INSERT OR REPLACE INTO meta VALUES (?,?)",
            [("version", version), ("attempt", result["generation"])],
        )
        db.execute("SAVEPOINT projection")
        if reset:
            for table in ("nodes", "edges", "facts"):
                db.execute(f"DELETE FROM {table}")
        synchronize(db, "facts", files)
        for table in ("nodes", "edges"):
            synchronize(db, table, result[table])
            if audit:
                result[table] = {
                    k: json.loads(v) for k, v in db.execute(f"SELECT id,value FROM {table}")
                }
        if audit:
            check(
                canonical(result)
                == canonical(
                    build(
                        root,
                        rows,
                        data,
                        clean,
                        schema,
                        unmatched=unmatched,
                        extension_path=extension_path,
                        base_spec=base_spec,
                        profile_meta=profile_meta,
                    )
                ),
                "warm and cold graph differ, retry with --cold",
            )
        if result["generation"] == "partial":
            # Keep the last complete projection. Memo entries only describe local inputs.
            db.execute("ROLLBACK TO projection")
            db.commit()
            return records.parse("graph snapshot", canonical(result))
        db.execute("INSERT OR REPLACE INTO meta VALUES ('published_version',?)", (version,))
        db.execute(
            "INSERT OR REPLACE INTO meta VALUES ('snapshot',?)",
            (canonical({k: v for k, v in result.items() if k not in ("nodes", "edges")}),),
        )
        db.commit()
        return records.parse("graph snapshot", canonical(result))
    finally:
        db.close()


def query(
    graph: t.Record,
    key: str,
    *,
    reverse: bool = False,
    depth: int | None = None,
    relations: t.Iterable[str] = (),
    standing: str = "accepted",
    target: str | None = None,
    include_schema: bool = False,
) -> t.Record:
    nodes, edges = vocabulary.view(graph, include_schema=include_schema)
    check(key in nodes, f"unknown identity {key}")
    check(depth is None or depth >= 0, "negative depth")
    adjacency = defaultdict(list)
    incomplete = vocabulary.incomplete_edges(graph, nodes, edges)
    reasons = set(graph["diagnostics"])
    if nodes[key].get("resolution", "resolved") in ("missing", "conflicting", "ambiguous"):
        reasons.add("unresolved seed")
    excluded = defaultdict(list)
    for eid, e in sorted(edges.items()):
        start = e["target" if reverse else "source"]

        def omit(reason: str) -> None:
            excluded[start].append(dict(edge=eid, reason=reason))
            if e["relation"] == "conflicts_with":
                excluded[e["source" if reverse else "target"]].append(dict(edge=eid, reason=reason))

        if standing != "all" and e["standing"] != standing:
            omit("standing")
            continue
        if relations and e["relation"] not in relations:
            omit("relations")
            continue
        if target and e["context"].get("target", "*") not in ("*", target):
            omit("target")
            continue
        a, b = e["source"], e["target"]
        if reverse:
            a, b = b, a
        adjacency[a].append((eid, b))
        if e["relation"] == "conflicts_with":
            adjacency[b].append((eid, a))
    if any(g["endpoint"] == key for g in graph["gaps"]):
        reasons.add("unresolved endpoint")
    paths: dict[str, list[str]] = {key: []}
    queue = deque([key])
    while queue:
        node = queue.popleft()
        for edge, other in adjacency[node]:
            if edge in incomplete:
                reasons.add(incomplete[edge])
            elif other not in paths:
                if depth is not None and len(paths[node]) >= depth:
                    reasons.add("depth limit")
                else:
                    paths[other] = paths[node] + [edge]
                    queue.append(other)
    for reached_id in paths:
        ureason = nodes[reached_id].get("properties", {}).get("unknown_reason@1")
        if isinstance(ureason, str):
            reasons.add(ureason)
    return dict(
        excluded={k: excluded[k] for k in paths if excluded[k]},
        witnesses={
            eid: witness(graph, eid, include_schema=include_schema, view_data=(nodes, edges))
            for eid in sorted({i for path in paths.values() for i in path})
        },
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


def witness(
    graph: t.Record,
    eid: str,
    *,
    include_schema: bool = False,
    view_data: tuple[t.Records, t.Records] | None = None,
) -> t.Record:
    nodes, edges = (
        view_data if view_data is not None else vocabulary.view(graph, include_schema=include_schema)
    )
    edge = edges[eid]
    return dict(
        edge,
        observation=observations.projection(nodes.get(edge["target"]), edge["property"]),
    )


def capture(
    root: t.Path,
    index: t.Index,
    args: t.Namespace,
    revision: str | None,
    action: str,
) -> tuple[t.Record, t.Record, t.Records]:
    with revisions.tree(root, revision) as (base, ref):
        return collect(base, index, args, ref, action)


def collect(
    root: t.Path,
    index: t.Index,
    args: t.Namespace,
    ref: str,
    action: str,
) -> tuple[t.Record, t.Record, t.Records]:
    _, area = project.config(root)
    historical = ref != "worktree"
    base_spec, _ = vocabulary.resolve_profile(root, historical=historical)
    schema = vocabulary.registry(read_config(area).get("vocabulary"), base_spec=base_spec)
    if action == "schema":
        return {}, schema, {}
    locations: t.Records = {}
    groups: t.Records = {}
    texts: t.Strings | None = {} if action == "find" else None
    rows = index(root, locations=locations, interventions=groups, texts=texts)
    stats: dict[str, int] = {}
    graph = snapshot(
        root,
        rows,
        cold=args.cold,
        audit=args.audit,
        locations=locations,
        stats=stats,
        historical=historical,
    )
    if getattr(args, "model", False):
        if __package__:
            from . import relevance
        else:
            import relevance
        model = records.load(project.local(area, "metadata/relevance.json"))
        view = relevance.ModelView(model, graph)
        nodes = {**graph["nodes"], **view.nodes}
        check(not vocabulary.validate(schema, nodes, list(view.edges.values())), "incomplete model")
        graph = dict(graph, nodes=nodes, edges={**graph["edges"], **view.edges})
    if getattr(args, "stats", False):
        print(
            canonical(dict(revision=ref, generation=graph["generation"], **stats)), file=sys.stderr
        )
    if action == "find":
        graph["search_texts"] = texts
    if action == "brief":
        graph["brief_evidence"] = development.assess(root, rows, groups)
    if action in ("snapshot", "changes", "assess", "explore"):
        assessment = development.assess(root, rows, groups)
        graph["evidence"] = incremental.evidence(assessment, groups)
    if action in ("assess", "explore"):
        graph["assurance"] = observations.assurance(graph, assessment["requirements"])
    graph["revision"] = ref
    return graph, schema, groups


def run(root: t.Path, index: t.Index, args: t.Namespace) -> None:
    action, key = args.action, args.key
    check(
        not args.since or (action == "changes" and key is None),
        "use changes --since REV without a snapshot",
    )
    check(not args.destination or action == "why", "unexpected destination")
    check(not args.reverse or action == "why", "--reverse requires why")
    check(not args.stats or action == "snapshot", "--stats requires snapshot")
    check(
        args.limit is None or (action in ("find", "brief") and args.limit > 0),
        "--limit requires find or brief and a positive count",
    )
    tracing = action in ("impact", "explain", "why", "brief")
    check(not getattr(args, "model", False) or tracing or action in ("show", "find"),
          "--model requires find, show, impact, explain, why or brief")
    include_schema = bool(getattr(args, "schema", False))
    check(
        not include_schema or tracing,
        "--schema requires impact, explain, why or brief",
    )
    check(
        tracing or (not args.relation and args.depth is None and args.standing == "accepted"),
        "relation, depth and standing filters require impact, explain, why or brief",
    )
    check(
        not args.target or tracing or action in ("gaps", "changes", "reads"),
        "unsupported target filter",
    )
    check(
        not args.text or action in ("impact", "explain", "why", "changes"),
        "text output requires a trace or changes",
    )
    graph, schema, groups = capture(root, index, args, args.at, action)
    if action == "schema":
        print(canonical(schema))
        return
    if action == "find":
        result = brief.find(graph, key, args.limit or 20)
    elif action == "brief":
        check(set(args.relation) <= schema["relations"].keys(), "unknown relation")
        result = brief.summarize(
            graph,
            key,
            query,
            depth=args.depth,
            relations=args.relation,
            standing=args.standing,
            target=args.target,
            limit=args.limit or 20,
            include_schema=include_schema,
        )
    elif action == "python":
        check("python" in graph, "configure python paths in metadata/semantic.json")
        result = dict(graph["python"])
        if key is not None:
            check(key in result["files"], f"unknown Python file {key}")
            result["files"] = {key: result["files"][key]}
        result["diagnostics"] = graph["diagnostics"]
        result["gaps"] = graph["gaps"]
    elif action == "reads":
        check(key is None or key in graph["reads"], "unknown read")
        result = dict(
            reads={
                k: v
                for k, v in graph["reads"].items()
                if (not key or k == key)
                and (not args.target or v["definition"]["target"] in ("*", args.target))
            }
        )
    elif action == "changes" and args.since:
        source, _, _ = capture(root, index, args, args.since, "snapshot")
        result = observations.compare(source, graph, schema, args.target)
    elif action == "assess":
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
        result = observations.compare(source, graph, schema, args.target)
    elif action == "snapshot":
        result = graph
    elif action == "pairs":
        pairs = sorted(
            [e["source"], e["target"]]
            for eid, e in graph["edges"].items()
            if eid.startswith("legacy:")
        )
        print(json.dumps(pairs, ensure_ascii=False, sort_keys=True, indent=2))
        return
    elif action == "show":
        nodes = all_nodes(graph)
        edges = all_edges(graph)
        check(key in nodes, f"unknown identity {key}")
        result = dict(
            node=nodes[key],
            edges=[e for e in edges.values() if key in (e["source"], e["target"])],
        )
    elif action in ("impact", "explain", "why"):
        check(set(args.relation) <= schema["relations"].keys(), "unknown relation")
        result = query(
            graph,
            key,
            reverse=action == "impact" or args.reverse,
            depth=args.depth,
            relations=args.relation,
            target=args.target,
            standing=args.standing,
            include_schema=include_schema,
        )
        if action == "why":
            dest = args.destination
            check(dest in all_nodes(graph, include_schema=include_schema), f"unknown destination {dest}")
            path = result["paths"].get(dest)
            result.update(
                destination=dest,
                found=path is not None,
                steps=[result["witnesses"][i] for i in path or []],
            )
            if path is None and result["reasons"]:
                result["status"] = "unknown"
            del result["paths"], result["witnesses"]
    elif action == "gaps":
        accepted = [
            e
            for e in graph["edges"].values()
            if (not args.target or e["context"].get("target", "*") in ("*", args.target))
            and e["standing"] == "accepted"
            and not any(g["edge"] == e["id"] for g in graph["gaps"])
        ]
        covered = {e["target"] for e in accepted if e["relation"] == "implements"}
        linked = {e["source"] for e in accepted if e["relation"] == "implements"}
        parents = defaultdict(set)
        for e in accepted:
            if e["relation"] in ("formalizes", "refines"):
                parents[e["source"]].add(e["target"])
        reached = set(covered)
        queue = deque(covered)
        while queue:
            for parent in parents[queue.popleft()] - reached:
                reached.add(parent)
                queue.append(parent)
        result = dict(
            scope=dict(
                target=args.target,
                standing="accepted",
                relations=["implements", "formalizes", "refines"],
            ),
            status="partial" if graph["diagnostics"] or graph["gaps"] else "complete",
            without_implementation_path=sorted(
                k
                for k, n in graph["nodes"].items()
                if vocabulary.subtype(schema, n["kind"], "Requirement") and k not in reached
            ),
            gaps=graph["gaps"],
            obligations={
                k: dict(
                    state=g["state"], question=g["question"], links=g["links"], cases=g["cases"]
                )
                for k, g in groups.items()
                if g["state"] != "resolved"
            },
            diagnostics=graph["diagnostics"],
            conflicts=[e for e in accepted if e["relation"] == "conflicts_with"],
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
    if isinstance(result, dict):
        result["revision"] = graph["revision"]
    if args.text and action in ("why", "impact", "explain"):
        print(
            result["revision"],
            key,
            result["status"],
            "target",
            args.target or "*",
            "standing",
            args.standing,
        )
        if action == "why":
            print(args.destination, "found" if result["found"] else "no witness")
        for e in result.get("steps", result.get("witnesses", {}).values()):
            print(
                e["id"],
                e["source"],
                e["relation"],
                e["target"],
                e["property"],
                canonical(e["observation"]),
            )
        print("Limits", canonical(result["reasons"]), "Excluded", canonical(result["excluded"]))
    elif args.text and action == "changes":
        print(result["baseline"], "→", result["revision"])
        for k, items in result["recheck"].items():
            for item in items:
                print(
                    k,
                    item["target"],
                    item["edge"],
                    item["reason"],
                    canonical(item["before"]),
                    "→",
                    canonical(item["after"]),
                )
        for field in (
            "changed",
            "categories",
            "evidence_changes",
            "pending_evidence",
            "query_changes",
            "decisions",
            "removed_assertions",
            "orphaned_links",
            "wider_check_required",
        ):
            print(field, canonical(result[field]))
    else:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
