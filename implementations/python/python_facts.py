"""Static observations only. Never import or execute the inspected project."""

from __future__ import annotations

import ast
import re
from collections import defaultdict

if __package__:
    from . import contracts as t
    from . import incremental, outputs, regions
    from . import python_bindings as bindings
else:
    import contracts as t
    import incremental
    import outputs
    import python_bindings as bindings
    import regions

VERSION = "ast-5"


def canonical_ast(node: object) -> object:
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, tuple):
            encoded: object = ["tuple", [canonical_ast(ast.Constant(item)) for item in value]]
        elif isinstance(value, frozenset):
            encoded = [
                "frozenset",
                sorted(
                    (canonical_ast(ast.Constant(item)) for item in value),
                    key=incremental.canonical,
                ),
            ]
        else:
            encoded = [type(value).__name__, repr(value)]
        fields: list[object] = [["value", encoded]]
        kind = getattr(node, "kind", None)
        if kind is not None:
            fields.append(["kind", kind])
        return ["Constant", fields]
    if isinstance(node, ast.AST):
        return [
            type(node).__name__,
            [
                [field, canonical_ast(value)]
                for field, value in ast.iter_fields(node)
                if value is not None and value != []
            ],
        ]
    if isinstance(node, list):
        return [canonical_ast(item) for item in node]
    if node is None or isinstance(node, (bool, int, str)):
        return [type(node).__name__, node]
    return [type(node).__name__, repr(node)]


def extract(path: str, raw: bytes) -> t.Record:
    module = path[:-3].replace("/", ".").removesuffix(".__init__")
    package = module if path.endswith("/__init__.py") else module.rpartition(".")[0]
    facts: t.Record = dict(
        module=module, nodes={}, imports=[], calls=[], diagnostics=[], digest=outputs.sha(raw)
    )
    if not all(name.isascii() and name.isidentifier() for name in module.split(".")):
        facts["diagnostics"].append(f"{path}: unsupported module path")
        return facts
    try:
        tree = ast.parse(raw.decode("utf-8-sig"), filename=path)
    except (SyntaxError, UnicodeError, ValueError, RecursionError) as exc:
        facts["diagnostics"].append(f"{path}: incomplete parse: {exc}")
        return facts
    # AST offsets count UTF-8 bytes within each physical line.
    lines = [3 if raw.startswith(b"\xef\xbb\xbf") else 0]
    lines.extend(m.end() for m in re.finditer(rb"\r\n?|\n", raw))

    def position(node: ast.expr | ast.stmt | ast.alias) -> t.Record:
        start = lines[node.lineno - 1] + node.col_offset
        assert node.end_lineno is not None and node.end_col_offset is not None
        end = lines[node.end_lineno - 1] + node.end_col_offset
        loc = regions.span(path, raw, start, end)
        loc.update(line=node.lineno, column=len(raw[lines[node.lineno - 1] : start].decode()) + 1)
        return loc

    class Visitor(ast.NodeVisitor):
        owner = module
        generator_depth = 0

        def __init__(self) -> None:
            self.scopes = [bindings.Scope(tree, module, package)]

        def add(self, key: str, kind: str, loc: t.Record, **extra: object) -> None:
            if not key.isascii():
                facts["diagnostics"].append(f"{path}: unsupported Unicode identifier {key}")
                return
            if key in facts["nodes"]:
                facts["nodes"][key]["resolution"] = "conflicting"
                facts["diagnostics"].append(f"duplicate declaration {key}")
                return
            facts["nodes"][key] = dict(
                kind=kind,
                title=key,
                location=loc,
                digest=loc["digest"],
                basis=dict(
                    provider="python", version=VERSION, revision=facts["digest"], method="ast"
                ),
                **extra,
            )

        def visit_Import(self, node: ast.Import | ast.ImportFrom) -> None:
            for name, value, base, alias in bindings.imports(node, package):
                facts["imports"].append(
                    dict(
                        owner=self.owner,
                        name=name,
                        symbol=value,
                        module=base,
                        locator=position(alias),
                        statement=position(node),
                    )
                )
                if not value or name == "*":
                    facts["diagnostics"].append(f"{path}:{node.lineno}: unresolved import {name}")

        visit_ImportFrom = visit_Import

        def definition(
            self,
            node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef,
            kind: str,
            **extra: object,
        ) -> None:
            # Decorators, defaults and bases are evaluated outside the new scope.
            for field, value in ast.iter_fields(node):
                if field == "body":
                    continue
                for item in value if isinstance(value, list) else [value]:
                    if isinstance(item, ast.AST):
                        self.visit(item)
            previous = self.owner, self.scopes
            self.owner += "." + node.name
            self.add(self.owner, kind, position(node), **extra)
            parents = [s for s in self.scopes if not isinstance(s.parent_node, ast.ClassDef)]
            self.scopes = parents + [bindings.Scope(node, self.owner, package)]
            for stmt in node.body:
                self.visit(stmt)
            self.owner, self.scopes = previous

        def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
            signature = [
                type(node).__name__,
                canonical_ast(node.args),
                canonical_ast(node.returns) if node.returns is not None else None,
                [canonical_ast(x) for x in node.decorator_list],
            ]
            self.definition(
                node,
                "Function",
                signature=signature,
                syntax=outputs.sha(incremental.canonical(canonical_ast(node)).encode()),
            )

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            self.definition(node, "Type")

        def assertion(self, node: ast.Assert | ast.Call, method: str) -> None:
            self.add(
                f"{self.owner}:assert:{node.lineno}:{node.col_offset}",
                "Assertion",
                position(node),
                owner=self.owner,
                method=method,
            )

        def visit_Assert(self, node: ast.Assert) -> None:
            self.assertion(node, "assert")
            self.generic_visit(node)

        def visit_Lambda(self, node: ast.Lambda) -> None:
            self.visit(node.args)
            previous = self.scopes
            self.scopes = [s for s in previous if not isinstance(s.parent_node, ast.ClassDef)]
            self.scopes.append(bindings.Scope(node, self.owner, package))
            self.visit(node.body)
            self.scopes = previous

        def visit_GeneratorExp(
            self,
            node: ast.GeneratorExp | ast.ListComp | ast.SetComp | ast.DictComp,
        ) -> None:
            self.generator_depth += 1
            self.generic_visit(node)
            self.generator_depth -= 1

        def visit_Call(self, node: ast.Call) -> None:
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "self"
                and re.fullmatch(r"assert[A-Z]\w*", node.func.attr)
            ):
                self.assertion(node, "unittest-style candidate")
            dest, options, reason, binding = bindings.resolve(
                self.scopes, node.func, self.generator_depth > 0
            )
            facts["calls"].append(
                dict(
                    owner=self.owner,
                    spelling=ast.unparse(node.func),
                    locator=position(node),
                    destination=dest,
                    binding=list(binding) if binding else None,
                    alternatives=options,
                    reason=reason,
                )
            )
            self.generic_visit(node)

    visitor = Visitor()
    visitor.add(module, "Module", regions.span(path, raw, 0, len(raw)))
    visitor.visit(tree)
    scope = visitor.scopes[0]
    facts["exports"] = {
        name: values[0].symbol
        for name, values in scope.bindings.items()
        if len(values) == 1
        and values[0].definite
        and values[0].symbol
        and "*" not in scope.bindings
    }
    facts["nodes"][module]["imports"] = facts["imports"]
    return facts


