"""FM-24. Inspect declared operations and construct conditional plans without dispatch."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import project, records
    from .vocabulary import check
else:
    import contracts as t
    import project
    import records
    from vocabulary import check


def operations() -> t.Records:
    """The finite allowlist uses logical port types for the existing Python bindings."""
    definitions = {
        "compile": ("relevance.brief", {"root": "ProjectRoot", "path": "ChangeFile",
                    "graph": "Graph", "texts": "ClauseTexts"}, {"brief": "ChangeBrief"},
                    ["valid-change", "same-revision"], ["read"], "FM-14", "AC-31"),
        "select": ("focused.select_brief", {"root": "ProjectRoot", "graph": "Graph",
                   "brief": "ChangeBrief"}, {"selection": "TestSelection"},
                   ["same-revision"], ["read"], "FM-15", "AC-32"),
        "names": ("focused.execution_names", {"selection": "TestSelection"},
                  {"names": "TestNames"}, ["selection-current"], [], "FM-15", "AC-32"),
        "run": ("focused.execute", {"names": "TestNames"}, {"status": "DiagnosticStatus"},
                ["trusted-tests", "selection-current", "project-cwd"],
                ["read", "execute", "write"], "FM-15", "AC-32"),
    }
    # Bind evidence to the code actually installed, including shared helpers.
    engine = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(Path(__file__).parent.glob("*.py"))}
    catalog = {}
    for key, spec in definitions.items():
        binding, inputs, outputs, premises, effects, guarantee, case = spec
        version = hashlib.sha256(json.dumps([engine, spec], sort_keys=True).encode()).hexdigest()
        catalog[key] = dict(id=key, version=version, binding=binding, inputs=inputs, outputs=outputs,
                            preconditions=premises, effects=effects, postcondition=guarantee,
                            preserves=["verification-receipts", "review-decisions"],
                            evidence=[case, "AC-41"])
    return catalog


def observation(operation: t.Record, evidence: t.Record | None) -> str:
    """Compare an independently trusted observation. Never take evidence from a plan request."""
    if not evidence:
        return "unobserved"
    if any(operation[k] != evidence.get(k) for k in ("id", "version")):
        return "stale"
    if evidence.get("result") == "failed" or any(
            evidence.get(k) is False for k in ("postcondition", "invariants")):
        return "failed"
    if evidence.get("result") == "passed" and all(
            evidence.get(k) is True for k in ("postcondition", "invariants")):
        return "observed"
    return "unobserved"


def plan(request: t.Record) -> t.Record:
    """Resolve the single producer of each nominal output, preserving unmet refinements."""
    check(set(request) <= {"inputs", "goal", "effects", "premises"}, "unknown request field")
    goal, inputs = request.get("goal", ""), request.get("inputs", None)
    effects, premises = request.get("effects", []), request.get("premises", {})
    check(isinstance(goal, str) and goal.strip(), "expected an output type")
    if not isinstance(inputs, dict):
        raise ValueError("expected named input types")
    check(all(k and isinstance(v, str) and v for k, v in inputs.items()),
          "expected named input types")
    check(isinstance(effects, list) and all(e in ("read", "execute", "write") for e in effects),
          "invalid effect budget")
    check(isinstance(premises, dict) and all(type(v) is bool for v in premises.values()),
          "expected Boolean premises")
    producers: dict[str, tuple[t.Record, str]] = {}
    for op in operations().values():
        for port, kind in op["outputs"].items():
            check(kind not in producers, f"ambiguous producer for {kind}")
            producers[kind] = op, port
    gaps: set[str] = set()
    pending: set[str] = set()
    steps: t.Records = {}
    visiting: set[str] = set()

    def resolve(name: str, kind: str) -> str:
        if name in inputs:
            if inputs[name] != kind:
                gaps.add(f"incompatible {name}: expected {kind}, got {inputs[name]}")
            return "input." + name
        if kind not in producers or kind in visiting:
            gaps.add(f"unbound {name}: {kind}")
            return ""
        operation, output = producers[kind]
        key: str = operation["id"]
        if key not in steps:
            visiting.add(kind)
            bindings = {k: resolve(k, v) for k, v in operation["inputs"].items()}
            visiting.remove(kind)
            gaps.update("forbidden " + e for e in operation["effects"] if e not in effects)
            for condition in operation["preconditions"]:
                if premises.get(condition) is False:
                    gaps.add("unsatisfied " + condition)
                else:
                    # Even a caller's positive assertion is not independent proof.
                    pending.add(condition)
            steps[key] = dict(operation, bindings=bindings)
        return key + "." + output

    check("goal" not in inputs, "reserved input name goal")
    result = resolve("goal", goal)
    return dict(goal=goal, result=None if gaps else result, steps=[] if gaps else list(steps.values()),
                gaps=sorted(gaps), pending=sorted(pending), authorized=False,
                postcondition="unobserved")


def describe(root: Path, request: str | None, texts: t.Strings) -> t.Record:
    if request is not None:
        return plan(records.load(project.local(root, request)))
    workflows = {}
    for key, raw in texts.items():
        if key.startswith("SK-"):
            contract = records.parse(key, raw)
            procedure = key.replace("SK-", "PROC-")
            workflows[key] = dict(contract=contract, procedure=procedure,
                                  version=hashlib.sha256(json.dumps([raw, texts[procedure]]).encode()).hexdigest(),
                                  binding=None, effects="unknown")
    return dict(operations=operations(), workflows=workflows)
