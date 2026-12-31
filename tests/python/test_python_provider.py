"""Static, hand-labelled Python observations and adversarial binding histories."""

import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import evidence_guidance, incremental, outputs, project, python_facts, semantic, specmake


class PythonProvider(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        self.path = self.root / "specmake-data/metadata/semantic.json"
        self.path.write_text(json.dumps({"version": "1", "python": ["pkg/**/*.py"]}))
        self.pkg = self.root / "pkg"
        self.pkg.mkdir()
        (self.pkg / "__init__.py").write_bytes(b"")
        self.rule = self.pkg / "rule.py"
        self.rule.write_text("def balance(a,b): return a==b\n")
        self.main = self.pkg / "main.py"

    def snapshot(self, **flags):
        return semantic.snapshot(self.root, specmake.index(self.root), **flags)

    def cli(self, *args):
        return json.loads(
            subprocess.check_output(
                [sys.executable, specmake.__file__, "graph", *args], cwd=self.root
            )
        )

    def calls(self, g):
        return sorted(
            [e for e in g["edges"].values() if e["relation"] == "calls"],
            key=lambda e: e["basis"]["locator"]["start"],
        )

    def report(self, g):
        return g["python"]["files"]["pkg/main.py"]

    def test_sentinel_and_spans(self):
        raw = (
            "\ufefffrom .rule import balance as exact\r\n"
            'open("sentinel","w")\r\n'
            "def run(fn):\r\n"
            '    label = "€"; assert exact(3, 3)\r\n'
            "    return fn(1)\r\n"
        ).encode()
        self.main.write_bytes(raw)

        def tracked():
            return {
                p.relative_to(self.root): p.read_bytes()
                for p in self.root.rglob("*")
                if p.is_file() and ".build" not in p.parts
            }

        before = tracked()
        g = self.cli("snapshot", "--audit")
        report = self.cli("python", "pkg/main.py")["files"]["pkg/main.py"]
        self.assertEqual(report, self.report(g))
        self.assertEqual(before, tracked())
        self.assertFalse((self.root / "sentinel").exists())
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["imports"][0]["symbol"], "pkg.rule.balance")
        self.assertEqual(
            [e["target"] for e in g["edges"].values() if e["relation"] == "imports"], ["pkg.rule"]
        )
        (call,) = self.calls(g)
        self.assertEqual((call["source"], call["target"]), ("pkg.main.run", "pkg.rule.balance"))
        self.assertEqual(call["standing"], "proposed")
        self.assertEqual(call["basis"]["revision"], report["revision"])
        self.assertEqual(call["basis"]["method"], "import")
        (assertion,) = [n for n in g["nodes"].values() if n["kind"] == "Assertion"]
        self.assertEqual(assertion["owner"], "pkg.main.run")
        for loc, expected, line, column in [
            (g["nodes"]["pkg.main.run"]["location"], raw[raw.index(b"def run") :].rstrip(), 3, 1),
            (call["basis"]["locator"], b"exact(3, 3)", 4, 25),
            (assertion["location"], b"assert exact(3, 3)", 4, 18),
            (report["imports"][0]["locator"], b"balance as exact", 1, 19),
        ]:
            self.assertEqual(
                (loc["start"], loc["end"]),
                (raw.index(expected), raw.index(expected) + len(expected)),
            )
            self.assertEqual((loc["line"], loc["column"]), (line, column))
        self.assertIn("fn", [item["spelling"] for item in report["unresolved"]])

    def test_rebinding(self):
        (self.pkg / "other.py").write_text("def balance(a,b): return a<=b\n")
        self.main.write_text(
            "from .rule import balance as check\n"
            "check(1,1)\n"
            "from .other import balance as check\n"
            "check(2,2)\n"
            "def shadow(check):\n"
            "    check(3,3)\n"
            "    from .rule import balance as check\n"
            "    return check(4,4)\n"
            "def global_alias(): return check(5,5)\n"
        )
        g = self.snapshot(audit=True)
        self.assertEqual(
            [(e["basis"]["locator"]["line"], e["target"]) for e in self.calls(g)],
            [
                (2, "pkg.rule.balance"),
                (4, "pkg.other.balance"),
                (8, "pkg.rule.balance"),
                (9, "pkg.other.balance"),
            ],
        )
        (unresolved,) = self.report(g)["unresolved"]
        self.assertEqual((unresolved["locator"]["line"], unresolved["reason"]), (6, "parameter"))
        self.assertEqual(unresolved["alternatives"], [])
        self.assertEqual(g, self.snapshot(cold=True))

    def test_conditional_and_deferred(self):
        (self.pkg / "other.py").write_text("def balance(a,b): return a<=b\n")
        self.main.write_text(
            "from .rule import balance as check\n"
            "def later(): return check(1,1)\n"
            "from .other import balance as check\n"
            "def choose(flag):\n"
            "    if flag:\n"
            "        from .rule import balance as f\n"
            "    else:\n"
            "        from .other import balance as f\n"
            "    return f(1,1)\n"
        )
        g = self.snapshot()
        self.assertFalse(self.calls(g))
        unresolved = self.report(g)["unresolved"]
        self.assertEqual(
            [u["reason"] for u in unresolved], ["late-bound name", "conditional or dynamic binding"]
        )
        for u in unresolved:
            self.assertEqual(u["alternatives"], ["pkg.other.balance", "pkg.rule.balance"])

    def test_dynamic_and_nested(self):
        self.main.write_text(
            "from . import rule as api\n"
            "class Example:\n"
            "    def balance(self): pass\n"
            "    def test_it(self): self.assertTrue(api.balance(1,1))\n"
            "def outer(obj):\n"
            "    def inner(): return api.balance(1,2)\n"
            "    obj.balance()\n"
            "    return inner()\n"
        )
        g = self.snapshot(audit=True)
        self.assertEqual(
            [e["target"] for e in self.calls(g)],
            ["pkg.rule.balance", "pkg.rule.balance", "pkg.main.outer.inner"],
        )
        self.assertEqual(sum(n["kind"] == "Assertion" for n in g["nodes"].values()), 1)
        item = next(u for u in self.report(g)["unresolved"] if u["spelling"] == "obj.balance")
        self.assertIn("pkg.main.Example.balance", item["alternatives"])
        self.assertEqual(self.report(g)["status"], "partial")

    def test_parse_recovery(self):
        self.main.write_text("from .rule import balance\nasync def caller(): return balance(1,1)\n")
        g = self.snapshot()
        self.assertEqual(g["generation"], "complete")
        (call,) = self.calls(g)
        reviewed = dict(call, standing="accepted")
        self.path.write_text(
            json.dumps({"version": "1", "python": ["pkg/**/*.py"], "edges": [reviewed]})
        )
        good = self.snapshot()
        self.assertFalse(good["gaps"])
        original = self.rule.read_bytes()
        self.rule.write_bytes(b"def balance(")
        partial = self.snapshot(audit=True)
        self.assertEqual(partial["python"]["files"]["pkg/rule.py"]["status"], "partial")
        self.assertEqual(partial["edges"][call["id"]], reviewed)
        self.assertIn("stale extraction", str(partial["gaps"]))
        self.assertEqual(self.report(partial)["status"], "partial")
        self.rule.write_bytes(original)
        self.assertEqual(good, self.snapshot())
        self.assertEqual(good, self.snapshot(cold=True))
        self.main.write_text(
            "from .rule import balance\nasync def caller(balance): return balance(1,1)\n"
        )
        shadowed = self.snapshot()
        self.assertEqual(shadowed["edges"][call["id"]], reviewed)
        self.assertIn("stale extraction", str(shadowed["gaps"]))
        self.assertFalse(self.report(shadowed)["unresolved"][0]["alternatives"])

    def test_missing_scope(self):
        self.path.write_text('{"version":"1","python":["absent/*.py"]}')
        graph = self.snapshot()
        self.assertEqual(graph["generation"], "partial")
        self.assertIn("no Python files matched", str(graph["diagnostics"]))

    def test_lambda_scope(self):
        (self.pkg / "other.py").write_text("def balance(a,b): return a<=b\n")
        self.main.write_text(
            "from .rule import balance as check\n"
            "shadow = lambda check: check(1,1)\n"
            "check(1,2)\n"
            "late = lambda: check(1,3)\n"
            "from .other import balance as check\n"
            "check(1,4)\n"
        )
        graph = self.snapshot()
        self.assertEqual(
            [e["target"] for e in self.calls(graph)], ["pkg.rule.balance", "pkg.other.balance"]
        )
        self.assertEqual(
            [u["reason"] for u in self.report(graph)["unresolved"]],
            ["parameter", "late-bound name"],
        )

    def test_canonical_ast_across_versions(self):
        self.assertEqual(python_facts.VERSION, "ast-5")
        self.assertNotIn(sys.implementation.cache_tag, python_facts.VERSION)

        # Simulate Python 3.10 vs 3.12+ optional empty AST fields on FunctionDef,
        # AsyncFunctionDef and ClassDef without mutating stdlib ast classes.
        sample = (
            "def f(x: int = 1) -> int:\n"
            "    return x\n"
            "async def af(x):\n"
            "    return x\n"
            "class C:\n"
            "    pass\n"
        )
        for stmt in ast.parse(sample).body:
            baseline = python_facts.canonical_ast(stmt)
            cls = type(stmt)
            without_tp = type(
                cls.__name__, (cls,), {"_fields": tuple(f for f in cls._fields if f != "type_params")}
            )
            node_310 = without_tp.__new__(without_tp)
            node_310.__dict__.update(stmt.__dict__)
            node_310.__dict__.pop("type_params", None)
            self.assertEqual(python_facts.canonical_ast(node_310), baseline)

            with_empty_fields = type(
                cls.__name__,
                (cls,),
                {
                    "_fields": tuple(
                        dict.fromkeys((*cls._fields, "type_params", "future_none", "future_list"))
                    )
                },
            )
            node_312 = with_empty_fields.__new__(with_empty_fields)
            node_312.__dict__.update(stmt.__dict__)
            node_312.type_params = []
            node_312.future_none = None
            node_312.future_list = []
            self.assertEqual(python_facts.canonical_ast(node_312), baseline)

            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                binding = {"role": "subject", "path": "pkg/sample.py", "kind": "function", "id": stmt.name}
                sample_file = self.root / "pkg/sample.py"
                sample_file.write_text(sample, encoding="utf-8")
                expected_digest = outputs.sha(incremental.canonical(baseline).encode("utf-8"))
                self.assertEqual(evidence_guidance.binding_digest(self.root, binding), expected_digest)
                with patch.object(
                    evidence_guidance.ast, "parse", return_value=ast.Module(body=[node_310], type_ignores=[])
                ):
                    digest_310 = evidence_guidance.binding_digest(self.root, binding)
                with patch.object(
                    evidence_guidance.ast, "parse", return_value=ast.Module(body=[node_312], type_ignores=[])
                ):
                    digest_312 = evidence_guidance.binding_digest(self.root, binding)
                self.assertEqual(digest_310, expected_digest)
                self.assertEqual(digest_312, expected_digest)

        const_file = self.root / "pkg/constants.py"
        const_binding = {"role": "input", "path": "pkg/constants.py", "kind": "constant", "id": "LIMIT"}
        const_file.write_text("LIMIT = 1\n", encoding="utf-8")
        const_base = evidence_guidance.binding_digest(self.root, const_binding)
        const_file.write_text("# comment\nLIMIT = 1  # unchanged\n", encoding="utf-8")
        self.assertEqual(evidence_guidance.binding_digest(self.root, const_binding), const_base)
        const_file.write_text("LIMIT = 2\n", encoding="utf-8")
        self.assertNotEqual(evidence_guidance.binding_digest(self.root, const_binding), const_base)

        # Distinct constant scalar types never collide.
        constants = [True, 1, 1.0, 0.0, -0.0, "", b"", None, ...]
        encoded = [python_facts.canonical_ast(ast.Constant(v)) for v in constants]
        self.assertEqual(len({json.dumps(item) for item in encoded}), len(constants))
        self.assertNotEqual(
            python_facts.canonical_ast(ast.Constant((1, True))),
            python_facts.canonical_ast(ast.Constant((True, 1))),
        )
        self.assertEqual(
            python_facts.canonical_ast(ast.Constant(frozenset({1, "a"}))),
            python_facts.canonical_ast(ast.Constant(frozenset({"a", 1}))),
        )

        def fn(source: str) -> dict:
            facts = python_facts.extract("pkg/mod.py", source.encode())
            self.assertFalse(facts["diagnostics"])
            return facts["nodes"]["pkg.mod.f"]

        base = fn("def f(x: int = 1) -> int:\n    return x\n")
        formatted = fn(
            "# leading comment\n\ndef f(\n    x: int = 1,  # param\n) -> int:\n"
            "    # body comment\n    return x\n\n"
        )
        self.assertEqual(base["signature"], formatted["signature"])
        self.assertEqual(base["syntax"], formatted["syntax"])
        self.assertEqual(base["basis"]["version"], "ast-5")

        # Signature-affecting changes alter both signature and syntax.
        for variant in (
            "@dec\ndef f(x: int = 1) -> int:\n    return x\n",
            "def f(x: str = 1) -> int:\n    return x\n",
            "def f(x: int = 2) -> int:\n    return x\n",
            "def f(x: int = True) -> int:\n    return x\n",
            "def f(x: int = 1.0) -> int:\n    return x\n",
            "def f(x: int = 1) -> str:\n    return x\n",
        ):
            changed = fn(variant)
            self.assertNotEqual(changed["signature"], base["signature"])
            self.assertNotEqual(changed["syntax"], base["syntax"])

        # Non-empty sequence positions (kw_defaults, Dict.keys) and return vs return None.
        self.assertNotEqual(
            fn("def f(*, a, b=1): return a\n")["signature"],
            fn("def f(*, a=1, b): return a\n")["signature"],
        )
        self.assertNotEqual(
            fn("def f(): return\n")["syntax"],
            fn("def f(): return None\n")["syntax"],
        )
        self.assertNotEqual(
            fn('def f(a): return {**a, "k": 1}\n')["syntax"],
            fn('def f(a): return {"k": 1, **a}\n')["syntax"],
        )
        self.assertNotEqual(
            fn("def f(): return 1\n")["syntax"],
            fn("def f(): return True\n")["syntax"],
        )
        self.assertNotEqual(
            fn("def f(): return 1\n")["syntax"],
            fn("def f(): return 1.0\n")["syntax"],
        )
