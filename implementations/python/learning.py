"""FM-26. Read-only comparison against a committed project and its review history."""
from __future__ import annotations

import subprocess
from collections import defaultdict

if __package__:
    from . import capabilities, outputs, project, records, relevance, revisions, rules, semantic, vocabulary
    from . import contracts as t
    from .incremental import canonical
    from .vocabulary import check, name
else:
    import capabilities
    import outputs
    import contracts as t
    import project
    import records
    import relevance
    import revisions
    import rules
    import semantic
    import vocabulary
    from incremental import canonical
    from vocabulary import check, name


def identity(item: t.Record) -> str:
    fields = {"kind", "key", "value", "provider", "version", "locator", "premises",
              "question", "example", "counterexample"}
    check(isinstance(item, dict) and set(item) == fields, "invalid observation fields")
    check(all(isinstance(item[k], str) and item[k].strip() for k in fields - {"value", "premises"})
          and name(item["key"]) and item["example"] != item["counterexample"],
          "expected stable key, provenance and distinguishing cases")
    check(isinstance(item["premises"], list) and all(name(p) for p in item["premises"]),
          "invalid premise references")
    kind = item["kind"]
    check(kind in ("type", "relation", "mapping", "classification", "constraint", "capability"),
          f"unknown candidate kind {kind}")
    if kind == "classification":
        check(isinstance(item["value"], str) and ":" not in item["value"], "invalid component")
        return f"{kind}:{item['key']}:{item['value']}"
    return f"{kind}:{item['key']}"


def git_read(root: t.Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, text=True, capture_output=True)
    check(result.returncode == 0, "cannot reconstruct committed review history")
    return result.stdout


def history(root: t.Path, revision: str, folder: str) -> t.Rows:
    """Only a committed append to the separate ledger can supply a disposition."""
    ledger = folder + "/learning-reviews.json"
    policy = folder + "/learning-reviewers.json"
    commits = git_read(root, "log", "--first-parent", "--reverse", "--format=%H", revision,
                       "--", ledger).splitlines()
    events: t.Rows = []
    for commit in commits:
        data = records.parse(ledger, git_read(root, "show", f"{commit}:{ledger}"))
        rows = data["events"]
        check(isinstance(rows, list) and rows[:len(events)] == events, "reviews must be append-only")
        prior = records.parse(policy, git_read(root, "show", f"{commit}^1:{policy}"))
        reviewers = prior["reviewers"]
        check(isinstance(reviewers, list) and all(name(k) for k in reviewers), "invalid reviewers")
        for event in rows[len(events):]:
            check(isinstance(event, dict) and event.keys() >= {"proposal", "state", "reason", "reviewer"}
                  and event.keys() <= {"proposal", "state", "reason", "reviewer", "replacement"}
                  and isinstance(event["reason"], str) and event["reason"].strip(), "invalid review")
            proposal = event["proposal"]
            check(isinstance(proposal, dict) and set(proposal) == {"base", "id", "observations"}
                  and isinstance(proposal["observations"], list) and proposal["observations"]
                  and all(identity(obs) == proposal["id"] for obs in proposal["observations"]),
                  "invalid reviewed proposal")
            check(event["reviewer"] in reviewers and all(
                event["reviewer"] != obs["provider"] for obs in proposal["observations"]),
                "review requires an independent authorized reviewer")
            check(event["state"] in ("approved", "rejected", "intentional", "retired", "superseded"),
                  "invalid disposition")
            if event["state"] == "superseded":
                check(isinstance(event.get("replacement"), str) and event["replacement"].strip()
                      and event["replacement"] != proposal["id"], "expected successor")
        events = rows
    return events


