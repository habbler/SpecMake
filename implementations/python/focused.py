"""FR-31. Select statically. Run trusted tests in a child without recording certification."""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import function_coverage, project, relevance, test_timings
else:
    import contracts as t
    import function_coverage
    import project
    import relevance
    import test_timings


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


def configured_command(
    root: Path, graph: t.Record, names: list[str]
) -> tuple[list[str], int] | None:
    cfg, _ = project.config(root)
    if "test" not in cfg:
        return None
    spec = cfg["test"]
    if not isinstance(spec, dict) or not set(spec) <= {"command", "target", "timeout"}:
        raise ValueError("invalid [test] configuration")
    command = spec.get("command")
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(item, str) and item for item in command)
    ):
        raise ValueError("invalid [test] configuration")
    if "target" in spec and (not isinstance(spec["target"], str) or not spec["target"].strip()):
        raise ValueError("invalid [test] configuration")
    timeout = spec.get("timeout", 300)
    if type(timeout) is not int or timeout < 1:
        raise ValueError("invalid [test] configuration")
    inv = function_coverage.test_inventory(root, graph, all_artifacts=True)
    if not inv:
        return [], timeout
    paths = sorted({inv[n]["path"] for n in names if n in inv})
    expanded: list[str] = []
    for token in command:
        if token == "{python}":
            expanded.append(sys.executable)
        elif token == "{tests}":
            expanded.extend(names)
        elif token == "{paths}":
            expanded.extend(paths)
        else:
            expanded.append(token)
    return expanded, timeout


def run(root: Path, index: t.Index, args: t.Namespace) -> int:
    graph, texts = relevance.snapshot(root, index)
    plan = selection(root, graph, texts, args)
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
    custom = configured_command(root, graph, names)
    print("Diagnostic run only. No suite receipt will be written.", flush=True)
    if custom is not None:
        cmd, timeout = custom
        unavailable = "configured test command does not expose per-test timings"
        if not cmd:
            print("no tests discovered", file=sys.stderr)
            test_timings.report_timings(
                root, [], scope="focused", runner="command",
                unavailable_reason=unavailable, stream=sys.stderr,
            )
            return 1
        try:
            code = subprocess.run(cmd, cwd=root, timeout=timeout, check=False).returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(str(exc), file=sys.stderr)
            code = 1
        test_timings.report_timings(
            root, [], scope="focused", runner="command",
            unavailable_reason=unavailable, stream=sys.stderr,
        )
        return code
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
    result = unittest.TextTestRunner(
        resultclass=test_timings.TimedTextTestResult, verbosity=2
    ).run(suite)
    assert isinstance(result, test_timings.TimedTextTestResult)
    test_timings.report_timings(
        Path.cwd(), result.timings, scope="focused", stream=result.stream
    )
    return int(not result.wasSuccessful() or result.testsRun == len(result.skipped))


if __name__ == "__main__":
    sys.exit(execute(sys.argv[1:]))
