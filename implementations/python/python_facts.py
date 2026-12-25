"""Static observations only. Never import or execute the inspected project."""

import ast
import sys

if __package__:
    from . import regions, outputs
else:
    import regions, outputs

VERSION = "ast-3-" + sys.implementation.cache_tag


def extract(path, raw):
    digest = outputs.sha(raw)
    facts = dict(nodes={}, imports={}, calls=[], diagnostics=[], digest=digest)
    module = path[:-3].replace("/", ".").removesuffix(".__init__")
    if not all(name.isascii() and name.isidentifier() for name in module.split(".")):
        facts["diagnostics"].append(f"{path}: unsupported module path")
        return facts
    try:
        tree = ast.parse(raw.decode("utf8"), filename=path)
    except (SyntaxError, UnicodeError, ValueError, RecursionError) as exc:
        facts["diagnostics"].append(f"{path}: incomplete parse: {exc}")
        return facts
    lines = [0]
    for line in raw.splitlines(keepends=True):
        lines.append(lines[-1] + len(line))

    def position(node):
        return regions.span(
            path,
            raw,
            lines[node.lineno - 1] + node.col_offset,
            lines[node.end_lineno - 1] + node.end_col_offset,
        )

    class Visitor(ast.NodeVisitor):
        owner = module

        def add(self, key, kind, loc, **extra):
            if not key.isascii():
                facts["diagnostics"].append(f"{path}: unsupported Unicode identifier {key}")
                return
            if key in facts["nodes"]:
                facts["nodes"][key]["resolution"] = "conflicting"
                facts["diagnostics"].append(f"duplicate declaration {key}")
                return
            facts["nodes"][key] = dict(
                kind=kind, title=key, location=loc, digest=loc["digest"], **extra
            )

        def visit_ImportFrom(self, node):
            if node.level or self.owner != module:
                facts["diagnostics"].append(
                    f"{path}:{node.lineno}: unresolved scoped or relative import"
                )
                return
            for alias in node.names:
                facts["imports"][alias.asname or alias.name] = node.module + "." + alias.name

        def visit_Import(self, node):
            for alias in node.names:
                short = alias.name.split(".")[0]
                facts["imports"][alias.asname or short] = alias.name if alias.asname else short

        def visit_FunctionDef(self, node):
            old = self.owner
            self.owner += "." + node.name
            signature = (
                type(node).__name__,
                ast.dump(node.args),
                ast.dump(node.returns) if node.returns else None,
                [ast.dump(x) for x in node.decorator_list],
            )
            self.add(
                self.owner,
                "Function",
                position(node),
                signature=signature,
                syntax=outputs.sha(ast.dump(node).encode()),
            )
            self.generic_visit(node)
            self.owner = old

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node):
            old = self.owner
            self.owner += "." + node.name
            self.add(self.owner, "Type", position(node))
            self.generic_visit(node)
            self.owner = old

        def visit_Assert(self, node):
            self.add(
                f"{self.owner}:assert:{node.lineno}:{node.col_offset}", "Assertion", position(node)
            )
            self.generic_visit(node)

        def visit_Call(self, node):
            name = ast.unparse(node.func)
            facts["calls"].append([self.owner, name, position(node)])
            self.generic_visit(node)

    visitor = Visitor()
    visitor.add(module, "Module", regions.span(path, raw, 0, len(raw)))
    visitor.visit(tree)
    facts["nodes"][module]["imports"] = facts["imports"]
    return facts


def link(files, nodes, diagnostics):
    """Resolve all call sites against this generation, including unchanged callers."""
    for facts in files.values():
        diagnostics.extend(facts["diagnostics"])
        for key, node in facts["nodes"].items():
            if key in nodes:
                raise ValueError(f"duplicate provider ID {key}")
            nodes[key] = node
    for path, facts in files.items():
        module = next(iter(k for k, n in facts["nodes"].items() if n["kind"] == "Module"), "")
        for owner, callee, loc in facts["calls"]:
            head, dot, rest = callee.partition(".")
            dest = facts["imports"].get(head, module + "." + head) + dot + rest
            if (
                owner not in nodes
                or nodes[owner]["kind"] == "Assertion"
                or dest not in nodes
                or nodes[dest]["kind"] != "Function"
            ):
                diagnostics.append(
                    f"{path}:{loc['line']}:{loc['column']}: unresolved call {callee}"
                )
                continue
            yield dict(
                id=f"call:{owner}:{loc['start']}",
                source=owner,
                target=dest,
                relation="calls",
                property="whole@1",
                context={},
                origin="extracted",
                standing="proposed",
                basis=dict(
                    provider="python",
                    version=VERSION,
                    revision=facts["digest"],
                    locator=loc,
                    spelling=callee,
                ),
            )
