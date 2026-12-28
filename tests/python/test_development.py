import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from io import StringIO

from implementations.python import development, project, specmake


class Development(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        area = self.root / "specmake-data"
        self.meta = area / "metadata"
        (self.meta / "provenance").mkdir()
        (area / "targets/status.json").write_text('{"format":"development","output":"status.md"}')
        self.source = area / "specifications/a.md"
        self.source.write_text("## FR-01 Entry\nA\n## AC-01 Exact\nB\n")
        self.test = self.root / "verification.py"
        self.test.write_text("pass")
        self.config = {"evidence_inputs": ["verification.py"], "requirements": {
            "FR-01": ["verified", "Balanced", ["AC-01"], ["test_check.Entry.test_exact"]]},
            "milestones": [["Start", "Check entries", [], ["FR-01"]]]}
        (self.meta / "development.json").write_text(json.dumps(self.config))
        self.record = self.meta / "provenance/tests.json"
        self.receipt = dict(inputs=development.inputs(self.root, self.config, specmake.index(self.root)),
                            passed=["test_check.Entry.test_exact"], result="passed")
        self.record.write_text(json.dumps(self.receipt))
        self.accept()

    def accept(self):
        token = self.assess()["requirements"]["FR-01"]["token"]
        with patch("sys.stdout", new_callable=StringIO):
            development.review(self.root, specmake.index, "FR-01", token, "Checked exact amounts against AC-01")

    def test_record_refresh_cannot_approve(self):
        self.source.write_text(self.source.read_text().replace("Entry", "Changed"))
        self.receipt["inputs"] = development.inputs(self.root, self.config, specmake.index(self.root))
        self.record.write_text(json.dumps(self.receipt))
        data = self.assess()
        claim = data["requirements"]["FR-01"]
        self.assertEqual((claim["evidence"], claim["review"], claim["stage"]),
                         ("passed", "stale", "review required"))
        self.assertEqual(data["milestones"][0][2], "0/1")
        for html in (False, True):
            self.assertIn("FR-01 · contract review stale", development.report(data, html))
        self.accept()
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "verified")

    def test_acceptance_and_mapping(self):
        self.source.write_text(self.source.read_text() + "Additional case")
        self.assertEqual(self.assess()["requirements"]["FR-01"]["review"], "stale")
        self.source.write_text("## FR-01 Entry\nA\n## AC-01 Exact\nB\n")
        self.config["requirements"]["FR-01"][1] = "Different claim"
        (self.meta / "development.json").write_text(json.dumps(self.config))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["review"], "stale")

    def assess(self):
        groups = {}
        rows = specmake.index(self.root, interventions=groups)
        return development.assess(self.root, rows, groups)

    def test_views(self):
        data = self.assess()
        self.assertEqual(data["milestones"][0][1], "complete")
        with patch("sys.stdout", new_callable=StringIO) as out:
            development.console(data, "progress")
        report = specmake.plan(self.root)[self.root / "specmake-data/documentation/status.md"]
        for view in (report.decode(), development.report(data, html=True), out.getvalue()):
            self.assertIn("verified", view)
            self.assertIn("Balanced", view)

    def test_active_blockers(self):
        data = self.assess()
        data["work"] = {
            "OBL-01": dict(title="Done", state="resolved", blocked_by=[]),
            "OBL-02": dict(title="Ready", state="open", blocked_by=["OBL-01"]),
            "OBL-03": dict(title="Waiting", state="blocked", blocked_by=["OBL-01", "OBL-02"]),
        }

        def blockers():
            rows = next(rows for title, _, rows in development.tables(data)
                        if title == "Outstanding work")
            return {row[0]: row[3] for row in rows}

        self.assertEqual(blockers(), {"OBL-02": "", "OBL-03": "OBL-02"})
        data["work"]["OBL-01"]["state"] = "stale"
        data["work"]["OBL-02"]["state"] = "blocked"
        self.assertEqual(blockers()["OBL-03"], "OBL-01 OBL-02")

    def test_stale(self):
        self.test.write_text("raise Exception")
        self.assertEqual(self.assess()["suite"], "stale")
        self.assertEqual(self.assess()["requirements"]["FR-01"]["review"], "stale")
        self.test.write_text("pass")
        self.source.write_text("## FR-01 Entry\nChanged\n## AC-01 Exact\nB\n")
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")

    def test_blocker(self):
        folder = self.meta / "obligations"
        folder.mkdir()
        (folder / "OBL-01.json").write_text(json.dumps(dict(title="Review", kind="decision",
            question="Allow?", links={"scope": ["FR-01"]}, cases={"case": "One"}, escalate=False)))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")

        with self.assertRaisesRegex(ValueError, "blockers"):
            self.accept()

    def test_released_needs_review(self):
        self.config["requirements"]["FR-01"][0] = "released"
        (self.meta / "development.json").write_text(json.dumps(self.config))
        self.receipt["inputs"] = development.inputs(self.root, self.config, specmake.index(self.root))
        self.record.write_text(json.dumps(self.receipt))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")
        self.accept()
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "released")
        (self.meta / "provenance/reviews.json").unlink()
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")

    def test_missing(self):
        self.receipt["passed"] = []
        self.record.write_text(json.dumps(self.receipt))
        self.assertEqual(self.assess()["requirements"]["FR-01"]["stage"], "review required")
        self.source.write_text(self.source.read_text() + "## FR-02 New\n")
        self.assertEqual(self.assess()["requirements"]["FR-02"]["stage"], "unmapped")

    def test_deferred(self):
        path = self.meta / "development.json"
        self.config["deferred_milestones"] = ["Start"]
        path.write_text(json.dumps(self.config))
        self.assertEqual(self.assess()["milestones"][0][1], "review required")
        self.config["requirements"]["FR-01"][0] = "in progress"
        path.write_text(json.dumps(self.config))
        self.assertEqual(self.assess()["milestones"][0][1:3], ["deferred", "0/1"])
        self.config["deferred_milestones"] = ["Typo"]
        path.write_text(json.dumps(self.config))
        with self.assertRaisesRegex(ValueError, "unknown deferred"):
            self.assess()