def suggestion(
    facts: t.Record,
    owner: str,
    relation: str,
    target: str,
    loc: t.Record,
    spelling: str,
    method: str,
) -> t.Record:
    return dict(
        id=f"{relation.removesuffix('s')}:{owner}:{loc['start']}",
        source=owner,
        target=target,
        relation=relation,
        property="whole@1",
        context={},
        origin="extracted",
        standing="proposed",
        basis=dict(
            provider="python",
            version=VERSION,
            revision=facts["digest"],
            locator=loc,
            spelling=spelling,
            method=method,
        ),
    )


def link(
    files: t.Records,
    nodes: t.Records,
    diagnostics: list[str],
    coverage: t.Record,
) -> t.Iterator[t.Record]:
    """Relink unchanged callers against the current set of parsed definitions."""
    definitions = {}
    modules = {}
    by_name = defaultdict(list)
    for facts in files.values():
        for key, node in facts["nodes"].items():
            if key in nodes:
                raise ValueError(f"duplicate provider ID {key}")
            nodes[key] = node
            if node["kind"] == "Module":
                modules[key] = facts
            if node["kind"] == "Function" and "resolution" not in node:
                definitions[key] = facts
                by_name[key.split(".")[-1]].append(key)
    for path, facts in files.items():
        problems = list(facts["diagnostics"])
        unresolved = []
        emitted = []
        for item in facts["imports"]:
            dest = item["module"]
            if item["symbol"] in modules:
                dest = item["symbol"]
            if dest in modules and item["owner"] in nodes:
                emitted.append(
                    suggestion(
                        facts,
                        item["owner"],
                        "imports",
                        dest,
                        item["locator"],
                        item["name"],
                        "import syntax",
                    )
                )
        for call in facts["calls"]:
            owner, callee, loc = call["owner"], call["spelling"], call["locator"]
            dest = call["destination"]
            reason = call["reason"]
            if dest in definitions and owner in nodes:
                origin = definitions[dest]
                parent, _, name = dest.rpartition(".")
                if parent == origin["module"]:
                    valid = origin["exports"].get(name) == dest
                else:
                    # An import cannot reach a local function or prove method dispatch.
                    valid = origin is facts and reason == "definition" and "." not in callee
                if valid and not nodes[owner].get("resolution"):
                    proposed = suggestion(facts, owner, "calls", dest, loc, callee, reason)
                    proposed["basis"]["binding"] = call["binding"]
                    emitted.append(proposed)
                    continue
                reason = "ambiguous or dynamic declaration"
            elif dest:
                reason = "outside indexed definitions"
            options = set(call["alternatives"])
            if dest:
                options.add(dest)
            if "." in callee:
                options.update(by_name[callee.rsplit(".", 1)[-1]])
            unresolved.append(
                dict(
                    owner=owner,
                    spelling=callee,
                    locator=loc,
                    reason=reason,
                    alternatives=sorted(options),
                )
            )
            problems.append(
                f"{path}:{loc['line']}:{loc['column']}: unresolved call {callee} ({reason})"
            )
        diagnostics.extend(problems)
        coverage[path] = dict(
            revision=facts["digest"],
            status="partial" if problems else "complete",
            diagnostics=sorted(problems),
            imports=facts["imports"],
            unresolved=unresolved,
            definitions=sorted(facts["nodes"]),
            edges=[],
        )
        yield from emitted
