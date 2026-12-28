"""Challenge applicability with independent, replayable evidence (FM-19 to FM-21)."""
from __future__ import annotations

import json
import re
from collections import defaultdict

if __package__:
    from . import contracts as t
    from . import outputs, project, python_facts, records, relevance, revisions, semantic
    from .vocabulary import check
else:
    import contracts as t
    import outputs
    import project
    import python_facts
    import records
    import relevance
    import revisions
    import semantic
    from vocabulary import check

REQUIREMENTS = ("BR-", "FR-", "NFR-")
GOVERNED = REQUIREMENTS + ("FM-", "INV-", "AC-")


def evidence(root: t.Path, area: t.Path, model: t.Record, framework: bool) -> t.Record:
    check("dimensions" not in model, "component evidence review requires the architecture model")
    data = records.load(project.local(area, "metadata/relevance-evidence.json"))
    check(set(data) == {"owners", "terms", "history"}, "expected owners, terms and history")
    owners = data["owners"]
    check(isinstance(owners, dict) and isinstance(data["terms"], dict)
          and isinstance(data["history"], dict), "expected evidence objects")
    for path, owner in owners.items():
        check(isinstance(owner, str) and owner in model["component"], f"{path}: unknown owner")
        check(project.local(root, path).is_file(), f"{path}: missing owned file")
    for component, terms in data["terms"].items():
        check(component in model["component"] and isinstance(terms, list)
              and all(isinstance(s, str) and s.strip() for s in terms), f"invalid terms for {component}")
    if framework:
        paths = {f.relative_to(root).as_posix() for pattern in
                 ("implementations/python/**/*.py", "tests/python/test*.py") for f in root.glob(pattern)}
        check(not paths - owners.keys(), f"missing component owners {sorted(paths - owners.keys())}")
    data["root"] = root
    return data


def mentions(text: str, phrase: str, *, exact: bool = False) -> bool:
    return bool(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text, 0 if exact else re.I))


def history(root: t.Path, index: t.Index, commits: list[str], owners: t.Strings) -> t.Records:
    """Preview first-parent observations. Only persisted, reviewed rows enter admission."""
    events: t.Records = {}
    for revision in commits:
        with revisions.tree(root, revision) as (after, sha), revisions.tree(root, sha + "^1") as (before, _):
            old = {r["id"]: r["digest"] for r in index(before)}
            keys = sorted(r["id"] for r in index(after) if r["id"].startswith(REQUIREMENTS)
                          and old.get(r["id"]) != r["digest"])
            paths = sorted(p for p in owners if outputs.read(project.local(before, p))
                           != outputs.read(project.local(after, p)))
            if paths and keys:
                events[sha] = dict(requirements=keys, paths=paths)
    return events


def findings(model: t.Record, graph: t.Record, texts: t.Strings, data: t.Record) -> t.Records:
    nodes = graph["nodes"]
    lattice = relevance.Lattice(model, nodes)
    contexts = model["contexts"]
    scopes = {k: lattice.scope(n["properties"]["relevancy"], k) for k, n in nodes.items()
              if "relevancy" in n.get("properties", {})}
    files: dict[str, dict[int, str]] = {}
    raw_files: dict[str, bytes] = {}
    signals: dict[tuple[str, str, str], list[str]] = defaultdict(list)

    def suggest(key: str, kind: str, owner: str, witness: str) -> None:
        if key in scopes and not scopes[key] & lattice.members["component"][owner]:
            signals[key, kind, owner].append(witness)

    for name, edge in sorted(graph["edges"].items()):
        if edge["standing"] != "accepted":
            continue
        src, dst, rel = edge["source"], edge["target"], edge["relation"]
        if rel == "depends_on" and src.startswith(REQUIREMENTS) and dst.startswith(REQUIREMENTS):
            if src in scopes and dst in scopes and scopes[src].isdisjoint(scopes[dst]):
                signals[src, "dependency", dst].append(name + " " + semantic.digest(
                    [texts.get(dst), {k: contexts[k] for k in sorted(scopes[dst])}]))
        if rel not in ("implements", "verifies") or dst not in scopes:
            continue
        locations = relevance.locations(nodes.get(src, {}))
        check(locations, f"{name}: no resolved owner location for {src}")
        for loc in locations:
            path = loc["path"]
            check(path in data["owners"], f"{name}: missing component owner for {path}")
            owner = data["owners"][path]
            if scopes[dst] & lattice.members["component"][owner]:
                continue
            if path not in files:
                raw = project.local(data["root"], path).read_bytes()
                raw_files[path] = raw
                files[path] = {-1: outputs.sha(raw)}
                if path.endswith(".py"):
                    facts = python_facts.extract(path, raw)
                    for fact in facts["nodes"].values():
                        if fact["kind"] == "Function":
                            files[path][fact["location"]["start"]] = fact["syntax"]
            start = loc.get("start")
            end = loc.get("end")
            loc_digest = loc.get("digest")
            if isinstance(start, int) and start >= 0 and start in files[path]:
                declaration = files[path][start]
            elif isinstance(loc_digest, str) and loc_digest:
                declaration = loc_digest
            elif isinstance(start, int) and isinstance(end, int) and 0 <= start <= end <= len(raw_files[path]):
                declaration = outputs.sha(raw_files[path][start:end])
            else:
                declaration = files[path][-1]
            digest = semantic.digest([edge, declaration])
            suggest(dst, rel, owner, f"{name} {path} {digest}")

    for key in sorted(scopes.keys() & texts.keys()):
        if not key.startswith(REQUIREMENTS):
            continue
        text = texts[key]
        for component in model["component"]:
            if mentions(text, component, exact=True):
                suggest(key, "text", component, component)
            for term in data["terms"].get(component, []):
                if mentions(text, term):
                    suggest(key, "text", component, term)
        processes = {selector["process"] for selector in nodes[key]["properties"]["relevancy"]
                     if "process" in selector}
        processes.update(label for label in model["process"]
                         if mentions(text, "process " + label, exact=True))
        for process in processes:
            participants = lattice.members["process"][process]
            for row in participants:
                owner = contexts[row]["component"]
                if not (scopes[key] & participants & lattice.members["component"][owner]):
                    signals[key, "process", owner].append(process + " " + row + " " + semantic.digest(contexts[row]))
        for source, target, protocol, payload in model["flows"]:
            # Shared technology labels such as Python or Git are ambiguous in prose.
            named = (mentions(text, "protocol " + protocol) or mentions(text, protocol + " protocol")
                     or mentions(text, "via " + protocol))
            if named or mentions(text, payload, exact=True) or mentions(text, "payload " + payload):
                for endpoint in (source, target):
                    suggest(key, "interface", endpoint, f"{source} -> {target} {protocol} / {payload}")

    history: dict[tuple[str, str], set[str]] = defaultdict(set)
    for commit, event in data["history"].items():
        check(re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", commit) and isinstance(event, dict)
              and set(event) == {"requirements", "paths"}, f"invalid co-change {commit}")
        for field in ("requirements", "paths"):
            check(isinstance(event[field], list) and event[field] and
                  all(isinstance(s, str) for s in event[field]), f"{commit}: invalid {field}")
        for key in event["requirements"]:
            check(key in texts and key.startswith(REQUIREMENTS), f"{commit}: unknown requirement {key}")
            for path in event["paths"]:
                check(path in data["owners"], f"{commit}: unknown path {path}")
                history[key, data["owners"][path]].add(commit + " " + path)
    for (key, owner), events in history.items():
        if len({s.split()[0] for s in events}) >= 2:
            for event_id in events:
                suggest(key, "history", owner, event_id)

    result: t.Records = {}
    for (key, signal, candidate), items in sorted(signals.items()):
        identity = f"{key}:{signal}:{candidate}"
        witnesses = sorted(set(items))
        scope = {k: contexts[k] for k in sorted(scopes[key])}
        fingerprint = semantic.digest([identity, texts.get(key), scope, witnesses])
        result[identity] = dict(subject=key, signal=signal, candidate=candidate,
                                evidence=witnesses, fingerprint=fingerprint)
    return result


