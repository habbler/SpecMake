"""Conservative name lookup for the syntax-only Python provider."""

from __future__ import annotations

if __package__:
    from . import contracts as t
else:
    import contracts as t

import ast
from collections import defaultdict
from typing import NamedTuple


def imports(
    node: ast.Import | ast.ImportFrom,
    package: str,
) -> t.Iterator[tuple[str, str | None, str | None, ast.alias]]:
    """Yield bound name, qualified symbol, imported module and alias syntax."""
    if isinstance(node, ast.Import):
        for alias in node.names:
            first = alias.name.partition(".")[0]
            yield alias.asname or first, alias.name if alias.asname else first, alias.name, alias
        return
    base: str | None = node.module or ""
    if node.level:
        parts = package.split(".") if package else []
        if node.level > len(parts):
            base = None
        else:
            base = ".".join(parts[: len(parts) - node.level + 1] + ([base] if base else []))
    for alias in node.names:
        yield alias.asname or alias.name, f"{base}.{alias.name}" if base else None, base, alias


class Binding(NamedTuple):
    symbol: str | None
    position: tuple[int, int]
    method: str
    definite: bool


class Scope(ast.NodeVisitor):
    """Distinguish local declarations from the bindings visible at each use."""

    def __init__(
        self,
        node: ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda,
        owner: str,
        package: str,
    ) -> None:
        self.parent_node = node
        self.owner = owner
        self.package = package
        self.bindings: defaultdict[str, list[Binding]] = defaultdict(list)
        body = node.body if isinstance(node.body, list) else [node.body]
        self.direct = set(body)
        if hasattr(node, "args"):
            for arg in ast.walk(node.args):
                if isinstance(arg, ast.arg):
                    self.bindings[arg.arg].append(Binding(None, (0, 0), "parameter", True))
        for stmt in body:
            self.visit(stmt)

    def block(self, name: str | None) -> None:
        if name:
            self.bindings[name].append(Binding(None, (0, 0), "dynamic write", False))

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.block(node.id)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            base: ast.expr = node
            while isinstance(base, ast.Attribute):
                base = base.value
            if isinstance(base, ast.Name):
                self.block(base.id)
        else:
            self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        value = self.owner + "." + node.name
        self.bindings[node.name].append(
            Binding(
                value,
                (node.lineno, node.col_offset),
                "definition",
                node in self.direct and not node.decorator_list,
            )
        )

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.block(node.name)

    def visit_Import(self, node: ast.Import | ast.ImportFrom) -> None:
        for name, value, _, alias in imports(node, self.package):
            self.bindings[name].append(
                Binding(value, (alias.lineno, alias.col_offset), "import", node in self.direct)
            )

    visit_ImportFrom = visit_Import

    def visit_Global(self, node: ast.Global | ast.Nonlocal) -> None:
        for name in node.names:
            self.block(name)

    visit_Nonlocal = visit_Global

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self.block(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs | ast.MatchStar) -> None:
        self.block(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        self.block(node.rest)
        self.generic_visit(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        # The body has its own parameter bindings.
        for default in node.args.defaults + node.args.kw_defaults:
            if default is not None:
                self.visit(default)


def lookup(
    scope: Scope,
    head: str,
    point: tuple[int, int],
    deferred: bool,
) -> tuple[Binding | None, str]:
    """Only unconditional writes in the same execution order can supersede an alias."""
    events = scope.bindings.get(head, [])
    if "*" in scope.bindings:
        return None, "wildcard import"
    if deferred:
        # A closure may run before or after a later reassignment.
        if len(events) > 1 and any(e.position > point for e in events):
            return None, "late-bound name"
        visible = events
    else:
        visible = [e for e in events if e.position <= point]
    if any(not entry.definite for entry in visible):
        return None, "conditional or dynamic binding"
    if not visible:
        return None, "name used before binding"
    chosen = visible[-1]
    if not chosen.symbol:
        return None, chosen.method
    return chosen, chosen.method


def resolve(
    scopes: list[Scope],
    expr: ast.expr,
    deferred: bool = False,
) -> tuple[str | None, list[str], str, tuple[int, int] | None]:
    parts = []
    point = (expr.lineno, expr.col_offset)
    while isinstance(expr, ast.Attribute):
        parts.append(expr.attr)
        expr = expr.value
    if not isinstance(expr, ast.Name):
        return None, [], "computed callable", None
    head = expr.id
    suffix = "".join("." + p for p in reversed(parts))
    for scope in reversed(scopes):
        if head not in scope.bindings and "*" not in scope.bindings:
            deferred |= isinstance(
                scope.parent_node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
            )
            continue
        entry, reason = lookup(scope, head, point, deferred)
        if entry and entry.symbol:
            return entry.symbol + suffix, [], reason, entry.position
        candidates = sorted(
            {
                v.symbol + suffix
                for v in scope.bindings.get(head, [])
                if v.symbol and (deferred or v.position <= point)
            }
        )
        return None, candidates, reason, None
    return None, [], "no static binding", None