class ScopedReview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        area = self.root / "specmake-data"
        self.meta = area / "metadata"
        (self.meta / "provenance").mkdir()
        (self.root / "tests/python").mkdir(parents=True)
        self.rules = area / "specifications/a.md"
        self.rules.write_text("## FR-01 First\nA\n## AC-01 Exact\nB\n## FR-02 Second\nC\n## AC-02 Other\nD\n")
        self.config = dict(test_links="semantic", evidence_inputs=["*.py"],
                           requirements={f"FR-0{i}": ["verified", str(i), [f"AC-0{i}"]] for i in (1, 2)})
        self.data = dict(version="1", nodes={}, edges=[])
        for i in (1, 2):
            self.node(f"f{i}", f"f{i}.py", "Function", f"def f{i}(): pass\n")
            self.node(f"T{i}", f"tests/python/test_{i}.py", "Test",
                      "class Checks(unittest.TestCase):\n    def test_ok(self): pass\n")
            self.edge(f"f{i}", "implements", f"FR-0{i}")
            self.edge(f"T{i}", "verifies", f"FR-0{i}")
        self.sync()

    def node(self, key, path, kind, body):
        (self.root / path).write_text(body)
        self.data["nodes"][key] = dict(kind=kind, regions=[dict(
            path=path, role="declaration", ordinal=0, suffix="\n", text=body[body.index("def "):].strip())])

    def edge(self, src, relation, dest):
        self.data["edges"].append(dict(id=f"e{len(self.data['edges'])}", source=src, target=dest,
            relation=relation, property="whole@1", context={}, standing="accepted",
            origin="authored", basis={"case": "fixture"}))

    def sync(self):
        (self.meta / "semantic.json").write_text(json.dumps(self.data))
        (self.meta / "development.json").write_text(json.dumps(self.config))
        record = dict(inputs=development.inputs(self.root, self.config, specmake.index(self.root)),
                      passed=[f"test_{i}.Checks.test_ok" for i in (1, 2)], result="passed")
        (self.meta / "provenance/tests.json").write_text(json.dumps(record))

    def claim(self, key="FR-01"):
        return development.assess(self.root, specmake.index(self.root), {})["requirements"][key]

    def test_scoped_review(self):
        # Test ownership alone does not turn an unrelated check into a suite dependency.
        owners = {"f1.py": "Ledger", "f2.py": "Other", "tests/python/test_2.py": "Ledger"}
        (self.meta / "relevance-evidence.json").write_text(json.dumps({"owners": owners}))
        self.config["evidence_inputs"].append("specmake-data/metadata/relevance-evidence.json")
        self.sync()
        first, second = self.claim()["token"], self.claim("FR-02")["token"]
        for path in ("f2.py", "tests/python/test_2.py"):
            file = self.root / path
            original = file.read_text()
            file.write_text(original + "# changed\n")
            self.assertEqual(self.claim()["token"], first)
            self.assertNotEqual(self.claim("FR-02")["token"], second)
            self.assertEqual(self.claim()["evidence"], "stale")
            file.write_text(original)
        self.config["requirements"]["FR-02"][1] = "Different"
        self.data["edges"][3]["basis"]["case"] = "elsewhere"
        self.sync()
        self.assertEqual(self.claim()["token"], first)
        self.assertNotEqual(self.claim("FR-02")["token"], second)

        owners["f2.py"] = "Ledger"
        (self.meta / "relevance-evidence.json").write_text(json.dumps({"owners": owners}))
        self.assertNotEqual(self.claim()["token"], first)
        grouped = self.claim()["token"]
        (self.root / "f2.py").write_text("def f2(): pass\n# component edit")
        self.assertNotEqual(self.claim()["token"], grouped)

    def test_review_closure(self):
        self.node("bridge", "bridge.py", "Function", "def bridge(): pass\n")
        self.edge("f1", "calls", "bridge")
        self.edge("bridge", "calls", "f2")
        self.edge("f2", "calls", "bridge")
        self.sync()
        first = self.claim()["token"]
        (self.root / "f2.py").write_text("def f2(): pass\n# changed")
        self.assertNotEqual(self.claim()["token"], first)
        self.data["edges"].pop(0)
        self.sync()
        first = self.claim()["token"]
        (self.root / "tests/python/test_2.py").write_text("class Checks(unittest.TestCase):\n    def test_ok(self): pass\n# edit")
        self.assertNotEqual(self.claim()["token"], first)
        self.assertTrue(self.claim()["wider_check_required"])

    def test_review_checklist(self):
        token = self.claim()["token"]
        with patch("sys.stdout", new_callable=StringIO):
            with self.assertRaisesRegex(ValueError, "cite"):
                development.review(self.root, specmake.index, "FR-01", token, "suite passed")
            development.review(self.root, specmake.index, "FR-01", token, "AC-01 exact match via test_1.Checks.test_ok")
        path = self.meta / "provenance/reviews.json"
        saved = path.read_bytes()
        (self.root / "f1.py").write_text("def f1(): pass\n# edit")
        with patch("sys.stdout", new_callable=StringIO) as out:
            development.review(self.root, specmake.index, "FR-01")
        self.assertIn("implementation:f1.py", out.getvalue())
        self.assertIn("specmake test FR-01", out.getvalue())
        self.assertEqual(path.read_bytes(), saved)
        self.sync()
        self.assertEqual(self.claim()["review"], "stale")
        with patch("sys.stdout", new_callable=StringIO), self.assertRaises(ValueError):
            development.review(self.root, specmake.index, "FR-01", token, "AC-01 test_1.Checks.test_ok")
        decision = json.loads(saved)
        decision["FR-01"]["inputs"] = self.claim()["token"]
        path.write_text(json.dumps(decision))
        self.assertEqual(self.claim()["review"], "stale")

    def test_review_shared_inputs(self):
        token = self.claim()["token"]
        for path in ("specmake.toml", "unassigned.py", "tools/record_checks.py", "ontology/semantic-index.json"):
            file = self.root / path
            file.parent.mkdir(exist_ok=True)
            original = file.read_bytes() if file.exists() else None
            if path.startswith("ontology"):
                from implementations.python import vocabulary
                file.write_bytes(vocabulary.PROFILE.read_bytes())
            else:
                file.write_bytes((original or b"") + b"\n# shared\n")
            self.assertNotEqual(token, self.claim()["token"], path)
            if original is None:
                file.unlink()
            else:
                file.write_bytes(original)
            self.assertEqual(token, self.claim()["token"])
        self.data["edges"][0]["basis"]["case"] = "new"
        self.sync()
        self.assertNotEqual(token, self.claim()["token"])

    def test_review_baseline_and_validator(self):
        checks = {"guard": dict(scope={"FR-01": {}}, fingerprint="one", state="passed")}
        rows = specmake.index(self.root)
        def token():
            return development.assess(self.root, rows, {}, checks)["requirements"]["FR-01"]["token"]
        first = token()
        checks["guard"]["fingerprint"] = "two"
        self.assertNotEqual(first, token())
        path = self.meta / "provenance/reviews.json"
        path.write_text(json.dumps({"FR-01": {"inputs": "legacy", "reason": "old"}}))
        with patch("sys.stdout", new_callable=StringIO) as out:
            development.review(self.root, specmake.index, "FR-01")
        self.assertIn("No comparable accepted manifest", out.getvalue())
        self.assertEqual(self.claim()["review"], "stale")

    def test_owned_templates_and_foreign_sources(self):
        (self.root / "src").mkdir()
        (self.root / "pkg").mkdir()
        (self.root / "handbook.html").write_text("<h1>Handbook</h1>\n")
        (self.root / "src/Posting.hs").write_text("module Posting where\n")
        (self.root / "pkg/__init__.py").write_text("# bootstrap\n")
        (self.root / "tests/python/test_unlinked.py").write_text("def helper(): pass\n")
        owners = {
            "f1.py": "Ledger",
            "f2.py": "Other",
            "handbook.html": "Reports",
            "src/Posting.hs": "Other",
            "pkg/__init__.py": "Reports",
            "tests/python/test_unlinked.py": "Reports",
        }
        (self.meta / "relevance-evidence.json").write_text(json.dumps({"owners": owners}))
        self.config["evidence_inputs"].extend([
            "handbook.html",
            "src/Posting.hs",
            "pkg/__init__.py",
            "specmake-data/metadata/relevance-evidence.json",
        ])
        self.sync()

        first, second = self.claim()["token"], self.claim("FR-02")["token"]
        (self.root / "handbook.html").write_text("<h1>Updated</h1>\n")
        self.assertEqual(self.claim()["token"], first)
        self.assertEqual(self.claim("FR-02")["token"], second)
        (self.root / "handbook.html").write_text("<h1>Handbook</h1>\n")

        owners["f2.py"] = "Reports"
        (self.meta / "relevance-evidence.json").write_text(json.dumps({"owners": owners}))
        first, second = self.claim()["token"], self.claim("FR-02")["token"]
        (self.root / "handbook.html").write_text("<h1>Updated</h1>\n")
        self.assertEqual(self.claim()["token"], first)
        self.assertNotEqual(self.claim("FR-02")["token"], second)
        (self.root / "handbook.html").write_text("<h1>Handbook</h1>\n")

        owners["f2.py"] = "Other"
        (self.meta / "relevance-evidence.json").write_text(json.dumps({"owners": owners}))
        first, second = self.claim()["token"], self.claim("FR-02")["token"]
        (self.root / "src/Posting.hs").write_text("module Posting where\n-- edit\n")
        self.assertEqual(self.claim()["token"], first)
        self.assertNotEqual(self.claim("FR-02")["token"], second)
        (self.root / "src/Posting.hs").write_text("module Posting where\n")

        for path in ("pkg/__init__.py", "tests/python/test_unlinked.py"):
            file = self.root / path
            original = file.read_text()
            file.write_text(original + "# edit\n")
            self.assertNotEqual(self.claim()["token"], first, path)
            self.assertNotEqual(self.claim("FR-02")["token"], second, path)
            file.write_text(original)

    def test_validator_runtime_note_preserves_review(self):
        checks = {
            "guard": dict(
                scope={"FR-01": {}},
                fingerprint="run-1",
                claim_fingerprint="static-1",
                state="passed",
            )
        }
        rows = specmake.index(self.root)
        token = development.assess(self.root, rows, {}, checks)["requirements"]["FR-01"]["token"]
        with patch.object(development.verification, "inspect", return_value=(checks, [])), \
                patch("sys.stdout", new_callable=StringIO):
            development.review(self.root, specmake.index, "FR-01", token, "AC-01 via test_1.Checks.test_ok")

        checks["guard"]["fingerprint"] = "run-2"
        checks["guard"]["state"] = "stale"
        checks["guard"]["runtime_note"] = "runtime mismatch: recorded cpython-312, active cpython-314"
        data = development.assess(self.root, rows, {}, checks)
        claim = data["requirements"]["FR-01"]
        self.assertEqual(claim["review"], "current")
        self.assertEqual(claim["evidence"], "stale")
        self.assertEqual(claim["stage"], "review required")
        self.assertIn(
            "Validator guard · stale (runtime mismatch: recorded cpython-312, active cpython-314)",
            development.summary(data),
        )

        checks["guard"]["claim_fingerprint"] = "static-2"
        data = development.assess(self.root, rows, {}, checks)
        self.assertEqual(data["requirements"]["FR-01"]["review"], "stale")

    def test_polyglot_validator_backed_scoped_reviews(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        project.initialize(root, False)
        area = root / "specmake-data"
        meta = area / "metadata"
        (meta / "provenance").mkdir()
        (root / "src").mkdir()
        (root / "test").mkdir()
        self.assertFalse((root / "tests/python").exists())
        self.assertFalse((meta / "provenance/tests.json").exists())

        toml = (root / "specmake.toml").read_text() + """
[validators.ledger]
kind = "test"
claim = "LedgerClaim"
target = "haskell"
version = "1"
assumptions = ["Haskell toolchain"]
command = ["sh", "-c", "printf '{\\"verdict\\":\\"pass\\"}\\n'"]
subjects = ["FR-01"]
inputs = ["src/Ledger.hs", "test/LedgerSpec.hs"]

[validators.runtime]
kind = "test"
claim = "RuntimeClaim"
target = "shen"
version = "1"
assumptions = ["Shen toolchain"]
command = ["sh", "-c", "printf '{\\"verdict\\":\\"pass\\"}\\n'"]
subjects = ["FR-02"]
inputs = ["src/jit.shen", "src/runtime.c", "test/jit.shen"]
"""
        (root / "specmake.toml").write_text(toml)
        (area / "specifications/a.md").write_text(
            "## FR-01 Ledger\nA\n## AC-01 Exact\nB\n## FR-02 Runtime\nC\n## AC-02 Fast\nD\n"
        )
        (root / "src/Ledger.hs").write_text("module Ledger where\npost = 1\n")
        (root / "test/LedgerSpec.hs").write_text("module LedgerSpec where\nspec = True\n")
        (root / "src/jit.shen").write_text("(define compile X -> X)\n")
        (root / "src/runtime.c").write_text("int run(void) { return 0; }\n")
        (root / "test/jit.shen").write_text("(define test-compile -> true)\n")

        owners = {
            "src/Ledger.hs": "Ledger",
            "test/LedgerSpec.hs": "Ledger",
            "src/jit.shen": "Runtime",
            "src/runtime.c": "Runtime",
            "test/jit.shen": "Runtime",
        }
        (meta / "relevance-evidence.json").write_text(json.dumps({"owners": owners}))
        dev_cfg = dict(
            test_links="semantic",
            evidence_inputs=["src/*", "test/*", "specmake-data/metadata/relevance-evidence.json"],
            requirements={
                "FR-01": ["verified", "Ledger", ["AC-01"]],
                "FR-02": ["verified", "Runtime", ["AC-02"]],
            },
        )
        (meta / "development.json").write_text(json.dumps(dev_cfg))

        sem = dict(
            version="1",
            nodes={
                "LedgerClaim": dict(kind="Claim", properties={"requirement": "FR-01"}),
                "RuntimeClaim": dict(kind="Claim", properties={"requirement": "FR-02"}),
                "fn-ledger": dict(
                    kind="Function",
                    regions=[dict(path="src/Ledger.hs", role="body", ordinal=0, suffix="\n", text="post = 1")],
                ),
                "TEST-LEDGER": dict(
                    kind="Test",
                    regions=[dict(path="test/LedgerSpec.hs", role="body", ordinal=0, suffix="\n", text="spec = True")],
                ),
                "fn-jit": dict(
                    kind="Function",
                    regions=[dict(path="src/jit.shen", role="body", ordinal=0, suffix="\n", text="(define compile X -> X)")],
                ),
                "fn-rt": dict(
                    kind="Function",
                    regions=[dict(path="src/runtime.c", role="body", ordinal=0, suffix="\n", text="int run(void) { return 0; }")],
                ),
                "TEST-RUNTIME": dict(
                    kind="Test",
                    regions=[dict(path="test/jit.shen", role="body", ordinal=0, suffix="\n", text="(define test-compile -> true)")],
                ),
            },
            edges=[
                dict(id="e0", source="fn-ledger", target="FR-01", relation="implements",
                     property="whole@1", context={"target": "haskell"}, standing="accepted",
                     origin="authored", basis={"case": "fixture"}),
                dict(id="e1", source="TEST-LEDGER", target="FR-01", relation="verifies",
                     property="whole@1", context={"target": "haskell"}, standing="accepted",
                     origin="authored", basis={"case": "fixture"}),
                dict(id="e2", source="fn-jit", target="FR-02", relation="implements",
                     property="whole@1", context={"target": "shen"}, standing="accepted",
                     origin="authored", basis={"case": "fixture"}),
                dict(id="e3", source="fn-rt", target="FR-02", relation="implements",
                     property="whole@1", context={"target": "shen"}, standing="accepted",
                     origin="authored", basis={"case": "fixture"}),
                dict(id="e4", source="TEST-RUNTIME", target="FR-02", relation="verifies",
                     property="whole@1", context={"target": "shen"}, standing="accepted",
                     origin="authored", basis={"case": "fixture"}),
            ],
            reads={
                "ledger_spec": dict(consumer="LedgerClaim", target="haskell", version="1",
                                    select=dict(node="FR-01", property="content@1")),
                "runtime_spec": dict(consumer="RuntimeClaim", target="shen", version="1",
                                     select=dict(node="FR-02", property="content@1")),
            },
        )
        (meta / "semantic.json").write_text(json.dumps(sem))

        def assess_poly():
            return development.assess(root, specmake.index(root), {})["requirements"]

        before = assess_poly()
        self.assertEqual(before["FR-01"]["evidence"], "missing")
        self.assertEqual(before["FR-02"]["evidence"], "missing")

        with patch("sys.stdout", new_callable=StringIO):
            development.verification.verify(root, specmake.index)

        after = assess_poly()
        self.assertEqual(after["FR-01"]["evidence"], "passed")
        self.assertEqual(after["FR-02"]["evidence"], "passed")
        self.assertIn("test:test/LedgerSpec.hs", after["FR-01"]["manifest"])
        self.assertNotIn("implementation:test/LedgerSpec.hs", after["FR-01"]["manifest"])
        self.assertNotIn("shared:test/LedgerSpec.hs", after["FR-01"]["manifest"])
        self.assertIn("test:test/jit.shen", after["FR-02"]["manifest"])

        with patch("sys.stdout", new_callable=StringIO):
            development.review(root, specmake.index, "FR-01", after["FR-01"]["token"],
                               "AC-01 verified via TEST-LEDGER")
            development.review(root, specmake.index, "FR-02", after["FR-02"]["token"],
                               "AC-02 verified via TEST-RUNTIME")

        reviewed = assess_poly()
        self.assertEqual((reviewed["FR-01"]["review"], reviewed["FR-01"]["stage"]), ("current", "verified"))
        self.assertEqual((reviewed["FR-02"]["review"], reviewed["FR-02"]["stage"]), ("current", "verified"))

        (root / "src/jit.shen").write_text("(define compile X -> X)\n\\\\ changed\n")
        (root / "test/jit.shen").write_text("(define test-compile -> true)\n\\\\ changed\n")

        updated = assess_poly()
        self.assertEqual(updated["FR-01"]["evidence"], "passed")
        self.assertEqual(updated["FR-01"]["review"], "current")
        self.assertEqual(updated["FR-01"]["stage"], "verified")
        self.assertEqual(updated["FR-02"]["evidence"], "stale")
        self.assertEqual(updated["FR-02"]["review"], "stale")
        self.assertEqual(updated["FR-02"]["stage"], "review required")
