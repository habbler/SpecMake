"""Python unittest adapter for portable per-test execution evidence.

The adapter uses coverage.py when it is installed as the optional development
dependency, and falls back to a deterministic stdlib line/arc tracer so ordinary
reports never import or execute project code.  Branch semantics are documented
in the receipt's tool metadata: an ``if`` has true/false destinations, and a
loop has enter/exit outcomes.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import unittest
from typing import Any, Iterable, Mapping, Sequence

if __package__:
    from . import contracts as t
    from . import execution_coverage as ec
    from . import project, regions
else:
    import contracts as t
    import execution_coverage as ec
    import project
    import regions


ADAPTER_VERSION = "1"
BRANCH_SEMANTICS = (
    "Python AST line/arc semantics: If and IfExp branches have true and false outcomes; "
    "For/AsyncFor/While loops have enter and exit outcomes. An outcome is observed only "
    "when execution reaches the corresponding destination; importing a function definition "
    "records the definition statement, never a function call entry."
)


def _coverage_version() -> str | None:
    try:
        import coverage  # type: ignore[import-not-found]
    except Exception:
        return None
    return str(getattr(coverage, "__version__", "unknown"))


def _line_offsets(raw: bytes) -> list[int]:
    offsets = [0]
    for line in raw.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def _span(path: str, raw: bytes, node: ast.AST) -> dict[str, Any]:
    offsets = _line_offsets(raw)
    start_line = getattr(node, "lineno", 1)
    end_line = getattr(node, "end_lineno", start_line) or start_line
    start_col = getattr(node, "col_offset", 0)
    end_col = getattr(node, "end_col_offset", start_col) or start_col
    start = offsets[start_line - 1] + start_col
    end = offsets[end_line - 1] + end_col
    if start < 0:
        start = 0
    if end < start:
        end = start
    if end > len(raw):
        end = len(raw)
    result = regions.span(path, raw, start, end)
    result["start_line"] = start_line
    result["end_line"] = end_line
    result["start_column"] = len(raw[offsets[start_line - 1]:start].decode("utf8", "replace")) + 1
    result["end_column"] = len(raw[offsets[end_line - 1]:end].decode("utf8", "replace")) + 1
    return result


def _module_name(path: str) -> str:
    return path[:-3].replace("/", ".").removesuffix(".__init__")


def _qualname(stack: list[str], name: str) -> str:
    return ".".join([*stack, name]) if stack else name


def _branch_outcomes(path: str, node: ast.AST, raw: bytes) -> list[dict[str, Any]]:
    span = _span(path, raw, node)
    base = f"py:{path}:{span['start_line']}:{span['start_column']}:branch"
    if isinstance(node, (ast.If, ast.IfExp)):
        labels = ("true", "false")
    else:
        labels = ("enter", "exit")
    return [
        {
            "id": f"{base}:{label}",
            "label": label,
            "span": span,
        }
        for label in labels
    ]


def extract_universe(
    root: Path,
    files: Mapping[str, bytes],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Extract functions, executable statements and branch outcomes from Python ASTs."""
    universe_files: dict[str, Any] = {}
    indexes: dict[str, dict[str, Any]] = {}
    diagnostics: list[str] = []
    for rel, raw in sorted(files.items()):
        module = _module_name(rel)
        entry: dict[str, Any] = {
            "digest": ec.sha256(raw),
            "language": "python",
            "status": "measured",
            "functions": [],
            "statements": [],
            "branches": [],
            "excluded": [],
        }
        index: dict[str, Any] = {
            "module": module,
            "line_statements": {},
            "line_functions": {},
            "functions": {},
            "branches": {},
        }
        try:
            tree = ast.parse(raw.decode("utf-8-sig"), filename=rel)
        except (SyntaxError, UnicodeError, ValueError, RecursionError) as exc:
            entry["status"] = "partial"
            diagnostics.append(f"{rel}: incomplete parse: {exc}")
            universe_files[rel] = entry
            indexes[rel] = index
            continue

        class Visitor(ast.NodeVisitor):
            def __init__(self) -> None:
                self.stack: list[str] = []
                self.function_owner: list[str] = []

            def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
                qualname = _qualname(self.stack, node.name)
                subject = f"{module}.{qualname}"
                span = _span(rel, raw, node)
                declaration_span = span
                # Body span excludes decorators and signature for entry checks.
                body_start = node.body[0].lineno if node.body else node.lineno
                body_end = node.body[-1].end_lineno if node.body and node.body[-1].end_lineno else body_start
                entry["functions"].append({
                    "id": subject,
                    "subject": subject,
                    "name": node.name,
                    "qualname": qualname,
                    "span": span,
                    "declaration": declaration_span,
                    "body": {"path": rel, "start_line": body_start, "end_line": body_end},
                })
                index["functions"][subject] = {
                    "subject": subject,
                    "qualname": qualname,
                    "path": rel,
                    "start_line": span["start_line"],
                    "end_line": span["end_line"],
                    "body_start": body_start,
                    "body_end": body_end,
                    "name": node.name,
                }
                index["line_functions"].setdefault(span["start_line"], []).append(subject)
                self.stack.append(node.name)
                self.function_owner.append(subject)
                for child in node.body:
                    self.visit(child)
                self.function_owner.pop()
                self.stack.pop()

            def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
                # Decorators/defaults execute in the enclosing scope.
                for decorator in node.decorator_list:
                    self.visit(decorator)
                for default in node.args.defaults + node.args.kw_defaults:
                    if default is not None:
                        self.visit(default)
                self.function(node)

            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                self._visit_function(node)

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                self._visit_function(node)

            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                self.stack.append(node.name)
                for base in node.bases:
                    self.visit(base)
                for child in node.body:
                    self.visit(child)
                self.stack.pop()

            def visit(self, node: ast.AST) -> Any:
                if isinstance(node, ast.stmt) and not isinstance(
                    node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    span = _span(rel, raw, node)
                    subject = f"py:{rel}:{span['start_line']}:{span['start_column']}"
                    entry["statements"].append({
                        "id": subject,
                        "subject": subject,
                        "span": span,
                        "syntax": type(node).__name__,
                    })
                    index["line_statements"].setdefault(span["start_line"], []).append(subject)
                if isinstance(node, (ast.If, ast.IfExp, ast.For, ast.AsyncFor, ast.While)):
                    branch_span = _span(rel, raw, node)
                    branch_id = f"py:{rel}:{branch_span['start_line']}:{branch_span['start_column']}:branch"
                    outcomes = _branch_outcomes(rel, node, raw)
                    kind = type(node).__name__
                    branch: dict[str, Any] = {
                        "id": branch_id,
                        "subject": branch_id,
                        "kind": kind,
                        "span": branch_span,
                        "outcomes": outcomes,
                    }
                    if isinstance(node, (ast.If, ast.IfExp)):
                        branch["condition"] = _span(rel, raw, node.test)
                        branch["true_lines"] = _node_lines(node.body if isinstance(node, ast.If) else [node.body])
                        branch["false_lines"] = _node_lines(node.orelse if isinstance(node, ast.If) else [node.orelse])
                    else:
                        branch["true_lines"] = _node_lines(node.body)
                        branch["false_lines"] = []
                    entry["branches"].append(branch)
                    index["branches"][branch_id] = {
                        "path": rel,
                        "start_line": branch_span["start_line"],
                        "end_line": branch_span["end_line"],
                        "kind": kind,
                        "outcomes": outcomes,
                        "true_lines": branch["true_lines"],
                        "false_lines": branch["false_lines"],
                        "function": self.function_owner[-1] if self.function_owner else None,
                    }
                return super().visit(node)

        Visitor().visit(tree)
        universe_files[rel] = entry
        indexes[rel] = index
    return {"files": universe_files, "diagnostics": diagnostics}, indexes


def _node_lines(nodes: Iterable[ast.AST]) -> list[int]:
    result: set[int] = set()
    for node in nodes:
        start = getattr(node, "lineno", None)
        end = getattr(node, "end_lineno", start)
        if isinstance(start, int) and isinstance(end, int):
            result.update(range(start, end + 1))
    return sorted(result)


def _source_files(root: Path, patterns: Sequence[str] | None) -> tuple[dict[str, bytes], list[str], list[str]]:
    default = ["**/*.py"]
    ignore_parts = {".git", ".build", "__pycache__", ".venv", "venv", "node_modules", "build", "dist"}
    patterns = list(patterns or default)
    files: dict[str, bytes] = {}
    excluded: list[str] = []
    diagnostics: list[str] = []
    for pattern in patterns:
        project.local(root, pattern)
        for path in sorted(root.glob(pattern)):
            if not path.is_file() or path.suffix != ".py" or path.is_symlink():
                continue
            rel = path.relative_to(root).as_posix()
            parts = set(Path(rel).parts)
            if parts & ignore_parts:
                continue
            if patterns == default:
                if rel.startswith("tests/") or "/tests/" in rel or Path(rel).name.startswith("test_"):
                    excluded.append(rel)
                    continue
            if rel in files:
                continue
            try:
                files[rel] = project.local(root, rel).read_bytes()
            except (OSError, ValueError) as exc:
                diagnostics.append(f"{rel}: {exc}")
    return files, sorted(set(excluded)), diagnostics


def _load_config(root: Path) -> dict[str, Any]:
    try:
        cfg, _ = project.config(root)
    except (OSError, ValueError, KeyError):
        return {}
    section = cfg.get("coverage")
    return section if isinstance(section, dict) else {}


def _test_location(test: unittest.TestCase) -> dict[str, Any] | None:
    module = sys.modules.get(test.__class__.__module__)
    filename = getattr(module, "__file__", None)
    method = getattr(test, getattr(test, "_testMethodName", ""), None)
    if not isinstance(filename, str) or method is None:
        return None
    try:
        import inspect
        lines, line = inspect.getsourcelines(method)
    except (OSError, TypeError):
        return None
    return {"path": Path(filename).resolve(), "line": line, "name": getattr(test, "_testMethodName", test.id())}


def _rel_location(root: Path, location: dict[str, Any] | None) -> dict[str, Any] | None:
    if not location:
        return None
    path = Path(location["path"])
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = path.name
    return {"path": rel, "line": location["line"], "name": location.get("name")}


class _TrackingResult(unittest.TestResult):
    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        self.current: str | None = None
        self.current_test: unittest.TestCase | None = None
        self.status: dict[str, str] = {}
        self.locations: dict[str, dict[str, Any] | None] = {}

    def startTest(self, test: unittest.TestCase) -> None:
        super().startTest(test)
        self.current = test.id()
        self.current_test = test
        self.status.setdefault(self.current, "passed")
        self.locations[self.current] = _rel_location(self.root, _test_location(test))

    def stopTest(self, test: unittest.TestCase) -> None:
        if self.current is not None and self.current not in self.status:
            self.status[self.current] = "passed"
        self.current = None
        self.current_test = None
        super().stopTest(test)

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        if self.current is not None:
            self.status[self.current] = "passed"

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        super().addFailure(test, err)
        if self.current is not None:
            self.status[self.current] = "failed"

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        super().addError(test, err)
        if self.current is not None:
            self.status[self.current] = "error"

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        if self.current is not None:
            self.status[self.current] = "skipped"

    def addExpectedFailure(self, test: unittest.TestCase, err: Any) -> None:
        super().addExpectedFailure(test, err)
        if self.current is not None:
            self.status[self.current] = "expected-failure"

    def addUnexpectedSuccess(self, test: unittest.TestCase) -> None:
        super().addUnexpectedSuccess(test)
        if self.current is not None:
            self.status[self.current] = "unexpected-success"


def _flatten(suite: unittest.TestSuite) -> list[unittest.TestCase]:
    result: list[unittest.TestCase] = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            result.extend(_flatten(item))
        elif isinstance(item, unittest.TestCase):
            result.append(item)
    return result


def _discover_tests(root: Path, test_dir: Path | None, pattern: str | None) -> tuple[list[unittest.TestCase], str]:
    if test_dir is None:
        candidate = root / "tests/python"
        if not candidate.is_dir():
            candidate = root / "tests"
        test_dir = candidate if candidate.is_dir() else root
    test_dir = project.local(root, test_dir.relative_to(root).as_posix()) if test_dir.is_absolute() else project.local(root, test_dir.as_posix())
    pattern = pattern or "test*.py"
    top = root if (test_dir / "__init__.py").is_file() else test_dir
    loader = unittest.defaultTestLoader
    suite = loader.discover(str(test_dir), pattern=pattern, top_level_dir=str(top))
    return _flatten(suite), test_dir.as_posix()


def _branch_taken(
    branch: Mapping[str, Any],
    executed_lines: set[int],
    arcs: set[tuple[int, int]],
    condition_line: int | None,
) -> list[str]:
    outcomes = branch.get("outcomes", [])
    if not isinstance(outcomes, list) or len(outcomes) < 2:
        return []
    labels = [str(o.get("label")) for o in outcomes if isinstance(o, dict)]
    ids = [str(o.get("id")) for o in outcomes if isinstance(o, dict)]
    if not labels or not ids:
        return []
    kind = branch.get("kind")
    true_lines = set(branch.get("true_lines", [])) if isinstance(branch.get("true_lines"), list) else set()
    false_lines = set(branch.get("false_lines", [])) if isinstance(branch.get("false_lines"), list) else set()
    start_line = branch.get("start_line")
    end_line = branch.get("end_line", start_line)
    if not isinstance(start_line, int):
        start_line = condition_line if isinstance(condition_line, int) else 0
    if not isinstance(end_line, int):
        end_line = start_line
    true_hit = bool(executed_lines & true_lines)
    false_hit = bool(executed_lines & false_lines)
    if kind in ("If", "IfExp"):
        if true_hit:
            return [ids[0]]
        # The condition itself executed and the true destination did not: the
        # false destination was taken.  For if/else, an else line is direct proof.
        if false_hit:
            return [ids[1]]
        if executed_lines & set(range(start_line, end_line + 1)):
            return [ids[1]]
        return []
    if kind in ("For", "AsyncFor", "While"):
        if true_hit:
            return [ids[0]]
        if false_hit or (executed_lines & set(range(start_line, end_line + 1))):
            return [ids[1]]
        return []
    if true_hit:
        return [ids[0]]
    if false_hit:
        return [ids[1]]
    return []


def _observation_for_lines(
    indexes: Mapping[str, Mapping[str, Any]],
    lines_by_file: Mapping[str, set[int]],
    arcs_by_file: Mapping[str, set[tuple[int, int]]],
    functions: set[str] | None = None,
) -> dict[str, list[str]]:
    observation: dict[str, list[str]] = {"functions": [], "statements": [], "branches": []}
    observed_functions = set(functions or ())
    statements: set[str] = set()
    branches: set[str] = set()
    for path, lines in lines_by_file.items():
        index = indexes.get(path)
        if not index:
            continue
        for line in lines:
            for statement in index.get("line_statements", {}).get(line, []):
                statements.add(statement)
            for function in index.get("line_functions", {}).get(line, []):
                info = index.get("functions", {}).get(function)
                if info and info.get("body_start", line) <= line <= info.get("body_end", line):
                    observed_functions.add(function)
        for branch_id, branch in index.get("branches", {}).items():
            taken = _branch_taken(branch, lines, arcs_by_file.get(path, set()), branch.get("start_line"))
            branches.update(taken)
    observation["functions"] = sorted(observed_functions)
    observation["statements"] = sorted(statements)
    observation["branches"] = sorted(branches)
    return observation


def _merge(target: dict[str, list[str]], source: Mapping[str, Any]) -> None:
    for kind in ("functions", "statements", "branches"):
        values = source.get(kind, [])
        if isinstance(values, list):
            merged = set(target[kind])
            merged.update(str(v) for v in values)
            target[kind] = sorted(merged)


def collect(
    root: Path,
    *,
    test_names: Sequence[str] | None = None,
    source_patterns: Sequence[str] | None = None,
    pattern: str | None = None,
    test_dir: str | Path | None = None,
    output: str | Path | None = None,
    backend: str = "auto",
) -> dict[str, Any]:
    """Run unittest with per-test tracing and return a portable receipt."""
    root = root.resolve()
    config = _load_config(root)
    cfg_sources = config.get("source")
    if source_patterns is None and isinstance(cfg_sources, list):
        source_patterns = [str(s) for s in cfg_sources if isinstance(s, str)]
    files, excluded_files, source_diagnostics = _source_files(root, source_patterns)
    universe, indexes = extract_universe(root, files)
    diagnostics = list(universe.pop("diagnostics", [])) + source_diagnostics
    universe_status = "complete"
    if not files:
        universe_status = "unavailable"
    elif diagnostics or any(
        isinstance(entry, dict) and entry.get("status") != "measured"
        for entry in universe.get("files", {}).values()
    ):
        universe_status = "partial"
    universe["status"] = universe_status
    universe["excluded"] = excluded_files
    universe["unavailable"] = diagnostics
    # coverage.py is an optional development dependency.  Its availability and
    # version are recorded in provenance; the stdlib tracer keeps the adapter
    # deterministic when the package is absent.
    coverage_version = _coverage_version()
    backend_name = "coverage.py" if backend == "coverage" and coverage_version else "specmake-trace"
    if backend == "coverage" and not coverage_version:
        raise ValueError("coverage.py backend requested but the optional dependency is not installed")
    if backend == "trace":
        backend_name = "specmake-trace"
    cov: Any = None
    if backend_name == "coverage.py":
        import coverage
        cov = coverage.Coverage(branch=True, data_file=None, config_file=False)

    start = time.monotonic()
    # Ensure imports resolve against the project root.
    old_path = list(sys.path)
    before_modules = set(sys.modules)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    actual_test_dir: Path | None = None
    if test_dir is not None:
        actual_test_dir = Path(test_dir) if Path(test_dir).is_absolute() else root / Path(test_dir)
    # Run discovery/imports under the tracer as unattributed activity.
    current_test: list[str | None] = [None]
    active_phase: dict[int, str] = {}
    lines_by_bucket: dict[str, dict[str, set[int]]] = {}
    arcs_by_bucket: dict[str, dict[str, set[tuple[int, int]]]] = {}
    functions_by_bucket: dict[str, set[str]] = {}
    last_line: dict[int, int] = {}
    frames: dict[int, dict[str, Any]] = {}
    source_real = {os.path.realpath(str(root / rel)): rel for rel in files}
    adapter_file = os.path.realpath(__file__)

    def bucket_for(frame: Any, phase: str) -> str:
        if phase in ("setup", "teardown"):
            return "shared:" + phase
        current = current_test[0]
        if current is not None and phase == "test":
            return "test:" + current
        if current is not None:
            return "test:" + current
        return "unattributed"

    def record_line(frame: Any, lineno: int) -> None:
        rel = source_real.get(os.path.realpath(frame.f_code.co_filename))
        if rel is None:
            return
        info = frames.get(id(frame))
        if info is None:
            return
        phase = str(info.get("phase", "unattributed"))
        bucket = bucket_for(frame, phase)
        lines_by_bucket.setdefault(bucket, {}).setdefault(rel, set()).add(lineno)
        previous = last_line.get(id(frame))
        if previous is not None:
            arcs_by_bucket.setdefault(bucket, {}).setdefault(rel, set()).add((previous, lineno))
        last_line[id(frame)] = lineno
        function = info.get("function")
        if isinstance(function, str):
            functions_by_bucket.setdefault(bucket, set()).add(function)

    def tracer(frame: Any, event: str, arg: Any) -> Any:
        filename = frame.f_code.co_filename
        if filename == adapter_file or os.path.realpath(filename) not in source_real:
            return None
        if event == "call":
            name = frame.f_code.co_name
            parent_phase = active_phase.get(id(frame.f_back), "unattributed") if frame.f_back else "unattributed"
            caller = frame.f_back
            caller_phase: str | None = None
            for _ in range(6):
                if caller is None:
                    break
                caller_name = caller.f_code.co_name
                if caller_name in ("setUp", "setUpClass", "setUpModule"):
                    caller_phase = "setup"
                    break
                if caller_name in ("tearDown", "tearDownClass", "tearDownModule"):
                    caller_phase = "teardown"
                    break
                caller = caller.f_back
            if name in ("setUp", "setUpClass", "setUpModule") or caller_phase == "setup":
                phase = "setup"
            elif name in ("tearDown", "tearDownClass", "tearDownModule") or caller_phase == "teardown":
                phase = "teardown"
            elif current_test[0] is not None:
                phase = "test"
            else:
                phase = parent_phase if parent_phase in ("setup", "teardown") else "unattributed"
            active_phase[id(frame)] = phase
            rel = source_real.get(os.path.realpath(filename))
            function = None
            if rel is not None:
                for candidate in indexes.get(rel, {}).get("line_functions", {}).get(frame.f_code.co_firstlineno, []):
                    info = indexes[rel]["functions"].get(candidate)
                    if info and info.get("name") == name:
                        function = candidate
                        break
            frames[id(frame)] = {"phase": phase, "function": function}
            if function is not None:
                bucket = bucket_for(frame, phase)
                functions_by_bucket.setdefault(bucket, set()).add(function)
            return tracer
        if event == "line":
            record_line(frame, frame.f_lineno)
            return tracer
        if event == "return":
            info = frames.pop(id(frame), None)
            if info is not None and info.get("phase") in ("setup", "teardown"):
                # Keep the parent phase for the remainder of the test.
                pass
            last_line.pop(id(frame), None)
            active_phase.pop(id(frame), None)
            return tracer
        if event == "exception":
            return tracer
        return tracer

    result: _TrackingResult | None = None
    selected_ids: list[str] = []
    run_complete = True
    runner_error: str | None = None
    suite_dir = root
    try:
        sys.settrace(tracer)
        if test_dir is not None:
            suite_dir = Path(test_dir) if Path(test_dir).is_absolute() else root / Path(test_dir)
        else:
            candidate = root / "tests/python"
            if not candidate.is_dir():
                candidate = root / "tests"
            suite_dir = candidate if candidate.is_dir() else root
        suite_dir = project.local(root, suite_dir.relative_to(root).as_posix()) if suite_dir.is_absolute() else project.local(root, suite_dir.as_posix())
        pattern = pattern or (str(config.get("pattern")) if isinstance(config.get("pattern"), str) else "test*.py")
        top = root if (suite_dir / "__init__.py").is_file() else suite_dir
        # Discovery itself may import test modules; trace it as unattributed.
        discovered = _flatten(unittest.defaultTestLoader.discover(str(suite_dir), pattern=pattern, top_level_dir=str(top)))
        all_ids = [test.id() for test in discovered]
        if test_names:
            wanted = set(test_names)
            selected = [test for test in discovered if test.id() in wanted]
            missing = sorted(wanted - {test.id() for test in selected})
            if missing:
                # Also allow module/class prefixes and dotted names.
                selected = [test for test in discovered
                            if any(test.id() == name or test.id().startswith(name + ".") for name in wanted)]
                still_missing = sorted(name for name in wanted
                                       if not any(test.id() == name or test.id().startswith(name + ".") for test in selected))
                if still_missing:
                    raise ValueError(f"unknown test selection {still_missing}")
            suite = unittest.TestSuite(selected)
        else:
            selected = discovered
            suite = unittest.TestSuite(discovered)
        selected_ids = [test.id() for test in selected]
        result = _TrackingResult(root)

        # Hook startTest/stopTest to switch the current test ID in the tracer.
        original_start = result.startTest
        original_stop = result.stopTest

        def start_test(test: unittest.TestCase) -> None:
            original_start(test)
            current_test[0] = test.id()
            if cov is not None:
                cov.erase()
                cov.start()

        def stop_test(test: unittest.TestCase) -> None:
            if cov is not None and current_test[0] is not None:
                cov.stop()
                data = cov.get_data()
                bucket = "test:" + current_test[0]
                for rel in files:
                    absolute = os.path.realpath(str(root / rel))
                    try:
                        measured_lines = set(data.lines(absolute) or [])
                        measured_arcs = set(data.arcs(absolute) or [])
                    except Exception:
                        measured_lines, measured_arcs = set(), set()
                    if measured_lines:
                        lines_by_bucket.setdefault(bucket, {})[rel] = measured_lines
                    if measured_arcs:
                        arcs_by_bucket.setdefault(bucket, {})[rel] = measured_arcs
                cov.erase()
                # Restore our phase tracer for fixtures between tests.
                sys.settrace(tracer)
            original_stop(test)
            current_test[0] = None

        result.startTest = start_test  # type: ignore[method-assign]
        result.stopTest = stop_test  # type: ignore[method-assign]
        suite.run(result)
    except Exception as exc:
        run_complete = False
        runner_error = f"runner error: {exc}"
    finally:
        sys.settrace(None)
        sys.path[:] = old_path
        for name in list(set(sys.modules) - before_modules):
            module = sys.modules.get(name)
            filename = getattr(module, "__file__", None)
            if isinstance(filename, str):
                try:
                    Path(filename).resolve().relative_to(root)
                except ValueError:
                    continue
                sys.modules.pop(name, None)

    # Assemble per-test observations from traced line/arc data.
    tests_observation: dict[str, Any] = {}
    if result is not None:
        for test_id in sorted(selected_ids):
            key = "test:" + test_id
            lines = lines_by_bucket.get(key, {})
            arcs = arcs_by_bucket.get(key, {})
            functions = functions_by_bucket.get(key, set())
            obs = _observation_for_lines(indexes, lines, arcs, functions)
            entry: dict[str, Any] = dict(obs)
            entry["status"] = result.status.get(test_id, "passed")
            location = result.locations.get(test_id)
            if location:
                entry["location"] = location
            tests_observation[test_id] = entry
    shared_observation: dict[str, Any] = {}
    for phase in ("setup", "teardown"):
        key = "shared:" + phase
        shared_observation[phase] = _observation_for_lines(
            indexes, lines_by_bucket.get(key, {}), arcs_by_bucket.get(key, {}),
            functions_by_bucket.get(key, set()),
        )
    shared_observation["other"] = {"functions": [], "statements": [], "branches": []}
    unattributed = _observation_for_lines(
        indexes, lines_by_bucket.get("unattributed", {}), arcs_by_bucket.get("unattributed", {}),
        functions_by_bucket.get("unattributed", set()),
    )
    combined: dict[str, list[str]] = {"functions": [], "statements": [], "branches": []}
    for entry in tests_observation.values():
        _merge(combined, entry)
    total = {kind: list(combined[kind]) for kind in combined}
    for phase in shared_observation.values():
        _merge(total, phase)
    _merge(total, unattributed)

    source_files = {rel: ec.sha256(raw) for rel, raw in sorted(files.items())}
    revision = ec._git_revision(root) or "worktree"
    scope = "focused" if test_names else "full-suite"
    unmeasured: list[str] = []
    if backend_name != "coverage.py":
        unmeasured.append("subprocesses and dynamically loaded code outside the traced interpreter are not measured")
    if universe_status != "complete":
        unmeasured.extend(diagnostics or [f"measured universe is {universe_status}"])
    if excluded_files:
        unmeasured.append(f"excluded source files: {', '.join(excluded_files)}")
    if not files:
        unmeasured.append("no Python source files matched the configured coverage source patterns")
    if runner_error:
        unmeasured.append(runner_error)
    if any(entry.get("status") in ("failed", "error") for entry in tests_observation.values()):
        # Test failures do not make the run incomplete, but retain them as evidence.
        pass
    receipt: dict[str, Any] = {
        "format": ec.FORMAT,
        "version": ec.VERSION,
        "target": str(config.get("target", "python")),
        "subject": _project_name(root),
        "source": {
            "revision": revision,
            "digest": ec.source_digest(source_files),
            "files": source_files,
        },
        "tool": {
            "name": backend_name,
            "version": coverage_version if backend_name == "coverage.py" else "1",
            "adapter": "python",
            "adapter_version": ADAPTER_VERSION,
            "configuration": {
                "source": list(source_patterns or ["**/*.py"]),
                "pattern": pattern,
                "test_dir": suite_dir.relative_to(root).as_posix() if suite_dir.is_relative_to(root) else str(suite_dir),
                "backend": backend_name,
                "coverage_py_available": coverage_version is not None,
            },
            "branch_semantics": BRANCH_SEMANTICS,
        },
        "environment": {
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "platform": platform.platform(),
            "executable": sys.executable,
        },
        "run": {
            "id": "run-" + ec.sha256(
                f"{revision}:{scope}:{','.join(sorted(tests_observation))}:{int(time.time())}"
            )[:16],
            "scope": scope,
            "complete": run_complete,
            "tests": sorted(tests_observation),
            "unmeasured": unmeasured,
            "subprocesses": {
                "supported": backend_name == "coverage.py",
                "measured": False,
                "disclosure": "unmeasured subprocess execution is disclosed in run.unmeasured",
            },
            "seconds": round(time.monotonic() - start, 3),
        },
        "universe": universe,
        "observations": {
            "tests": tests_observation,
            "shared": shared_observation,
            "unattributed": unattributed,
            "combined": combined,
            "total": total,
        },
    }
    return receipt


def _project_name(root: Path) -> str:
    try:
        cfg, _ = project.config(root)
        name = cfg.get("project", {}).get("name")
        if isinstance(name, str) and name.strip():
            return name
    except (OSError, ValueError, KeyError):
        pass
    return root.name
