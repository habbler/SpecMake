"""Project-owned JSON mutator and independent checks for the framework policy."""

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from graphlib import CycleError

CONTROLLER = Path(__file__).resolve().parents[1]
TREE = Path.cwd()
sys.path.insert(0, str(CONTROLLER))
from tools.mutation_baseline import FAULTS, FOCUSED

TESTS = dict(zip((key for key in FAULTS if key != "E2"), FOCUSED))
TESTS["M1"] = "test_mutation.Mutation.test_missing_policy"
TESTS["M2"] = "test_mutation.Mutation.test_receipt_adequacy"
TESTS["M3"] = "test_change_gate.ChangeGate.test_mutation_snapshot_precedes_index"


def emit(request):
    return {"version": 1, "mutants": [
        {"id": key, **{field: case[field] for field in ("path", "old", "new")}}
        for key, case in request["cases"].items()
    ]}


def focused(key):
    sys.path.insert(0, str(TREE))
    sys.path.insert(0, str(TREE / "tests/python"))
    if key == "E2":
        from implementations.python.development import review_state
        state = review_state({"inputs": "current", "reason": "  "}, "current")
        if state == "stale":
            return {"outcome": "pass"}
        return {"outcome": "killed", "witness": "blank approval accepted"} if state == "current" else {"outcome": "unknown", "actual": state}
    test = TESTS[key]
    with redirect_stdout(sys.stderr):
        result = unittest.TextTestRunner(stream=sys.stderr).run(unittest.defaultTestLoader.loadTestsFromName(test))
    failures = [item.id() for item, _ in result.failures]
    if result.testsRun != 1 or result.errors or result.skipped or result.expectedFailures or result.unexpectedSuccesses:
        return {"outcome": "unknown", "failures": failures, "errors": [item.id() for item, _ in result.errors]}
    if result.wasSuccessful():
        return {"outcome": "pass"}
    if key == "R5":
        witnesses = [f"{test} (stage={stage!r})" for stage in ("before", "omit-0", "omit-1", "after")]
        if failures == witnesses:
            return {"outcome": "killed", "witness": witnesses}
    elif failures == [test]:
        return {"outcome": "killed", "witness": test}
    return {"outcome": "unknown", "failures": failures}


def cli(engine, root, *args):
    run = subprocess.run([sys.executable, "-B", str(engine / "implementations/python/specmake.py"),
                          "--project", str(root), *args], capture_output=True, text=True, check=False)
    if run.returncode:
        raise ValueError(f"{args}: {run.returncode} {run.stdout} {run.stderr}")
    return run.stdout


def propagation(key):
    """Use actual independent verdicts and scoped review receipts from the clean example."""
    with tempfile.TemporaryDirectory() as tmp:
        baseline = Path(tmp) / "baseline"
        shutil.copytree(CONTROLLER / "examples/revalidation", baseline)
        cli(CONTROLLER, baseline, "verify")
        for requirement in ("FR-01", "FR-02"):
            line = next(line for line in cli(CONTROLLER, baseline, "review", requirement).splitlines()
                        if line.startswith("Review:"))
            token = line.split()[-1]
            cli(CONTROLLER, baseline, "review", requirement, "--accept", token, "--reason", "Independent fixture control")
        trial = TREE / "examples/revalidation"
        shutil.copytree(baseline / "metadata/provenance", trial / "metadata/provenance")
        report = json.loads(cli(TREE, trial, "revalidate"))
        witness = {"balance": report["validators"]["balance"]["action"],
                   "amount": report["validators"]["amount"]["action"],
                   "FR-01": report["requirements"]["FR-01"]["review"],
                   "FR-02": report["requirements"]["FR-02"]["eligible"]}
        if key == "N1":
            # The input is the approved business property. Expectations for 98–102
            # are independently enumerated in the policy, not derived from it.
            property_data = json.loads((trial / "metadata/semantic.json").read_text())
            tolerance = property_data["nodes"]["BR-01"]["properties"]["tolerance@1"]
            probe = subprocess.run([sys.executable, "-B", "-c",
                "from predicate import within; import json,sys; print(json.dumps([within(100,c,int(sys.argv[1])) for c in range(98,103)]))", str(tolerance)],
                cwd=trial, text=True, capture_output=True, check=True)
            witness["accepted"] = json.loads(probe.stdout)
        clean = {"balance": "retain", "amount": "retain", "FR-01": "current", "FR-02": True}
        if key == "N1":
            clean["accepted"] = [False, False, True, False, False]
        return {"outcome": "pass"} if witness == clean else {"outcome": "propagation", "witness": witness}


