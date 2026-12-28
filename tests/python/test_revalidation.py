import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from implementations.python import specmake, verification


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

    @contextlib.contextmanager
    def runtime(self, impl, tag, version_info, version, platform):
        fake_impl = types.SimpleNamespace(name=impl, cache_tag=tag)
        with (
            patch.object(sys, "implementation", fake_impl),
            patch.object(sys, "version_info", version_info),
            patch.object(sys, "version", version),
            patch.object(sys, "platform", platform),
        ):
            yield

    def set_balance_runtime(self, policy):
        config = self.root / "specmake.toml"
        lines = [
            line
            for line in config.read_text().splitlines()
            if not line.strip().startswith("runtime = ")
        ]
        idx = lines.index("[validators.balance]") + 1
        if policy is not None:
            lines.insert(idx, f'runtime = "{policy}"')
        config.write_text("\n".join(lines) + "\n")

    def test_runtime_compatible_policy(self):
        rt312 = ("cpython", "cpython-312", (3, 12, 16), "3.12.16 (main) [Clang]", "linux")
        rt314 = ("cpython", "cpython-314", (3, 14, 4), "3.14.4 (main) [GCC]", "darwin")
        with self.runtime(*rt312):
            self.cli("verify", "--affected")
            for key in ("FR-01", "FR-02"):
                self.accept(key)
        saved = json.loads(self.receipts.read_text())
        self.assertEqual(
            saved["balance"]["recorded_runtime"],
            ["cpython-312", "3.12.16 (main) [Clang]", "linux"],
        )
        self.assertEqual(saved["balance"]["basis"]["runtime"], "python>=3.10")
        with self.runtime(*rt314):
            plan = self.plan()
            self.assertEqual(plan["validators"]["balance"]["state"], "passed")
            self.assertEqual(plan["validators"]["balance"]["action"], "retain")
            self.assertTrue(plan["requirements"]["FR-01"]["eligible"])
            self.assertEqual(plan["requirements"]["FR-01"]["review"], "current")
            out = self.cli("verify", "--affected")
            self.assertIn("balance current", out)
        after = json.loads(self.receipts.read_text())
        self.assertEqual(
            after["balance"]["recorded_runtime"],
            ["cpython-312", "3.12.16 (main) [Clang]", "linux"],
        )

    def test_runtime_minor_and_exact_policies(self):
        rt312 = ("cpython", "cpython-312", (3, 12, 16), "3.12.16 (main) [Clang]", "linux")
        rt314 = ("cpython", "cpython-314", (3, 14, 4), "3.14.4 (main) [GCC]", "darwin")
        with self.runtime(*rt312):
            baseline_checks, _, _, _ = verification.inspect(self.root, specmake.index(self.root))
            baseline_claim_fp = baseline_checks["balance"]["claim_fingerprint"]
        for policy in ("minor", "exact"):
            with self.subTest(policy=policy):
                self.set_balance_runtime(policy)
                with self.runtime(*rt312):
                    self.cli("verify", "--affected")
                    for key in ("FR-01", "FR-02"):
                        self.accept(key)
                    checks312, _, _, _ = verification.inspect(
                        self.root, specmake.index(self.root)
                    )
                    self.assertEqual(checks312["balance"]["claim_fingerprint"], baseline_claim_fp)
                with self.runtime(*rt314):
                    checks314, _, _, _ = verification.inspect(
                        self.root, specmake.index(self.root)
                    )
                    self.assertEqual(checks314["balance"]["claim_fingerprint"], baseline_claim_fp)
                    plan = self.plan()
                    row = plan["validators"]["balance"]
                    self.assertEqual(row["state"], "stale")
                    self.assertEqual(row["action"], "recheck")
                    self.assertIn(
                        "runtime mismatch: recorded cpython-312 (3.12.16, linux), "
                        "active cpython-314 (3.14.4, darwin)",
                        row["reasons"][0],
                    )
                    self.assertEqual(plan["requirements"]["FR-01"]["review"], "current")
                    self.cli("verify", "--affected")
                    refreshed = self.plan()
                    self.assertTrue(refreshed["requirements"]["FR-01"]["eligible"])
                    self.assertEqual(refreshed["requirements"]["FR-01"]["review"], "current")

    def test_runtime_floor_invalid_policy_and_malformed_provenance(self):
        rt39 = ("cpython", "cpython-39", (3, 9, 18), "3.9.18 (main) [GCC]", "linux")
        with self.runtime(*rt39):
            plan = self.plan()
            self.assertEqual(plan["validators"]["balance"]["state"], "blocked")
            self.assertIn(
                "unsupported Python runtime (<3.10)",
                plan["validators"]["balance"]["reasons"],
            )
            self.cli("verify", "--affected", status=1)

        self.cli("verify", "--affected")
        for bad in (
            ["cpython-312"],
            ["cpython-39", "3.9.18 (main) [GCC]", "linux"],
            ["cpython-312", "not-a-version", "linux"],
            123,
        ):
            saved = json.loads(self.receipts.read_text())
            saved["balance"]["recorded_runtime"] = bad
            self.receipts.write_text(json.dumps(saved))
            self.assertEqual(self.plan()["validators"]["balance"]["state"], "unknown")

        self.set_balance_runtime("bogus")
        with self.assertRaisesRegex(ValueError, "invalid runtime policy"):
            verification.inspect(self.root, specmake.index(self.root))

    def test_runtime_non_python_target(self):
        rt312 = ("cpython", "cpython-312", (3, 12, 16), "3.12.16 (main) [Clang]", "linux")
        rt314 = ("cpython", "cpython-314", (3, 14, 4), "3.14.4 (main) [GCC]", "darwin")
        for q in self.data["reads"].values():
            if q.get("target") == "python":
                q["target"] = "*"
        self.save()
        config = self.root / "specmake.toml"
        out_lines = []
        in_balance = False
        for line in config.read_text().splitlines():
            stripped = line.strip()
            if stripped.startswith("["):
                in_balance = stripped == "[validators.balance]"
            if in_balance and stripped.startswith("target = "):
                out_lines.append('target = "haskell"')
            elif in_balance and stripped.startswith("command = "):
                out_lines.append(
                    'command = ["sh", "-c", "printf \'{\\"verdict\\":\\"pass\\"}\'"]'
                )
            else:
                out_lines.append(line)
        config.write_text("\n".join(out_lines) + "\n")
        with self.runtime(*rt312):
            self.cli("verify", "FR-01")
        saved = json.loads(self.receipts.read_text())
        self.assertEqual(saved["balance"]["basis"]["runtime"], "target:haskell:1")
        self.assertNotIn("recorded_runtime", saved["balance"])
        with self.runtime(*rt314):
            plan = self.plan()
            self.assertEqual(plan["validators"]["balance"]["state"], "passed")
            self.assertEqual(plan["validators"]["balance"]["action"], "retain")
            self.assertIsNone(plan["validators"]["balance"]["active_runtime"])
        saved["balance"]["recorded_runtime"] = ["cpython-312", "3.12.16 (main)", "linux"]
        self.receipts.write_text(json.dumps(saved))
        self.assertEqual(self.plan()["validators"]["balance"]["state"], "unknown")
