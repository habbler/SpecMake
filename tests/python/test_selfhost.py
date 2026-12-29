from pathlib import Path
import json
import shutil
import tempfile
import unittest

from tools import selfhost


class SelfHosting(unittest.TestCase):
    def test_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            shutil.copytree(selfhost.ROOT, root, ignore=selfhost.controlled.ignore)
            original = selfhost.audit(root)
            self.assertEqual(original["errors"], [])
            self.assertEqual(
                original["linked"] + len(original["unlinked"]), original["total"]
            )
            for name, requirement in selfhost.CORE.items():
                self.assertIn(requirement, original["functions"][name]["requirements"])
            helper = root / "implementations/python/new_helper.py"
            helper.write_text("def unmentioned():\n    return 42\n")
            extra = selfhost.audit(root)
            self.assertIn("new_helper.unmentioned", extra["unlinked"])
            self.assertEqual(original["linked"], extra["linked"])
            file = root / "metadata/semantic.json"
            data = json.loads(file.read_text())
            data["edges"] = [
                e for e in data["edges"] if e["source"] != "project.closure"
            ]
            file.write_text(json.dumps(data))
            missing = selfhost.audit(root)
            self.assertIn(
                "missing core link project.closure -> FR-03", missing["errors"]
            )

    def test_drill(self):
        import ast

        manifest = json.loads((selfhost.ROOT / "metadata/implementations.json").read_bytes())
        start, end = manifest["outputs"]["review-decision"]["region"]
        source = (selfhost.ROOT / "implementations/python/development.py").read_text()
        writable = ast.parse(source[source.index(start):source.index(end)]).body
        self.assertEqual(len(writable), 1)
        self.assertIsInstance(writable[0], ast.FunctionDef)
        self.assertEqual(writable[0].name, "review_state")
        result = selfhost.drill(selfhost.ROOT)
        self.assertTrue(result["protected"])
        self.assertEqual(result["witness"]["expected"], ["stale"])
        self.assertEqual(result["witness"]["actual"], {"engine": "current"})
        self.assertEqual(result["checks"]["before"]["core"], "failed")
        self.assertEqual(
            result["checks"]["after"], {"bindings": "passed", "core": "passed"}
        )
        self.assertEqual(result["second_writes"], [])

    def test_coverage(self):
        import re

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            shutil.copytree(selfhost.ROOT, root, ignore=selfhost.controlled.ignore)
            report = selfhost.audit(root)
            html = (root / "docs/coverage.html").read_text("utf8")
            self.assertIn(
                'href="coverage.html"', (root / "docs/index.html").read_text("utf8")
            )
            rows = re.findall(
                r'<tr data-module="([^"]+)" data-status="([^"]+)">(.*?)</tr>',
                html.split("</section>", 1)[0],
            )
            self.assertEqual(len(rows), report["total"])
            seen = set()
            for module, status, row in rows:
                name = module + "." + re.search(r"<code>(.*?)</code>", row)[1]
                seen.add(name)
                entry = report["functions"][name]
                self.assertEqual(
                    status, "linked" if entry["requirements"] else "unlinked"
                )
                self.assertIn(f'/blob/main/{entry["path"]}#L{entry["line"]}"', row)
                self.assertEqual(
                    re.findall(r"handbook/fr\.html#(FR-\d+)", row),
                    sorted(entry["requirements"]),
                )
            self.assertEqual(seen, set(report["functions"]))
            path = root / "implementations/python/private.py"
            path.write_text("def helper():\n    return 'secret-sentinel'\n")
            with self.assertRaisesRegex(ValueError, "review coverage publication"):
                selfhost.specmake.plan(root)
            target = root / "targets/coverage.json"
            settings = json.loads(target.read_text())
            settings["modules"].append("implementations/python/private.py")
            target.write_text(json.dumps(settings))
            page = selfhost.specmake.plan(root)[root / "docs/coverage.html"]
            self.assertIn(b"private.py:1", page)
            self.assertNotIn(b"secret-sentinel", page)

    def test_verification_links(self):
        import re
        from implementations.python import development, function_coverage

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            shutil.copytree(selfhost.ROOT, root, ignore=selfhost.controlled.ignore)
            groups = {}
            rows = selfhost.specmake.index(root, interventions=groups)
            graph = selfhost.semantic.snapshot(root, rows)
            inventory = function_coverage.test_inventory(root, graph)
            # Compare the static inventory to the running suite's independent loader.
            suite = unittest.defaultTestLoader.discover(
                str(selfhost.ROOT / "tests/python")
            )
            expected = {t.id() for module in suite for cls in module for t in cls}
            self.assertEqual(set(inventory), expected)
            profile = "test_semantic.Graph.test_profile"
            self.assertEqual(inventory[profile]["requirements"], ["FR-15"])
            self.assertGreater(
                len(
                    inventory["test_semantic.Graph.test_provider_relink"][
                        "requirements"
                    ]
                ),
                1,
            )
            html = (root / "docs/coverage.html").read_text()
            section = html.split('<section id="tests">')[1].split("</section>")[0]
            tests = re.findall(
                r'<tr data-module="([^"]+)" data-status="([^"]+)">(.*?)</tr>', section
            )
            self.assertEqual(len(tests), len(expected))
            for module, status, row in tests:
                name = module + "." + re.search(r"<code>(.*?)</code>", row)[1]
                item = inventory[name]
                self.assertIn(f'/{item["path"]}#L{item["line"]}"', row)
                self.assertEqual(
                    status, "linked" if item["requirements"] else "unlinked"
                )
                self.assertEqual(
                    re.findall(r"handbook/fr\.html#(FR-\d+)", row),
                    sorted(item["requirements"]),
                )
            claims = development.assess(root, rows, groups)["requirements"]
            functions = selfhost.audit(root)["functions"]
            for key, claim in claims.items():
                direct = {t for t, v in inventory.items() if key in v["requirements"]}
                self.assertEqual(
                    direct,
                    {t for t in claim["tests"] if not t.startswith("validator:")},
                )
                for view, count in (
                    ("tests", len(direct)),
                    (
                        "functions",
                        sum(key in f["requirements"] for f in functions.values()),
                    ),
                ):
                    self.assertIn(f'href="#view={view}&amp;q={key}">{count} ', html)
            claims["FR-15"]["evidence"] = "stale"
            table, _ = function_coverage.requirement_rows(claims, functions, inventory)
            self.assertRegex(
                table, r'<tr data-status="unlinked">[^\n]*#FR-15"[^\n]*>stale<'
            )
            graph["edges"]["profile-regression"]["standing"] = "proposed"
            self.assertEqual(
                function_coverage.test_inventory(root, graph)[profile]["requirements"],
                [],
            )
            file = root / "tests/python/test_extra.py"
            file.write_text(
                "class Extra(unittest.TestCase):\n    def test_gap(self): pass\n    def helper(self): pass\n"
            )
            assessment = development.assess(root, rows, groups)
            self.assertEqual(assessment["suite"], "stale")
            self.assertEqual(
                assessment["test_inventory"]["test_extra.Extra.test_gap"][
                    "requirements"
                ],
                [],
            )
            self.assertNotIn("test_extra.Extra.helper", assessment["test_inventory"])
            with self.assertRaisesRegex(ValueError, "review coverage publication"):
                selfhost.specmake.plan(root)
            file.unlink()
            path = root / "tests/python/test_semantic.py"
            path.write_text(
                path.read_text()
                + "\nclass Another(unittest.TestCase):\n    def test_profile(self): pass\n"
            )
            with self.assertRaisesRegex(ValueError, "unresolved test"):
                development.assess(root, rows, groups)
            config = root / "metadata/development.json"
            data = json.loads(config.read_text())
            data["requirements"]["FR-15"].append([profile])
            config.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "semantic test links"):
                development.assess(root, rows, groups)

    def test_polyglot_semantic_inventory_and_symbols(self):
        from implementations.python import function_coverage, project, semantic, specmake

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "polyglot"
            root.mkdir()
            project.initialize(root, False)
            area = root / "specmake-data"
            with (root / "specmake.toml").open("a", encoding="utf-8") as cfg:
                cfg.write('\n[agents]\nlanguage = "haskell"\n[test]\ntarget = "shen"\ncommand = ["{python}", "-c", "pass"]\n')
            (area / "specifications/core.md").write_text("## FR-01 Ledger\nRule.\n", encoding="utf-8")
            (root / "test").mkdir()
            (root / "test/LedgerSpec.hs").write_text("prop_balance = True\n", encoding="utf-8")
            (root / "test/jit.shen").write_text("(define test-lower -> true)\n", encoding="utf-8")
            sem = {
                "version": "1",
                "nodes": {
                    "TEST-HS": {
                        "kind": "Test",
                        "regions": [{
                            "path": "test/LedgerSpec.hs",
                            "role": "body",
                            "ordinal": 0,
                            "suffix": "\n",
                            "text": "prop_balance = True",
                        }],
                    },
                    "TEST-SHEN": {
                        "kind": "Test",
                        "regions": [{
                            "path": "test/jit.shen",
                            "role": "body",
                            "ordinal": 0,
                            "suffix": "\n",
                            "text": "(define test-lower -> true)",
                        }],
                    },
                },
                "edges": [
                    {
                        "id": "v-hs",
                        "source": "TEST-HS",
                        "target": "FR-01",
                        "relation": "verifies",
                        "property": "whole@1",
                        "context": {"target": "haskell"},
                        "standing": "accepted",
                        "origin": "authored",
                        "basis": {"case": "fixture"},
                    },
                    {
                        "id": "v-shen",
                        "source": "TEST-SHEN",
                        "target": "FR-01",
                        "relation": "verifies",
                        "property": "whole@1",
                        "context": {"target": "shen"},
                        "standing": "accepted",
                        "origin": "authored",
                        "basis": {"case": "fixture"},
                    },
                ],
            }
            (area / "metadata/semantic.json").write_text(json.dumps(sem), encoding="utf-8")
            targets = function_coverage.active_targets(root)
            self.assertTrue({"*", "haskell", "shen"} <= targets)
            locations = {}
            rows = specmake.index(root, locations=locations)
            graph = semantic.snapshot(root, rows, locations=locations, audit=True)
            inv = function_coverage.test_inventory(root, graph)
            self.assertEqual(inv["TEST-HS"]["path"], "test/LedgerSpec.hs")
            self.assertEqual(inv["TEST-SHEN"]["requirements"], ["FR-01"])
            html, counts = function_coverage.symbol_rows(
                inv,
                "example/polyglot",
                {"test/LedgerSpec.hs", "test/jit.shen"},
                {"FR-01"},
            )
            self.assertIn("test/LedgerSpec.hs:1", html)
            self.assertIn("test/jit.shen:1", html)
            self.assertEqual(counts["test.LedgerSpec"], 1)
            self.assertEqual(counts["test.jit"], 1)
