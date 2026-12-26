"""One offline assessment shared by the terminal, Markdown and Pages."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from html import escape
from urllib.parse import quote

if __package__:
    from . import contracts as t
    from . import github_issues, outputs, project, records, verification
else:
    import contracts as t
    import github_issues
    import outputs
    import project
    import records
    import verification


STAGES = ("proposed", "accepted", "in progress", "implemented", "verified", "released")


def evidence_files(root: t.Path, config: t.Record) -> t.Strings:
    observed = {}
    patterns = set(config.get("evidence_inputs", []))
    if config.get("test_links") == "semantic":
        _, area = project.config(root)
        patterns.update(["tests/python/test*.py", (area / "metadata/semantic.json").relative_to(root).as_posix()])
    for pattern in sorted(patterns):
        project.local(root, pattern)
        for file in sorted(root.glob(pattern)):
            name = file.relative_to(root).as_posix()
            observed[name] = outputs.sha(project.local(root, name).read_bytes())
    return observed


def inputs(root: t.Path, config: t.Record, rows: t.Rows, files: t.Strings | None = None) -> str:
    """Fingerprint the declared verification boundary, excluding derived reports."""
    roots = [r["id"] for r in rows if r["id"].startswith(("FR-", "AC-"))]
    observed: t.Record = project.closure(rows, roots)
    observed.update(evidence_files(root, config) if files is None else files)
    data = json.dumps([config, observed], sort_keys=True).encode()
    return hashlib.sha256(data).hexdigest()


def review_store(area: t.Path) -> tuple[t.Path, bytes | None, t.Records]:
    path = project.local(area, "metadata/provenance/reviews.json")
    original = outputs.read(path)
    saved = records.parse(path,original) if original is not None else {}
    if not isinstance(saved, dict):
        raise ValueError("invalid review store")
    return path, original, saved


def review(
    root: t.Path,
    index: t.Index,
    key: str,
    accept: t.ReviewToken | None = None,
    reason: str | None = None,
) -> int:
    """Preview a claim or record a decision for exactly the previewed inputs."""
    _, area = project.config(root)
    path, original, saved = review_store(area)
    groups: t.Records = {}
    rows = index(root, interventions=groups)
    data = assess(root, rows, groups)
    claim = data["requirements"].get(key)
    if not claim or not claim["token"]:
        raise ValueError("select a requirement declared verified or released")
    print(key, claim["title"], "·", claim["scope"])
    print("Review inputs:", *claim["subjects"])
    print("Checks:", *claim["tests"], "·", claim["evidence"])
    print("Review:", claim["review"], "·", claim["token"])
    if key in saved:
        print("Previous decision:", saved[key].get("reason", "missing"))
    if accept is None and reason is None:
        return 0
    if accept != claim["token"] or not reason or not reason.strip():
        raise ValueError("review requires the current --accept digest and a nonempty --reason")
    if not claim["ready"]:
        raise ValueError("review requires acceptance cases, passing evidence and no open blockers")
    saved[key] = dict(inputs=accept, reason=reason.strip())
    batch = outputs.Batch()
    batch.add(path, verification.encode(saved), original)
    batch.apply()
    print("Recorded review for", key)
    return 0


def review_state(decision: object, token: t.ReviewToken) -> t.Review:
    if decision is None:
        return "missing"
    if not isinstance(decision, dict):
        raise ValueError("invalid review decision")
    reason = decision.get("reason")
    if decision.get("inputs") == token and isinstance(reason, str) and reason.strip():
        return "current"
    return "stale"


def assess(
    root: t.Path,
    rows: t.Rows,
    groups: t.Records,
    checks: t.Checks | None = None,
    *,
    graph: t.Record | None = None,
) -> t.Record:
    cfg, area = project.config(root)
    repo, bindings = github_issues.settings(cfg, area, groups)
    path = project.local(area, "metadata/development.json")
    config = records.load(path) if path.exists() else {}
    receipt = project.local(area, "metadata/provenance/tests.json")
    record = records.load(receipt) if receipt.exists() else {}
    files = evidence_files(root, config)
    current = record.get("inputs") == inputs(root, config, rows, files)
    reviews = review_store(area)[2]
    passed = set(record.get("passed", [])) if current else set()
    if checks is None:
        checks = verification.inspect(root, rows)[0]
    ids = {r["id"]: r for r in rows}
    keys = sorted(k for k in ids if k.startswith("FR-"))
    specs = config.get("requirements", {})
    inventory = None
    by_requirement: dict[str, list[str]] = {key: [] for key in keys}
    if "test_links" in config:
        if config["test_links"] != "semantic" or any(len(v) != 3 for v in specs.values()):
            raise ValueError("semantic test links require stage, scope and cases only")
        if __package__:
            from . import function_coverage, semantic
        else:
            import function_coverage
            import semantic
        if graph is None:
            graph = semantic.snapshot(root, rows)
        inventory = function_coverage.test_inventory(root, graph)
        for name, entry in sorted(inventory.items()):
            for key in entry["requirements"]:
                by_requirement[key].append(name)
        specs = {key: [*value, by_requirement[key]] for key, value in specs.items()}
    if specs.keys() - set(keys):
        raise ValueError(f"unknown requirements {sorted(specs.keys() - set(keys))}")
    requirements = {}
    for key in keys:
        stage, scope, cases, tests = specs.get(key, ("unmapped", "Needs review", [], by_requirement[key]))
        if (key in specs and stage not in STAGES) or any(
                k not in ids or not k.startswith("AC-") for k in cases):
            raise ValueError(f"invalid stage or acceptance reference for {key}")
        related = [k for k, g in groups.items() if key in g["depends"]]
        active = [k for k in related if groups[k]["state"] != "resolved"]
        evidence = ("unmapped" if not tests else "missing" if not record else "stale" if not current
                    else "passed" if record.get("result") == "passed" and set(tests) <= passed else "incomplete")
        mapped = [n for n, c in checks.items() if key in c["scope"] and c.get("requirement", key) == key]
        if mapped:
            validator_states = [checks[n]["state"] for n in mapped]
            verdict = next((v for v in validator_states if v != "passed"), "passed")
            if not tests or verdict != "passed":
                evidence = verdict
            tests = list(tests) + ["validator:" + n for n in mapped]
        ready = evidence == "passed" and not active and bool(cases)
        token, subjects, decision = None, [], "—"
        if stage in ("verified", "released"):
            # Independent of the execution receipt. A rerun cannot update a decision.
            contract = project.closure(rows, [key, *cases])
            validators = {n: checks[n]["fingerprint"] for n in mapped}
            subjects = sorted(set(contract).union(*(checks[n]["scope"] for n in mapped)))
            token = t.ReviewToken(outputs.sha(verification.encode([specs[key], contract, validators,
                                                     files if specs[key][3] else {}])))
            decision = review_state(reviews.get(key), token)
            if not ready or decision != "current":
                stage = "review required"
        requirements[key] = dict(title=ids[key]["title"], stage=stage, scope=scope,
                                 cases=cases, tests=tests, evidence=evidence, related=related,
                                 review=decision, token=token, subjects=subjects, ready=ready)
    verification.revalidation.gate(requirements, checks)
    milestones = []
    deferred = config.get("deferred_milestones", [])
    if not isinstance(deferred, list) or not all(isinstance(t, str) for t in deferred):
        raise ValueError("deferred_milestones must list milestone titles")
    if set(deferred) - {m[0] for m in config.get("milestones", [])}:
        raise ValueError("unknown deferred milestone")
    for title, exit_test, work, criteria in config.get("milestones", []):
        states = [groups[k]["state"] for k in work]
        done = sum(s == "resolved" for s in states) + sum(
            requirements[k]["stage"] in ("verified", "released") for k in criteria)
        total = len(work) + len(criteria)
        state = ("complete" if total and done == total else "blocked" if "blocked" in states
                 else "review required" if any(requirements[k]["stage"] == "review required" for k in criteria)
                 else "in progress" if done or any(r["stage"] == "in progress" and
                 set(r["related"]).intersection(work) for r in requirements.values()) else "planned")
        if title in deferred and state in ("planned", "in progress"):
            state = "deferred"
        milestones.append([title, state, f"{done}/{total}", exit_test, work + criteria])
    decisions = {k: v for k, v in config.get("decisions", {}).items() if groups[k]["state"] != "resolved"}
    return dict(test_inventory=inventory, validator_subjects={n: sorted(c["scope"]) for n,c in checks.items()},
                validators={n: c["state"] for n, c in checks.items()}, name=cfg["project"]["name"], repo=repo, bindings=bindings, requirements=requirements,
                work=groups, milestones=milestones, decisions=decisions, history=config.get("history", {}),
                suite=("missing" if not record else "stale" if not current else record["result"]),
                passes=len(passed), paths={k: v["path"] for k, v in ids.items()})


def summary(data: t.Record) -> list[str]:
    req, work = data["requirements"], data["work"]
    stages = Counter(v["stage"] for v in req.values())
    states = Counter(v["state"] for v in work.values())
    counts = ", ".join(f"{n} {s}" for s, n in sorted(stages.items()))
    return [f"{len(req)} requirements" + (f" · {counts}" if counts else ""),
            f"{states['open']} open · {states['blocked']} blocked · {states['stale']} stale · "
            f"{states['resolved']} resolved obligations",
            *([f"Test record {data['suite']} · {data['passes']} passing tests on current inputs"]
              if data["suite"] != "missing" or not data["validators"] else []),
            *(f"Validator {name} · {state}" for name, state in data["validators"].items()),
            *(f"{key} · contract review {r['review']}" for key, r in req.items()
              if r["review"] in ("missing", "stale"))]


def tables(data: t.Record) -> t.Iterator[tuple[str, list[str], list[t.Sequence[str]]]]:
    req = data["requirements"]
    yield "Milestones", ["Milestone", "State", "Gates", "Exit criterion", "Work"], [
        [title, state, gates, criterion, " ".join(keys)]
        for title, state, gates, criterion, keys in data["milestones"]]
    yield "Requirements", ["Requirement", "Stage", "Implemented scope and gaps", "Work"], [
        [k + " " + r["title"], r["stage"], r["scope"], " ".join(r["related"])] for k, r in req.items()]
    for closed in [False, True]:
        yield ("Resolved work" if closed else "Outstanding work"), [
            "ID", "Obligation", "State", "Blocked by", "Issue"], [
            [k, g["title"], g["state"], " ".join(b for b in g["blocked_by"]
                                                if data["work"][b]["state"] != "resolved"),
             f"#{data['bindings'][k]}" if k in data["bindings"] else "internal"]
            for k, g in data["work"].items() if (g["state"] == "resolved") == closed]
    yield "Decisions needed", ["Work", "Question"], list(data["decisions"].items())
    yield "Test coverage", ["ID", "Scenarios", "Evidence", "Contract review", "Mapped checks"], [
        [k, " ".join(r["cases"]), r["evidence"], r["review"], " ".join(r["tests"])] for k, r in req.items()]
    yield "Delivered changes", ["Commit", "Capability"], list(data["history"].items())


def console(data: t.Record, command: str) -> None:
    print(*summary(data), sep="\n")
    for title, headers, rows in tables(data):
        if command == "coverage" and title != "Test coverage":
            continue
        if command == "roadmap" and title in ("Test coverage", "Requirements", "Delivered changes"):
            continue
        if command == "progress" and title not in ("Requirements", "Milestones"):
            continue
        if rows and command != "status":
            print(title)
            for row in rows:
                print(" | ".join(row))


def report(data: t.Record, html: bool = False) -> str:
    base = f"https://github.com/{data['repo']}" if data["repo"] else ""
    def clean(s: str) -> str:
        return escape(s).replace("|", "&#124;").replace("\n", " ")

    def link(token: str) -> str:
        url = ""
        label = token
        if token in data["paths"]:
            url = "#" + token if html else base + "/blob/main/" + quote(data["paths"][token])
        elif token.startswith("#") and token[1:].isdigit():
            url = base + "/issues/" + token[1:]
        elif token in data["bindings"]:
            url = base + "/issues/" + str(data["bindings"][token])
        elif token in data["history"]:
            url, label = base + "/commit/" + quote(token), token[:8]
        elif token.startswith("test_") and token.count(".") == 2:
            url = base + "/blob/main/tests/python/" + quote(token.split(".")[0]) + ".py"
            label = token.split(".")[-1]
        if not url or not base:
            return clean(label)
        if html:
            return f'<a href="{escape(url)}">{clean(label)}</a>'
        return f"[{clean(label)}]({url})"

    title = clean(data["name"]) + " development status"
    lines = [f'<section id="development"><h2>{title}</h2>' if html else "# " + title]
    mapped = sum(bool(r["tests"]) for r in data["requirements"].values())
    notes = summary(data) + [
        f"{mapped} of {len(data['requirements'])} requirements have mapped tests. "
        "Coverage counts links to tests, not lines of code or proof of completeness.",
        "Gates count resolved obligations or verified requirements. States come from Git. "
        "GitHub discussions may change independently."]
    for note in notes:
        lines.append(f"<p>{clean(note)}</p>" if html else "\n" + clean(note))
    if base:
        links = [(base + "/issues?q=is%3Aissue+is%3A" + state, state.title() + " issues")
                 for state in ("open", "closed")]
        lines.append(" · ".join(f'<a href="{url}">{label}</a>' if html else
                                f'[{label}]({url})' for url, label in links))
    for section, headers, rows in tables(data):
        lines.append(f"<h3>{section}</h3>" if html else f"\n## {section}\n")
        if not rows:
            lines.append("<p>None recorded.</p>" if html else "None recorded.")
            continue
        if html:
            lines.append('<div class="scroll"><table><tr>' +
                         "".join(f"<th>{h}</th>" for h in headers) + "</tr>")
        else:
            lines.extend(["| " + " | ".join(headers) + " |", "|---" * len(headers) + "|"])
        for row in rows:
            cells = [" ".join(link(t) for t in s.split()) or "—" for s in row]
            lines.append("<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"
                         if html else "| " + " | ".join(cells) + " |")
        if html:
            lines.append("</table></div>")
    if html:
        lines.append("</section>")
    return "\n".join(lines) + "\n"