def formal_boundary():
    # Interpret only the deliberately finite inclusive/exclusive contract word.
    # Expected behavior for the boundary is independent of the clause being read.
    text = (TREE / "examples/revalidation/rules.md").read_text()
    if "within the inclusive tolerance." in text:
        accepts = abs(100 - 99) <= 1
    elif "within the exclusive tolerance." in text:
        accepts = abs(100 - 99) < 1
    else:
        return {"outcome": "unknown"}
    return {"outcome": "pass"} if accepts else {"outcome": "formal", "witness": {"debit": 100, "credit": 99, "expected": True, "actual": False}}


def graph_case(key):
    sys.path.insert(0, str(TREE))
    from implementations.python import project, records, relevance, relevance_gate, specmake, vocabulary
    root = TREE / "examples/relevance"
    if key == "N3":
        # The actual registry must reject an undefined endpoint kind.
        try:
            vocabulary.registry(base_spec=records.load(TREE / "ontology/semantic-index.json"))
        except ValueError as exc:
            return {"outcome": "static", "witness": str(exc)}
        return {"outcome": "pass"}
    if key == "N5":
        found = sorted(project.closure(specmake.index(root), ["FM-01"]))
        return {"outcome": "pass"} if found == ["FM-01", "FR-01", "FR-02"] else {"outcome": "propagation", "witness": found}
    graph, _ = relevance.snapshot(root, specmake.index)
    model = records.load(root / "metadata/relevance.json")
    try:
        lattice = relevance.Lattice(model, graph["nodes"])
        relevance_gate.views(model, lattice)
    except CycleError as exc:
        return {"outcome": "static", "witness": sorted(set(exc.args[1]))}
    except ValueError as exc:
        return {"outcome": "static", "witness": str(exc)}
    return {"outcome": "pass"}


def test_quality():
    root = TREE / "examples/relevance"
    faulty = root / "posting.py"
    source = faulty.read_text()
    if source.count("return -amount") != 1:
        return {"outcome": "unknown"}
    faulty.write_text(source.replace("return -amount", "return amount"))
    script = '''import json,sys,unittest
sys.path.insert(0,'.')
sys.path.insert(0,'tests/python')
r=unittest.TextTestRunner(stream=sys.stderr).run(unittest.defaultTestLoader.loadTestsFromName('test_billing.Billing.test_amount'))
print(json.dumps({'tests':r.testsRun,'failures':[t.id() for t,_ in r.failures],'errors':[t.id() for t,_ in r.errors],'skips':len(r.skipped)}))'''
    run = subprocess.run([sys.executable, "-B", "-c", script], cwd=root, text=True, capture_output=True, check=True)
    result = json.loads(run.stdout)
    if result == {"tests": 1, "failures": ["test_billing.Billing.test_amount"], "errors": [], "skips": 0}:
        return {"outcome": "pass"}
    if result == {"tests": 1, "failures": [], "errors": [], "skips": 0}:
        return {"outcome": "propagation", "witness": "frozen reversal fault survived"}
    return {"outcome": "unknown", "actual": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("emit", "check"))
    args = parser.parse_args()
    request = json.load(sys.stdin)
    if request.get("version") != 1:
        raise ValueError("unsupported mutation request")
    if args.operation == "emit":
        result = emit(request)
    else:
        key = request["id"]
        if key in FAULTS or key in TESTS:
            result = focused(key)
        elif key in ("N1", "N8"):
            result = propagation(key)
        elif key == "N2":
            result = formal_boundary()
        elif key in ("N3", "N4", "N5", "N6"):
            result = graph_case(key)
        elif key == "N7":
            result = test_quality()
        else:
            raise ValueError(f"unknown framework case {key}")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
