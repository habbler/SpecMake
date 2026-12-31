"""AC-73 through AC-75. Readiness coverage, repeated review additions and pre-PR summary."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import development, evidence_guidance, readiness, specmake

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "implementations/python/specmake.py"


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _workflow_step_script(name: str) -> str:
    lines = (ROOT / ".github/workflows/traceability.yml").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == f"- name: {name}")
    run_line = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    collected: list[str] = []
    for line in lines[run_line + 1:]:
        if line.strip() and not line.startswith("          "):
            break
        collected.append(line[10:] if line.startswith("          ") else "")
    return "\n".join(collected).rstrip() + "\n"


def _workflow_decision_writer() -> str:
    script = _workflow_step_script("Check pre-PR readiness with the trusted base verifier")
    start = script.index("<<'PY'\n") + len("<<'PY'\n")
    end = script.index("\nPY\n", start)
    return script[start:end] + "\n"


def _run_workflow_step(name: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    script = _workflow_step_script(name)
    return subprocess.run(
        ["bash", "-e", "-c", script],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(CLI), "--project", str(root), *args],
        capture_output=True,
        text=True,
        cwd=root,
        check=False,
    )


def _init_repo(root: Path, message: str) -> str:
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Tester")
    _git(root, "config", "user.email", "tester@example.invalid")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", message)
    return _git(root, "rev-parse", "HEAD")


def _framework_base(tmp: Path, *, name: str = "SpecMake") -> Path:
    root = tmp / "project"
    root.mkdir(parents=True)
    (root / "specmake.toml").write_text(
        f'[project]\nname = "{name}"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n\n'
        '[github]\nrepository = "habbler/SpecMake"\n',
        encoding="utf-8",
    )
    (root / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (root / "specs").mkdir()
    (root / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FM-01 Existing\nBase.\n\n## AC-01 Existing\nBase.\n",
        encoding="utf-8",
    )
    _write_json(root / "metadata/dependencies/trace.json", {"FM-01": ["FR-01"], "AC-01": ["FM-01"]})
    _write_json(
        root / "metadata/development.json",
        {
            "evidence_inputs": ["tests/python/test*.py", "metadata/claims.json", "tools/*.py"],
            "requirements": {"FR-01": ["implemented", "Legacy base scope.", ["AC-01"], ["test_case.Cases.test_base"]]},
            "milestones": [],
        },
    )
    (root / "tests/python").mkdir(parents=True)
    (root / "tests/python/test_case.py").write_text(
        "import unittest\n\nclass Cases(unittest.TestCase):\n"
        "    def test_base(self) -> None:\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    (root / "tools").mkdir()
    (root / "tools/evaluator.py").write_text("VERSION = 1\n", encoding="utf-8")
    return root


def _refresh_tests_receipt(root: Path) -> None:
    rows = specmake.index(root)
    config = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
    passed = ["test_case.Cases.test_base"]
    for path in sorted((root / "tests/python").glob("test_*.py")):
        tree = __import__("ast").parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, __import__("ast").ClassDef):
                for member in node.body:
                    if isinstance(member, __import__("ast").FunctionDef) and member.name.startswith("test"):
                        passed.append(f"{path.stem}.{node.name}.{member.name}")
    _write_json(
        root / "metadata/provenance/tests.json",
        {"inputs": development.inputs(root, config, rows), "result": "passed", "passed": sorted(set(passed))},
    )


def _add_new_fr(root: Path, *, acs: tuple[str, ...] = ("AC-02", "AC-03")) -> None:
    spec_lines = ["# Base\n\n## FR-01 Existing\nBase.\n\n## FM-01 Existing\nBase.\n\n## AC-01 Existing\nBase.\n"]
    trace = {"FM-01": ["FR-01"], "AC-01": ["FM-01"]}
    dev = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
    spec_lines.append("\n## FR-02 New behaviour\nNew.\n\n## FM-02 New contract\nNew.\n")
    trace["FR-02"] = ["FR-01"]
    trace["FM-02"] = ["FR-02"]
    for ac in acs:
        spec_lines.append(f"\n## {ac} New acceptance\nNew.\n")
        trace[ac] = ["FM-02"]
    (root / "specs/base.md").write_text("".join(spec_lines), encoding="utf-8")
    _write_json(root / "metadata/dependencies/trace.json", trace)
    dev["requirements"]["FR-02"] = [
        "implemented",
        "New delivered behaviour.",
        list(acs),
        [f"test_case.Cases.test_{ac.lower().replace('-', '_')}" for ac in acs],
    ]
    _write_json(root / "metadata/development.json", dev)


def _add_claim_checks(root: Path, *, claims: list[dict], passed: list[str] | None = None) -> Path:
    (root / "tests/python/test_case.py").write_text(
        "import unittest\n\nclass Cases(unittest.TestCase):\n"
        "    def test_base(self) -> None:\n        self.assertTrue(True)\n"
        "    def test_ac_02(self) -> None:\n        self.assertTrue(True)\n"
        "    def test_ac_03(self) -> None:\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    producers = {"runner": {"kind": "runner", "evaluator": "tools/evaluator.py"}}
    _write_json(
        root / "metadata/claims.json",
        {"version": 1, "producers": producers, "claims": claims},
    )
    _refresh_tests_receipt(root)
    eval_sha = evidence_guidance.outputs.sha((root / "tools/evaluator.py").read_bytes())
    test_sha = evidence_guidance.outputs.sha((root / "tests/python/test_case.py").read_bytes())
    observations: list[dict] = []
    ledger: dict[str, str] = {}
    for claim in claims:
        cid = str(claim["id"])
        ac = str(claim["case"])
        for obs in claim.get("observations", []):
            if not isinstance(obs, dict) or obs.get("kind") not in evidence_guidance.CONTROL_KINDS:
                continue
            obs_id = str(obs["id"])
            config = obs.get("config", {})
            run_id = f"run-{obs_id}"
            control = claim.get("faulty_control") if isinstance(claim.get("faulty_control"), dict) else {}
            intended = str(control.get("intended_reason") or "observable result differs")
            bindings = evidence_guidance.observation_binding_digests(root, obs)
            case_sha = next((v for k, v in bindings.items() if k.startswith("case:")), "")
            source_sha = next((v for k, v in bindings.items() if k.startswith("subject:")), "")
            record = {
                "observation_id": obs_id,
                "claim_id": cid,
                "kind": str(obs["kind"]),
                "run_id": run_id,
                "producer": str(obs["producer"]),
                "target": str(claim.get("target", "python")),
                "evaluator_sha256": eval_sha,
                "test_digests": {"tests/python/test_case.py": test_sha},
                "case_sha256": case_sha,
                "source_sha256": source_sha,
                "input_digests": bindings,
                "config_sha256": evidence_guidance.outputs.sha(evidence_guidance.canonical(config).encode()),
                "exit_code": 0,
                "good": {
                    "passed": True, "exit_code": 0, "stdout": "same", "stderr": "same",
                    "result": {"blockers": [], "fallback": []},
                },
                "faulty": {
                    "passed": False, "exit_code": 1, "reason": intended,
                    "stdout": "same", "stderr": "same",
                    "result": {"blockers": ["unexpected"], "fallback": []},
                },
            }
            if isinstance(control.get("test"), str):
                record["check"] = control["test"]
            observations.append(record)
            ledger[f"{obs['producer']}:{run_id}"] = evidence_guidance.observation_core_digest(record)
    _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": observations})
    ledger_path = root / ".build/trusted-ledger.json"
    _write_json(ledger_path, ledger)
    return ledger_path


def _simple_claims() -> list[dict]:
    expected = {"exit_code": 0, "result": {"blockers": [], "fallback": []}}
    return [
        {
            "id": "CLM-02",
            "title": "AC-02 behaviour",
            "requirement": "FR-02",
            "case": "AC-02",
            "target": "python",
            "expected_outcome": expected,
            "faulty_control": {"test": "test_case.Cases.test_ac_02", "intended_reason": "weakened assertion fails"},
            "observations": [{
                "id": "OBS-02", "kind": "control_comparison", "producer": "runner",
                "evaluator_path": "tools/evaluator.py",
                "test_paths": ["tests/python/test_case.py"],
                "config": {"claim": "CLM-02"},
                "case_path": "specs/base.md", "case_id": "AC-02",
                "subject": "tools/evaluator.py",
            }],
        },
        {
            "id": "CLM-03",
            "title": "AC-03 behaviour",
            "requirement": "FR-02",
            "case": "AC-03",
            "target": "python",
            "expected_outcome": expected,
            "faulty_control": {"test": "test_case.Cases.test_ac_03", "intended_reason": "weakened assertion fails"},
            "observations": [{
                "id": "OBS-03", "kind": "control_comparison", "producer": "runner",
                "evaluator_path": "tools/evaluator.py",
                "test_paths": ["tests/python/test_case.py"],
                "config": {"claim": "CLM-03"},
                "case_path": "specs/base.md", "case_id": "AC-03",
                "subject": "tools/evaluator.py",
            }],
        },
    ]


class ReadinessTests(unittest.TestCase):
    def test_uncovered_acceptance_blocks_and_controlled_claims_are_ready(self) -> None:
        """TEST-325 / AC-73: Empty/partial claims block naming uncovered ACs; frozen controls make ready."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _framework_base(Path(tmp))
            base = _init_repo(root, "base")
            _add_new_fr(root)
            _refresh_tests_receipt(root)
            _git(root, "add", ".")
            blocked = _run_cli(root, "next", "--readiness", "--baseline", base, "--json")
            self.assertEqual(blocked.returncode, 1, blocked.stderr)
            report = json.loads(blocked.stdout)
            self.assertEqual(report["overall"], "blocked")
            uncovered = [g for g in report["blocking_gaps"] if g["kind"] == "uncovered_acceptance"]
            self.assertEqual(sorted(g["ac"] for g in uncovered), ["AC-02", "AC-03"])
            self.assertEqual(report["base"], base)
            self.assertTrue(report["candidate_tree"])

            # Only one AC covered still blocks and names the other.
            ledger = _add_claim_checks(root, claims=_simple_claims()[:1])
            _git(root, "add", ".")
            partial = json.loads(_run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json").stdout)
            self.assertEqual(partial["overall"], "blocked")
            self.assertEqual(
                [g["ac"] for g in partial["blocking_gaps"] if g["kind"] == "uncovered_acceptance"],
                ["AC-03"],
            )

            # Empty configuration also blocks.
            _write_json(root / "metadata/claims.json", {"version": 1, "producers": {}, "claims": []})
            _refresh_tests_receipt(root)
            _git(root, "add", ".")
            empty = json.loads(_run_cli(root, "next", "--readiness", "--baseline", base, "--json").stdout)
            self.assertEqual(empty["overall"], "blocked")
            self.assertEqual(len(empty["blocking_gaps"]), 2)

            # Both claims with frozen expectation and rejected faulty control are ready.
            ledger = _add_claim_checks(root, claims=_simple_claims())
            _git(root, "add", ".")
            ready = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(ready.returncode, 0, ready.stdout + ready.stderr)
            data = json.loads(ready.stdout)
            self.assertEqual(data["overall"], "ready")
            self.assertEqual(data["blocking_gaps"], [])
            self.assertTrue(all(c["disposition"] == "supported" for c in data["coverage"]))
            self.assertTrue(all(c["expected_outcome"] for c in data["coverage"]))
            self.assertTrue(all(c["mapped_check"] for c in data["coverage"]))
            self.assertTrue(all(c["evidence_reference"] for c in data["coverage"]))

    def test_faulty_controls_payload_changes_and_trust_boundaries(self) -> None:
        """TEST-326 / AC-73: Faulty pass/crash and result-payload changes fail; trust/removal/exclusion block."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _framework_base(Path(tmp))
            base = _init_repo(root, "base")
            _add_new_fr(root, acs=("AC-02",))
            dev = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
            dev["requirements"]["FR-02"] = [
                "implemented", "New.", ["AC-02"], ["test_case.Cases.test_base"],
            ]
            _write_json(root / "metadata/development.json", dev)
            (root / "tests/python/test_case.py").write_text(
                "import unittest\n\nclass Cases(unittest.TestCase):\n"
                "    def test_base(self) -> None:\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            expected = {"exit_code": 0, "result": {"blockers": [], "fallback": []}}
            claim = {
                "id": "CLM-02",
                "title": "Payload promise",
                "requirement": "FR-02",
                "case": "AC-02",
                "target": "python",
                "expected_outcome": expected,
                "observations": [{
                    "id": "OBS-02",
                    "kind": "control_comparison",
                    "producer": "runner",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_case.py"],
                    "config": {"case": "payload"},
                    "case_path": "specs/base.md",
                    "case_id": "AC-02",
                    "subject": "tools/evaluator.py",
                }],
            }
            _write_json(
                root / "metadata/claims.json",
                {"version": 1, "producers": {"runner": {"kind": "runner", "evaluator": "tools/evaluator.py"}}, "claims": [claim]},
            )
            _refresh_tests_receipt(root)
            eval_sha = evidence_guidance.outputs.sha((root / "tools/evaluator.py").read_bytes())
            test_sha = evidence_guidance.outputs.sha((root / "tests/python/test_case.py").read_bytes())
            config_sha = evidence_guidance.outputs.sha(evidence_guidance.canonical({"case": "payload"}).encode())

            obs_spec = claim["observations"][0]
            bindings = evidence_guidance.observation_binding_digests(root, obs_spec)
            case_sha = next((v for k, v in bindings.items() if k.startswith("case:")), "")
            source_sha = next((v for k, v in bindings.items() if k.startswith("subject:")), "")

            def observation(run_id: str, *, good: dict, faulty: dict) -> dict:
                return {
                    "observation_id": "OBS-02",
                    "claim_id": "CLM-02",
                    "kind": "control_comparison",
                    "run_id": run_id,
                    "producer": "runner",
                    "target": "python",
                    "evaluator_sha256": eval_sha,
                    "test_digests": {"tests/python/test_case.py": test_sha},
                    "case_sha256": case_sha,
                    "source_sha256": source_sha,
                    "config_sha256": config_sha,
                    "exit_code": 0,
                    "good": good,
                    "faulty": faulty,
                }

            good = {"passed": True, "exit_code": 0, "stdout": "same", "stderr": "same", "result": {"blockers": [], "fallback": []}}
            faulty = {
                "passed": False, "exit_code": 1, "reason": "blockers changed",
                "stdout": "same", "stderr": "same", "result": {"blockers": ["unexpected"], "fallback": []},
            }
            rec = observation("good-run", good=good, faulty=faulty)
            ledger_path = root / ".build/trusted-ledger.json"
            _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [rec]})
            _write_json(ledger_path, {"runner:good-run": evidence_guidance.observation_core_digest(rec)})
            _git(root, "add", ".")
            ok = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger_path), "--json")
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

            # Changing only blockers or only fallback in the observed result is detected separately.
            for field, value in (("blockers", ["unexpected"]), ("fallback", ["ambiguous"])):
                altered = copy.deepcopy(good)
                altered["result"][field] = value
                bad_rec = observation(f"bad-{field}", good=altered, faulty=faulty)
                _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [bad_rec]})
                _write_json(ledger_path, {f"runner:bad-{field}": evidence_guidance.observation_core_digest(bad_rec)})
                _git(root, "add", ".")
                result = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger_path), "--json")
                self.assertEqual(result.returncode, 1, field)
                self.assertIn("frozen expectation", json.dumps(json.loads(result.stdout)["blocking_gaps"]))

            # Faulty control passing or crashing is inconclusive.
            for label, bad_faulty in (
                ("pass", {**faulty, "passed": True, "exit_code": 0}),
                ("crash", {**faulty, "crashed": True, "reason": "crash"}),
            ):
                rec = observation(f"faulty-{label}", good=good, faulty=bad_faulty)
                _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [rec]})
                _write_json(ledger_path, {f"runner:faulty-{label}": evidence_guidance.observation_core_digest(rec)})
                _git(root, "add", ".")
                result = json.loads(_run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger_path), "--json").stdout)
                self.assertEqual(result["overall"], "blocked", label)
                self.assertTrue(any(word in json.dumps(result["blocking_gaps"]).lower() for word in ("inconclusive", "passed instead of failing", "crashed")))

            # Restore good record; changing the test assertion invalidates the old receipt.
            _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [rec]})
            _write_json(ledger_path, {"runner:good-run": evidence_guidance.observation_core_digest(rec)})
            _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [rec]})
            # Restore original good observation from ledger helper.
            rec_good = observation("good-run", good=good, faulty=faulty)
            _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [rec_good]})
            _write_json(ledger_path, {"runner:good-run": evidence_guidance.observation_core_digest(rec_good)})
            test_path = root / "tests/python/test_case.py"
            original_test = test_path.read_text(encoding="utf-8")
            test_path.write_text(original_test.replace("self.assertTrue(True)", "self.assertIsNotNone(True)"), encoding="utf-8")
            _git(root, "add", ".")
            stale = json.loads(_run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger_path), "--json").stdout)
            self.assertEqual(stale["overall"], "blocked")
            self.assertIn("stale", json.dumps(stale["blocking_gaps"]).lower())
            test_path.write_text(original_test, encoding="utf-8")

            # Candidate-authored ledger in the candidate tree is rejected.
            _write_json(root / "trusted-ledger.json", {"runner:good-run": evidence_guidance.observation_core_digest(rec_good)})
            _git(root, "add", ".")
            own_ledger = json.loads(_run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(root / "trusted-ledger.json"), "--json").stdout)
            self.assertEqual(own_ledger["overall"], "blocked")
            self.assertIn("untrusted_ledger", [g["kind"] for g in own_ledger["blocking_gaps"]])
            _git(root, "rm", "--cached", "trusted-ledger.json")
            (root / "trusted-ledger.json").unlink()

            # Candidate claims an exclusion: untrusted until independently present in baseline.
            claims = json.loads((root / "metadata/claims.json").read_text(encoding="utf-8"))
            claims["exclusions"] = [{
                "requirement": "FR-02", "case": "AC-02", "target": "python",
                "reason": "skip it", "authority": "implementer",
                "scope": {"requirement": "FR-02", "ac": "AC-02", "target": "python"},
            }]
            _write_json(root / "metadata/claims.json", claims)
            _git(root, "add", ".")
            excluded = json.loads(_run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger_path), "--json").stdout)
            self.assertEqual(excluded["overall"], "blocked")
            self.assertIn("unapproved_exclusion", [g["kind"] for g in excluded["blocking_gaps"]])

            # F2: compare_controls rejects weak reasons, exit-status-only faulty payloads,
            # descriptive string expectations against dicts, and missing expected top-level keys.
            base_expected = {"exit_code": 0, "result": {"blockers": [], "fallback": []}}
            for label, exp, g_case, f_case, reason in (
                ("whitespace-reason", base_expected, good, {**faulty, "reason": "   "}, "blockers changed"),
                ("reverse-substring", base_expected, good, {**faulty, "reason": "a"}, "blockers changed"),
                ("exit-only-faulty", base_expected, good, {"passed": False, "exit_code": 1}, None),
                ("string-expected-dict-result", "descriptive promise", good, faulty, None),
                ("missing-top-level-key", {**base_expected, "extra_field": "required"}, good, faulty, None),
            ):
                cmp_result = evidence_guidance.compare_controls(exp, g_case, f_case, intended_reason=reason)
                self.assertNotEqual(cmp_result["status"], "supported", label)

            # F2: inspect_readiness blocks a control_comparison claim citing an unmapped test name.
            claims["exclusions"] = []
            claims["claims"][0]["faulty_control"] = {
                "test": "test_case.Cases.test_unmapped",
                "intended_reason": "blockers changed",
            }
            _write_json(root / "metadata/claims.json", claims)
            unmapped_rec = observation("unmapped-check", good=good, faulty=faulty)
            unmapped_rec["check"] = "test_case.Cases.test_unmapped"
            unmapped_rec["control_sha256"] = evidence_guidance.outputs.sha(
                evidence_guidance.canonical(claims["claims"][0]["faulty_control"]).encode()
            )
            _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [unmapped_rec]})
            _write_json(ledger_path, {"runner:unmapped-check": evidence_guidance.observation_core_digest(unmapped_rec)})
            _git(root, "add", ".")
            unmapped = readiness.inspect_readiness(root, specmake.index, baseline=base, ledger_path=ledger_path)
            self.assertEqual(unmapped["overall"], "blocked")
            self.assertTrue(unmapped["blocking_gaps"])

    def test_staged_snapshot_unstaged_edits_invalid_inputs_and_determinism(self) -> None:
        """TEST-327 / AC-75: Staged snapshot controls local/CI parity; unstaged edits flagged; invalid exits 2."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _framework_base(Path(tmp))
            base = _init_repo(root, "base")
            _add_new_fr(root)
            ledger = _add_claim_checks(root, claims=_simple_claims())
            _git(root, "add", ".")
            # Unstaged edit changes claims/config, but staged snapshot remains ready.
            claims_path = root / "metadata/claims.json"
            staged_bytes = claims_path.read_bytes()
            claims_path.write_text('{"version":1,"producers":{},"claims":[]}\n', encoding="utf-8")
            local = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(local.returncode, 0, local.stdout + local.stderr)
            local_data = json.loads(local.stdout)
            self.assertTrue(local_data["unstaged_differences"])
            self.assertTrue(local_data["staged"])
            self.assertEqual(local_data["overall"], "ready")
            # Candidate commit of the same staged tree gives same decision.
            tree = _git(root, "write-tree")
            ci = _run_cli(root, "next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--ledger", str(ledger), "--json")
            self.assertEqual(ci.returncode, 0, ci.stdout + ci.stderr)
            ci_data = json.loads(ci.stdout)
            self.assertEqual(ci_data["candidate_tree"], local_data["candidate_tree"])
            self.assertEqual(ci_data["overall"], local_data["overall"])
            self.assertEqual(ci_data["blocking_gaps"], local_data["blocking_gaps"])
            self.assertFalse(ci_data["staged"])
            claims_path.write_bytes(staged_bytes)
            # Repeated identical runs give identical JSON.
            one = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            two = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(one.stdout, two.stdout)
            # Missing baseline refuses ambiguous comparison with exit 2.
            missing = _run_cli(root, "next", "--readiness", "--json")
            self.assertEqual(missing.returncode, 2)
            self.assertEqual(json.loads(missing.stdout)["overall"], "invalid")
            # Direct ambiguous inputs are invalid.
            invalid = readiness.inspect_readiness(root, specmake.index, baseline=base, candidate=base, staged=True)
            self.assertEqual(invalid["overall"], "invalid")

            # F1: explicit candidate_tree is evaluated even when the repo index is reset to clean base.
            _write_json(root / "metadata/claims.json", {"version": 1, "producers": {}, "claims": []})
            _git(root, "add", ".")
            broken_tree = _git(root, "write-tree")
            _git(root, "reset", "--hard", base)
            tree_check = readiness.inspect_readiness(
                root, specmake.index, baseline=base, candidate_tree=broken_tree, ledger_path=ledger
            )
            self.assertEqual(tree_check["overall"], "blocked")
            self.assertEqual(tree_check["candidate_tree"], broken_tree)
            ambiguous_cli = _run_cli(
                root, "next", "--readiness", "--baseline", base,
                "--candidate", base, "--candidate-tree", broken_tree, "--json",
            )
            self.assertEqual(ambiguous_cli.returncode, 2)
            self.assertEqual(json.loads(ambiguous_cli.stdout)["overall"], "invalid")

            # F5: public_readiness preserves FR/AC IDs, scrubs filesystem paths, and strips subtest params.
            sanitized = readiness.public_readiness({
                "_root": "/workspace/secret-repo",
                "overall": "blocked",
                "blocking_gaps": [{
                    "requirement": "FR-02", "ac": "AC-02", "target": "python", "kind": "uncovered_acceptance",
                    "reason": "FR-02/AC-02 failed at /tmp/secret/file.py and /workspace/secret-repo/src/a.py",
                }],
                "coverage": [{
                    "claim": "CLM-02", "requirement": "FR-02", "ac": "AC-02", "target": "python",
                    "mapped_check": "test_case.Cases.test_ac_02 [param=secret]",
                    "evidence_reference": "observation:OBS-02:run-1 [param=secret]",
                    "disposition": "supported",
                    "reason": "ok for FR-02/AC-02",
                }],
            })
            gap_reason = sanitized["blocking_gaps"][0]["reason"]
            self.assertIn("FR-02/AC-02", gap_reason)
            self.assertNotIn("FR-02<path>", gap_reason)
            self.assertNotIn("/tmp/secret/file.py", gap_reason)
            self.assertNotIn("/workspace/secret-repo", gap_reason)
            self.assertIn("<path>", gap_reason)
            cov_item = sanitized["coverage"][0]
            self.assertNotIn("[param=secret]", str(cov_item["mapped_check"]))
            self.assertNotIn("[param=secret]", str(cov_item["evidence_reference"]))

    def test_growth_categories_thresholds_renames_binary_and_metrics(self) -> None:
        """TEST-328 / AC-75: Implementation/generated split, thresholds, renames, binary and unavailable timing."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _framework_base(Path(tmp))
            (root / "implementations/python").mkdir(parents=True)
            (root / "implementations/python/a.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "implementations/python/old_name.py").write_text("OLD = 1\n", encoding="utf-8")
            _init_repo(root, "base")
            (root / "implementations/python/a.py").write_text("VALUE = 1\n" + "A = 1\n" * 1063, encoding="utf-8")
            (root / "implementations/python/b.py").write_text("B = 1\n" * 1258, encoding="utf-8")
            (root / "documentation").mkdir()
            (root / "documentation/status.md").write_text("line\n" * 8000, encoding="utf-8")
            _git(root, "mv", "implementations/python/old_name.py", "implementations/python/new_name.py")
            (root / "binary.bin").write_bytes(b"\x00\x01\x02")
            _git(root, "add", ".")
            report = readiness.inspect_readiness(root, specmake.index, baseline=_git(root, "rev-parse", "HEAD"), candidate_tree=_git(root, "write-tree"))
            growth = report["growth"]
            self.assertEqual(growth["categories"]["implementation"]["added"], 2321)
            self.assertEqual(growth["categories"]["generated"]["added"], 8000)
            self.assertEqual(growth["categories"]["implementation"]["files"], 3)  # rename counted once
            warnings = growth["warnings"]
            self.assertEqual(len([w for w in warnings if w["kind"] == "implementation_file_growth"]), 2)
            self.assertEqual(len([w for w in warnings if w["kind"] == "implementation_change_growth"]), 1)
            self.assertTrue(growth["binary_or_unavailable"])
            self.assertEqual(report["overall"], "ready")
            self.assertTrue(report["unavailable_measurements"])
            self.assertIsNone(report["measurements"]["verification_time"])
            self.assertTrue(any(item["measurement"] in ("verification_time", "timing") for item in report["unavailable_measurements"]))

            # 500 added per file with tests/fixtures growth triggers no size warning.
            (root / "implementations/python/a.py").write_text("VALUE = 1\n" + "A = 1\n" * 500, encoding="utf-8")
            (root / "implementations/python/b.py").write_text("B = 1\n" * 500, encoding="utf-8")
            (root / "documentation/status.md").unlink()
            (root / "tests/fixtures").mkdir(parents=True)
            (root / "tests/fixtures/big.txt").write_text("fixture\n" * 1000, encoding="utf-8")
            _git(root, "add", "-A")
            report2 = readiness.inspect_readiness(root, specmake.index, baseline=_git(root, "rev-parse", "HEAD"), candidate_tree=_git(root, "write-tree"))
            self.assertEqual(report2["growth"]["warnings"], [])
            self.assertGreater(report2["growth"]["categories"]["fixtures"]["added"], 0)

    def test_repeated_review_additions_and_shared_decision_counting(self) -> None:
        """TEST-329 / AC-74: 39 added sentence group, two matches/whitespace ignored, shared decision counted once."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "renewals"
            root.mkdir()
            (root / "specmake.toml").write_text(
                '[project]\nname = "Group"\nschema = 1\nworkspace = "."\n\n[sources]\nsections = ["specs/*.md"]\n',
                encoding="utf-8",
            )
            (root / "specs").mkdir()
            (root / "src").mkdir()
            (root / "src/shared.py").write_text("X = 1\n", encoding="utf-8")
            (root / "tests/python").mkdir(parents=True)
            lines = ["# S\n"]
            trace: dict[str, list[str]] = {}
            dev: dict[str, list] = {}
            test_lines = ["import unittest\n\nclass T(unittest.TestCase):\n"]
            passed = []
            for i in range(1, 40):
                fr, fm, ac, tn = f"FR-{i:02d}", f"FM-{i:02d}", f"AC-{i:02d}", f"test_{i:02d}"
                lines.append(f"\n## {fr} R{i}\n\n## {fm} F{i}\n\n## {ac} A{i}\n")
                trace[fm] = [fr]
                trace[ac] = [fm]
                dev[fr] = ["verified", f"scope {i}", [ac], [f"test_b.T.{tn}"]]
                test_lines.append(f"    def {tn}(self): self.assertTrue(True)\n")
                passed.append(f"test_b.T.{tn}")
            (root / "specs/all.md").write_text("".join(lines), encoding="utf-8")
            (root / "tests/python/test_b.py").write_text("".join(test_lines), encoding="utf-8")
            _write_json(root / "metadata/dependencies/trace.json", trace)
            _write_json(
                root / "metadata/development.json",
                {"evidence_inputs": ["src/*.py", "tests/python/test*.py"], "requirements": dev, "milestones": []},
            )
            rows = specmake.index(root)
            cfg = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
            _write_json(
                root / "metadata/provenance/tests.json",
                {"inputs": development.inputs(root, cfg, rows), "result": "passed", "passed": passed},
            )
            prior = {
                f"FR-{i:02d}": {
                    "inputs": "old",
                    "reason": f"Distinct prior rationale {i * 13} for AC-{i:02d} using test_b.T.test_{i:02d}.",
                }
                for i in range(1, 40)
            }
            (root / "src/shared.py").write_text("X = 2\n", encoding="utf-8")
            rows = specmake.index(root)
            _write_json(
                root / "metadata/provenance/tests.json",
                {"inputs": development.inputs(root, cfg, rows), "result": "passed", "passed": passed},
            )
            sentence = (
                "This identical added explanation has more than eight words and cites varying "
                "AC-02 and test_b.T.test_02 details."
            )
            current = {
                fr: {"inputs": "new", "reason": old["reason"] + " " + sentence}
                for fr, old in prior.items()
            }
            _write_json(root / "metadata/provenance/reviews.json", current)
            report = evidence_guidance.inspect_renewals(root, specmake.index, prior_reviews=prior)
            additions = [g for g in report["advisory_groups"] if g["kind"] == "repeated_reason_addition"]
            self.assertEqual(len(additions), 1)
            group = additions[0]
            self.assertEqual(group["count"], 39)
            self.assertEqual(len(group["affected_ids"]), 39)
            self.assertEqual(group["manifest_origin"], "reviews.json")
            self.assertTrue(group["fingerprint"])
            self.assertEqual(len(group["excerpt"]), len(group["excerpt"]))

            # Two matches, unchanged common text and whitespace edits produce no new group.
            subset = {k: current[k] for k in list(current)[:2]}
            _write_json(root / "metadata/provenance/reviews.json", subset)
            two = evidence_guidance.inspect_renewals(root, specmake.index, prior_reviews=prior)
            self.assertEqual([g for g in two["advisory_groups"] if g["kind"] == "repeated_reason_addition"], [])
            whitespace = {
                fr: {"inputs": "new", "reason": "  ".join(old["reason"].split()) + "\n\n"}
                for fr, old in prior.items()
            }
            _write_json(root / "metadata/provenance/reviews.json", whitespace)
            ws = evidence_guidance.inspect_renewals(root, specmake.index, prior_reviews=prior)
            self.assertEqual([g for g in ws["advisory_groups"] if g["kind"] == "repeated_reason_addition"], [])

            # Three decisions across manifests, one shared by 100 FRs: count 3, list FRs separately.
            preservation = {
                "version": 2,
                "bindings": {},
                "decisions": {
                    "old-shared": {
                        "version": 2, "plan": "p", "authority": "A", "evidence": "E", "execution": "x",
                        "reason": "Original shared rationale for entries.",
                        "entries": {"shared:a.py": ["old", "new"]},
                        "consumers": {f"FR-{i:02d}": {} for i in range(1, 101)},
                    }
                },
            }
            _write_json(root / "metadata/provenance/preservation.json", {
                "version": 2,
                "bindings": {},
                "decisions": {
                    "new-shared": {
                        "version": 2, "plan": "p", "authority": "A", "evidence": "E", "execution": "x",
                        "reason": "Original shared rationale for entries. " + sentence,
                        "entries": {"shared:a.py": ["old", "new"]},
                        "consumers": {f"FR-{i:02d}": {} for i in range(1, 101)},
                    }
                },
            })
            individual = {
                "FR-01": {"inputs": "new", "reason": prior["FR-01"]["reason"] + " " + sentence},
                "FR-02": {"inputs": "new", "reason": prior["FR-02"]["reason"] + " " + sentence},
            }
            _write_json(root / "metadata/provenance/reviews.json", individual)
            # Baseline snapshot directory with old reviews/preservation/development.
            base_dir = Path(tmp) / "base_snapshot"
            base_dir.mkdir()
            (base_dir / "specmake.toml").write_text(
                '[project]\nname = "Group"\nschema = 1\nworkspace = "."\n\n[sources]\nsections = ["specs/*.md"]\n',
                encoding="utf-8",
            )
            _write_json(base_dir / "metadata/provenance/preservation.json", preservation)
            _write_json(base_dir / "metadata/provenance/reviews.json", {
                "FR-01": prior["FR-01"], "FR-02": prior["FR-02"],
            })
            _write_json(base_dir / "metadata/development.json", cfg)
            _write_json(base_dir / "metadata/dependencies/trace.json", trace)
            shared_report = evidence_guidance.inspect_renewals(
                root,
                specmake.index,
                baseline="base",
                candidate_root=root,
                baseline_root=base_dir,
                revision="candidate",
                dirty=False,
            )
            shared_groups = [g for g in shared_report["advisory_groups"] if g["kind"] == "repeated_reason_addition"]
            self.assertEqual(len(shared_groups), 1)
            sg = shared_groups[0]
            self.assertEqual(sg["count"], 3)
            self.assertEqual(sg["manifest_origin"], "mixed")
            self.assertEqual(len(sg["requirements"]), 100)
            self.assertEqual(len(sg["requirements_by_decision"]["new-shared"]), 100)
            self.assertIn("preservation.json", sg["origins"])

            # Missing baseline is unknown comparison coverage, never reported as zero findings.
            missing = evidence_guidance.inspect_renewals(root, specmake.index, baseline=None)
            self.assertEqual(missing["baseline_status"], "missing_prior_snapshot")
            self.assertEqual(missing["comparison_coverage"]["status"], "unknown")
            self.assertTrue(missing["comparison_coverage"]["unknown"])

    def test_admission_shares_decision_and_verifier_cannot_self_authorize(self) -> None:
        """TEST-330 / AC-73: Pure decision is shared; candidate verifier edits require independent authority."""
        state = {
            "schema_version": 1,
            "blocking_gaps": [{
                "requirement": "FR-02", "ac": "AC-02", "kind": "uncovered_acceptance",
                "reason": "no claim", "next_action": {"summary": "add claim", "command": None},
            }],
            "advisory_groups": [],
            "growth": {"warnings": []},
        }
        decided = readiness.decide(state)
        self.assertEqual(decided["overall"], "blocked")
        self.assertEqual(decided["next_actions"][0]["priority"], "blocking")
        with tempfile.TemporaryDirectory() as tmp:
            root = _framework_base(Path(tmp))
            base = _init_repo(root, "base")
            # Baseline already has the readiness verifier; candidate modifies it to self-authorize.
            (root / "implementations/python").mkdir(parents=True)
            (root / "implementations/python/readiness.py").write_text("# verifier v1\n", encoding="utf-8")
            _git(root, "add", ".")
            _git(root, "commit", "-qm", "verifier base")
            verifier_base = _git(root, "rev-parse", "HEAD")
            (root / "implementations/python/readiness.py").write_text("# verifier v2 always ready\n", encoding="utf-8")
            _git(root, "add", ".")
            report = readiness.inspect_readiness(root, specmake.index, baseline=verifier_base)
            kinds = [g["kind"] for g in report["blocking_gaps"]]
            self.assertIn("verifier_self_authorization", kinds)
            # write_controller_handoff only pins changed protected paths, never both-absent ones.
            cand_tree = _git(root, "write-tree")
            decision_path = Path(tmp) / "handoff-decision.json"
            handoff_path = Path(tmp) / "handoff.json"
            _write_json(decision_path, {
                "version": 1, "base": verifier_base, "candidate_tree": cand_tree,
                "overall": "ready", "blocking_gaps": [],
            })
            handoff = readiness.write_controller_handoff(
                decision_path, handoff_path,
                base=verifier_base, candidate_tree=cand_tree, repo=root,
            )
            self.assertEqual(
                handoff["authorized_verifier_paths"],
                {"implementations/python/readiness.py": evidence_guidance.outputs.sha(
                    (root / "implementations/python/readiness.py").read_bytes()
                )},
            )

    def test_enrolled_claim_changes_controls_and_verifier_authorization(self) -> None:
        """TEST-331 / AC-73: Changed expectations/controls, missing authority and verifier updates are bounded."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            # Enrolled baseline claim with a real good/faulty observation and ledger.
            root = _framework_base(tmp_path / "enrolled")
            _add_new_fr(root, acs=("AC-02",))
            dev = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
            dev["requirements"]["FR-02"] = ["implemented", "New.", ["AC-02"], ["test_case.Cases.test_ac_02"]]
            _write_json(root / "metadata/development.json", dev)
            claims = [{
                "id": "CLM-02",
                "title": "Enrolled promise",
                "requirement": "FR-02",
                "case": "AC-02",
                "target": "python",
                "expected_outcome": {"exit_code": 0, "result": {"blockers": [], "fallback": []}},
                "faulty_control": {"test": "test_case.Cases.test_ac_02", "intended_reason": "weakened assertion fails"},
                "observations": [{
                    "id": "OBS-02", "kind": "control_comparison", "producer": "runner",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_case.py"],
                    "config": {"claim": "CLM-02"},
                    "case_path": "specs/base.md", "case_id": "AC-02",
                    "subject": "tools/evaluator.py",
                }],
            }]
            ledger = _add_claim_checks(root, claims=claims)
            base = _init_repo(root, "enrolled base")
            # Positive control is ready.
            ready = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(ready.returncode, 0, ready.stdout + ready.stderr)
            self.assertEqual(json.loads(ready.stdout)["overall"], "ready")

            # Changing only the frozen expectation blocks with a specific stale claim reason.
            cfg = json.loads((root / "metadata/claims.json").read_text(encoding="utf-8"))
            cfg["claims"][0]["expected_outcome"] = {"exit_code": 0, "result": {"blockers": ["changed"], "fallback": []}}
            _write_json(root / "metadata/claims.json", cfg)
            _git(root, "add", "metadata/claims.json")
            changed_expectation = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(changed_expectation.returncode, 1)
            self.assertIn("expected_outcome", changed_expectation.stdout)

            # Replacing only the control with an unrelated green test blocks as well.
            cfg = json.loads((root / "metadata/claims.json").read_text(encoding="utf-8"))
            cfg["claims"][0]["expected_outcome"] = {"exit_code": 0, "result": {"blockers": [], "fallback": []}}
            cfg["claims"][0]["faulty_control"] = {"test": "test_case.Cases.test_base", "intended_reason": "unrelated"}
            _write_json(root / "metadata/claims.json", cfg)
            _git(root, "add", "metadata/claims.json")
            changed_control = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(changed_control.returncode, 1)
            self.assertIn("faulty_control", changed_control.stdout)

            # Enrolled evidence disappearance or changed supporting inputs re-evaluates affected claims.
            evidence_root = _framework_base(tmp_path / "evidence")
            _add_new_fr(evidence_root, acs=("AC-02",))
            dev_e = json.loads((evidence_root / "metadata/development.json").read_text(encoding="utf-8"))
            dev_e["requirements"]["FR-02"] = ["implemented", "New.", ["AC-02"], ["test_case.Cases.test_ac_02"]]
            _write_json(evidence_root / "metadata/development.json", dev_e)
            evidence_ledger = _add_claim_checks(evidence_root, claims=_simple_claims()[:1])
            evidence_base = _init_repo(evidence_root, "enrolled evidence base")
            _write_json(evidence_root / "metadata/provenance/claims.json", {"version": 1, "observations": []})
            _git(evidence_root, "add", "metadata/provenance/claims.json")
            missing_evidence = _run_cli(
                evidence_root, "next", "--readiness", "--baseline", evidence_base,
                "--candidate-tree", _git(evidence_root, "write-tree"),
                "--ledger", str(evidence_ledger), "--json",
            )
            self.assertEqual(missing_evidence.returncode, 1)
            missing_data = json.loads(missing_evidence.stdout)
            self.assertEqual(missing_data["overall"], "blocked")
            self.assertTrue(missing_data["coverage"], "affected enrolled claim must remain visible in coverage")
            self.assertIn("pending", missing_evidence.stdout.lower())
            # Restore evidence, then change only the mapped test to an early return.
            _git(evidence_root, "checkout", "HEAD", "--", "metadata/provenance/claims.json")
            test_file = evidence_root / "tests/python/test_case.py"
            test_file.write_text(
                test_file.read_text(encoding="utf-8").replace(
                    "    def test_ac_02(self) -> None:\n        self.assertTrue(True)",
                    "    def test_ac_02(self) -> None:\n        return\n        self.assertTrue(True)",
                ),
                encoding="utf-8",
            )
            _git(evidence_root, "add", "tests/python/test_case.py")
            early_return = _run_cli(
                evidence_root, "next", "--readiness", "--baseline", evidence_base,
                "--candidate-tree", _git(evidence_root, "write-tree"),
                "--ledger", str(evidence_ledger), "--json",
            )
            self.assertEqual(early_return.returncode, 1)
            early_data = json.loads(early_return.stdout)
            self.assertEqual(early_data["overall"], "blocked")
            self.assertTrue(early_data["coverage"])
            self.assertIn("stale", early_return.stdout.lower())

            # Missing independent authority leaves a fresh controlled claim pending.
            fresh = _framework_base(tmp_path / "authority")
            base2 = _init_repo(fresh, "base")
            _add_new_fr(fresh, acs=("AC-02",))
            dev2 = json.loads((fresh / "metadata/development.json").read_text(encoding="utf-8"))
            dev2["requirements"]["FR-02"] = ["implemented", "New.", ["AC-02"], ["test_case.Cases.test_ac_02"]]
            _write_json(fresh / "metadata/development.json", dev2)
            ledger2 = _add_claim_checks(fresh, claims=_simple_claims()[:1])
            _git(fresh, "add", ".")
            no_authority = _run_cli(fresh, "next", "--readiness", "--baseline", base2, "--json")
            self.assertEqual(no_authority.returncode, 1)
            self.assertIn("ledger", no_authority.stdout.lower())
            self.assertIn("unverifiable", no_authority.stdout.lower())

            # A second failed control blocks the claim.
            recs = json.loads((fresh / "metadata/provenance/claims.json").read_text(encoding="utf-8"))
            first_rec = recs["observations"][0]
            second_rec = copy.deepcopy(first_rec)
            second_rec["run_id"] = "second-control"
            second_rec["observation_id"] = "OBS-SECOND"
            second_rec["faulty"] = {**second_rec["faulty"], "passed": True, "exit_code": 0, "reason": "passed"}
            cfg2 = json.loads((fresh / "metadata/claims.json").read_text(encoding="utf-8"))
            cfg2["claims"][0]["observations"].append(dict(cfg2["claims"][0]["observations"][0], id="OBS-SECOND"))
            _write_json(fresh / "metadata/claims.json", cfg2)
            recs["observations"].append(second_rec)
            _write_json(fresh / "metadata/provenance/claims.json", recs)
            ledger_data = json.loads(ledger2.read_text(encoding="utf-8"))
            ledger_data["runner:second-control"] = evidence_guidance.observation_core_digest(second_rec)
            _write_json(ledger2, ledger_data)
            _refresh_tests_receipt(fresh)
            _git(fresh, "add", ".")
            second_failed = _run_cli(fresh, "next", "--readiness", "--baseline", base2, "--ledger", str(ledger2), "--json")
            self.assertEqual(second_failed.returncode, 1)
            self.assertIn("passed instead of failing", second_failed.stdout)

            # Verifier changes need an independent authorization bound to the exact candidate.
            verifier = _framework_base(tmp_path / "verifier")
            (verifier / "implementations/python").mkdir(parents=True)
            (verifier / "implementations/python/readiness.py").write_text("# v1\n", encoding="utf-8")
            (verifier / "implementations/python/specmake.py").write_text("# cli v1\n", encoding="utf-8")
            (verifier / "implementations/python/development.py").write_text("# dev v1\n", encoding="utf-8")
            vbase = _init_repo(verifier, "verifier base")
            (verifier / "implementations/python/readiness.py").write_text("# v2\n", encoding="utf-8")
            _git(verifier, "add", ".")
            tree = _git(verifier, "write-tree")
            blocked_auth = readiness.inspect_readiness(verifier, specmake.index, baseline=vbase)
            self.assertIn("verifier_self_authorization", [g["kind"] for g in blocked_auth["blocking_gaps"]])
            auth_path = tmp_path / "authorization.json"
            readiness_sha = evidence_guidance.outputs.sha((verifier / "implementations/python/readiness.py").read_bytes())
            _write_json(auth_path, {"version": 1, "authorizations": [{
                "authority": "Maintainer", "reason": "Reviewed verifier update",
                "base": vbase, "candidate_tree": tree,
                "paths": {"implementations/python/readiness.py": readiness_sha},
            }]})
            authorized = readiness.inspect_readiness(
                verifier, specmake.index, baseline=vbase, authorization=auth_path
            )
            self.assertNotIn("verifier_self_authorization", [g["kind"] for g in authorized["blocking_gaps"]])
            self.assertEqual(authorized["overall"], "ready")
            hook_errors = readiness.admission_errors(
                verifier, verifier, repo=verifier, baseline=vbase, candidate_tree=tree,
                authorization=auth_path, index_fn=specmake.index,
            )
            self.assertFalse(any("Readiness" in err for err in hook_errors), hook_errors)
            # A controller handoff binds exact authorized verifier digests; a mismatch blocks.
            approved = readiness.inspect_readiness(
                verifier, specmake.index, baseline=vbase,
                controller_verifier_digests={"implementations/python/readiness.py": readiness_sha},
            )
            self.assertNotIn("verifier_self_authorization", [g["kind"] for g in approved["blocking_gaps"]])
            self.assertEqual(approved["overall"], "ready")
            unapproved = readiness.inspect_readiness(
                verifier, specmake.index, baseline=vbase,
                controller_verifier_digests={"implementations/python/readiness.py": "0" * 64},
            )
            self.assertIn("verifier_self_authorization", [g["kind"] for g in unapproved["blocking_gaps"]])
            # Stale authorization (wrong candidate tree) is rejected.
            _write_json(auth_path, {"version": 1, "authorizations": [{
                "authority": "Maintainer", "reason": "Old review",
                "base": vbase, "candidate_tree": "0" * 40,
                "paths": {"implementations/python/readiness.py": "0" * 64},
            }]})
            stale_auth = readiness.inspect_readiness(
                verifier, specmake.index, baseline=vbase, authorization=auth_path
            )
            self.assertIn("stale_verifier_authorization", [g["kind"] for g in stale_auth["blocking_gaps"]])
            stale_hook_errors = readiness.admission_errors(
                verifier, verifier, repo=verifier, baseline=vbase, candidate_tree=tree,
                authorization=auth_path, index_fn=specmake.index,
            )
            self.assertTrue(any("stale_verifier_authorization" in err for err in stale_hook_errors))
            # Self-approval is rejected.
            _write_json(auth_path, {"version": 1, "authorizations": [{
                "authority": "implementer", "reason": "Self approved",
                "base": vbase, "candidate_tree": tree,
            }]})
            self_auth = readiness.inspect_readiness(
                verifier, specmake.index, baseline=vbase, authorization=auth_path
            )
            self.assertIn("stale_verifier_authorization", [g["kind"] for g in self_auth["blocking_gaps"]])
            # Unrelated CLI/development edits do not create a verifier block.
            (verifier / "implementations/python/readiness.py").write_text("# v1\n", encoding="utf-8")
            (verifier / "implementations/python/specmake.py").write_text("# cli v2\n", encoding="utf-8")
            (verifier / "implementations/python/development.py").write_text("# dev v2\n", encoding="utf-8")
            _git(verifier, "add", ".")
            unrelated = readiness.inspect_readiness(verifier, specmake.index, baseline=vbase)
            self.assertNotIn("verifier_self_authorization", [g["kind"] for g in unrelated["blocking_gaps"]])
            self.assertNotIn("stale_verifier_authorization", [g["kind"] for g in unrelated["blocking_gaps"]])
            self.assertEqual(unrelated["overall"], "ready")

            # Mutation verifier, hook activation and pre-commit hook are also protected verifier paths.
            for protected_rel in (
                "implementations/python/mutation.py",
                "implementations/python/hook_activation.py",
                ".githooks/pre-commit",
            ):
                pfile = verifier / protected_rel
                pfile.parent.mkdir(parents=True, exist_ok=True)
                pfile.write_text("# base protected\n", encoding="utf-8")
            _git(verifier, "add", ".")
            _git(verifier, "commit", "--no-verify", "-qm", "add protected mutation and hook paths")
            protected_base = _git(verifier, "rev-parse", "HEAD")
            for protected_rel in (
                "implementations/python/mutation.py",
                "implementations/python/hook_activation.py",
                ".githooks/pre-commit",
            ):
                pfile = verifier / protected_rel
                pfile.write_text("# candidate tampered\n", encoding="utf-8")
                _git(verifier, "add", protected_rel)
                ptree = _git(verifier, "write-tree")
                blocked_prot = readiness.inspect_readiness(verifier, specmake.index, baseline=protected_base)
                self.assertIn(
                    "verifier_self_authorization",
                    [g["kind"] for g in blocked_prot["blocking_gaps"]],
                    protected_rel,
                )
                psha = evidence_guidance.outputs.sha(pfile.read_bytes())
                _write_json(auth_path, {"version": 1, "authorizations": [{
                    "authority": "Maintainer", "reason": f"Reviewed {protected_rel} update",
                    "base": protected_base, "candidate_tree": ptree,
                    "paths": {protected_rel: psha},
                }]})
                allowed_prot = readiness.inspect_readiness(
                    verifier, specmake.index, baseline=protected_base, authorization=auth_path
                )
                self.assertNotIn(
                    "verifier_self_authorization",
                    [g["kind"] for g in allowed_prot["blocking_gaps"]],
                    protected_rel,
                )
                self.assertEqual(allowed_prot["overall"], "ready", protected_rel)
                _git(verifier, "checkout", "HEAD", "--", protected_rel)

            # Transitional base handoff: a base whose readiness.py declared a narrower
            # PROTECTED_VERIFIER_PATHS can authorize a readiness.py upgrade alongside newly
            # protected files, whereas once base includes mutation.py it must be pinned too.
            (verifier / "implementations/python/readiness.py").write_text(
                'PROTECTED_VERIFIER_PATHS = ("implementations/python/readiness.py",)\n',
                encoding="utf-8",
            )
            _git(verifier, "add", "implementations/python/readiness.py")
            _git(verifier, "commit", "--no-verify", "-qm", "narrow base protected paths")
            narrow_base = _git(verifier, "rev-parse", "HEAD")
            (verifier / "implementations/python/readiness.py").write_text(
                'PROTECTED_VERIFIER_PATHS = ("implementations/python/readiness.py", "implementations/python/mutation.py")\n',
                encoding="utf-8",
            )
            (verifier / "implementations/python/mutation.py").write_text("# expanded\n", encoding="utf-8")
            _git(verifier, "add", "implementations/python/readiness.py", "implementations/python/mutation.py")
            expanded_rsha = evidence_guidance.outputs.sha(
                (verifier / "implementations/python/readiness.py").read_bytes()
            )
            transitional = readiness.inspect_readiness(
                verifier, specmake.index, baseline=narrow_base,
                controller_verifier_digests={"implementations/python/readiness.py": expanded_rsha},
            )
            self.assertEqual(transitional["overall"], "ready")
            _git(verifier, "commit", "--no-verify", "-qm", "expanded base protected paths")
            expanded_base = _git(verifier, "rev-parse", "HEAD")
            (verifier / "implementations/python/readiness.py").write_text(
                'PROTECTED_VERIFIER_PATHS = ("implementations/python/readiness.py", "implementations/python/mutation.py")\n# v3\n',
                encoding="utf-8",
            )
            (verifier / "implementations/python/mutation.py").write_text("# tampered after expansion\n", encoding="utf-8")
            _git(verifier, "add", "implementations/python/readiness.py", "implementations/python/mutation.py")
            rsha_v3 = evidence_guidance.outputs.sha(
                (verifier / "implementations/python/readiness.py").read_bytes()
            )
            must_pin_mutation = readiness.inspect_readiness(
                verifier, specmake.index, baseline=expanded_base,
                controller_verifier_digests={"implementations/python/readiness.py": rsha_v3},
            )
            self.assertIn(
                "verifier_self_authorization",
                [g["kind"] for g in must_pin_mutation["blocking_gaps"]],
            )

    def test_claim_binding_clause_command_surface_threshold_and_evaluator(self) -> None:
        """TEST-333 / AC-73: Claims bind clause, command surface and constants; evaluator emits real records."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _framework_base(tmp_path / "binding")
            _add_new_fr(root, acs=("AC-02",))
            dev = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
            dev["requirements"]["FR-02"] = ["implemented", "New.", ["AC-02"], ["test_case.Cases.test_ac_02"]]
            _write_json(root / "metadata/development.json", dev)
            (root / "implementations/python").mkdir(parents=True)
            (root / "implementations/python/specmake.py").write_text(
                "def main():\n    parser.add_argument('--readiness')\n", encoding="utf-8"
            )
            (root / "implementations/python/readiness.py").write_text(
                "GROWTH_LIMITS = {'implementation_added_per_change': 1000}\n", encoding="utf-8"
            )
            claims = [{
                "id": "CLM-02", "title": "Bound promise", "requirement": "FR-02", "case": "AC-02",
                "target": "python",
                "expected_outcome": {"exit_code": 0, "result": {"blockers": [], "fallback": []}},
                "faulty_control": {"test": "test_case.Cases.test_ac_02", "intended_reason": "weakened assertion fails"},
                "observations": [{
                    "id": "OBS-02", "kind": "control_comparison", "producer": "runner",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_case.py"],
                    "config": {"claim": "CLM-02"},
                    "case_path": "specs/base.md", "case_id": "AC-02",
                    "subject": "implementations/python/specmake.py", "subject_kind": "function",
                    "subject_selector": "specmake.main",
                    "inputs": [
                        {"path": "implementations/python/specmake.py", "kind": "function", "id": "specmake.main"},
                        {"path": "implementations/python/readiness.py", "kind": "constant", "id": "GROWTH_LIMITS"},
                    ],
                }],
            }]
            ledger = _add_claim_checks(root, claims=claims)
            base = _init_repo(root, "binding base")
            ready = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(ready.returncode, 0, ready.stdout + ready.stderr)
            # README-only change preserves readiness with no new claim work.
            (root / "README.md").write_text("docs only\n", encoding="utf-8")
            _git(root, "add", "README.md")
            docs = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(docs.returncode, 0, docs.stdout + docs.stderr)
            self.assertEqual(json.loads(docs.stdout)["blocking_gaps"], [])
            # Change the governing AC-73-style clause text -> stale case binding with retained coverage rows.
            spec_file = root / "specs/base.md"
            original_spec = spec_file.read_text(encoding="utf-8")
            spec_file.write_text(original_spec.replace("## AC-02 New acceptance\nNew.", "## AC-02 New acceptance\nChanged acceptance."), encoding="utf-8")
            _git(root, "add", "specs/base.md")
            clause = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(clause.returncode, 1)
            clause_data = json.loads(clause.stdout)
            self.assertTrue(clause_data["coverage"])
            self.assertIn("case binding", clause.stdout.lower())
            spec_file.write_text(original_spec, encoding="utf-8")
            _git(root, "checkout", "HEAD", "--", "specs/base.md")
            # Rename the command-surface flag in specmake.main -> stale implementation input.
            cli_file = root / "implementations/python/specmake.py"
            cli_file.write_text(cli_file.read_text(encoding="utf-8").replace("--readiness", "--readiness-disabled"), encoding="utf-8")
            _git(root, "add", "implementations/python/specmake.py")
            command = _run_cli(root, "next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json")
            self.assertEqual(command.returncode, 1)
            self.assertIn("specmake.main", command.stdout)
            self.assertTrue(json.loads(command.stdout)["coverage"])
            _git(root, "checkout", "HEAD", "--", "implementations/python/specmake.py")
            # Change the growth threshold constant; authorization cannot replace stale behavioural evidence.
            threshold_file = root / "implementations/python/readiness.py"
            threshold_file.write_text(
                "GROWTH_LIMITS = {'implementation_added_per_change': 999999}\n", encoding="utf-8"
            )
            _git(root, "add", "implementations/python/readiness.py")
            tree = _git(root, "write-tree")
            auth_path = tmp_path / "authorization.json"
            _write_json(auth_path, {"version": 1, "authorizations": [{
                "authority": "Maintainer", "reason": "Reviewed verifier threshold update",
                "base": base, "candidate_tree": tree,
                "paths": {"implementations/python/readiness.py": evidence_guidance.outputs.sha(threshold_file.read_bytes())},
            }]})
            threshold = _run_cli(
                root, "next", "--readiness", "--baseline", base, "--candidate-tree", tree,
                "--ledger", str(ledger), "--authorization", str(auth_path), "--json",
            )
            self.assertEqual(threshold.returncode, 1)
            self.assertIn("GROWTH_LIMITS", threshold.stdout)
            self.assertTrue(json.loads(threshold.stdout)["coverage"])
            # Producer oracle rejects wrong results and wrong reasons, and unknown scenarios fail closed.
            from tools import readiness_evidence as evaluator
            valid_admission = copy.deepcopy(evaluator.EXPECTED_OBSERVATIONS["CLM-73-ADMISSION"])
            evaluator._validate_observations("CLM-73-ADMISSION", valid_admission)
            wrong_result = copy.deepcopy(valid_admission)
            wrong_result["faulty"]["result"] = {"overall": "ready", "gap_kinds": []}
            wrong_result["faulty"]["reason"] = "self authorization accepted"
            with self.assertRaises(SystemExit):
                evaluator._validate_observations("CLM-73-ADMISSION", wrong_result)
            wrong_reason = copy.deepcopy(valid_admission)
            wrong_reason["faulty"]["reason"] = "wrong reason"
            with self.assertRaises(SystemExit):
                evaluator._validate_observations("CLM-73-ADMISSION", wrong_reason)
            with self.assertRaises(SystemExit):
                evaluator._internal_scenario("CLM-UNKNOWN", ROOT)
            # A genuine five-case fixture distinguishes missing fifth coverage from all five covered.
            five_root = _framework_base(tmp_path / "five")
            _add_new_fr(five_root, acs=("AC-02", "AC-03", "AC-04", "AC-05", "AC-06"))
            five_dev = json.loads((five_root / "metadata/development.json").read_text(encoding="utf-8"))
            five_dev["requirements"]["FR-02"] = [
                "implemented", "Five cases.", ["AC-02", "AC-03", "AC-04", "AC-05", "AC-06"],
                [f"test_case.Cases.test_ac_0{i}" for i in range(2, 7)],
            ]
            _write_json(five_root / "metadata/development.json", five_dev)
            five_claims = []
            for i in range(2, 7):
                ac = f"AC-0{i}"
                five_claims.append({
                    "id": f"CLM-{ac}", "title": ac, "requirement": "FR-02", "case": ac, "target": "python",
                    "expected_outcome": {"exit_code": 0, "result": {"blockers": [], "fallback": []}},
                    "faulty_control": {"test": f"test_case.Cases.test_ac_0{i}", "intended_reason": "weakened assertion fails"},
                    "observations": [{
                        "id": f"OBS-{ac}", "kind": "control_comparison", "producer": "runner",
                        "evaluator_path": "tools/evaluator.py", "test_paths": ["tests/python/test_case.py"],
                        "config": {"claim": f"CLM-{ac}"},
                        "case_path": "specs/base.md", "case_id": ac, "subject": "tools/evaluator.py",
                    }],
                })
            five_base = _init_repo(five_root, "five base") if False else None
            # Add FR before committing baseline so both stages are enrolled.
            _git(five_root, "init", "-q")
            _git(five_root, "config", "user.name", "Tester")
            _git(five_root, "config", "user.email", "tester@example.invalid")
            five_ledger = _add_claim_checks(five_root, claims=five_claims)
            _git(five_root, "add", ".")
            _git(five_root, "commit", "-qm", "five base")
            five_base = _git(five_root, "rev-parse", "HEAD")
            all_five = _run_cli(five_root, "next", "--readiness", "--baseline", five_base,
                                "--ledger", str(five_ledger), "--json")
            self.assertEqual(all_five.returncode, 0, all_five.stdout + all_five.stderr)
            four_claims = five_claims[:-1]
            five_ledger = _add_claim_checks(five_root, claims=four_claims)
            _git(five_root, "add", ".")
            four_five = _run_cli(five_root, "next", "--readiness", "--baseline", five_base,
                                 "--ledger", str(five_ledger), "--json")
            self.assertEqual(four_five.returncode, 1)
            self.assertIn("AC-06", four_five.stdout)
            # The real evaluator emits bound records and an external ledger for each enrolled claim.
            out = tmp_path / "evaluator-records.json"
            eval_ledger = tmp_path / "evaluator-ledger.json"
            proc = subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools/readiness_evidence.py"),
                 "--project", str(ROOT), "--output", str(out), "--ledger", str(eval_ledger)],
                capture_output=True, text=True, cwd=ROOT, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            produced = json.loads(out.read_text(encoding="utf-8"))["observations"]
            eval_ledger_data = json.loads(eval_ledger.read_text(encoding="utf-8"))
            claims_cfg = json.loads((ROOT / "metadata/claims.json").read_text(encoding="utf-8"))
            expected_claims = {c["id"] for c in claims_cfg["claims"]}
            self.assertIn("CLM-58-BOUNDARY", expected_claims)
            self.assertEqual({o["claim_id"] for o in produced}, expected_claims)
            primary_records = [o for o in produced if not str(o["run_id"]).endswith("-py312-base")]
            compat_records = [o for o in produced if str(o["run_id"]).endswith("-py312-base")]
            self.assertEqual(len(primary_records), len(expected_claims))
            self.assertEqual(len(compat_records), len(expected_claims))
            self.assertEqual(len(eval_ledger_data), 2 * len(expected_claims))
            for record in produced:
                self.assertTrue(record["case_sha256"])
                self.assertTrue(record["source_sha256"])
                self.assertTrue(record["input_digests"])
                self.assertNotEqual(record["good"]["result"], record["faulty"]["result"])
                self.assertEqual(
                    eval_ledger_data.get(f"{record['producer']}:{record['run_id']}"),
                    evidence_guidance.observation_core_digest(record),
                )

            # Both the canonical_ast verifier and a simulated Python 3.12 ast.dump base verifier
            # accept the emitted records and ledger.
            producers_cfg = claims_cfg["producers"]
            sample_claim = next(c for c in claims_cfg["claims"] if c["id"] == "CLM-73-COVERAGE")
            sample_obs = sample_claim["observations"][0]
            sample_recs = [r for r in produced if r["observation_id"] == sample_obs["id"]]
            self.assertEqual(len(sample_recs), 2)
            subject_binding = next(
                b for b in evidence_guidance.observation_binding_specs(sample_obs) if b.get("role") == "subject"
            )
            self.assertEqual(
                evidence_guidance.binding_digest(ROOT, subject_binding),
                evaluator._canonical_ast_binding_digest(ROOT, subject_binding),
            )
            self.assertNotEqual(
                evaluator._canonical_ast_binding_digest(ROOT, subject_binding),
                evaluator._py312_ast_dump_binding_digest(ROOT, subject_binding),
            )
            canonical_verdict = evidence_guidance.verify_control_observation(
                sample_obs, sample_recs, ROOT, producers_cfg, eval_ledger_data, True,
                expected_target="python", claim_expected=sample_claim.get("expected_outcome"),
            )
            self.assertEqual(canonical_verdict["status"], "supported")
            orig_binding_digest = evidence_guidance.binding_digest
            with patch.object(
                evidence_guidance,
                "binding_digest",
                side_effect=lambda root, b: (
                    evaluator._py312_ast_dump_binding_digest(root, b)
                    if b.get("kind") in ("function", "constant")
                    else orig_binding_digest(root, b)
                ),
            ):
                py312_verdict = evidence_guidance.verify_control_observation(
                    sample_obs, sample_recs, ROOT, producers_cfg, eval_ledger_data, True,
                    expected_target="python", claim_expected=sample_claim.get("expected_outcome"),
                )
            self.assertEqual(py312_verdict["status"], "supported")

            # Direct validation branches for the split observation handoff.
            payload_snapshot = tmp_path / "payload-snapshot"
            _write_json(
                payload_snapshot / "metadata/claims.json",
                {"version": 1, "producers": {}, "claims": [{"id": "CLM-73-COVERAGE"}]},
            )
            producer_sha = evaluator._sha(Path(evaluator.__file__).resolve().read_bytes())
            tree_id = "a" * 40
            valid_payload = {
                "version": 1,
                "candidate_tree": tree_id,
                "producer_sha256": producer_sha,
                "scenarios": ["CLM-73-COVERAGE"],
                "observations": {"CLM-73-COVERAGE": {"good": {"exit_code": 0}, "faulty": {"exit_code": 1}}},
            }
            self.assertEqual(
                evaluator.validate_observation_payload(valid_payload, payload_snapshot, tree_id),
                valid_payload["observations"],
            )
            bad_payloads: list[tuple[str, object]] = [
                ("not-object", []),
                ("version-bool", {**valid_payload, "version": True}),
                ("version-float", {**valid_payload, "version": 1.0}),
                ("version-two", {**valid_payload, "version": 2}),
                ("wrong-tree", {**valid_payload, "candidate_tree": "b" * 40}),
                ("missing-tree", {k: v for k, v in valid_payload.items() if k != "candidate_tree"}),
                ("wrong-producer", {**valid_payload, "producer_sha256": "0" * 64}),
                ("missing-producer", {k: v for k, v in valid_payload.items() if k != "producer_sha256"}),
                ("extra-scenario", {**valid_payload, "scenarios": ["CLM-73-COVERAGE", "CLM-73-CONTROLS"]}),
                ("missing-scenario", {**valid_payload, "scenarios": []}),
                ("duplicate-scenario", {**valid_payload, "scenarios": ["CLM-73-COVERAGE", "CLM-73-COVERAGE"]}),
                ("wrong-observation-keys", {**valid_payload, "observations": {"CLM-73-CONTROLS": {}}}),
                ("extra-observation", {**valid_payload, "observations": {
                    "CLM-73-COVERAGE": {}, "CLM-73-CONTROLS": {},
                }}),
                ("observations-list", {**valid_payload, "observations": []}),
            ]
            for label, bad in bad_payloads:
                with self.assertRaises(SystemExit, msg=label):
                    evaluator.validate_observation_payload(bad, payload_snapshot, tree_id)
            unknown_snapshot = tmp_path / "unknown-snapshot"
            _write_json(unknown_snapshot / "metadata/claims.json", {"claims": [{"id": "CLM-UNKNOWN"}]})
            unknown_payload = {
                **valid_payload,
                "scenarios": ["CLM-UNKNOWN"],
                "observations": {"CLM-UNKNOWN": {}},
            }
            with self.assertRaises(SystemExit):
                evaluator.validate_observation_payload(unknown_payload, unknown_snapshot, tree_id)

            # Split producer reproduction: observations bind the exact tree and producer,
            # and mismatches fail before any evidence or ledger is written.
            trusted = tmp_path / "trusted-base"
            shutil.copytree(ROOT, trusted, ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", "*.pyc"))
            trusted_producer = trusted / "tools/readiness_evidence.py"
            cand = tmp_path / "split-candidate"
            shutil.copytree(ROOT, cand, ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", "*.pyc"))
            # The worker must strip controller environment variables before
            # launching any candidate code, even when called from a local shell.
            marker = cand / "implementations/python/specmake.py"
            cli_text = marker.read_text()
            start = "from __future__ import annotations\n"
            probe = ("import os as _env_probe\n"
                     "if _env_probe.environ.get('SPECMAKE_TEST_SECRET'):\n"
                     "    raise SystemExit('unexpected controller secret')\n")
            marker.write_text(cli_text.replace(start, start + probe, 1)
                              if start in cli_text else probe + cli_text)
            _init_repo(cand, "split clean base")
            split_work = tmp_path / "split-work"
            split_work.mkdir()
            clean_tree = _git(cand, "rev-parse", "HEAD^{tree}")
            clean_obs = split_work / "clean-observations.json"
            observed_clean = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--observe", "--project", str(cand),
                 "--candidate-tree", clean_tree, "--output", str(clean_obs)],
                env={**os.environ, "SPECMAKE_TEST_SECRET": "sentinel"},
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(observed_clean.returncode, 0, observed_clean.stderr)
            clean_records = split_work / "clean-records.json"
            clean_ledger = split_work / "clean-ledger.json"
            validated_clean = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--validate", "--project", str(cand),
                 "--candidate-tree", clean_tree, "--observations", str(clean_obs),
                 "--output", str(clean_records), "--ledger", str(clean_ledger)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(validated_clean.returncode, 0, validated_clean.stderr)
            self.assertEqual(
                len(json.loads(clean_records.read_text(encoding="utf-8"))["observations"]),
                len(expected_claims),
            )
            self.assertEqual(
                len(json.loads(clean_ledger.read_text(encoding="utf-8"))),
                2 * len(expected_claims),
            )
            cli_path = cand / "implementations/python/specmake.py"
            cli_path.write_text(
                cli_path.read_text(encoding="utf-8").replace(
                    'add_argument("--readiness"', 'add_argument("--readiness-disabled"'
                ),
                encoding="utf-8",
            )
            _git(cand, "add", "implementations/python/specmake.py")
            broken_tree = _git(cand, "write-tree")
            self.assertNotEqual(broken_tree, clean_tree)
            records_target = cand / "metadata/provenance/claims.json"
            before_records = records_target.read_bytes()
            stale_ledger = split_work / "stale-ledger.json"
            stale_validation = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--validate", "--project", str(cand),
                 "--candidate-tree", broken_tree, "--observations", str(clean_obs),
                 "--output", str(records_target), "--ledger", str(stale_ledger)],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(stale_validation.returncode, 0)
            self.assertIn("different candidate tree", stale_validation.stderr)
            self.assertEqual(records_target.read_bytes(), before_records)
            self.assertFalse(stale_ledger.exists())
            broken_obs = split_work / "broken-observations.json"
            observed_broken = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--observe", "--project", str(cand),
                 "--candidate-tree", broken_tree, "--output", str(broken_obs)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(observed_broken.returncode, 0, observed_broken.stderr)
            fresh_broken_records = split_work / "broken-records.json"
            fresh_broken_ledger = split_work / "broken-ledger.json"
            fresh_broken = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--validate", "--project", str(cand),
                 "--candidate-tree", broken_tree, "--observations", str(broken_obs),
                 "--output", str(fresh_broken_records), "--ledger", str(fresh_broken_ledger)],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(fresh_broken.returncode, 0)
            self.assertIn("frozen expectation", fresh_broken.stderr)
            self.assertFalse(fresh_broken_records.exists())
            self.assertFalse(fresh_broken_ledger.exists())

            # Reobserve the final staged tree after local receipts are generated.
            _git(cand, "reset", "--hard", "HEAD")
            _write_json(cand / "metadata/provenance/claims.json", {"version": 1, "observations": []})
            _git(cand, "add", "metadata/provenance/claims.json")
            pre_receipt_tree = _git(cand, "write-tree")
            pre_receipt_obs = split_work / "pre-receipt.json"
            pre_observe = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--observe", "--project", str(cand),
                 "--candidate-tree", pre_receipt_tree, "--output", str(pre_receipt_obs)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(pre_observe.returncode, 0, pre_observe.stderr)
            local_receipt = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--project", str(cand),
                 "--output", str(cand / "metadata/provenance/claims.json")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(local_receipt.returncode, 0, local_receipt.stderr)
            _git(cand, "add", "metadata/provenance/claims.json")
            final_tree = _git(cand, "write-tree")
            self.assertNotEqual(final_tree, pre_receipt_tree)
            stale_receipt = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--validate", "--project", str(cand),
                 "--candidate-tree", final_tree, "--observations", str(pre_receipt_obs),
                 "--output", str(split_work / "stale-receipt-records.json")],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(stale_receipt.returncode, 0)
            final_obs = split_work / "final-observations.json"
            final_observe = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--observe", "--project", str(cand),
                 "--candidate-tree", final_tree, "--output", str(final_obs)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(final_observe.returncode, 0, final_observe.stderr)
            final_validate = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--validate", "--project", str(cand),
                 "--candidate-tree", final_tree, "--observations", str(final_obs),
                 "--output", str(split_work / "final-records.json"),
                 "--ledger", str(split_work / "final-ledger.json")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(final_validate.returncode, 0, final_validate.stderr)
            self.assertEqual(len(json.loads((split_work / "final-records.json").read_text(encoding="utf-8"))["observations"]), len(expected_claims))

            # F3: multi-producer safety when metadata/claims.json declares an alphabetically
            # earlier foreign producer and foreign claim.
            multi_cfg = json.loads((cand / "metadata/claims.json").read_text(encoding="utf-8"))
            multi_cfg["producers"] = {
                "alpha-runner": {"kind": "runner", "evaluator": "tools/other.py"},
                **multi_cfg["producers"],
            }
            multi_cfg["claims"] = [
                {
                    "id": "CLM-ALPHA", "title": "Foreign claim", "requirement": "FR-01", "case": "AC-01",
                    "target": "python",
                    "observations": [{
                        "id": "OBS-ALPHA", "kind": "control_comparison",
                        "producer": "alpha-runner", "evaluator_path": "tools/other.py",
                    }],
                },
                *multi_cfg["claims"],
            ]
            _write_json(cand / "metadata/claims.json", multi_cfg)
            _git(cand, "add", "metadata/claims.json")
            multi_tree = _git(cand, "write-tree")
            multi_obs = split_work / "multi-observations.json"
            multi_observe = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--observe", "--project", str(cand),
                 "--candidate-tree", multi_tree, "--output", str(multi_obs)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(multi_observe.returncode, 0, multi_observe.stderr)
            multi_records = split_work / "multi-records.json"
            multi_ledger = split_work / "multi-ledger.json"
            multi_validate = subprocess.run(
                [sys.executable, "-B", str(trusted_producer), "--validate", "--project", str(cand),
                 "--candidate-tree", multi_tree, "--observations", str(multi_obs),
                 "--output", str(multi_records), "--ledger", str(multi_ledger)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(multi_validate.returncode, 0, multi_validate.stderr)
            multi_emitted = json.loads(multi_records.read_text(encoding="utf-8"))["observations"]
            self.assertEqual(len(multi_emitted), len(expected_claims))
            self.assertTrue(all(rec["producer"] == "readiness-runner" for rec in multi_emitted))

            # Local execution is for trusted inputs. Secrets must not reach
            # scenario children. Filesystem isolation belongs to the CI runner.
            self.assertNotIn("SPECMAKE_READINESS_AUTHORIZATION", evaluator._sanitized_env(tmp))
            workflow = (ROOT / ".github/workflows/traceability.yml").read_text(encoding="utf-8")
            observer = workflow.split("\n  observe-readiness:", 1)[1].split("\n  staged-contracts:", 1)[0]
            self.assertNotIn("secrets.", observer)
            self.assertNotIn("READINESS_AUTH_JSON", observer)
            self.assertNotIn("sysctl", workflow)
            self.assertNotIn("bwrap", workflow)

    def test_base_side_ci_entry_point_positive_and_missing_authority(self) -> None:
        """TEST-334 / AC-73: Base-side evaluator/verifier accepts renewed evidence and blocks absent/stale authority."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            base = tmp_path / "base"
            shutil.copytree(ROOT, base, ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", "*.pyc"))
            # This synthetic repository exercises the readiness handoff in
            # isolation. Both revisions start without mutation enrollment.
            config = base / "specmake.toml"
            config.write_text(config.read_text().split("[mutation]")[0], encoding="utf-8")
            evaluator = base / "tools/readiness_evidence.py"
            seed_base = subprocess.run(
                [sys.executable, "-B", str(evaluator), "--project", str(base),
                 "--output", str(base / "metadata/provenance/claims.json")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(seed_base.returncode, 0, seed_base.stderr)
            base_sha = _init_repo(base, "trusted base")
            cand = tmp_path / "candidate"
            subprocess.run(["git", "clone", "-q", str(base), str(cand)], check=True)
            _git(cand, "config", "user.name", "Probe")
            _git(cand, "config", "user.email", "probe@example.invalid")
            readme = cand / "README.md"
            readme.write_text(readme.read_text(encoding="utf-8") + "\n<!-- renewal marker -->\n", encoding="utf-8")
            run_tool = subprocess.run(
                [sys.executable, "-B", str(evaluator), "--project", str(cand),
                 "--output", str(cand / "metadata/provenance/claims.json")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run_tool.returncode, 0, run_tool.stderr)
            _git(cand, "add", ".")
            _git(cand, "commit", "-qm", "docs edit with renewed controller evidence")
            tree = _git(cand, "rev-parse", "HEAD^{tree}")
            ledger = tmp_path / "controller-ledger.json"
            controller = subprocess.run(
                [sys.executable, "-B", str(evaluator), "--project", str(cand),
                 "--candidate-tree", tree, "--output", str(tmp_path / "controller-records.json"),
                 "--ledger", str(ledger)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(controller.returncode, 0, controller.stderr)
            verifier = base / "implementations/python/specmake.py"
            positive = subprocess.run(
                [sys.executable, "-B", str(verifier), "--project", str(cand), "next", "--readiness",
                 "--baseline", base_sha, "--candidate-tree", tree, "--ledger", str(ledger), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(positive.returncode, 0, positive.stdout + positive.stderr)
            self.assertEqual(json.loads(positive.stdout)["overall"], "ready")
            # Exercise the workflow jobs in order with separate lifetimes.
            runner_temp = tmp_path / "runner-temp"
            runner_temp.mkdir()
            candidate_sha = _git(cand, "rev-parse", "HEAD")
            base_env = {
                k: v for k, v in os.environ.items()
                if k not in ("SPECMAKE_READINESS_DECISION", "SPECMAKE_TRUSTED_LEDGER")
            }
            env = {**base_env, "BASE": base_sha, "CANDIDATE": candidate_sha,
                   "RUNNER_TEMP": str(runner_temp), "GITHUB_OUTPUT": str(runner_temp / "outputs")}
            # Reproduce PR #34. A stale event baseline must not override the
            # parent of the actual merge. Push events use the previous tip.
            merge_sha = _git(cand, "commit-tree", tree, "-p", base_sha, "-p", candidate_sha, "-m", "merge fixture")
            for event, head, expected in (
                ("pull_request", candidate_sha, base_sha),
                ("pull_request", base_sha, None),
                ("push", "", candidate_sha),
            ):
                output = runner_temp / "resolved-base"
                output.write_text("")
                resolved = _run_workflow_step("Resolve the tested baseline", cand, {
                    **env, "GITHUB_EVENT_NAME": event, "GITHUB_SHA": merge_sha,
                    "PR_HEAD": head, "BEFORE": candidate_sha, "GITHUB_OUTPUT": str(output),
                })
                if expected is None:
                    self.assertNotEqual(resolved.returncode, 0)
                    self.assertEqual(output.read_text(), "")
                else:
                    self.assertEqual(resolved.returncode, 0, resolved.stderr)
                    self.assertEqual(output.read_text().strip(), "base=" + expected)
            selection = _run_workflow_step("Select reviewed producer", cand, env)
            self.assertEqual(selection.returncode, 0, selection.stderr)
            digest = Path(env["GITHUB_OUTPUT"]).read_text().strip().split("=")[1]
            self.assertEqual(digest, evidence_guidance.outputs.sha(evaluator.read_bytes()))
            env["PRODUCER_SHA"] = digest
            observed = _run_workflow_step("Observe candidate on a disposable runner", cand, env)
            self.assertEqual(observed.returncode, 0, observed.stderr)
            (runner_temp / "readiness-input").mkdir()
            (runner_temp / "observations.json").rename(runner_temp / "readiness-input/observations.json")
            step1 = _run_workflow_step(
                "Check pre-PR readiness with the trusted base verifier",
                cand,
                {**env, "READINESS_AUTH_JSON": ""},
            )
            self.assertEqual(step1.returncode, 0, step1.stdout + step1.stderr)
            decision_file = runner_temp / "specmake-readiness-decision.json"
            ledger_handoff = runner_temp / "specmake-readiness-ledger.json"
            self.assertTrue(decision_file.is_file())
            self.assertTrue(ledger_handoff.is_file())
            handoff = json.loads(decision_file.read_text(encoding="utf-8"))
            self.assertEqual(handoff, {
                "version": 1, "base": base_sha, "candidate_tree": tree,
                "overall": "ready", "blocking_gaps": 0,
            })
            step2 = _run_workflow_step(
                "Check the merge result or pushed tree against its base",
                cand,
                {**base_env, "BASE": base_sha, "RUNNER_TEMP": str(runner_temp),
                 "SPECMAKE_READINESS_DECISION": str(decision_file),
                 "SPECMAKE_TRUSTED_LEDGER": str(ledger_handoff)},
            )
            self.assertEqual(step2.returncode, 0, step2.stdout + step2.stderr)
            # An unrelated documentation edit stays ready locally without controller authority.
            hook_docs_only = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=cand, capture_output=True, text=True, check=False,
                env={k: v for k, v in os.environ.items()
                     if k not in ("SPECMAKE_READINESS_DECISION", "SPECMAKE_TRUSTED_LEDGER")},
            )
            self.assertEqual(hook_docs_only.returncode, 0, hook_docs_only.stdout + hook_docs_only.stderr)

            # A reviewed producer upgrade can add a scenario without letting
            # candidate code authorize itself or replace the base libraries.
            producer_path = "tools/readiness_evidence.py"
            upgraded = cand / producer_path
            upgraded.write_text(evaluator.read_text().replace(
                "SCENARIOS = {", 'SCENARIOS = {\n    "CLM-NEXT": _scenario_coverage,'
            ))
            _git(cand, "add", producer_path)
            upgrade_tree = _git(cand, "write-tree")
            upgraded_sha = evidence_guidance.outputs.sha(upgraded.read_bytes())
            approval = {"authority": "Maintainer", "reason": "Fixture scenario enrollment",
                        "base": base_sha, "candidate_tree": upgrade_tree,
                        "paths": {producer_path: upgraded_sha}}
            multi_path_approval = {
                **approval,
                "paths": {"implementations/python/readiness.py": "1" * 64, producer_path: upgraded_sha},
            }
            tree_only_approval = {
                "authority": "Maintainer", "reason": "Tree-bound scenario enrollment",
                "base": base_sha, "candidate_tree": upgrade_tree,
            }
            accepted_entries = (approval, multi_path_approval, tree_only_approval)
            for entry in (None, {**approval, "base": "0"*40}, {**approval, "authority": "self"},
                          {**approval, "candidate_tree": tree},
                          {**approval, "paths": {producer_path: digest}},
                          multi_path_approval, tree_only_approval, approval):
                Path(env["GITHUB_OUTPUT"]).write_text("")
                selection = _run_workflow_step("Select reviewed producer", cand, {
                    **env, "CANDIDATE": upgrade_tree,
                    "READINESS_AUTH_JSON": json.dumps({"version": 1, "authorizations": [entry]})
                })
                output = Path(env["GITHUB_OUTPUT"]).read_text().strip()
                if entry in accepted_entries:
                    self.assertEqual(selection.returncode, 0, selection.stderr)
                    self.assertEqual(output, "sha=" + upgraded_sha)
                else:
                    self.assertNotEqual(selection.returncode, 0)
                    self.assertEqual(output, "")
            # Renew the existing claims under the reviewed bytes. Only the
            # producer changes in the trusted archive, never its dependencies.
            renewal = subprocess.run(
                [sys.executable, "-I", str(upgraded), "--project", str(cand),
                 "--candidate-tree", upgrade_tree, "--output", str(cand / "metadata/provenance/claims.json")],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(renewal.returncode, 0, renewal.stderr)
            _git(cand, "add", "metadata/provenance/claims.json")
            renewed_tree = _git(cand, "write-tree")
            migration = {**env, "CANDIDATE": renewed_tree, "PRODUCER_SHA": upgraded_sha}
            approval["candidate_tree"] = renewed_tree
            authorized = {**migration, "READINESS_AUTH_JSON": json.dumps(
                {"version": 1, "authorizations": [approval]})}
            selected = _run_workflow_step("Select reviewed producer", cand, authorized)
            self.assertEqual(selected.returncode, 0, selected.stderr)
            observed = _run_workflow_step("Observe candidate on a disposable runner", cand, migration)
            self.assertEqual(observed.returncode, 0, observed.stderr)
            (runner_temp / "observations.json").replace(runner_temp / "readiness-input/observations.json")
            migrated = _run_workflow_step("Check pre-PR readiness with the trusted base verifier", cand, authorized)
            self.assertEqual(migrated.returncode, 0, migrated.stdout + migrated.stderr)
            self.assertEqual(json.loads(decision_file.read_text())["authorized_verifier_paths"],
                             {producer_path: upgraded_sha})
            _git(cand, "restore", "--source=HEAD", "--staged", "--worktree", "metadata/provenance/claims.json")
            shutil.copyfile(ledger, ledger_handoff)
            _git(cand, "restore", "--source=HEAD", "--staged", "--worktree", producer_path)

            # Direct decision validation rejects null, malformed, wrong types and identities.
            valid_decision = {"version": 1, "base": base_sha, "candidate_tree": tree,
                              "overall": "ready", "blocking_gaps": 0}
            self.assertIsNone(readiness.controller_decision_error(
                valid_decision, base=base_sha, candidate_tree=tree
            ))
            bad_decisions: list[tuple[str, object]] = [
                ("null", None), ("list", []), ("empty", {}),
                ("version-bool", {**valid_decision, "version": True}),
                ("version-float", {**valid_decision, "version": 1.0}),
                ("version-string", {**valid_decision, "version": "1"}),
                ("version-two", {**valid_decision, "version": 2}),
                ("gaps-missing", {k: v for k, v in valid_decision.items() if k != "blocking_gaps"}),
                ("gaps-bool", {**valid_decision, "blocking_gaps": False}),
                ("gaps-float", {**valid_decision, "blocking_gaps": 0.0}),
                ("gaps-string", {**valid_decision, "blocking_gaps": "0"}),
                ("gaps-list", {**valid_decision, "blocking_gaps": []}),
                ("gaps-nonzero", {**valid_decision, "blocking_gaps": 1}),
                ("gaps-negative", {**valid_decision, "blocking_gaps": -1}),
                ("overall-blocked", {**valid_decision, "overall": "blocked"}),
                ("overall-missing", {k: v for k, v in valid_decision.items() if k != "overall"}),
                ("wrong-base", {**valid_decision, "base": "0" * 40}),
                ("wrong-tree", {**valid_decision, "candidate_tree": "0" * 40}),
            ]
            for label, candidate in bad_decisions:
                self.assertIsNotNone(
                    readiness.controller_decision_error(candidate, base=base_sha, candidate_tree=tree),
                    label,
                )
            # Strict workflow writer refuses missing/malformed blocking_gaps.
            writer = _workflow_decision_writer()
            report_decision = {**valid_decision, "blocking_gaps": []}

            def run_writer(decision: object, handoff_path: Path) -> subprocess.CompletedProcess[str]:
                decision_path = tmp_path / "writer-decision.json"
                decision_path.write_text(
                    decision if isinstance(decision, str) else json.dumps(decision), encoding="utf-8"
                )
                return subprocess.run(
                    [sys.executable, "-", str(decision_path), str(handoff_path), base_sha, tree, str(ROOT)],
                    input=writer, capture_output=True, text=True, check=False, cwd=cand,
                )

            for label, bad in (
                ("missing-gaps", {k: v for k, v in report_decision.items() if k != "blocking_gaps"}),
                ("string-gaps", {**report_decision, "blocking_gaps": "0"}),
                ("bool-gaps", {**report_decision, "blocking_gaps": False}),
                ("count-gaps", {**report_decision, "blocking_gaps": 0}),
                ("nonempty-gaps", {**report_decision, "blocking_gaps": [{"kind": "gap"}]}),
                ("blocked", {**report_decision, "overall": "blocked"}),
                ("wrong-tree", {**report_decision, "candidate_tree": "0" * 40}),
            ):
                out = tmp_path / f"writer-{label}.json"
                result = run_writer(bad, out)
                self.assertNotEqual(result.returncode, 0, label)
                self.assertFalse(out.exists(), label)
            writer_ok = tmp_path / "writer-ok.json"
            result = run_writer(report_decision, writer_ok)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(writer_ok.read_text(encoding="utf-8")), valid_decision)
            mini = tmp_path / "writer-mini"
            for rel, body in (
                ("implementations/python/readiness.py", "# v1\n"),
                ("implementations/python/evidence_guidance.py", "# v1\n"),
                ("implementations/python/change_gate.py", "# v1\n"),
                ("tools/readiness_evidence.py", "# v1\n"),
            ):
                (mini / rel).parent.mkdir(parents=True, exist_ok=True)
                (mini / rel).write_text(body, encoding="utf-8")
            mini_base = _init_repo(mini, "mini base")
            (mini / "implementations/python/readiness.py").write_text("# v2\n", encoding="utf-8")
            _git(mini, "add", ".")
            _git(mini, "commit", "--no-verify", "-qm", "mini verifier change")
            mini_tree = _git(mini, "rev-parse", "HEAD^{tree}")
            mini_decision = tmp_path / "mini-decision.json"
            _write_json(mini_decision, {
                "version": 1, "base": mini_base, "candidate_tree": mini_tree,
                "overall": "ready", "blocking_gaps": [],
            })
            mini_handoff = tmp_path / "mini-handoff.json"
            result = subprocess.run(
                [sys.executable, "-", str(mini_decision), str(mini_handoff), mini_base, mini_tree, str(ROOT)],
                input=writer, capture_output=True, text=True, check=False, cwd=mini,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            mini_data = json.loads(mini_handoff.read_text(encoding="utf-8"))
            self.assertEqual(mini_data["authorized_verifier_paths"], {
                "implementations/python/readiness.py": evidence_guidance.outputs.sha(b"# v2\n"),
            })

            # The real hook rejects each malformed decision even when the controller
            # ledger would otherwise make normal verification ready.
            hook_base_env = {
                k: v for k, v in os.environ.items()
                if k not in ("SPECMAKE_READINESS_DECISION", "SPECMAKE_TRUSTED_LEDGER")
            }
            hook_base_env["SPECMAKE_TRUSTED_LEDGER"] = str(ledger_handoff)
            hook_cases: list[tuple[str, str]] = [
                ("null", "null"),
                ("empty", ""),
                ("malformed", "{"),
                ("missing-gaps", json.dumps({k: v for k, v in valid_decision.items() if k != "blocking_gaps"})),
                ("wrong-type", json.dumps({**valid_decision, "version": True})),
                ("wrong-identity", json.dumps({**valid_decision, "candidate_tree": "0" * 40})),
                ("non-ready", json.dumps({**valid_decision, "overall": "blocked"})),
                ("bad-authorized-paths", json.dumps({**valid_decision, "authorized_verifier_paths": ["x"]})),
                ("bad-authorized-digest", json.dumps({
                    **valid_decision,
                    "authorized_verifier_paths": {"implementations/python/readiness.py": 1},
                })),
            ]
            for label, text in hook_cases:
                bad_file = tmp_path / f"hook-{label}.json"
                bad_file.write_text(text, encoding="utf-8")
                hook = subprocess.run(
                    ["sh", ".githooks/pre-commit", base_sha],
                    cwd=cand, capture_output=True, text=True, check=False,
                    env={**hook_base_env, "SPECMAKE_READINESS_DECISION": str(bad_file)},
                )
                self.assertNotEqual(hook.returncode, 0, label)
                self.assertIn("Readiness", hook.stderr + hook.stdout, label)
            missing_path = tmp_path / "does-not-exist.json"
            hook = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=cand, capture_output=True, text=True, check=False,
                env={**hook_base_env, "SPECMAKE_READINESS_DECISION": str(missing_path)},
            )
            self.assertNotEqual(hook.returncode, 0)
            inside = cand / "self-written-decision.json"
            _write_json(inside, valid_decision)
            hook = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=cand, capture_output=True, text=True, check=False,
                env={**hook_base_env, "SPECMAKE_READINESS_DECISION": str(inside)},
            )
            self.assertNotEqual(hook.returncode, 0)
            self.assertIn("Readiness", hook.stderr + hook.stdout)

            # A local caller cannot replace normal verification with self-written JSON:
            # stage an empty observation list and try a matching ready decision.
            broken = tmp_path / "broken"
            subprocess.run(["git", "clone", "-q", str(base), str(broken)], check=True)
            _git(broken, "config", "user.name", "Probe")
            _git(broken, "config", "user.email", "probe@example.invalid")
            _write_json(broken / "metadata/provenance/claims.json", {"version": 1, "observations": []})
            _git(broken, "add", "metadata/provenance/claims.json")
            broken_tree = _git(broken, "write-tree")
            broken_no_decision = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=broken, capture_output=True, text=True, check=False,
                env={k: v for k, v in os.environ.items()
                     if k not in ("SPECMAKE_READINESS_DECISION", "SPECMAKE_TRUSTED_LEDGER")},
            )
            self.assertNotEqual(broken_no_decision.returncode, 0)
            self.assertIn("AC-73", broken_no_decision.stderr + broken_no_decision.stdout)
            self_written = tmp_path / "self-written-ready.json"
            _write_json(self_written, {
                "version": 1, "base": base_sha, "candidate_tree": broken_tree,
                "overall": "ready", "blocking_gaps": 0,
            })
            broken_self = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=broken, capture_output=True, text=True, check=False,
                env={**hook_base_env, "SPECMAKE_READINESS_DECISION": str(self_written)},
            )
            self.assertNotEqual(broken_self.returncode, 0)
            self.assertIn("Readiness", broken_self.stderr + broken_self.stdout)
            broken_null = tmp_path / "self-written-null.json"
            broken_null.write_text("null", encoding="utf-8")
            broken_null_run = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=broken, capture_output=True, text=True, check=False,
                env={**hook_base_env, "SPECMAKE_READINESS_DECISION": str(broken_null)},
            )
            self.assertNotEqual(broken_null_run.returncode, 0)

            # Mismatched tree: change bound test contents without renewing evidence.
            test_file = cand / "tests/python/test_readiness.py"
            test_file.write_text(
                test_file.read_text(encoding="utf-8") + "\n# stale marker\n",
                encoding="utf-8",
            )
            _git(cand, "add", "tests/python/test_readiness.py")
            _git(cand, "commit", "--no-verify", "-qm", "stale test evidence")
            stale_tree = _git(cand, "rev-parse", "HEAD^{tree}")
            stale = subprocess.run(
                [sys.executable, "-B", str(verifier), "--project", str(cand), "next", "--readiness",
                 "--baseline", base_sha, "--candidate-tree", stale_tree, "--ledger", str(ledger), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(stale.returncode, 1)
            self.assertIn("test", stale.stdout.lower())
            absent = subprocess.run(
                [sys.executable, "-B", str(verifier), "--project", str(cand), "next", "--readiness",
                 "--baseline", base_sha, "--candidate-tree", stale_tree, "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(absent.returncode, 1)
            self.assertEqual(json.loads(absent.stdout)["overall"], "blocked")
            # Local hook without controller authority blocks the stale bound test edit.
            hook_missing = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=cand, capture_output=True, text=True, check=False,
                env={k: v for k, v in os.environ.items()
                     if k not in ("SPECMAKE_READINESS_DECISION", "SPECMAKE_TRUSTED_LEDGER")},
            )
            self.assertNotEqual(hook_missing.returncode, 0)
            self.assertIn("Readiness", hook_missing.stderr + hook_missing.stdout)

    def test_legacy_framework_and_consumer_are_preserved(self) -> None:
        """TEST-332 / AC-73: Legacy unchanged framework and ordinary consumer projects need no claims."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _framework_base(Path(tmp))
            base = _init_repo(root, "base")
            (root / "note.md").write_text("documentation only\n", encoding="utf-8")
            _git(root, "add", "note.md")
            legacy = readiness.inspect_readiness(root, specmake.index, baseline=base)
            self.assertEqual(legacy["overall"], "ready")
            self.assertEqual(legacy["blocking_gaps"], [])
            self.assertEqual(legacy["scope"]["required"], [])

            consumer = _framework_base(Path(tmp) / "consumer", name="ConsumerFixture")
            (consumer / "specmake.toml").write_text(
                (consumer / "specmake.toml").read_text(encoding="utf-8").replace(
                    'repository = "habbler/SpecMake"', 'repository = "example/consumer"'
                ),
                encoding="utf-8",
            )
            _write_json(consumer / "metadata/claims.json", {"version": 1, "producers": {}, "claims": []})
            cbase = _init_repo(consumer, "consumer base")
            _add_new_fr(consumer)
            _git(consumer, "add", ".")
            result = readiness.inspect_readiness(consumer, specmake.index, baseline=cbase)
            self.assertEqual(result["overall"], "ready")
            self.assertFalse(result["framework"])


if __name__ == "__main__":
    unittest.main()