def ownership(graph: t.Record, lattice: relevance.Lattice, owners: t.Strings,
              gaps: list[str]) -> t.Iterator[t.Record]:
    """Challenge missing as well as partial classifications using independent file owners."""
    for eid, edge in graph["edges"].items():
        if edge["standing"] != "accepted" or edge["relation"] not in ("implements", "verifies"):
            continue
        key = edge["target"]
        subject = graph["nodes"].get(key)
        if not subject:
            continue
        selectors = subject.get("properties", {}).get("relevancy")
        current = lattice.scope(selectors, key) if selectors is not None else set()
        for loc in relevance.locations(graph["nodes"].get(edge["source"], {})):
            path = loc["path"]
            owner = owners.get(path)
            if not isinstance(owner, str) or owner not in lattice.members.get("component", {}):
                gaps.append(f"{eid}: unresolved owner for {path}")
                continue
            if current & lattice.members["component"][owner]:
                continue
            yield dict(kind="classification", key=key, value=owner, provider="ownership", version="1",
                       locator=path, premises=[eid, edge["source"], key],
                       question=f"Does {key} apply to {owner}?",
                       example=f"{edge['source']} {edge['relation']} {key} in {owner}",
                       counterexample="A shared test or adapter can live outside the applicable component.")


def validate(item: t.Record, state: t.Record, missing: set[str], impact: set[str]) -> t.Record:
    """Validate a single isolated delta. No proposal can borrow another proposal as a premise."""
    kind, key, value = item["kind"], item["key"], item["value"]
    graph, schema = state["graph"], state["schema"]
    nodes = semantic.all_nodes(graph)
    if kind in ("type", "relation"):
        field = "parents" if kind == "type" else "relations"
        refs = [value] if kind == "type" else [value.get(k) for k in ("source", "target")] if isinstance(value, dict) else []
        missing.update(x for x in refs if isinstance(x, str) and name(x) and x not in schema["parents"])
        candidate = vocabulary.registry({"version": "1", field: {key: value}}, base_spec=schema)
        return dict(signature=candidate[field][key])
    if kind == "classification":
        lattice = state["lattice"]
        if key not in nodes or lattice is None:
            missing.add(key if key not in nodes else "metadata/relevance.json")
            return {}
        proposed = lattice.scope([{"component": value}], key)
        old = nodes[key].get("properties", {}).get("relevancy")
        current = lattice.scope(old, key) if old is not None else set()
        check(proposed - current, "classification already covered")
        return dict(added_contexts=sorted(proposed - current))
    if kind == "mapping":
        check(isinstance(value, dict) and set(value) == {"source", "target", "relation"}
              and all(name(v) for v in value.values()), "invalid mapping")
        impact.update((value["source"], value["target"]))
        missing.update(value[k] for k in ("source", "target") if value[k] not in nodes)
        if value["relation"] not in schema["relations"]:
            missing.add(value["relation"])
        check(key not in semantic.all_edges(graph) and not key.startswith(("legacy:", "ontology:")),
              "duplicate mapping identity")
        check(not any(e["standing"] == "accepted" and all(e[k] == v for k, v in value.items())
                      for e in graph["edges"].values()), "existing mapping")
        edge = dict(value, id=key, standing="proposed", origin="authored", context={},
                    property="whole@1", basis={"provider": item["provider"]})
        gaps = vocabulary.validate(schema, nodes, [edge])
        missing.update(g["endpoint"] for g in gaps)
        return dict(edge=edge)
    if kind == "constraint":
        check(isinstance(value, dict) and isinstance(value.get("rules"), dict)
              and isinstance(value["rules"].get(key), dict) and value["rules"][key].get("head") is None,
              "expected named constraint")
        result = rules.evaluate(value, cold=True)
        if result["status"] == "unknown":
            missing.add("constraint evidence")
        check(result["status"] != "contradiction", "contradictory constraint observations")
        return dict(constraint=result["constraints"][key])
    check(key not in state["operations"], "duplicate capability")
    check(isinstance(value, dict) and set(value) == {"inputs", "outputs", "effects"}
          and isinstance(value["effects"], list)
          and all(e in ("read", "write", "execute") for e in value["effects"]), "invalid description")
    for field in ("inputs", "outputs"):
        ports = value[field]
        check(isinstance(ports, dict) and all(name(k) and name(v) for k, v in ports.items()),
              "invalid signature")
        missing.update(v for v in ports.values() if v not in schema["parents"])
    return dict(description=value, binding=None)


