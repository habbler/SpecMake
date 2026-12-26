"""Independent examples for stored verdicts and live semantic disagreements."""

import json
import subprocess
import unittest
from unittest.mock import patch

from implementations.python import receipts, revalidation


class Receipts(unittest.TestCase):
    def test_decisions(self):
        for protocol in ("command", "claim"):
            for result, code, expected in [
                ("passed", 0, "passed"),
                ("failed", 1, "failed"),
                ("passed", False, "unknown"),
                ("failed", True, "unknown"),
                ("failed", 0, "unknown"),
                ("passed", 1, "unknown"),
                ("unknown", None, "unknown"),
                (["passed"], 0, "unknown"),
                ("failed", 7, "failed" if protocol == "command" else "unknown"),
            ]:
                with self.subTest(protocol=protocol, result=result, code=code):
                    before = json.dumps(result)
                    with patch("builtins.open", side_effect=AssertionError), patch(
                        "subprocess.run", side_effect=AssertionError
                    ):
                        decision = receipts.decide(protocol, result, code)
                        self.assertEqual(decision, receipts.decide(protocol, result, code))
                    self.assertEqual(json.dumps(result), before)
                    self.assertEqual(decision.state, expected)
                    self.assertTrue(decision.reason)

    def test_claim_receipt(self):
        check = dict(fingerprint="a", basis={}, spec={}, values={})
        saved = dict(inputs="a", basis={}, validator={}, active={}, result="passed", exit_code=0)
        self.assertEqual(revalidation.receipt_state(check, saved), "passed")
        saved["exit_code"] = False
        self.assertEqual(revalidation.receipt_state(check, saved), "unknown")
        saved["inputs"] = "old"
        self.assertEqual(revalidation.receipt_state(check, saved), "stale")

    def test_equal_witness(self):
        witness = dict(input=1, expected=1, actual=1)
        for actual, expected in [(1, "unknown"), (True, "failed")]:
            witness["actual"] = actual
            out = json.dumps(dict(verdict="disagreement", witness=witness)).encode()
            process = subprocess.CompletedProcess([], 1, out)
            self.assertEqual(revalidation.verdict(process)[0], expected)
