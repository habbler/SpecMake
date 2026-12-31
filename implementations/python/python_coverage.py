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
                    condition_lines: list[int] = []
                    true_start: list[int] = []
                    false_start: list[int] = []
                    same_line = False
                    if isinstance(node, (ast.If, ast.IfExp)):
                        branch["condition"] = _span(rel, raw, node.test)
                        branch["true_lines"] = _node_lines(node.body if isinstance(node, ast.If) else [node.body])
                        branch["false_lines"] = _node_lines(node.orelse if isinstance(node, ast.If) else [node.orelse])
                        condition_lines = sorted(set(_node_lines([node.test]) + [node.lineno]))
                        if isinstance(node, ast.If):
                            true_start = sorted({stmt.lineno for stmt in node.body})
                            false_start = sorted({stmt.lineno for stmt in node.orelse})
                            same_line = any(stmt.lineno == node.lineno for stmt in node.body) or any(
                                stmt.lineno == node.lineno for stmt in node.orelse)
                        else:
                            true_start = _node_lines([node.body])
                            false_start = _node_lines([node.orelse])
                            same_line = node.lineno == (node.end_lineno or node.lineno)
                    else:
                        branch["true_lines"] = _node_lines(node.body)
                        branch["false_lines"] = []
                        if isinstance(node, (ast.For, ast.AsyncFor)):
                            iter_end = getattr(node.iter, "end_lineno", node.iter.lineno) or node.iter.lineno
                            condition_lines = sorted(set(range(node.lineno, iter_end + 1)))
                        else:
                            condition_lines = sorted(set(_node_lines([node.test]) + [node.lineno]))
                        true_start = sorted({stmt.lineno for stmt in node.body})
                        false_start = []
                    branch["condition_lines"] = condition_lines
                    branch["true_start_lines"] = true_start
                    branch["false_start_lines"] = false_start
                    branch["same_line"] = same_line
                    entry["branches"].append(branch)
                    index["branches"][branch_id] = {
                        "path": rel,
                        "start_line": branch_span["start_line"],
                        "end_line": branch_span["end_line"],
                        "kind": kind,
                        "outcomes": outcomes,
                        "true_lines": branch["true_lines"],
                        "false_lines": branch["false_lines"],
                        "condition_lines": condition_lines,
                        "true_start_lines": true_start,
                        "false_start_lines": false_start,
                        "same_line": same_line,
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


def _test_file_digests(root: Path, tests: Iterable[unittest.TestCase]) -> dict[str, str]:
    paths: set[str] = set()
    root_resolved = root.resolve()
    for test in tests:
        module = sys.modules.get(test.__class__.__module__)
        filename = getattr(module, "__file__", None)
        if not isinstance(filename, str):
            continue
        try:
            relative = Path(filename).resolve().relative_to(root_resolved).as_posix()
        except (OSError, ValueError):
            continue
        if project.local(root, relative).is_file():
            paths.add(relative)
    return {rel: ec.sha256(project.local(root, rel).read_bytes()) for rel in sorted(paths)}


class _TrackingResult(unittest.TestResult):
    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        self.current: str | None = None
        self.current_test: unittest.TestCase | None = None
        self.status: dict[str, str] = {}
        self.locations: dict[str, dict[str, Any] | None] = {}
        self.failure_details: dict[str, dict[str, Any]] = {}
        self.subtest_counts: dict[str, int] = {}
        self.selected: set[str] = set()
        self.started: set[str] = set()
        self.completed: set[str] = set()
        self.fixture_errors: list[dict[str, Any]] = []

    def _exception_detail(self, err: Any, kind: str) -> dict[str, Any]:
        import traceback as traceback_module
        values = err if isinstance(err, tuple) else (None, None, None)
        exc_type = values[0] if len(values) > 0 else None
        exc_value = values[1] if len(values) > 1 else None
        tb = values[2] if len(values) > 2 else None
        name = getattr(exc_type, "__name__", str(exc_type) if exc_type is not None else kind)
        message = str(exc_value) if exc_value is not None else ""
        detail: dict[str, Any] = {
            "kind": kind,
            "type": name,
            "message": message,
            "assertion": bool(isinstance(exc_type, type) and issubclass(exc_type, AssertionError)),
        }
        if tb is not None:
            try:
                frames = traceback_module.extract_tb(tb)
                if frames:
                    last = frames[-1]
                    filename = Path(last.filename).resolve()
                    try:
                        relative = filename.relative_to(self.root.resolve()).as_posix()
                    except ValueError:
                        relative = last.filename
                    detail["location"] = {
                        "path": relative,
                        "line": last.lineno,
                        "function": last.name,
                    }
            except Exception:
                pass
        return detail

    def _record_failure(self, test: unittest.TestCase, err: Any, kind: str) -> None:
        if self.current is None:
            return
        if self.current not in self.failure_details:
            self.failure_details[self.current] = self._exception_detail(err, kind)

    def _set_status(self, status: str) -> None:
        if self.current is None:
            return
        existing = self.status.get(self.current)
        rank = {
            "passed": 1, "expected-failure": 1, "skipped": 2,
            "unexpected-success": 3, "failed": 4, "error": 5,
        }
        if existing is None or rank.get(status, 3) >= rank.get(existing, 3):
            self.status[self.current] = status

    def startTest(self, test: unittest.TestCase) -> None:
        super().startTest(test)
        self.current = test.id()
        self.current_test = test
        self.started.add(self.current)
        self.locations[self.current] = _rel_location(self.root, _test_location(test))

    def stopTest(self, test: unittest.TestCase) -> None:
        if self.current is not None:
            self.completed.add(self.current)
            if self.current not in self.status:
                self.status[self.current] = "incomplete"
        self.current = None
        self.current_test = None
        super().stopTest(test)

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        if self.current is not None and self.current not in self.failure_details:
            self._set_status("passed")

    def addFailure(self, test: unittest.TestCase, err: Any) -> None:
        super().addFailure(test, err)
        if self.current is not None:
            self._set_status("failed")
        self._record_failure(test, err, "failure")

    def addError(self, test: unittest.TestCase, err: Any) -> None:
        super().addError(test, err)
        if self.current is not None and isinstance(test, unittest.TestCase):
            self._set_status("error")
            self._record_failure(test, err, "error")
        else:
            detail = self._exception_detail(err, "error")
            identifier = test.id() if hasattr(test, "id") else str(test)
            self.fixture_errors.append(dict(detail, id=str(identifier), kind="fixture-error"))

    def addSubTest(self, test: unittest.TestCase, subtest: Any, err: Any) -> None:
        super().addSubTest(test, subtest, err)
        if self.current is None:
            return
        ordinal = self.subtest_counts.get(self.current, 0) + 1
        self.subtest_counts[self.current] = ordinal
        if err is None:
            return
        detail = self._exception_detail(err, "failure" if isinstance(err, tuple)
                                        and isinstance(err[0], type)
                                        and issubclass(err[0], AssertionError) else "error")
        detail["subtest"] = subtest.id() if hasattr(subtest, "id") else str(subtest)
        detail["subtest_ordinal"] = ordinal
        if self.current not in self.failure_details:
            self.failure_details[self.current] = detail
        self._set_status("failed" if detail["kind"] == "failure" else "error")

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        self._set_status("skipped")

    def addExpectedFailure(self, test: unittest.TestCase, err: Any) -> None:
        super().addExpectedFailure(test, err)
        self._set_status("expected-failure")

    def addUnexpectedSuccess(self, test: unittest.TestCase) -> None:
        super().addUnexpectedSuccess(test)
        self._set_status("unexpected-success")


def _flatten(suite: unittest.TestSuite) -> list[unittest.TestCase]:
    result: list[unittest.TestCase] = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            result.extend(_flatten(item))
        elif isinstance(item, unittest.TestCase):
            result.append(item)
    return result


def _default_test_dir(root: Path, config: Mapping[str, Any]) -> Path:
    configured = config.get("tests")
    if isinstance(configured, str) and configured.strip():
        candidate = Path(configured)
        return candidate if candidate.is_absolute() else root / candidate
    candidate = root / "tests/python"
    if not candidate.is_dir():
        candidate = root / "tests"
    return candidate if candidate.is_dir() else root


def _resolved_test_dir(root: Path, test_dir: str | Path | None, config: Mapping[str, Any]) -> Path:
    if test_dir is None:
        raw = _default_test_dir(root, config)
    else:
        raw = Path(test_dir) if Path(test_dir).is_absolute() else root / Path(test_dir)
    resolved = raw.resolve()
    try:
        relative = resolved.relative_to(root.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError(f"test directory outside project root: {test_dir}") from exc
    return project.local(root, relative)


def _configured_discovery(root: Path, config: Mapping[str, Any]) -> dict[str, str]:
    test_dir = _resolved_test_dir(root, None, config)
    pattern = str(config.get("pattern")) if isinstance(config.get("pattern"), str) else "test*.py"
    return {"tests_dir": test_dir.relative_to(root).as_posix(), "pattern": pattern}


def _clear_project_modules(root: Path) -> None:
    """Remove project test/source modules so each isolated execution is fresh."""
    tool_dir = Path(__file__).resolve().parent
    try:
        root_resolved = root.resolve()
    except OSError:
        return
    for name, module in list(sys.modules.items()):
        filename = getattr(module, "__file__", None)
        if not isinstance(filename, str):
            continue
        try:
            path = Path(filename).resolve()
            path.relative_to(root_resolved)
        except (OSError, ValueError):
            continue
        try:
            path.relative_to(tool_dir)
            continue
        except ValueError:
            pass
        sys.modules.pop(name, None)
    for name, module in list(sys.modules.items()):
        if getattr(module, "__file__", None) is None and (
            name in ("tests", "implementations", "tools")
            or name.startswith(("tests.", "implementations.", "tools."))
        ):
            sys.modules.pop(name, None)


def discover(
    root: Path,
    *,
    test_dir: str | Path | None = None,
    pattern: str | None = None,
) -> dict[str, Any]:
    """Discover tests for an explicit execution/planning operation."""
    root = root.resolve()
    config = _load_config(root)
    configured = _configured_discovery(root, config)
    used_dir = _resolved_test_dir(root, test_dir, config)
    used_pattern = pattern or configured["pattern"]
    result: dict[str, Any] = {
        "configured": configured,
        "used": {"tests_dir": used_dir.relative_to(root).as_posix(), "pattern": used_pattern},
        "tests": [],
        "error": None,
    }
    old_path = list(sys.path)
    saved_modules = {
        name: mod for name, mod in sys.modules.items()
        if isinstance(getattr(mod, "__file__", None), str)
    }
    _clear_project_modules(root)
    if used_dir.is_dir():
        for candidate_py in used_dir.rglob("*.py"):
            if candidate_py.stem != "__init__":
                sys.modules.pop(candidate_py.stem, None)
    if not sys.path or sys.path[0] != str(root):
        sys.path.insert(0, str(root))
    try:
        top = root if (used_dir / "__init__.py").is_file() else used_dir
        suite = unittest.TestLoader().discover(
            str(used_dir), pattern=used_pattern, top_level_dir=str(top)
        )
        result["tests"] = sorted(test.id() for test in _flatten(suite))
    except Exception as exc:
        result["error"] = f"discovery unavailable: {exc}"
    finally:
        sys.path[:] = old_path
        _clear_project_modules(root)
        for name, mod in saved_modules.items():
            mod_file = getattr(mod, "__file__", None)
            if isinstance(mod_file, str) and Path(mod_file).is_file():
                sys.modules.setdefault(name, mod)
    return result


def _branch_observation(
    branch: Mapping[str, Any],
    executed_lines: set[int],
    arcs: set[tuple[int, int]],
    exception_lines: set[int],
) -> tuple[list[str], bool]:
    """Return every observed outcome and whether the branch remains unknown."""
    outcomes = branch.get("outcomes", [])
    if not isinstance(outcomes, list) or len(outcomes) < 2:
        return [], False
    ids: dict[str, str] = {}
    for outcome in outcomes:
        if isinstance(outcome, dict) and isinstance(outcome.get("id"), str):
            ids[str(outcome.get("label"))] = outcome["id"]
    if len(ids) < 2:
        return [], False
    kind = branch.get("kind")
    start_line = branch.get("start_line")
    end_line = branch.get("end_line", start_line)
    if not isinstance(start_line, int):
        start_line = 0
    if not isinstance(end_line, int):
        end_line = start_line
    true_lines = {int(x) for x in branch.get("true_lines", []) if isinstance(x, int)}
    false_lines = {int(x) for x in branch.get("false_lines", []) if isinstance(x, int)}
    true_start = {int(x) for x in branch.get("true_start_lines", []) if isinstance(x, int)}
    false_start = {int(x) for x in branch.get("false_start_lines", []) if isinstance(x, int)}
    condition_lines = {int(x) for x in branch.get("condition_lines", []) if isinstance(x, int)}
    if not condition_lines:
        condition_lines = {start_line}
    condition_executed = bool(executed_lines & condition_lines) or any(
        src in condition_lines for src, _ in arcs
    )
    if not condition_executed:
        return [], False
    normalized_arcs = {(src, dst if dst >= 0 else -1) for src, dst in arcs}
    exception_on_condition = bool(exception_lines & (condition_lines | set(range(start_line, end_line + 1))))
    if kind in ("If", "IfExp"):
        if branch.get("same_line") or (true_lines and false_lines and true_lines == false_lines):
            return [], True
        true_hit = bool(executed_lines & true_lines)
        false_hit = bool(executed_lines & false_lines)
        for src, dst in normalized_arcs:
            if src in condition_lines or src == start_line:
                if dst in true_lines or dst in true_start:
                    true_hit = True
                elif dst in false_lines or dst in false_start:
                    false_hit = True
                elif dst == -1 and not false_lines and not exception_on_condition:
                    false_hit = True
                elif dst > end_line and not false_lines and not exception_on_condition:
                    false_hit = True
        if not false_lines and not true_hit and not exception_on_condition:
            # The condition ran without reaching its true destination and without
            # raising: the fall-through false destination was taken.
            false_hit = True
        observed: list[str] = []
        if true_hit and "true" in ids:
            observed.append(ids["true"])
        if false_hit and "false" in ids:
            observed.append(ids["false"])
        unknown = exception_on_condition and not observed
        if exception_on_condition and len(observed) < 2:
            unknown = True
        return observed, unknown
    if kind in ("For", "AsyncFor", "While"):
        loop_lines = set(range(start_line, end_line + 1))
        enter = bool(executed_lines & true_lines) or any(
            dst in true_lines or dst in true_start for _, dst in normalized_arcs
        )
        exit_ = any(
            (src in loop_lines or src in condition_lines)
            and (dst == -1 or (dst not in loop_lines and dst not in condition_lines))
            for src, dst in normalized_arcs
        )
        observed = []
        if enter and "enter" in ids:
            observed.append(ids["enter"])
        if exit_ and "exit" in ids:
            observed.append(ids["exit"])
        unknown = False
        if exception_on_condition and not observed:
            unknown = True
        elif condition_executed and not observed and not exception_on_condition:
            unknown = True
        return observed, unknown
    true_hit = bool(executed_lines & true_lines)
    false_hit = bool(executed_lines & false_lines)
    observed = []
    if true_hit and len(ids) >= 1:
        observed.append(next(iter(ids.values())))
    if false_hit and len(ids) >= 2:
        observed.append(list(ids.values())[1])
    return observed, not observed


def _observation_for_lines(
    indexes: Mapping[str, Mapping[str, Any]],
    lines_by_file: Mapping[str, set[int]],
    arcs_by_file: Mapping[str, set[tuple[int, int]]],
    functions: set[str] | None = None,
    exceptions_by_file: Mapping[str, set[int]] | None = None,
) -> dict[str, Any]:
    observation: dict[str, Any] = {
        "functions": [], "statements": [], "branches": [], "unknown_branches": []
    }
    observed_functions = set(functions or ())
    statements: set[str] = set()
    branches: set[str] = set()
    unknown_branches: set[str] = set()
    exceptions_by_file = exceptions_by_file or {}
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
        for function, info in index.get("functions", {}).items():
            if any(
                isinstance(info.get("body_start"), int) and isinstance(info.get("body_end"), int)
                and info["body_start"] <= line <= info["body_end"]
                for line in lines
            ):
                observed_functions.add(function)
        for branch_id, branch in index.get("branches", {}).items():
            taken, unknown = _branch_observation(
                branch, lines, arcs_by_file.get(path, set()), exceptions_by_file.get(path, set())
            )
            branches.update(taken)
            if unknown:
                unknown_branches.add(branch_id)
    observation["functions"] = sorted(observed_functions)
    observation["statements"] = sorted(statements)
    observation["branches"] = sorted(branches)
    observation["unknown_branches"] = sorted(unknown_branches)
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
    previous_trace: Any = sys.gettrace()
    saved_modules = {
        name: mod for name, mod in sys.modules.items()
        if isinstance(getattr(mod, "__file__", None), str)
    }
    before_modules = set(sys.modules)
    _clear_project_modules(root)
    if not sys.path or sys.path[0] != str(root):
        sys.path.insert(0, str(root))
    for module_name in list(sys.modules):
        module = sys.modules.get(module_name)
        if (module_name in ("tests", "implementations", "tools")
                or module_name.startswith(("tests.", "implementations.", "tools."))):
            if getattr(module, "__file__", None) is None:
                sys.modules.pop(module_name, None)
    if (root / "implementations/python").is_dir():
        for module_name in list(sys.modules):
            if (module_name in ("implementations", "tools")
                    or module_name.startswith(("implementations.", "tools."))):
                sys.modules.pop(module_name, None)
    configured_discovery = _configured_discovery(root, config)
    used_test_dir = _resolved_test_dir(root, test_dir, config)
    if used_test_dir.is_dir():
        for candidate_py in used_test_dir.rglob("*.py"):
            if candidate_py.stem != "__init__":
                sys.modules.pop(candidate_py.stem, None)
    used_pattern = pattern or configured_discovery["pattern"]
    discovery_metadata: dict[str, Any] = {
        "configured": configured_discovery,
        "used": {
            "tests_dir": used_test_dir.relative_to(root).as_posix(),
            "pattern": used_pattern,
        },
        "discovered": [],
        "selected": [],
        "omitted": [],
        "complete": False,
        "error": None,
    }
    # Run discovery/imports under the tracer as unattributed activity.
    current_test: list[str | None] = [None]
    active_phase: dict[int, str] = {}
    lines_by_bucket: dict[str, dict[str, set[int]]] = {}
    arcs_by_bucket: dict[str, dict[str, set[tuple[int, int]]]] = {}
    exceptions_by_bucket: dict[str, dict[str, set[int]]] = {}
    functions_by_bucket: dict[str, set[str]] = {}
    last_line: dict[int, int] = {}
    frames: dict[int, dict[str, Any]] = {}
    delegates: dict[int, Any] = {}
    source_real = {str(root / rel): rel for rel in files}
    resolved_paths: dict[str, str | None] = {}
    adapter_file = str(Path(__file__).resolve())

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
        filename = frame.f_code.co_filename
        rel = source_real.get(filename)
        if rel is None and source_real:
            if filename not in resolved_paths:
                try:
                    resolved_paths[filename] = source_real.get(os.path.realpath(filename))
                except OSError:
                    resolved_paths[filename] = None
            rel = resolved_paths[filename]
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
        frame_id = id(frame)
        if previous_trace is not None and previous_trace is not tracer:
            if event == "call":
                delegates.pop(frame_id, None)
                delegate = previous_trace(frame, "call", arg)
                if delegate is not None:
                    delegates[frame_id] = delegate
            else:
                delegate = delegates.get(frame_id)
                if delegate is not None:
                    next_delegate = delegate(frame, event, arg)
                    if event == "return" or next_delegate is None:
                        delegates.pop(frame_id, None)
                    else:
                        delegates[frame_id] = next_delegate
        filename = frame.f_code.co_filename
        if filename == adapter_file:
            return tracer if frame_id in delegates else None
        rel = source_real.get(filename)
        if rel is None and source_real:
            if filename not in resolved_paths:
                try:
                    resolved_paths[filename] = source_real.get(os.path.realpath(filename))
                except OSError:
                    resolved_paths[filename] = None
            rel = resolved_paths[filename]
        if rel is None:
            return tracer if frame_id in delegates else None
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
            active_phase[frame_id] = phase
            function = None
            for candidate in indexes.get(rel, {}).get("line_functions", {}).get(frame.f_code.co_firstlineno, []):
                info = indexes[rel]["functions"].get(candidate)
                if info and info.get("name") == name:
                    function = candidate
                    break
            frames[frame_id] = {"phase": phase, "function": function}
            if function is not None:
                bucket = bucket_for(frame, phase)
                functions_by_bucket.setdefault(bucket, set()).add(function)
            return tracer
        if event == "line":
            record_line(frame, frame.f_lineno)
            return tracer
        if event == "return":
            info = frames.pop(frame_id, None)
            if info is not None:
                phase = str(info.get("phase", "unattributed"))
                bucket = bucket_for(frame, phase)
                previous = last_line.get(frame_id)
                if previous is not None:
                    arcs_by_bucket.setdefault(bucket, {}).setdefault(rel, set()).add((previous, -1))
            last_line.pop(frame_id, None)
            active_phase.pop(frame_id, None)
            return tracer
        if event == "exception":
            info = frames.get(frame_id)
            if info is not None:
                phase = str(info.get("phase", "unattributed"))
                bucket = bucket_for(frame, phase)
                exceptions_by_bucket.setdefault(bucket, {}).setdefault(rel, set()).add(frame.f_lineno)
            return tracer
        return tracer

    result: _TrackingResult | None = None
    selected_ids: list[str] = []
    test_digests: dict[str, str] = {}
    run_complete = True
    runner_error: str | None = None
    suite_dir = used_test_dir
    try:
        sys.settrace(tracer)
        top = root if (suite_dir / "__init__.py").is_file() else suite_dir
        # Discovery itself may import test modules; trace it as unattributed.
        discovered = _flatten(unittest.TestLoader().discover(
            str(suite_dir), pattern=used_pattern, top_level_dir=str(top)
        ))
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
        full_configuration = (
            used_test_dir.relative_to(root).as_posix() == configured_discovery["tests_dir"]
            and used_pattern == configured_discovery["pattern"]
        )
        discovery_metadata.update(
            discovered=all_ids,
            selected=selected_ids,
            omitted=sorted(set(all_ids) - set(selected_ids)),
            complete=bool(full_configuration and not test_names and selected_ids),
        )
        test_digests = _test_file_digests(root, discovered)
        result = _TrackingResult(root)
        result.selected = set(selected_ids)

        # Hook startTest/stopTest to switch the current test ID in the tracer.
        original_start = result.startTest
        original_stop = result.stopTest

        coverage_state: dict[str, Any] = {}

        def start_test(test: unittest.TestCase) -> None:
            original_start(test)
            current_test[0] = test.id()
            if cov is not None:
                cov.erase()
                cov.start()
                coverage_state["orig"] = sys.gettrace()

                def coverage_trace(frame: Any, event: str, arg: Any) -> Any:
                    orig_trace = coverage_state.get("orig")
                    if orig_trace is not None:
                        orig_trace(frame, event, arg)
                    if event == "exception" and current_test[0] is not None:
                        filename = frame.f_code.co_filename
                        rel = source_real.get(filename)
                        if rel is None and source_real:
                            if filename not in resolved_paths:
                                try:
                                    resolved_paths[filename] = source_real.get(os.path.realpath(filename))
                                except OSError:
                                    resolved_paths[filename] = None
                            rel = resolved_paths[filename]
                        if rel is not None:
                            bucket = "test:" + current_test[0]
                            exceptions_by_bucket.setdefault(bucket, {}).setdefault(rel, set()).add(frame.f_lineno)
                    return coverage_trace

                coverage_state["wrapper"] = coverage_trace
                sys.settrace(coverage_trace)
            else:
                sys.settrace(tracer)

        def stop_test(test: unittest.TestCase) -> None:
            if cov is not None and current_test[0] is not None:
                orig_trace = coverage_state.get("orig")
                if orig_trace is not None:
                    sys.settrace(orig_trace)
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
                coverage_state.clear()
                # Restore our phase tracer for fixtures between tests.
                sys.settrace(tracer)
            elif cov is None:
                sys.settrace(tracer)
            original_stop(test)
            current_test[0] = None

        result.startTest = start_test  # type: ignore[method-assign]
        result.stopTest = stop_test  # type: ignore[method-assign]
        suite.run(result)
    except Exception as exc:
        run_complete = False
        runner_error = f"runner error: {exc}"
        discovery_metadata["error"] = runner_error
    finally:
        sys.settrace(previous_trace)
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
        _clear_project_modules(root)
        for module_name in list(sys.modules):
            module = sys.modules.get(module_name)
            if (module_name in ("tests", "implementations")
                    or module_name.startswith(("tests.", "implementations."))):
                if getattr(module, "__file__", None) is None:
                    sys.modules.pop(module_name, None)
        if (root / "implementations/python").is_dir():
            for module_name in list(sys.modules):
                if (module_name in ("implementations", "tools")
                        or module_name.startswith(("implementations.", "tools."))):
                    sys.modules.pop(module_name, None)
        for name, mod in saved_modules.items():
            mod_file = getattr(mod, "__file__", None)
            if isinstance(mod_file, str) and Path(mod_file).is_file():
                sys.modules.setdefault(name, mod)

    # Assemble per-test observations from traced line/arc data.
    tests_observation: dict[str, Any] = {}
    if result is not None:
        for test_id in sorted(selected_ids):
            key = "test:" + test_id
            lines = lines_by_bucket.get(key, {})
            arcs = arcs_by_bucket.get(key, {})
            functions = functions_by_bucket.get(key, set())
            obs = _observation_for_lines(
                indexes, lines, arcs, functions, exceptions_by_bucket.get(key, {})
            )
            entry: dict[str, Any] = dict(obs)
            status = result.status.get(test_id)
            if status is None:
                status = "incomplete" if test_id in result.started or test_id in result.completed else "not-started"
            entry["status"] = status
            location = result.locations.get(test_id)
            if location:
                entry["location"] = location
            failure = result.failure_details.get(test_id)
            if failure:
                entry["failure"] = failure
            if status in ("not-started", "incomplete"):
                entry["reason"] = "fixture error or incomplete run" if result.fixture_errors else "incomplete run"
            tests_observation[test_id] = entry
    shared_observation: dict[str, Any] = {}
    for phase in ("setup", "teardown"):
        key = "shared:" + phase
        shared_observation[phase] = _observation_for_lines(
            indexes, lines_by_bucket.get(key, {}), arcs_by_bucket.get(key, {}),
            functions_by_bucket.get(key, set()), exceptions_by_bucket.get(key, {}),
        )
    shared_observation["other"] = {"functions": [], "statements": [], "branches": [], "unknown_branches": []}
    unattributed = _observation_for_lines(
        indexes, lines_by_bucket.get("unattributed", {}), arcs_by_bucket.get("unattributed", {}),
        functions_by_bucket.get("unattributed", set()), exceptions_by_bucket.get("unattributed", {}),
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
    started_ids = sorted(result.started) if result is not None else []
    completed_ids = sorted(result.completed) if result is not None else []
    fixture_errors = list(result.fixture_errors) if result is not None else []
    outcome_counts: dict[str, int] = {}
    for observation in tests_observation.values():
        status = observation.get("status") if isinstance(observation, dict) else "incomplete"
        outcome_counts[str(status)] = outcome_counts.get(str(status), 0) + 1
    tests_run = result.testsRun if result is not None else 0
    run_complete = bool(
        run_complete and result is not None and not fixture_errors
        and not runner_error and selected_ids
        and len(started_ids) == len(selected_ids)
        and len(completed_ids) == len(selected_ids)
        and tests_run == len(started_ids)
        and all(
            isinstance(entry, dict) and entry.get("status") not in ("not-started", "incomplete")
            for entry in tests_observation.values()
        )
    )
    complete_discovery = bool(discovery_metadata.get("complete")) and run_complete
    scope = "full-suite" if complete_discovery else "focused"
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
                "test_dir": used_test_dir.relative_to(root).as_posix(),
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
            "selected": sorted(selected_ids),
            "started": started_ids,
            "completed": completed_ids,
            "fixture_errors": fixture_errors,
            "totals": {
                "selected": len(selected_ids),
                "started": len(started_ids),
                "completed": len(completed_ids),
                "tests_run": tests_run,
                "outcomes": outcome_counts,
            },
            "test_digests": test_digests,
            "discovery": discovery_metadata,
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