def assess(proposal: t.Record, state: t.Record) -> t.Record:
    observations = proposal["observations"]
    item = observations[0]
    graph = state["graph"]
    nodes = semantic.all_nodes(graph)
    edges = semantic.all_edges(graph)
    known = nodes.keys() | edges.keys() | state["schema"]["parents"].keys() | state["schema"]["relations"].keys()
    premises = {p for obs in observations for p in obs["premises"]}
    missing = premises - known
    if any(not obs["premises"] for obs in observations):
        missing.add("missing premises")
    impact = {item["key"]}
    errors = []
    result: t.Record = {}
    if len({canonical(o["value"]) for o in observations}) > 1:
        errors.append("contradictory observations")
    for obs in observations:
        try:
            candidate = validate(obs, state, missing, impact)
            if not errors:
                result = candidate
        except ValueError as exc:
            errors.append(str(exc))
    for seed in sorted((impact | premises) & nodes.keys()):
        impact.update(semantic.query(graph, seed, reverse=True)["paths"])
    if graph["generation"] != "complete":
        missing.add("incomplete accepted projection")
    return dict(id=proposal["id"], proposal=proposal, impact=sorted(impact),
                unresolved=sorted(missing), errors=errors, witness=result,
                validation="invalid" if errors else "unknown" if missing else "valid")


def compare(state: t.Record, observations: t.Rows, events: t.Rows) -> t.Records:
    grouped: dict[str, t.Records] = defaultdict(dict)
    for item in observations:
        grouped[identity(item)][canonical(item)] = item
    latest = {event["proposal"]["id"]: event for event in events}
    rows: t.Records = {}
    for key in sorted(grouped.keys() | latest.keys()):
        evidence = grouped[key]
        proposal = dict(id=key, base=state["base"], observations=[evidence[k] for k in sorted(evidence)])
        row = (assess(proposal, state) if evidence else
               dict(id=key, proposal=proposal, validation="unknown", unresolved=["missing witness"],
                    impact=[], errors=[], witness={}))
        prior = latest.get(key)
        standing = "proposed"
        if prior:
            standing = prior["state"] if canonical(prior["proposal"]) == canonical(proposal) else "reopened"
        row.update(standing=standing, eligible=standing == "approved" and row["validation"] == "valid")
        rows[key] = row
    return rows


def report(root: t.Path, index: t.Index, revision: str, path: str | None) -> t.Record:
    incoming = records.load(project.local(root, path)) if path is not None else {"observations": []}
    check(set(incoming) == {"observations"} and isinstance(incoming["observations"], list),
          "expected observations only")
    with revisions.tree(root, revision) as (base, sha):
        _, area = project.config(base)
        folder = project.local(area, "metadata")
        events = history(root, sha, folder.relative_to(base).as_posix())
        files = {f.relative_to(base).as_posix(): outputs.sha(f.read_bytes())
                 for f in base.rglob("*") if f.is_file() and f != folder / "learning-reviews.json"}
        profile, meta = vocabulary.resolve_profile(base, historical=True)
        schema = vocabulary.registry(semantic.read_config(area).get("vocabulary"), base_spec=profile)
        operations = capabilities.operations()
        snapshot = semantic.digest([files, meta, operations])
        locations: t.Records = {}
        graph = semantic.snapshot(base, index(base, locations=locations), locations=locations, historical=True)
        model = folder / "relevance.json"
        lattice = relevance.Lattice(records.load(model), graph["nodes"]) if model.exists() else None
        observations = list(incoming["observations"])
        gaps: list[str] = []
        source = folder / "relevance-evidence.json"
        if source.exists() and (lattice is None or not lattice.legacy):
            gaps.append("ownership evidence requires a component model")
        elif source.exists() and lattice is not None:
            owners = records.load(source)["owners"]
            check(isinstance(owners, dict), "expected independent owners")
            observations.extend(ownership(graph, lattice, owners, gaps))
        state = dict(base=snapshot, graph=graph, schema=schema, operations=operations, lattice=lattice)
        proposals = compare(state, observations, events)
        for event in events:
            if event["state"] == "superseded" and event["replacement"] not in proposals:
                gaps.append("unresolved successor " + event["replacement"])
        return dict(revision=sha, snapshot=snapshot, history=events, proposals=proposals,
                    unresolved=sorted(set(gaps)), diagnostics=graph["diagnostics"], gaps=graph["gaps"],
                    applied=False)
