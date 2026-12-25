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


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        shutil.copytree(specmake.ROOT / "examples/differential", self.root)
        self.file = self.root / "balance.json"
        self.spec = json.loads(self.file.read_text())
        self.ledger = self.root / "ledger.py"
        self.receipts = self.root / "metadata/provenance/validators.json"

    def cli(self, *args, rc=0):
        out = io.StringIO()
        with (
            patch.object(sys, "argv", ["specmake", "--project", str(self.root), *args]),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            status = specmake.main()
        self.assertEqual(status, rc, out.getvalue())
        return out.getvalue()

    def save(self):
        self.file.write_text(json.dumps(self.spec))

    def previous(self, reference=False):
        self.spec["targets"]["old"] = dict(
            version="1",
            command=["{python}", "-B", "previous.py"],
            files=["previous.py"],
            reference=reference,
        )
        self.save()

    def compare(self, *args, rc=0):
        return json.loads(self.cli("compare", "balance", *args, rc=rc))

    def receipt(self):
        return json.loads(self.receipts.read_text())["balance"]

    def test_single(self):
        report = self.compare()
        self.assertEqual(len(report["cases"]), 14)
        self.assertEqual(report["cases"]["100-99"]["actual"], {"candidate": True})
        self.assertFalse(self.receipts.exists())
        self.cli("verify", "--affected")
        self.assertEqual(self.receipt()["comparison"]["cases"], report["cases"])
        with patch("subprocess.run", side_effect=AssertionError):
            self.assertIn("current", self.cli("verify", "--affected"))
        before = self.receipts.read_bytes()
        malformed = json.loads(before)
        del malformed["balance"]["comparison"]["cases"]["100-99"]
        self.receipts.write_text(json.dumps(malformed))
        self.assertEqual(
            json.loads(self.cli("revalidate"))["validators"]["balance"]["state"], "unknown"
        )
        self.receipts.write_bytes(before)
        self.ledger.write_text(self.ledger.read_text() + "\n")
        self.assertEqual(
            json.loads(self.cli("revalidate"))["validators"]["balance"]["action"], "recheck"
        )

    def test_shared_error(self):
        self.previous()
        correct = self.ledger.read_text()
        self.ledger.write_text(correct.replace("abs(debit - credit)", "debit - credit"))
        self.cli("verify", rc=1)
        receipt = self.receipt()
        row = receipt["comparison"]["cases"]["100-102"]
        self.assertFalse(row["different"])
        self.assertEqual(row["failed"], ["candidate", "old"])
        self.assertEqual(row["actual"], {"candidate": True, "old": True})
        self.assertEqual(
            json.loads(self.cli("revalidate"))["validators"]["balance"]["action"], "repair"
        )
        token = row["fixture"]
        self.assertEqual(self.compare("--replay", token, rc=1)["cases"], {"100-102": row})
        self.ledger.write_text(correct)
        self.previous(reference=True)
        self.cli("verify", "--affected")
        before = self.receipts.read_bytes()
        replay = self.compare("--replay", token)
        self.assertEqual(replay["original"]["observed"], row["actual"])
        self.assertEqual(replay["cases"]["100-102"]["actual"], {"candidate": False, "old": True})
        self.assertEqual(before, self.receipts.read_bytes())
        data = json.loads(before)
        data["balance"]["fixtures"][token]["case"]["allowed"] = [True]
        self.receipts.write_text(json.dumps(data))
        with self.assertRaises(SystemExit):
            self.compare("--replay", token)

    def test_replacement(self):
        self.previous(reference=True)
        report = self.compare()
        self.assertEqual(report["result"], "passed")
        self.assertEqual(report["cases"]["100-102"]["reference_mismatches"], ["old"])
        self.assertTrue(report["cases"]["100-102"]["different"])
        self.previous()
        self.assertEqual(self.compare(rc=1)["cases"]["100-102"]["failed"], ["old"])
        self.spec["targets"]["candidate"]["reference"] = True
        self.spec["targets"]["old"]["reference"] = True
        self.save()
        with self.assertRaises(SystemExit):
            self.compare()

    def test_allowed(self):
        self.previous()
        case = {"input": [100, 102], "allowed": [False, True]}
        self.spec["examples"] = {"choice": case}
        self.save()
        (self.root / "oracle.py").write_text(
            "print(" + repr(json.dumps({"cases": {"choice": case}})) + ")"
        )
        row = self.compare()["cases"]["choice"]
        self.assertEqual(row["failed"], [])
        self.assertTrue(row["different"])
        self.assertIn("fixture", row)
        self.spec["targets"]["candidate"]["normalize"][1][1] = 0
        self.save()
        self.assertEqual(self.compare(rc=1)["cases"]["choice"]["failed"], ["candidate"])

    def test_inconclusive(self):
        oracle = self.root / "oracle.py"
        good = oracle.read_text()
        for bad in [
            "print('invalid')",
            "raise SystemExit(1)",
            "print('{\"cases\":{}}')",
            good.replace("d - limit <= c <= d + limit", "True"),
        ]:
            oracle.write_text(bad)
            report = self.compare(rc=1)
            self.assertEqual(report["result"], "unknown")
            self.assertEqual(report["errors"][0]["adapter"], "oracle")
        oracle.write_text(good)
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("comparison", 1)):
            self.cli("verify", rc=1)
        self.assertEqual(self.receipt()["result"], "unknown")
        self.assertIsNone(self.receipt()["witness"])
        self.spec["targets"]["candidate"]["normalize"].pop()
        self.save()
        report = self.compare(rc=1)
        self.assertEqual(report["result"], "unknown")
        self.assertEqual(report["errors"][0]["adapter"], "candidate")

    def test_scope(self):
        self.spec["oracle"]["files"].append("ledger.py")
        self.save()
        with self.assertRaises(SystemExit):
            self.compare()
        self.spec["oracle"]["files"].pop()
        self.save()
        original = subprocess.run

        def race(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[0][-1] == "oracle.py":
                self.ledger.write_text(self.ledger.read_text() + "\n")
            return result

        with patch("subprocess.run", side_effect=race), self.assertRaises(SystemExit):
            self.cli("verify")
        self.assertFalse(self.receipts.exists())

    def test_protected(self):
        path = self.root / "src"
        path.mkdir()
        (self.root / "oracle.py").rename(path / "oracle.py")
        self.spec["oracle"]["command"][-1] = "src/oracle.py"
        self.spec["oracle"]["files"] = ["src/oracle.py"]
        self.save()
        policy = dict(
            version=1,
            targets={
                "py": {
                    "dimensions": dict(language="python", architecture="domain", persistence="none")
                }
            },
            outputs={
                "x": dict(
                    path="src/oracle.py", owners=["py"], axes=["language"], validators=["balance"]
                )
            },
        )
        (self.root / "metadata/implementations.json").write_text(json.dumps(policy))
        with self.assertRaises(SystemExit):
            self.cli("repair", "plan")
