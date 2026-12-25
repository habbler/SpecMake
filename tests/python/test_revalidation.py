import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import specmake


def edge(key, source, target, relation="assumes"):
    return dict(
        id=key,
        source=source,
        target=target,
        relation=relation,
        property="whole@1",
        context={},
        standing="accepted",
        origin="authored",
        basis={"rule": "AC-21"},
    )


class Revalidation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        shutil.copytree(specmake.ROOT / "examples/revalidation", self.root)
        self.semantic = self.root / "metadata/semantic.json"
        self.data = json.loads(self.semantic.read_text())
        self.receipts = self.root / "metadata/provenance/validators.json"

    def cli(self, *args, status=0):
        out = io.StringIO()
        with (
            patch.object(sys, "argv", ["specmake", "--project", str(self.root), *args]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(out),
        ):
            rc = specmake.main()
        self.assertEqual(rc, status, out.getvalue())
        return out.getvalue()

    def save(self):
        self.semantic.write_text(json.dumps(self.data))

    def plan(self):
        return json.loads(self.cli("revalidate"))

    def accept(self, key):
        token = self.cli("review", key).split("Review:")[1].splitlines()[0].split()[-1]
        self.cli(
            "review",
            key,
            "--accept",
            token,
            "--reason",
            "Fixture baseline checked against AC boundaries",
        )

    def test_boundary(self):
        self.cli("verify", "--affected")
        for key in ("FR-01", "FR-02"):
            self.accept(key)
        before = self.receipts.read_bytes()
        self.data["nodes"]["BR-01"]["properties"]["tolerance@1"] = 1
        self.save()
        with patch("subprocess.run", side_effect=AssertionError):
            plan = self.plan()
        self.assertEqual(before, self.receipts.read_bytes())
        self.assertIn("observations", plan["validators"]["balance"]["changes"])
        self.assertEqual(plan["validators"]["amount"]["action"], "retain")
        self.assertIn("amount current", self.cli("verify", "--affected", status=1))
        failure = self.plan()["validators"]["balance"]
        self.assertEqual(failure["action"], "repair")
        self.assertEqual(failure["witness"]["input"], [100, 99])
        candidate = self.root / "candidate.py"
        candidate.write_text("def accepts(d,c): return 0 <= d-c <= 1\n")
        self.cli("verify", "--affected", status=1)
        self.assertEqual(self.plan()["validators"]["balance"]["witness"]["input"], [100, 101])
        candidate.write_text("def accepts(d,c): return abs(d-c) <= 1\n")
        self.cli("verify", "--affected")
        req = self.plan()["requirements"]
        self.assertEqual(req["FR-01"]["review"], "stale")
        self.assertEqual(req["FR-01"]["action"], "request decision")
        self.assertFalse(req["FR-01"]["eligible"])
        self.assertTrue(req["FR-02"]["eligible"])

    def test_oracle(self):
        self.cli("verify")
        self.accept("FR-01")
        (self.root / "candidate.py").write_text("def accepts(d,c): return True\n")
        (self.root / "predicate.py").write_text("def within(d,c,t): return True\n")
        self.cli("verify", "--affected", status=1)
        self.assertEqual(self.plan()["validators"]["balance"]["witness"]["subject"], "predicate")
        (self.root / "check_balance.py").write_text("""print('{"verdict":"pass"}')""")
        self.cli("verify", "--affected")
        self.assertFalse(self.plan()["requirements"]["FR-01"]["eligible"])
        config = self.root / "specmake.toml"
        config.write_text(config.read_text().replace('version = "1"', 'version = "2"', 1))
        self.assertEqual(self.plan()["validators"]["balance"]["action"], "recheck")

    def test_unknown(self):
        self.cli("verify")
        self.accept("FR-01")
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("checker", 1)):
            self.cli("verify", "FR-01", status=1)
        self.assertFalse(self.plan()["requirements"]["FR-01"]["eligible"])
        for bad in [
            "raise SystemExit(1)",
            "print('pass')",
            """print('{"verdict":"pass","verdict":"pass"}')""",
        ]:
            (self.root / "check_balance.py").write_text(bad)
            self.cli("verify", "--affected", status=1)
            row = self.plan()["validators"]["balance"]
            self.assertEqual(row["state"], "unknown")
            self.assertIsNone(row["witness"])

    def test_support(self):
        self.cli("verify")
        self.data["edges"] = [edge("ab", "Balance", "Amount"), edge("ba", "Amount", "Balance")]
        self.save()
        with patch("subprocess.run", side_effect=AssertionError):
            self.cli("verify", "--affected", status=1)
        for row in self.plan()["validators"].values():
            self.assertEqual(row["action"], "request decision")
        self.data["edges"].pop()
        self.save()
        log = self.cli("verify", "FR-01")
        self.assertLess(log.index("running amount"), log.index("running balance"))
        self.assertEqual(self.plan()["requirements"]["FR-01"]["blocked_by"], ["FR-02"])
        self.accept("FR-02")
        self.accept("FR-01")
        self.assertTrue(self.plan()["requirements"]["FR-01"]["eligible"])
        (self.root / "amount.py").write_text("def valid(v): return True\n")
        self.assertIn("ab", self.plan()["validators"]["balance"]["reasons"][0])
        self.assertIn("balance blocked", self.cli("verify", "--affected", status=1))
        self.data["edges"] = [edge("dispute", "FR-01", "FR-02", "conflicts_with")]
        self.save()
        self.assertIn("disputed", self.plan()["validators"]["balance"]["reasons"][0])

    def test_switch(self):
        self.data["environment"] = {"switch": True}
        props = self.data["nodes"]["BR-01"]["properties"]
        props["other@1"] = 0
        q = self.data["reads"]["tolerance"]
        q["select"] = {
            "if": {"environment": "switch"},
            "equals": True,
            "then": q["select"],
            "else": {"node": "BR-01", "property": "other@1"},
        }
        self.save()
        self.cli("verify")
        self.data["environment"]["switch"] = False
        self.save()
        row = self.plan()["validators"]["balance"]
        self.assertEqual(row["action"], "retain")
        self.assertTrue(row["active_changed"])
        with patch("subprocess.run", side_effect=AssertionError):
            self.cli("verify", "--affected")
        props["tolerance@1"] = 1
        self.save()
        row = self.plan()["validators"]["balance"]
        self.assertFalse(row["active_changed"])
        self.assertEqual(row["action"], "retain")
        props["other@1"] = 1
        self.save()
        self.assertEqual(self.plan()["validators"]["balance"]["state"], "stale")
        del props["other@1"]
        self.save()
        self.assertEqual(self.plan()["validators"]["balance"]["state"], "blocked")
