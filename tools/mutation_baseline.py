"""Replay selected faults on a trusted committed SpecMake tree. Never edit the checkout."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
# One literal substitution per copy. Keep line counts unchanged for the coverage report.
FAULTS = {
    "P1": ("verification", 'saved[name]["active"] = c["active"]', "pass"),
    "P2": (
        "observations",
        "for eid in sorted(left.keys() | right.keys())",
        "for eid in sorted(right.keys())",
    ),
    "P3": (
        "observations",
        'uncertain or any(q["output"]["state"] != "known" for q in (a, b))',
        "uncertain",
    ),
    "P4": ("observations", "if u not in pending:", "if False:"),
    "P5": (
        "reads",
        'observations.same(condition["value"], expr["equals"])',
        'condition["value"] == expr["equals"]',
    ),
    "P6": ("reads", 'and n.get("resolution") != "retired"', "and True"),
    "P7": ("reads", 'and not node and not graph["diagnostics"]', "and not node"),
    "E1": (
        "development",
        'if decision.get("inputs") == token and',
        "if isinstance(decision, dict) and",
    ),
    "E2": ("development", "and reason.strip():", ":"),
    "E3": ("development", "and not active and bool(cases)", "and bool(cases)"),
    "E4": (
        "verification",
        "encode([spec, scope, files])",
        'encode([{k:v for k,v in spec.items() if k != "version"}, scope, files])',
    ),
    "E5": (
        "verification",
        'code, result = None, "unknown"',
        'code, result = 0, "passed"',
    ),
    "E6": (
        "revalidation",
        'if type(receipt.get("exit_code")) is not int:',
        'if not isinstance(receipt.get("exit_code"), int):',
    ),
    "E7": (
        "revalidation",
        'and not observations.same(witness["expected"], witness["actual"])',
        "and True",
    ),
    "R1": ("controlled", "check(accept is None or accept == token,", "check(True,"),
    "R2": ("controlled", "snapshot(root) == base", "True"),
    "R3": (
        "controlled",
        'any(initial[k] == states[k] == "failed" for k in required)',
        "True",
    ),
    "R4": (
        "controlled",
        'and proposal(root, folder, inputs["outputs"])[0] == patch',
        "and True",
    ),
    "R5": ("controlled", "check(expected == observed,", "check(True,"),
}
# One targeted assertion per behavior where available. E2 needs the separate
# core validator. Keep this list independent of which fault is under test.
FOCUSED = (
    "test_revalidation.Revalidation.test_switch",
    "test_queries.Queries.test_removed_edge",
    "test_queries.Queries.test_collection",
    "test_incremental.Replay.test_diamond",
    "test_queries.Queries.test_switch",
    "test_queries.Queries.test_retired_member",
    "test_queries.Queries.test_incomplete_absence",
    "test_adoption.Adoption.test_one_cent",
    "test_development.Development.test_blocker",
    "test_adoption.Adoption.test_validator_version",
    "test_revalidation.Revalidation.test_unknown",
    "test_receipts.Receipts.test_claim_receipt",
    "test_receipts.Receipts.test_equal_witness",
    "test_controlled.Controlled.test_obsolete",
    "test_controlled.Controlled.test_workspace_addition",
    "test_controlled.Controlled.test_unnecessary",
    "test_controlled.Controlled.test_candidate_edit",
    "test_controlled.Controlled.test_staged_writes",
)

# Collect real unittest outcomes separately from arbitrary output printed by tests.
DRIVER = """
import json, sys, unittest
sys.path.insert(0, ".")
loader = unittest.TestLoader()
if sys.argv[2:]:
    sys.path.insert(0, "tests/python")
    suite = loader.loadTestsFromNames(sys.argv[2:])
else:
    suite = loader.discover("tests/python")
result = unittest.TextTestRunner(verbosity=2).run(suite)
def ids(pairs):
    return [t.id() for t, _ in pairs]
with open(sys.argv[1], "w") as stream:
    json.dump(dict(tests=result.testsRun, failures=ids(result.failures), errors=ids(result.errors),
                   skipped=ids(result.skipped), unexpected=[t.id() for t in result.unexpectedSuccesses],
                   expected=ids(result.expectedFailures)), stream)