def dispositions(found: t.Records, decisions: t.Record) -> t.Records:
    rows: t.Records = {}
    for key in sorted(found.keys() | decisions.keys()):
        item = found.get(key, {})
        if key not in decisions:
            rows[key] = dict(item, state="unreviewed")
            continue
        decision = decisions[key]
        check(isinstance(decision, dict) and set(decision) == {"state", "fingerprint", "reason"}
              and decision["state"] in ("confirmed", "intentional")
              and isinstance(decision["reason"], str) and decision["reason"].strip()
              and isinstance(decision["fingerprint"], str)
              and re.fullmatch("[a-f0-9]{64}", decision["fingerprint"]), f"{key}: invalid relevance decision")
        state = decision["state"] if item.get("fingerprint") == decision["fingerprint"] else "obsolete"
        rows[key] = dict(item, state=state, decision=decision)
    return rows


def report(root: t.Path, index: t.Index, framework: bool = False) -> t.Record:
    _, area = project.config(root)
    graph, texts = relevance.snapshot(root, index)
    model = records.load(project.local(area, "metadata/relevance.json"))
    data = evidence(root, area, model, framework)
    path = project.local(area, "metadata/relevance-decisions.json")
    found = findings(model, graph, texts, data)
    rows = dispositions(found, records.load(path) if path.exists() else {})
    missing = sorted(k for k in texts if (framework or k.startswith(GOVERNED))
                     and "relevancy" not in graph["nodes"][k].get("properties", {}))
    return dict(findings=rows, unclassified=missing, history_commits=len(data["history"]),
                owners=len(data["owners"]))


def violations(rows: t.Records, baseline: t.Records) -> list[str]:
    return [f"{k}: {row['state']} relevance finding (metadata/relevance-decisions.json)"
            for k, row in sorted(rows.items()) if row["state"] != "intentional"
            and not (row["state"] == "unreviewed" and row == baseline.get(k))]


def run(root: t.Path, index: t.Index, args: t.Namespace) -> int:
    config, area = project.config(root)
    if args.history:
        owners = records.load(project.local(area, "metadata/relevance-evidence.json"))["owners"]
        print(json.dumps(history(root, index, args.history, owners), indent=2, sort_keys=True))
        return 0
    result = report(root, index, "framework_hook_sha256" in config["project"])
    if args.pending:
        result["findings"] = {k: v for k, v in result["findings"].items() if v["state"] != "intentional"}
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"{result['owners']} mapped files, {result['history_commits']} recorded commits")
        print(len(result["unclassified"]), "unclassified,", len(result["findings"]), "findings shown")
        for key in result["unclassified"]:
            print(key, "unclassified")
        for key, row in result["findings"].items():
            print(key, row["state"], row.get("fingerprint", "witness removed"))
            for witness in row.get("evidence", []):
                print(" ", witness)
            if "decision" in row:
                print(" ", row["decision"]["reason"])
    return 0
