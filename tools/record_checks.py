"""Run this repository's tests explicitly and record their observed inputs."""
import argparse
import json
from pathlib import Path
import sys
from typing import Sequence
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from implementations.python import development, early_feedback, specmake, test_timings

Checks = early_feedback.FeedbackResult


def fingerprint():
    config = json.loads((ROOT / "metadata/development.json").read_text("utf8"))
    return development.inputs(ROOT, config, specmake.index(ROOT))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--ordered", action="store_true",
                        help="use bounded serial fixture-group ordering for complete verification")
    parser.add_argument("--plan", action="store_true",
                        help="preview deterministic ordered plan without executing tests")
    parser.add_argument("--failfast", action="store_true",
                        help="stop diagnostic execution after the first failure or error")
    parser.add_argument("--change", metavar="SCOPE", help="FR-31 project-relative change scope")
    parser.add_argument("subjects", nargs="*", metavar="ID", help="FR-31 artifact subjects")
    args = parser.parse_args(argv)
    if (args.plan or args.failfast) and not args.ordered:
        parser.error("--plan and --failfast require --ordered")
    if args.plan and args.failfast:
        parser.error("--plan and --failfast are mutually exclusive")
    if (args.change or args.subjects) and not args.ordered:
        parser.error("FR-31 selection requires --ordered")
    if args.change and args.subjects:
        parser.error("supply either artifact IDs or --change SCOPE")
    before = fingerprint()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests/python"))
    plan = early_feedback.build_plan(
        ROOT, suite, ROOT / "tests/python", args, ordered=args.ordered
    )
    if args.plan:
        early_feedback.write_diagnostic(
            ROOT, early_feedback.diagnostic_record(plan, "plan", None)
        )
        return 0
    verbosity = 2 if args.verbose else 1
    if args.failfast:
        run_suite = early_feedback.suite_for_plan(suite, plan)
        checks = unittest.TextTestRunner(
            resultclass=early_feedback.FeedbackResult,
            verbosity=verbosity,
            failfast=True,
        ).run(run_suite)
        early_feedback.write_diagnostic(
            ROOT, early_feedback.diagnostic_record(plan, "failfast", checks)
        )
        return int(not checks.wasSuccessful())
    run_suite = early_feedback.suite_for_plan(suite, plan) if args.ordered else suite
    checks = unittest.TextTestRunner(
        resultclass=early_feedback.FeedbackResult, verbosity=verbosity
    ).run(run_suite)
    if not args.ordered:
        test_timings.report_timings(ROOT, checks.timings, scope="full", stream=checks.stream)
    if before != fingerprint():
        sys.exit("Inputs changed during verification. Record discarded.")
    mismatches = early_feedback.validate_complete(plan, checks)
    if mismatches:
        sys.exit(
            "Verification inventory or outcome mismatch: "
            + "; ".join(mismatches)
            + ". Record discarded."
        )
    mode = "ordered" if args.ordered else "reference"
    early_feedback.write_complete(
        ROOT, early_feedback.complete_record(plan, mode, checks)
    )
    result = (
        "passed"
        if checks.wasSuccessful()
        and len(checks.passed) == checks.testsRun
        and sorted(checks.passed) == plan.inventory
        else "incomplete"
    )
    record = dict(inputs=before, result=result, passed=sorted(checks.passed))
    target = ROOT / "metadata/provenance/tests.json"
    target.write_bytes(specmake.encode(record))
    return int(result != "passed")


if __name__ == "__main__":
    sys.exit(main())
