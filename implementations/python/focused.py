"""FR-31. Select statically. Run trusted tests in a child without recording certification."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import function_coverage, relevance
else:
    import contracts as t
    import function_coverage
    import relevance


def selection(root: Path, graph: t.Record, texts: t.Strings, args: t.Namespace) -> t.Record:
    if bool(args.subjects) == bool(args.change):
        raise ValueError("supply either artifact IDs or --change SCOPE")
    subjects = set(args.subjects)
    missing = subjects - graph["nodes"].keys()
    if missing:
        raise ValueError(f"unknown subjects {sorted(missing)}")
    if args.change:
        return select_brief(root, graph, relevance.brief(root, args.change, graph, texts))
    return match_tests(root, graph, subjects, subjects.copy(), scoped=False)


def select_brief(root: Path, graph: t.Record, brief: t.Record) -> t.Record:
    subjects = set(brief["entries"])
    required = {key for key in subjects.union(brief["unclassified"])
                if graph["nodes"][key]["kind"] in ("Requirement", "Predicate", "Invariant",
                                                   "Constraint", "Specification")}
    return match_tests(root, graph, subjects | required, required, scoped=True)


def match_tests(root: Path, graph: t.Record, subjects: set[str], required: set[str],
                *, scoped: bool) -> t.Record:
    inventory = function_coverage.test_inventory(root, graph, all_artifacts=True)
    matches = {}
    unlinked = []
    for name, test in sorted(inventory.items()):
        targets = set(test["requirements"])
        if not targets:
            unlinked.append(name)
        if targets & subjects:
            matches[name] = sorted(targets & subjects)
            required.difference_update(targets)
    reasons = []
    if required:
        reasons.append(f"no accepted test for {sorted(required)}")
    if graph["gaps"] or graph["diagnostics"]:
        reasons.append("incomplete graph")
    if not matches:
        reasons.append("no linked matches")
    if scoped and unlinked:
        reasons.append("unlinked tests may cover this change")
    return dict(matches=matches, unlinked=unlinked, reasons=reasons)


def execution_names(selection: t.Record) -> list[str]:
    """The existing runner uses an empty list for full discovery."""
    return [] if selection["reasons"] else list(selection["matches"])


def run(root: Path, index: t.Index, args: t.Namespace) -> int:
    plan = selection(root, *relevance.snapshot(root, index), args)
    if plan["unlinked"]:
        print("Unlinked tests:", ", ".join(plan["unlinked"]))
    for name, keys in plan["matches"].items():
        print(f"{name} <- {', '.join(keys)}")
    names = execution_names(plan)
    if plan["reasons"]:
        print("Using full discovery:", "; ".join(plan["reasons"]))
    else:
        print(f"Selected {len(names)} linked tests")
    if args.list:
        return 0
    print("Diagnostic run only. No suite receipt will be written.", flush=True)
    return subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), *names],
                          cwd=root).returncode


def execute(names: list[str]) -> int:
    folder = Path.cwd() / "tests/python"
    if not folder.is_dir():
        sys.exit("no tests found in tests/python")
    sys.path[:0] = [str(folder), str(Path.cwd())]
    loader = unittest.TestLoader()
    suite = loader.loadTestsFromNames(names) if names else loader.discover(str(folder))
    if suite.countTestCases() == 0:
        sys.exit("no tests discovered")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful() or result.testsRun == len(result.skipped))


if __name__ == "__main__":
    sys.exit(execute(sys.argv[1:]))
