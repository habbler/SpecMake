"""Index and check a SpecMake project. Python 3.10+."""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import quote

if __package__:
    from . import (
        agents,
        development,
        github_issues,
        hook_activation,
        obligations,
        outputs,
        project,
        records,
        revisions,
        verification,
    )
    from . import contracts as t
    from .handbook import render_pages, render_site
else:
    import agents
    import contracts as t
    import github_issues
    import hook_activation
    import obligations
    import outputs
    import project
    import records
    import revisions
    import verification
    from handbook import render_pages, render_site

    import development

ROOT = Path(__file__).resolve().parents[2]
HEADING = re.compile(rb"^## ([A-Z]+-[0-9]+) ([^\r\n]+)", re.M)


digest = outputs.sha


def encode(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def fragments(path: str, data: bytes) -> t.Iterator[t.Fragment]:
    headings = list(HEADING.finditer(data))
    for i, match in enumerate(headings):
        start = match.start()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(data)
        yield region(match[1].decode(), match[2].decode(), path, data, start, end)


def region(
    key: str,
    title: str,
    path: str,
    data: bytes,
    start: int,
    end: int,
    *,
    allow_binary: bool = False,
) -> t.Fragment:
    body = data[start:end]
    try:
        text = body.decode("utf-8")
        prefix = data[:start].decode("utf-8")[-48:]
        suffix = data[end:].decode("utf-8")[:48]
    except UnicodeDecodeError:
        if not allow_binary:
            raise
        return (key, title, path, start, end, 1, "", "", "", "", digest(body))
    return (key, title, path, start, end, data.count(b"\n", 0, start) + 1,
            prefix, text[:64], text[-64:], suffix, digest(body))


def workflows(
    root: t.Path,
    links: dict[str, list[str]],
    texts: t.Strings | None = None,
) -> t.Iterator[t.Fragment]:
    """Read the repository's deliberately small, single-line frontmatter subset."""
    for folder in sorted((root / ".agents/skills").glob("*")):
        if folder.name.startswith("specmake-") and not (folder / "contract.json").exists():
            continue
        if not folder.is_dir():
            continue
        name = folder.name
        contract = folder / "contract.json"
        procedure = folder / "SKILL.md"
        raw = contract.read_bytes()
        spec = records.parse(contract,raw)
        instructions = procedure.read_bytes()
        header = instructions.decode().splitlines()
        if (not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
                or len(header) < 5 or header[:2] != ["---", f"name: {name}"]
                or not re.fullmatch(r"description: \S.*", header[2])
                or header[3] != "---" or not "".join(header[4:]).strip()
                or not isinstance(spec, dict) or spec.get("name") != name):
            raise ValueError(f"invalid workflow metadata in {folder}")
        key = spec.get("id")
        if (not isinstance(key, str) or not re.fullmatch(r"SK-[0-9]+", key)
                or type(spec.get("version")) is not int or spec["version"] < 1):
            raise ValueError(f"invalid workflow ID or version in {contract}")
        for field in ("requires", "inputs", "outputs", "validators", "preserves"):
            items = spec.get(field)
            if (not isinstance(items, list) or not items
                    or any(not isinstance(x, str) or not x.strip() for x in items)
                    or len(set(items)) != len(items)):
                raise ValueError(f"invalid {field} in {contract}")
        proc = key.replace("SK-", "PROC-")
        if key in links or proc in links:
            raise ValueError(f"duplicate workflow or manual edge for {key}")
        links[key] = spec["requires"]
        links[proc] = [key]
        if texts is not None:
            texts[key], texts[proc] = raw.decode(), instructions.decode()
        yield region(key, f"{name} contract", contract.relative_to(root).as_posix(),
                     raw, 0, len(raw))
        yield region(proc, name, procedure.relative_to(root).as_posix(),
                     instructions, 0, len(instructions))


def index(
    root: t.Path,
    texts: t.Strings | None = None,
    interventions: t.Records | None = None,
    locations: t.Records | None = None,
) -> t.Rows:
    root = root.resolve()
    cfg, area = project.config(root)
    revisions.require_merged(root)
    if project.inspection.get():
        db = sqlite3.connect(":memory:")
    else:
        cache = project.local(area, ".build")
        project.local(cache, "index.sqlite")
        cache.mkdir(exist_ok=True)
        db = sqlite3.connect(cache / "index.sqlite")
    try:
        with db:
            db.execute("BEGIN")
            db.execute("DROP TABLE IF EXISTS artifact")
            db.execute("""CREATE TABLE artifact(
                id TEXT PRIMARY KEY, title, path, start_byte, end_byte,
                start_line, prefix, opening, closing, suffix, digest)""")
            for key, file in project.sources(root, cfg):
                data = file.read_bytes()
                revisions.check_markers(file,data)
                name = file.relative_to(root).as_posix()
                entries = ([region(key, file.name, name, data, 0, len(data), allow_binary=True)]
                           if key else fragments(name, data))
                for row in entries:
                    if texts is not None:
                        try:
                            texts[row[0]] = data[row[3]:row[4]].decode("utf-8")
                        except UnicodeDecodeError:
                            texts[row[0]] = f"Binary artifact ({row[4] - row[3]} bytes, sha256 {row[10]})"
                    try:
                        db.execute("INSERT INTO artifact VALUES (?,?,?,?,?,?,?,?,?,?,?)", row)
                    except sqlite3.IntegrityError as exc:
                        raise ValueError(f"duplicate ID {row[0]} in {file}") from exc
            links = records.load(project.local(area, "metadata/dependencies/trace.json"))
            if cfg["project"].get("workflows", False):
                db.executemany("INSERT INTO artifact VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                               workflows(root, links, texts))
            rows = db.execute("SELECT id,title,path,digest FROM artifact ORDER BY id").fetchall()
            if locations is not None:
                for key,path,start,end,line in db.execute("SELECT id,path,start_byte,end_byte,start_line FROM artifact"):
                    locations[key] = dict(path=path,start=start,end=end,line=line)
            missing = (set(links) | {v for vs in links.values() for v in vs}) - {r[0] for r in rows}
            if missing:
                raise ValueError(f"unknown IDs {sorted(missing)}")
            db.execute("DROP TABLE IF EXISTS trace")
            db.execute("CREATE TABLE trace(consumer, producer, PRIMARY KEY(consumer,producer))")
            db.executemany("INSERT INTO trace VALUES (?,?)",
                           [(k, v) for k, vs in links.items() for v in vs])
            result = [dict(id=k, title=t, path=p, digest=h, depends=sorted(links.get(k, [])))
                    for k, t, p, h in rows]
            groups = obligations.load(area, result)
            repo, bindings = github_issues.settings(cfg, area, groups)
            db.execute("DROP TABLE IF EXISTS obligation")
            db.execute("CREATE TABLE obligation(id TEXT PRIMARY KEY, state, details, external)")
            db.executemany("INSERT INTO obligation VALUES (?,?,?,?)",
                           [(k, g["state"], json.dumps(g, sort_keys=True),
                             f"{repo}#{bindings[k]}" if k in bindings else None)
                            for k, g in groups.items()])
            if interventions is not None:
                interventions.update(groups)
            return result
    finally:
        db.close()


def render(fmt: str, rows: t.Rows, title: str, prefix: str) -> bytes:
    if fmt == "json":
        return encode(rows)
    if fmt != "markdown":
        raise ValueError(f"unsupported format {fmt}")
    lines = [f"# {title} catalog", "", "Generated from identified sections. Edit the sources.", "",
             "| ID | Section | Depends on |", "|---|---|---|"]
    for row in rows:
        title = row["title"].replace("|", "&#124;")
        lines.append(f"| {row['id']} | [{title}]({prefix}/{quote(row['path'], safe='/.')}) | {', '.join(row['depends'])} |")
    return ("\n".join(lines) + "\n").encode()


def plan(root: t.Path) -> outputs.Batch:
    root = root.resolve()
    cfg, area = project.config(root)
    prefix = Path(os.path.relpath(root, area / "documentation")).as_posix()
    texts: t.Strings = {}
    groups: t.Records = {}
    locations: t.Records = {}
    rows = index(root, texts, groups, locations)
    destinations = set()
    changes = outputs.Batch()
    previous = project.local(area, "metadata/provenance/reports.json")
    original_receipt = outputs.read(previous)
    old = records.parse(previous,original_receipt) if original_receipt is not None else {}
    receipts = {}
    targets = [(file, records.load(file)) for file in sorted(project.local(area, "targets").glob("*.json"))]
    has_coverage = any(t["format"] == "specification-coverage" for _, t in targets)
    graph = None
    if has_coverage or any(t["format"] == "semantic-explorer" for _, t in targets):
        if __package__:
            from . import semantic
        else:
            import semantic
        graph = semantic.snapshot(root, rows, locations=locations, audit=has_coverage)
    assessment = development.assess(root, rows, groups, graph=graph)
    for file, target in targets:
        name = target["output"]
        pages = target["format"] == "github-pages"
        valid = name == "docs/index.html" if pages else re.fullmatch(r"[a-z0-9_-]+\.(md|json)", name)
        if target["format"] == "semantic-explorer":
            valid = name == "docs/trace.html"
        if target["format"] == "specification-coverage":
            valid = name == "docs/coverage.html"
        if not valid or name in destinations:
            raise ValueError(f"invalid or conflicting output {name}")
        if target["format"] == "semantic-explorer":
            assert graph is not None
            graph["assurance"] = semantic.observations.assurance(graph,assessment["requirements"])
            publication = semantic.vocabulary.load(project.local(root,target["manifest"]))
            data = ("\n".join(semantic.explorer.render(graph,publication))+"\n").encode()
            pages = True
        elif target["format"] == "specification-coverage":
            if __package__:
                from . import function_coverage
            else:
                import function_coverage
            assert graph is not None
            data = function_coverage.render(root, graph, target, assessment)
            pages = True
        elif pages:
            section = development.report(assessment, html=True) if (area / "metadata/development.json").exists() else ""
            rendered = render_pages(root, rows, texts, target["repository"], section,
                                    template_path=target.get("template"), example_path=target.get("example"),
                                    coverage=has_coverage)
            prior = old.get(file.stem, {})
            prior_files = prior.get("files")
            if not isinstance(prior_files, dict):
                prior_files = {prior["target"]["output"]: prior["sha256"]} if "sha256" in prior and "target" in prior else {}
            same_target = (prior.get("target", {}).get("output") == target["output"] and
                           prior.get("target", {}).get("ownership", "generated") == target.get("ownership", "generated"))
            file_hashes: dict[str, str] = {}
            for out_name, page_data in sorted(rendered.items()):
                if out_name in destinations:
                    raise ValueError(f"invalid or conflicting output {out_name}")
                destinations.add(out_name)
                path = project.local(root, out_name)
                original = outputs.read(path)
                file_prior = (dict(target=dict(target, output=out_name), sha256=prior_files[out_name])
                              if same_target and out_name in prior_files else {})
                candidate, checksum, conflict = outputs.report(dict(target, output=out_name), page_data, original, file_prior)
                changes.add(path, candidate, original, conflict)
                file_hashes[out_name] = checksum
            receipts[file.stem] = dict(target=target, sha256=file_hashes[name], files=file_hashes)
            continue
        elif target["format"] == "development" and name.endswith(".md"):
            data = development.report(assessment).encode()
        else:
            data = render(target["format"], rows, cfg["project"]["name"], prefix)
        destinations.add(name)
        path = project.local(root if pages else area / "documentation", name)
        original = outputs.read(path)
        candidate, checksum, conflict = outputs.report(target, data, original, old.get(file.stem, {}))
        changes.add(path, candidate, original, conflict)
        receipts[file.stem] = dict(target=target, sha256=checksum)
    for receipt in old.values():
        old_names = list(receipt["files"]) if isinstance(receipt.get("files"), dict) else [receipt["target"]["output"]]
        for old_name in old_names:
            if old_name not in destinations:
                print("retired output retained for review:", old_name)
    changes.add(previous, encode(receipts), original_receipt)
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root")
    commands = parser.add_subparsers(dest="command", required=True)
    hooks = commands.add_parser("hooks")
    hooks.add_argument("--base", help="trusted comparison commit for hooks run")
    hooks.add_argument("operation", choices=["install", "status", "register", "run"])
    commands.add_parser("init").add_argument("--existing", action="store_true")
    mutation_cmd = commands.add_parser("mutation", help="execute a trusted staged mutation campaign")
    mutation_cmd.add_argument("operation", choices=["run"])
    mutation_cmd.add_argument("--base", help="comparison commit (default HEAD)")
    mutation_cmd.add_argument("--full", action="store_true", help="run all required cases")
    mutation_cmd.add_argument("--full-tests", action="store_true",
                              help="replay complete test discovery for every Python mutation case")
    mutation_cmd.add_argument("--execution-receipt",
                              help="trusted runtime execution receipt for test prioritization")
    compare = commands.add_parser("compare", help="run a trusted comparison without updating receipts")
    compare.add_argument("validator")
    compare.add_argument("--replay", metavar="FIXTURE")
    repair_cmd = commands.add_parser("repair", help="inspect ownership or validate a trusted patch directory")
    repair_cmd.add_argument("operation", choices=("plan", "preview", "apply"))
    repair_cmd.add_argument("directory", nargs="?", type=Path)
    repair_cmd.add_argument("--accept", type=t.RepairToken, metavar="DIGEST")
    trial = commands.add_parser("trial", help="run trusted validators on a trusted replacement in a temporary copy")
    trial.add_argument("source")
    trial.add_argument("candidate", type=Path)
    trial.add_argument("--accept", metavar="DIGEST")
    assess = commands.add_parser("assess", help="compare competency witnesses against a trusted Git baseline")
    assess.add_argument("--baseline", required=True, help="trusted revision matching this controller")
    assess.add_argument("--candidate", help="candidate Git revision, read as data")
    assess.add_argument("--trusted-review", help="full SHA of independently reviewed executable code to run")
    compose = commands.add_parser("compose", help="inspect scoped mappings across versioned ontologies")
    compose.add_argument("manifest", help="project-relative composition JSON")
    compose.add_argument("--find", help="local concept name")
    compose.add_argument("--from", dest="source", help="namespace@version/local")
    compose.add_argument("--to", help="destination namespace")
    compose.add_argument("--context", help="JSON object of known conditions")
    types_cmd = commands.add_parser("types", help="inspect a target-neutral mapping selection")
    types_cmd.add_argument("catalog", help="project-relative mapping catalog JSON")
    types_cmd.add_argument("--use", required=True, help="named use to select")
    learn = commands.add_parser("learn", help="compare evidence with a committed ontology")
    learn.add_argument("observations", nargs="?", help="project-relative observations JSON")
    learn.add_argument("--at", default="HEAD", help="trusted accepted Git revision")
    rules_cmd = commands.add_parser("rules", help="evaluate scoped rules without granting verification")
    rules_cmd.add_argument("program", help="project-relative JSON rule document")
    rules_cmd.add_argument("--cold", action="store_true", help="bypass compiled rule reuse")
    capabilities_cmd = commands.add_parser("capabilities", help="list contracts or preview a typed plan")
    capabilities_cmd.add_argument("request", nargs="?", help="project-relative JSON planning request")
    tests = commands.add_parser("test", help="preview or run focused Python tests")
    tests.add_argument("subjects", nargs="*", metavar="ID")
    tests.add_argument("--change", metavar="SCOPE")
    tests.add_argument("--list", action="store_true", help="select without importing tests")
    review_scope = commands.add_parser("relevance-review", help="inspect candidate omissions and decisions")
    review_scope.add_argument("--json", action="store_true")
    review_scope.add_argument("--pending", action="store_true", help="omit current intentional exclusions")
    review_scope.add_argument("--history", nargs="+", metavar="COMMIT", help="preview co-change evidence")
    relevance_cmd = commands.add_parser("relevance", help="compile scoped context and diagrams")
    selection_scope = relevance_cmd.add_mutually_exclusive_group(required=True)
    selection_scope.add_argument("--views", action="store_true", help="print complete Markdown diagrams")
    selection_scope.add_argument("change", nargs="?", help="project-relative change scope JSON")
    relevance_cmd.add_argument("--json", action="store_true")
    graph_parser = commands.add_parser("graph", help="inspect the semantic projection")
    graph_parser.add_argument("action", choices=("schema","snapshot","impact","explain","show","pairs","changes","explore","gaps","assess","why","reads","python","find","brief"))
    graph_parser.add_argument("key", nargs="?")
    graph_parser.add_argument("destination", nargs="?")
    graph_parser.add_argument("--at", metavar="REV")
    graph_parser.add_argument("--since", metavar="REV")
    graph_parser.add_argument("--text", action="store_true")
    graph_parser.add_argument("--reverse", action="store_true")
    graph_parser.add_argument("--depth", type=int)
    graph_parser.add_argument("--limit", type=int, help="matches or paths per direction for find and brief (default 20)")
    graph_parser.add_argument("--relation", action="append", default=[])
    graph_parser.add_argument("--standing", choices=("accepted","proposed","rejected","deferred","superseded","all"), default="accepted")
    graph_parser.add_argument("--target")
    graph_parser.add_argument("--cold", action="store_true")
    graph_parser.add_argument("--stats", action="store_true", help="print projection reuse counts on stderr")
    graph_parser.add_argument("--audit", action="store_true")
    graph_parser.add_argument("--model", action="store_true", help="include architecture and relevance facts")
    graph_parser.add_argument("--schema", action="store_true", help="include derived schema dependency links")
    anchor = commands.add_parser("anchor", help="preview a UTF-8 byte-range anchor")
    anchor.add_argument("path")
    anchor.add_argument("start", type=int)
    anchor.add_argument("end", type=int)
    next_cmd = commands.add_parser("next", help="inspect behavioural evidence gaps, next actions or review renewals")
    next_cmd.add_argument("requirement", nargs="?", help="requirement ID (e.g. FR-65)")
    next_cmd.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    next_cmd.add_argument("--public", action="store_true", help="emit allowlisted and redacted public projection")
    next_cmd.add_argument("--html", action="store_true", help="emit HTML when combined with --public")
    next_cmd.add_argument("--target", help="target dimension filter")
    next_cmd.add_argument("--ledger", type=Path, help="trusted producer ledger path")
    next_cmd.add_argument("--renewals", action="store_true", help="compare contract-review renewals and advisory groups")
    next_cmd.add_argument("--readiness", action="store_true", help="summarize behavioural readiness, advisory reviews and growth before a PR")
    next_cmd.add_argument("--baseline", help="pinned Git revision for prior review snapshot or readiness comparison")
    next_cmd.add_argument("--candidate", help="explicit candidate Git revision instead of the staged snapshot")
    next_cmd.add_argument("--candidate-tree", help="explicit candidate Git tree instead of the staged snapshot")
    commands.add_parser("plan").add_argument("--diff", action="store_true")
    review = commands.add_parser("review", help="inspect or accept a requirement's contract and checks")
    review.add_argument("requirement")
    review.add_argument("--accept", type=t.ReviewToken, metavar="DIGEST")
    review.add_argument("--reason")
    shared_review = commands.add_parser("shared-review", help="preview or explicitly review shared preservation")
    shared_review.add_argument("--group")
    shared_review.add_argument("--baseline", action="append", default=[],
                               help="Git revision containing an accepted declaration payload (repeatable)")
    shared_review.add_argument("--summary", action="store_true")
    shared_review.add_argument("--requirement")
    shared_review.add_argument("--accept")
    shared_review.add_argument("--authority")
    shared_review.add_argument("--reason")
    shared_review.add_argument("--evidence")
    shared_review.add_argument("--revoke")
    shared_review.add_argument("--compact", action="store_true",
                               help="prune unreferenced binding payloads and compact superseded inline payloads")
    commands.add_parser("revalidate", help="plan property checks and review decisions without executing validators")
    verify = commands.add_parser("verify")
    selection = verify.add_mutually_exclusive_group()
    selection.add_argument("subject", nargs="?")
    selection.add_argument("--affected", action="store_true")
    commands.add_parser("agents").add_argument("operation", choices=["init", "sync", "check", "coverage"])
    identities_cmd = commands.add_parser("identities", help="report identity collisions or validate reservations")
    identities_ops = identities_cmd.add_subparsers(dest="operation", required=True)
    collisions_cmd = identities_ops.add_parser("collisions")
    collisions_cmd.add_argument("left")
    collisions_cmd.add_argument("right")
    reserve_cmd = identities_ops.add_parser("reserve")
    reserve_cmd.add_argument("--authority-ref", required=True)
    reserve_cmd.add_argument("--expect", required=True)
    reserve_cmd.add_argument("--issue", type=int, required=True)
    reserve_cmd.add_argument("--ids", nargs="+", required=True)
    check_cmd = identities_ops.add_parser("check")
    check_cmd.add_argument("--authority", required=True)
    check_cmd.add_argument("--candidate", required=True)
    check_cmd.add_argument("--issue", type=int, required=True)
    ledger_cmd = identities_ops.add_parser("ledger")
    ledger_cmd.add_argument("--old")
    ledger_cmd.add_argument("--new", required=True)
    ledger_cmd.add_argument("--authority")
    for name in ("index", "discover", "build", "check", "status", "progress", "roadmap", "coverage"):
        commands.add_parser(name)
    execution = commands.add_parser("execution", help="collect, validate and reconcile runtime execution evidence")
    execution_ops = execution.add_subparsers(dest="operation", required=True)
    collect = execution_ops.add_parser("collect", help="run a trusted test suite with a language adapter")
    collect.add_argument("--test", action="append", help="test ID or module/class prefix to run (repeatable)")
    collect.add_argument("--source", action="append", help="source glob to measure (repeatable)")
    collect.add_argument("--pattern", help="unittest discovery pattern")
    collect.add_argument("--tests-dir", help="project-relative test directory")
    collect.add_argument("--output", help="write the receipt to a project-relative path")
    collect.add_argument("--backend", choices=("auto", "coverage", "trace"), default="auto")
    validate_cmd = execution_ops.add_parser("validate")
    validate_cmd.add_argument("receipt")
    attribute = execution_ops.add_parser("attribute")
    attribute.add_argument("receipt")
    attribute.add_argument("query", nargs="?")
    attribute.add_argument("--reverse", action="store_true")
    attribute.add_argument("--kind", choices=("functions", "statements", "branches"))
    attribute.add_argument("--branch", help="show per-test outcomes for one branch")
    reconcile_cmd = execution_ops.add_parser("reconcile")
    reconcile_cmd.add_argument("receipt")
    compare = execution_ops.add_parser("compare")
    compare.add_argument("baseline")
    compare.add_argument("candidate")
    compare.add_argument("--policy")
    compare.add_argument("--baseline-root", help="snapshot root for the pinned baseline receipt")
    compare.add_argument("--candidate-root", help="snapshot root for the candidate receipt")
    compare.add_argument("--changed-path", action="append")
    report_cmd = execution_ops.add_parser("report")
    report_cmd.add_argument("receipt")
    report_cmd.add_argument("--baseline")
    report_cmd.add_argument("--baseline-root")
    report_cmd.add_argument("--candidate-root")
    report_cmd.add_argument("--graph", action="store_true", default=True)
    report_cmd.add_argument("--policy")
    report_cmd.add_argument("--changed-path", action="append")
    report_cmd.add_argument("--mutation-policy")
    report_cmd.add_argument("--changed-subject", action="append")
    report_cmd.add_argument("--mutants")
    report_cmd.add_argument("--mutation-observations")
    report_cmd.add_argument("--full-replay", action="store_true")
    report_cmd.add_argument("--public", action="store_true", help="redact private diagnostics and code excerpts")
    report_cmd.add_argument("--html", action="store_true", help="render the public HTML view")
    report_cmd.add_argument("--text", action="store_true")
    mutation_plan = execution_ops.add_parser("mutation-plan")
    mutation_plan.add_argument("receipt")
    mutation_plan.add_argument("policy")
    mutation_plan.add_argument("--changed-subject", action="append")
    for name in ("impact", "explain"):
        commands.add_parser(name).add_argument("artifact")
    resolution = commands.add_parser("resolution")
    resolution.add_argument("group")
    resolution.add_argument("evidence", nargs="+")
    commands.add_parser("unresolved").add_argument("--target")
    commands.add_parser("issues").add_argument("artifact", nargs="?")
    ops = commands.add_parser("github").add_subparsers(dest="operation", required=True)
    ops.add_parser("preview")
    ops.add_parser("reconcile").add_argument("--snapshot", type=Path)
    publish = ops.add_parser("publish")
    publish.add_argument("group")
    publish.add_argument("--repo", required=True)
    groups: t.Records
    locations: t.Records
    args = parser.parse_args()
    root = args.project.resolve()
    try:
        if args.command == "assess":
            if __package__:
                from . import assessment as audit44
            else:
                import assessment as audit44
            report = audit44.assess(root, index, args.baseline, args.candidate, args.trusted_review)
            print(json.dumps(report, indent=2, sort_keys=True))
            return 1 if report["reasons"] else 0
        if args.command == "compose":
            if __package__:
                from . import composition
            else:
                import composition
            manifest = records.load(project.local(root, args.manifest))
            context = records.parse("--context", args.context) if args.context is not None else None
            answer = composition.compose(manifest, find=args.find, source=args.source,
                                         destination=args.to, context=context)
            print(json.dumps(answer, indent=2, sort_keys=True))
            return 0
        if args.command == "types":
            if __package__:
                from . import type_mapping
            else:
                import type_mapping
            return type_mapping.run(root, args.catalog, args.use)
        if args.command == "learn":
            if __package__:
                from . import learning
            else:
                import learning
            print(json.dumps(learning.report(root, index, args.at, args.observations), indent=2, sort_keys=True))
            return 0
        if args.command == "rules":
            if __package__:
                from . import rules
            else:
                import rules
            document = records.load(project.local(root, args.program))
            print(json.dumps(rules.evaluate(document, cold=args.cold), indent=2, sort_keys=True))
            return 0
        if args.command == "capabilities":
            if __package__:
                from . import capabilities
            else:
                import capabilities
            contracts: t.Strings = {}
            if args.request is None and project.config(root)[0]["project"].get("workflows", False):
                list(workflows(root, {}, contracts))
            print(json.dumps(capabilities.describe(root, args.request, contracts), indent=2))
            return 0
        if args.command == "test":
            if __package__:
                from . import focused
            else:
                import focused
            return focused.run(root, index, args)
        if args.command == "execution":
            if __package__:
                from . import execution_coverage
            else:
                import execution_coverage
            return execution_coverage.run(root, index, args)
        if args.command == "relevance-review":
            if __package__:
                from . import relevance_review
            else:
                import relevance_review
            return relevance_review.run(root, index, args)
        if args.command == "relevance":
            if __package__:
                from . import relevance
            else:
                import relevance
            return relevance.run(root, index, args)
        if args.command == "compare":
            return verification.comparison.compare(root, index, args.validator, args.replay)
        if args.command == "repair":
            if __package__:
                from . import controlled
            else:
                import controlled
            if (args.operation == "apply") != (args.accept is not None):
                raise ValueError("only repair apply requires --accept DIGEST")
            return controlled.run(root, index, args.directory, args.accept, args.operation != "plan")
        if args.command == "trial":
            if __package__:
                from . import repair
            else:
                import repair
            return repair.run(root, index, args.source, args.candidate, args.accept)
        if args.command in ("graph","anchor"):
            if __package__:
                from . import regions, semantic
            else:
                import regions
                import semantic
            if args.command == "anchor":
                print(encode(regions.anchor(root,args.path,args.start,args.end)).decode(), end="")
            else:
                semantic.run(root, index, args)
            return 0
        if args.command == "mutation":
            if __package__:
                from . import mutation
            else:
                import mutation
            return mutation.run(root, args.base, args.full,
                                execution_receipt=args.execution_receipt,
                                full_tests=args.full_tests)
        if args.command == "hooks":
            project.config(root)
            if args.operation == "run":
                return hook_activation.run(root, args.base)
            if args.base is not None:
                raise ValueError("--base requires hooks run")
            return hook_activation.enforce(root, args.operation)
        if args.command == "init":
            project.initialize(root, args.existing)
            print("Created specmake.toml and specmake-data/")
            hook_activation.enforce(root, "init")
            return 0
        if args.command == "agents":
            return agents.run(root, args.operation)
        if args.command == "identities":
            if __package__:
                from . import identities
            else:
                import identities
            return identities.run(root, args)
        if args.command == "next":
            if __package__:
                from . import evidence_guidance
            else:
                import evidence_guidance
            return evidence_guidance.run_cli(root, index, args)
        if args.command == "shared-review":
            return development.shared_review(root, index, vars(args))
        if args.command == "review":
            return development.review(root, index, args.requirement, args.accept, args.reason)
        if args.command == "revalidate":
            groups = {}
            rows = index(root, interventions=groups)
            checks, _, _, saved = verification.inspect(root, rows)
            assessment = development.assess(root, rows, groups, checks)
            print(encode(verification.revalidation.report(checks, saved, assessment)).decode(), end="")
            return 0
        if args.command == "verify":
            result = verification.verify(root, index, args.subject, args.affected)
            groups = {}
            rows = index(root, interventions=groups)
            assessment = development.assess(root, rows, groups)
            for key, claim in assessment["requirements"].items():
                if claim["review"] in ("missing", "stale"):
                    print(key, "contract review", claim["review"], "· inspect with specmake review", key)
            return result
        if args.command == "discover":
            project.discover(root)
            return 0
        if args.command in ("index", "impact", "explain", "issues", "unresolved", "resolution", "github"):
            groups = {}
            locations = {}
            rows = index(root, interventions=groups,locations=locations)
            cfg, area = project.config(root)
            repo, bindings = github_issues.settings(cfg, area, groups)
            if args.command == "resolution":
                receipt = obligations.receipt(groups[args.group], rows, args.evidence)
                print(json.dumps({"resolution": receipt}, indent=2))
                return 0
            if args.command == "github":
                return github_issues.run(args, repo, bindings, groups, rows)
            if args.command == "index":
                if project.local(area, "metadata/semantic.json").exists():
                    if __package__:
                        from . import semantic
                    else:
                        import semantic
                    typed = semantic.snapshot(root, rows, locations=locations)
                    print(len(typed["nodes"]), "semantic nodes,", len(typed["edges"]), "typed edges,",
                          len(typed["gaps"]), "gaps,", typed["generation"])
                    if typed["generation"]=="partial":
                        print("Partial projection. No complete generation published.", *typed["diagnostics"])
                print(len(rows), "artifacts indexed,", len(groups), "obligations")
                return 0
            graph = rows + list(groups.values())
            aliases = {f"github:{n}": k for k, n in bindings.items()}
            key = getattr(args, "artifact", None)
            if key is not None:
                key = aliases.get(key, key)
            if args.command in ("issues", "unresolved"):
                reachable = {p[-1] for p in project.trace(graph, key, True)} if key else None
                for k, g in groups.items():
                    if reachable is not None and k not in reachable:
                        continue
                    if args.command == "unresolved":
                        if g["state"] == "resolved":
                            continue
                        if args.target and g["targets"] and args.target not in g["targets"]:
                            continue
                    print(k, g["state"], f"{repo}#{bindings[k]}" if k in bindings else "-", g["title"])
                return 0
            assert key is not None
            reverse = args.command == "impact"
            if reverse and key in groups:
                paths: dict[str, list[str]] = {}
                for ref in groups[key]["depends"]:
                    for route in project.trace(graph, ref, True):
                        end = route[-1]
                        if key not in route and (end not in paths or len(route) < len(paths[end])):
                            paths[end] = route
                for route in sorted(paths.values(), key=lambda p: (len(p), p)):
                    print(" -> ".join([key] + route))
            else:
                for route in project.trace(graph, key, reverse):
                    print(" -> ".join(route))
            return 0
        if args.command in ("status", "progress", "roadmap", "coverage"):
            groups = {}
            rows = index(root, interventions=groups)
            development.console(development.assess(root, rows, groups), args.command)
            if args.command != "status":
                return 0
        changes = plan(root)
        if args.command == "build":
            hook_activation.enforce(root, "build")
            changes.apply()
        for path, data in changes.items():
            label = str(path.relative_to(root))
            print("conflict" if path in changes.conflicts else
                  "write" if args.command == "build" else "stale", label)
            if args.command == "plan" and args.diff:
                old = (changes.before[path] or b"").decode("utf8", errors="replace")
                print("".join(difflib.unified_diff(old.splitlines(True), data.decode().splitlines(True),
                                                   "a/" + label, "b/" + label)))
        if not changes:
            print("Reports current")
        if args.command == "check":
            groups = {}
            locations = {}
            rows = index(root, interventions=groups,locations=locations)
            assessment = development.assess(root, rows, groups)
            failures = bool(hook_activation.enforce(root, "check")) or bool(changes)
            _, area = project.config(root)
            if project.local(area, "metadata/semantic.json").exists():
                if __package__:
                    from . import semantic
                else:
                    import semantic
                snapshot = semantic.snapshot(root, rows, audit=True, locations=locations)
                for key,node in snapshot["nodes"].items():
                    if node.get("resolution") in ("conflicting","ambiguous"):
                        failures=True
                        print("Conflicting semantic identity",key)
                for gap in snapshot["gaps"]:
                    if snapshot["edges"][gap["edge"]]["standing"] == "accepted":
                        print("Unresolved semantic link", gap)
                        failures = True
            for key, claim in assessment["requirements"].items():
                if claim["stage"] == "review required":
                    print(key, "review required · evidence", claim["evidence"],
                          "· contract review", claim["review"], "· inspect with specmake review", key)
                    failures = True
            for name, state in assessment["validators"].items():
                print(name, state)
                failures |= state != "passed"
            _, area = project.config(root)
            if (project.local(area, "metadata/implementations.json").exists()
                    or project.local(area, "metadata/provenance/implementations.json").exists()):
                if __package__:
                    from . import controlled, ownership
                else:
                    import controlled
                    import ownership
                model = controlled.inspect(root, index)
                _, prior_ownership, ownership_bytes, _ = ownership.inventory(root, area, model["targets"], model["outputs"], {})
                if prior_ownership != ownership_bytes or model["missing"] or any(x["blockers"] for x in model["outputs"].values()):
                    print("Implementation ownership needs review · inspect with specmake repair plan")
                    failures = True
            test_record = area / "metadata/provenance/tests.json"
            if not test_record.exists() and not assessment["validators"]:
                print("No validators configured. Application behaviour is unchecked.")
            if test_record.exists() and assessment["suite"] != "passed":
                print("test record", assessment["suite"])
                failures = True
            if (area / "metadata/provenance/agents.json").exists():
                failures |= bool(agents.run(root, "check"))
            return int(failures)
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
