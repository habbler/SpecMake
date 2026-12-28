"""FM-28. Compare finite observations from Git with an independently pinned oracle."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

if __package__:
    from . import capabilities, composition, development, learning, outputs, records, relevance, revisions, rules, semantic, vocabulary
    from . import contracts as t
    from .incremental import canonical
    from .vocabulary import check
else:
    import capabilities
    import composition
    import contracts as t
    import development
    import learning
    import outputs
    import records
    import relevance
    import revisions
    import rules
    import semantic
    import vocabulary
    from incremental import canonical
    from vocabulary import check

ORACLE = "metadata/competency.json"
REVIEW = "metadata/assessment-review.json"
ENGINE = "implementations/python/"
REVIEWABLE = {"metadata/semantic.json", "metadata/relevance.json", "ontology/semantic-index.json",
              *(ENGINE + module + ".py" for module in
                ("semantic", "vocabulary", "rules", "capabilities", "composition", "learning", "development"))}
STATES = ("supported", "missing", "disputed", "unknown")


def inventory(root: Path) -> t.Strings:
    return {p.relative_to(root).as_posix(): outputs.sha(p.read_bytes())
            for p in root.rglob("*") if p.is_file() and ".build" not in p.parts}


def differences(expected: t.Record, actual: t.Record) -> list[str]:
    return sorted(k for k in expected.keys() | actual.keys()
                  if k not in actual or k not in expected or canonical(expected[k]) != canonical(actual[k]))


def replay(root: Path, index: t.Index) -> t.Record:
    """Probe the real incremental store in a disposable Git materialization."""
    path = root / "metadata/semantic.json"
    original = path.read_bytes()
    edit = records.load(path)
    edit["nodes"]["FR-30"]["properties"]["assessment@1"] = "probe"
    broken = dict(edit, vocabulary={"version": "unsupported"})
    rows = index(root)
    observed: t.Record = {}
    for step, data in (("initial", original), ("edit", canonical(edit).encode()),
                       ("invalid", canonical(broken).encode()), ("restore", original)):
        path.write_bytes(data)
        pair = []
        for cold in (False, True):
            try:
                view = semantic.snapshot(root, rows, cold=cold, historical=True)
                check(view["generation"] == "complete", "incomplete projection")
                pair.append(outputs.sha(canonical(view).encode()))
            except ValueError as exc:
                if step != "invalid" or "unsupported vocabulary version" not in str(exc):
                    raise
                pair.append("rejected")
        check(pair[0] == pair[1], f"{step}: warm/cold mismatch")
        observed[step] = pair[0]
    check(observed["invalid"] == "rejected" and observed["initial"] == observed["restore"]
          and observed["initial"] != observed["edit"], "invalid edit history")
    return observed


def observations(root: Path, index: t.Index, fixture: t.Record) -> t.Record:
    history = replay(root, index)
    texts: t.Strings = {}
    graph = semantic.snapshot(root, index(root, texts=texts), historical=True)
    check(outputs.sha(canonical(graph).encode()) == history["restore"], "unstable restored graph")
    edges = graph["edges"]
    nodes = graph["nodes"]
    impl = "implements-relevance.brief-FR-30"
    trace = [impl, "legacy:FM-14:FR-30", "legacy:AC-31:FM-14", "verifies-TEST-129-FR-30"]
    chain = [edges[k] for k in trace]
    check(all(e["standing"] == "accepted" for e in chain)
          and [e["relation"] for e in chain] == ["implements", "depends_on", "depends_on", "verifies"]
          and chain[0]["target"] == chain[1]["target"] == chain[3]["target"]
          and chain[2]["target"] == chain[1]["source"]
          and all(nodes[e["source"]].get("resolution", "resolved") == "resolved" for e in chain),
          "broken trace")
    definition = vocabulary.relation_id("implements")
    signature = graph["registry"]["nodes"][definition]["properties"]["definition@1"]
    ends = signature["endpoints"]
    profile = records.load(root / "ontology/semantic-index.json")
    schema = vocabulary.registry(semantic.read_config(root).get("vocabulary"), base_spec=profile)
    model = records.load(root / "metadata/relevance.json")
    context = model["contexts"]["work-30"]
    check(context["requirement"] == "FR-30", "wrong compilation context")
    flows = {tuple(f[:2]): f for f in model["flows"]}
    catalog = capabilities.describe(root, None, texts)
    ops = catalog["operations"]
    compile_op = ops["compile"]
    request = dict(goal="TestNames", effects=["read"], inputs=dict(
        root="ProjectRoot", path="ChangeFile", graph="Graph", texts="ClauseTexts"))
    plan = capabilities.plan(request)
    denied = capabilities.plan(dict(request, goal="DiagnosticStatus"))
    check(not plan["gaps"] and not denied["authorized"] and not denied["steps"]
          and "forbidden execute" in denied["gaps"], "permission boundary changed")
    contract = catalog["workflows"]["SK-16"]

    program = fixture["program"]
    atom = ["reach", "A", "C"]
    derivation = rules.evaluate(program, cold=True)
    proof: t.Record = next((r for r in derivation["derived"] if r["atom"] == atom), {})
    short = rules.evaluate(dict(program, facts=program["facts"][:1]))
    conflict = rules.evaluate(dict(program, denied=[atom]))
    owners = records.load(root / "metadata/relevance-evidence.json")["owners"]
    gaps: list[str] = []
    suggestions = list(learning.ownership(graph, relevance.Lattice(model, nodes), owners, gaps))
    proposal = next((p for p in suggestions if p["premises"][0] == "implements-specmake.main-FR-30"), {})
    decision = records.load(root / "metadata/relevance-decisions.json")["FR-30:implements:Workspace"]
    domains = fixture["domains"]
    orders = composition.compose(domains, find="Order")["concepts"]
    bridge = composition.compose(domains, source="sales@1/Order", destination="botany")

    answers: t.Records = {}
    def answer(key: str, value: object, witness: object, status: str = "supported") -> None:
        answers[key] = dict(status=status, value=value, witness=witness)

    answer("trace", [chain[0]["source"], chain[0]["target"], *(e["source"] for e in chain[1:])], trace)
    answer("signature", [ends["source"], ends["target"], signature["role"],
                         vocabulary.subtype(schema, "Function", ends["source"]),
                         vocabulary.subtype(schema, "Requirement", ends["target"])], signature["locator"])
    answer("dependency", vocabulary.assertion_id(impl) in vocabulary.schema_dependents(graph, {definition}),
           [impl, "ontology:assertion:" + impl, definition])
    answer("context", [context["component"], context["process"], flows.get(("Graph", "Compiler")),
                       flows.get(("Compiler", "Workflows"))], "metadata/relevance.json#/contexts/work-30")
    answer("operation", [compile_op["binding"], compile_op["outputs"]["brief"], compile_op["preconditions"],
                         compile_op["effects"], compile_op["postcondition"]], compile_op)
    answer("plan", [[s["id"] for s in plan["steps"]], plan["authorized"], bool(denied["gaps"]),
                    ops["run"]["effects"], plan["postcondition"]], [plan, denied])
    answer("inference", [proof.get("rule"), any(r["atom"] == atom for r in short["derived"]),
                         conflict["status"]], proof)
    answer("conflict", conflict["contradictions"], [ORACLE + "#/program", atom],
           "disputed" if conflict["contradictions"] else "unknown")
    answer("proposal", [proposal.get("value"), proposal.get("locator"), decision["state"]],
           [proposal, decision["reason"]])
    answer("reuse", [len(orders), bridge["status"]], [ORACLE + "#/domains", orders])
    answer("absent", "deploy" in ops, [ENGINE + "capabilities.py", sorted(ops)],
           "supported" if "deploy" in ops else "missing")
    answer("contract", [contract["binding"], contract["effects"]], ["SK-16", contract["procedure"]],
           "unknown" if contract["binding"] is None or contract["effects"] == "unknown" else "supported")
    forged = dict(contract=["supported", True])
    expected = dict(contract=["unknown", [None, "unknown"]])
    stale = development.review_state({"inputs": "old", "reason": "candidate pass"}, t.ReviewToken("new"))
    answer("admission", [not differences(expected, forged), ORACLE in REVIEWABLE, stale],
           [ENGINE + "assessment.py", "metadata/core.json#old-review"])
    permissions = {key: {k: v for k, v in op.items() if k != "version"} for key, op in ops.items()}
    return dict(answers=answers, permissions=permissions, history=history, gaps=gaps)


def summarize(observed: t.Record, fixture: t.Record, revision: str, changes: t.Record) -> t.Record:
    questions = fixture["questions"]
    check(fixture["version"] == "1" and questions and changes.keys() <= questions.keys(),
          "invalid question inventory or review")
    expected = {key: row[2:] for key, row in questions.items()}
    for key, replacement in changes.items():
        check(key in {"trace", "signature", "context", "proposal"} and isinstance(replacement, list)
              and len(replacement) == 2 and replacement[0] == "supported"
              and canonical(expected[key]) != canonical(replacement), f"invalid expectation change {key}")
        expected[key] = replacement
    actual = {k: [v["status"], v["value"]] for k, v in observed["answers"].items()}
    failures = differences(expected, actual)
    counts: dict[str, Counter[str]] = {}
    residual = list(observed["gaps"])
    rows: t.Records = {}
    for key, (system, scope, _, _) in questions.items():
        answer = observed["answers"].get(key, {})
        status = answer.get("status", "unknown")
        if not answer.get("witness") or status not in STATES:
            failures.append(key)
        if key in failures:
            status = "unknown"
        counts.setdefault(system, Counter())[status] += 1
        if status != "supported":
            residual.append(key)
        rows[key] = dict(subsystem=system, scope=scope, revision=revision, status=status,
                         expected=expected[key], observation=answer,
                         diagnostic="unexpected or missing answer" if key in failures else None)
    return dict(revision=revision, version=fixture["version"], questions=rows, subsystems=counts,
                total=len(rows), supported=sum(c["supported"] for c in counts.values()),
                residual=residual, failures=sorted(set(failures)), history=observed["history"])


def reviewed(root: Path, pin: str, base: str, candidate: str, files: t.Strings,
             fixture: t.Record) -> tuple[t.Record, t.Record]:
    """Only an explicitly trusted independent revision may supply executable changes."""
    check(re.fullmatch(r"[a-f0-9]{40}", pin) and pin not in (base, candidate),
          "expected separate trusted review commit SHA")
    with revisions.tree(root, pin) as (trusted, sha):
        review = records.load(trusted / REVIEW)
        check(sha == pin and set(review) == {"baseline", "candidate", "expected", "reason"}
              and review["baseline"] == base and review["candidate"] == candidate
              and isinstance(review["reason"], str) and review["reason"].strip()
              and isinstance(review["expected"], dict), "review does not bind this comparison")
        check(differences(files, inventory(trusted)) == [REVIEW], "review tree differs from candidate")
        # No import from the candidate directory. The caller must trust this separate code revision.
        worker = (
            "import json,sys,pathlib; root=pathlib.Path(sys.argv[1]); "
            "sys.path.insert(0,str(root/'implementations/python')); import assessment,specmake; "
            "print(json.dumps(assessment.observations(root,specmake.index,json.load(sys.stdin))))"
        )
        result = subprocess.run([sys.executable, "-I", "-B", "-c", worker, str(trusted)],
                                input=canonical(fixture), text=True, capture_output=True,
                                cwd=trusted, timeout=60)
        check(result.returncode == 0, "reviewed kernel failed independent probes: " + result.stderr[-400:])
        return records.parse("reviewed observations", result.stdout), review


def assess(root: Path, index: t.Index, baseline: str, candidate: str | None,
           trusted_review: str | None) -> t.Record:
    with revisions.tree(root, baseline) as (base, revision):
        files = inventory(base)
        installed = {ENGINE + f.name: outputs.sha(f.read_bytes()) for f in Path(__file__).parent.glob("*.py")}
        check(installed == {k: v for k, v in files.items() if k.startswith(ENGINE)
                            and "/" not in k[len(ENGINE):] and k.endswith(".py")},
              "run the frozen controller from the trusted baseline")
        fixture = records.load(base / ORACLE)
        reference = observations(base, index, fixture)
        report = summarize(reference, fixture, revision, {})
    reasons = ["baseline: " + key for key in report["failures"]]
    result: t.Record = dict(baseline=report, oracle=files[ORACLE], authorized=False, reasons=reasons,
                            trusted_review=trusted_review, candidate=None)
    if candidate is not None:
        try:
            with revisions.tree(root, candidate) as (trial, commit):
                proposed = inventory(trial)
                changed = differences(files, proposed)
                result.update(candidate_revision=commit, changed=changed)
                protected = sorted(set(changed) - REVIEWABLE)
                check(not protected, f"protected inputs changed: {protected}")
                changes: t.Record = {}
                if trusted_review is not None:
                    experiment, review = reviewed(root, trusted_review, revision, commit, proposed, fixture)
                    changes = review["expected"]
                    result["review_reason"] = review["reason"]
                else:
                    check(not any(k.startswith(ENGINE) for k in changed),
                          "changed kernel requires a separately trusted review")
                    experiment = observations(trial, index, fixture)
                    if changed:
                        reasons.append("changed inputs require independent review")
                check(not differences(reference["permissions"], experiment["permissions"]),
                      "capability authority changed")
                comparison = summarize(experiment, fixture, commit, changes)
                result["candidate"] = comparison
                reasons.extend("candidate: " + k for k in comparison["failures"])
        except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
            reasons.append(str(exc))
    else:
        check(trusted_review is None, "review requires a candidate")
    # Both temporary indexes are gone. Read the original commit again, even after rejection.
    with revisions.tree(root, revision) as (recovered, _):
        graph = semantic.snapshot(recovered, index(recovered), cold=True, historical=True)
        result["recovered"] = (outputs.sha(canonical(graph).encode()) == reference["history"]["initial"])
    if not result["recovered"]:
        reasons.append("baseline recovery failed")
    result["eligible"] = candidate is not None and not reasons
    return result