"""


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def validators(copy, case, timeout):
    start = time.monotonic()
    try:
        run = subprocess.run(
            [
                sys.executable,
                "-B",
                "implementations/python/specmake.py",
                "verify",
                "FR-26",
            ],
            check=False,
            cwd=copy,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"case": case, "status": "timeout"}
    path = copy / "metadata/provenance/validators.json"
    log = run.stdout.decode(errors="replace").replace(str(copy), "<tree>")
    if (
        run.returncode not in (0, 1)
        or not path.exists()
        or not all("running " + key in log.splitlines() for key in ("bindings", "core"))
    ):
        return {"case": case, "status": "runner error", "log": log[-1500:]}
    receipts = json.loads(path.read_bytes())
    states = {k: v.get("result") for k, v in receipts.items()}
    passed = states == {"bindings": "passed", "core": "passed"} and run.returncode == 0
    return {
        "case": case,
        "status": "pass" if passed else "review",
        "seconds": round(time.monotonic() - start, 2),
        "returncode": run.returncode,
        "states": states,
        "witness": receipts.get("core", {}).get("witness"),
        "log": log[-1500:],
    }


def trial(archive, case, timeout, checks):
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        if base.is_relative_to(ROOT):
            raise ValueError("use a temporary directory outside the checkout")
        copy = base / "tree"
        with ZipFile(BytesIO(archive)) as files:
            files.extractall(copy)
        if case != "control":
            module, old, new = FAULTS[case]
            # E6 moved from the semantic adapter to the shared verdict predicate.
            if case == "E6" and (copy / "implementations/python/receipts.py").exists():
                module = "receipts"
                old = "if type(exit_code) is not int:"
                new = "if not isinstance(exit_code, int):"
            file = copy / "implementations/python" / (module + ".py")
            source = file.read_text("utf8")
            if source.count(old) != 1:
                return {"case": case, "status": "invalid", "matches": source.count(old)}
            changed = source.replace(old, new)
            try:
                compile(changed, str(file), "exec")
            except SyntaxError as exc:
                return {"case": case, "status": "invalid", "error": exc.msg}
            file.write_text(changed, encoding="utf8")
        if checks == "validators":
            return validators(copy, case, timeout)
        output = base / "results.json"
        names = FOCUSED if checks == "focused" else ()
        try:
            run = subprocess.run(
                [sys.executable, "-I", "-c", DRIVER, str(output), *names],
                check=False,
                cwd=copy,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return {"case": case, "status": "timeout"}
        if run.returncode or not output.exists():
            return {
                "case": case,
                "status": "runner error",
                "log": run.stdout.decode(errors="replace")[-1500:],
            }
        data = json.loads(output.read_text())
        status = (
            "review"
            if any(v for k, v in data.items() if k != "tests") or not data["tests"]
            else "pass"
        )
        log = run.stdout.decode(errors="replace").replace(str(copy), "<tree>")
        return dict(
            case=case,
            status=status,
            seconds=round(time.monotonic() - start, 2),
            **data,
            details=log.partition("=" * 70)[2] if status == "review" else "",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--checks", choices=["tests", "focused", "validators"], default="tests"
    )
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("cases", nargs="*")
    args = parser.parse_args()
    cases = args.cases or list(FAULTS)
    if set(cases) - FAULTS.keys() or args.jobs < 1 or args.timeout < 1:
        parser.error("choose known case IDs and positive limits")
    tree = (
        git("rev-parse", "--verify", "--end-of-options", args.ref + "^{tree}")
        .decode()
        .strip()
    )
    archive = git("archive", "--format=zip", tree)
    print(
        json.dumps(
            {
                "tree": tree,
                "checks": args.checks,
                "python": sys.version.split()[0],
                "jobs": args.jobs,
                "timeout": args.timeout,
            }
        ),
        flush=True,
    )
    control = trial(archive, "control", args.timeout, args.checks)
    print(json.dumps(control), flush=True)
    if control["status"] != "pass":
        return 2
    incomplete = False
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for record in pool.map(
            lambda case: trial(archive, case, args.timeout, args.checks), cases
        ):
            if record["status"] not in ("pass", "review") or record.get(
                "tests"
            ) != control.get("tests"):
                incomplete = True
            print(json.dumps(record), flush=True)
    return 2 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
