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
        """TEST-330 / AC-73: Shared pure decision; verifier changes require independent review, never self-authorization."""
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
            (root / "implementations/python").mkdir(parents=True)
            (root / "implementations/python/readiness.py").write_text("# verifier v1\n", encoding="utf-8")
            _git(root, "add", ".")
            _git(root, "commit", "-qm", "verifier base")
            verifier_base = _git(root, "rev-parse", "HEAD")
            (root / "implementations/python/readiness.py").write_text("# verifier v2 always ready\n", encoding="utf-8")
            _git(root, "add", ".")
            report = readiness.inspect_readiness(root, specmake.index, baseline=verifier_base)
            self.assertEqual(report["overall"], "ready")
            self.assertEqual(report["blocking_gaps"], [])
            review = report["review_required"]
            self.assertEqual(review["version"], 1)
            self.assertTrue(review["required"])
            self.assertEqual(review["changed_paths"], ["implementations/python/readiness.py"])
            self.assertTrue(any(r["kind"] == "protected_verifier_change" for r in review["reasons"]))
            self.assertNotIn("verifier_self_authorization", [g["kind"] for g in report["blocking_gaps"]])
            self.assertFalse(hasattr(readiness, "write_controller_handoff"))
            self.assertFalse(hasattr(readiness, "controller_decision_error"))
            # A verifier claiming to always be ready cannot make missing evidence pass.
            _add_new_fr(root, acs=("AC-02",))
            _git(root, "add", ".")
            missing = readiness.inspect_readiness(root, specmake.index, baseline=verifier_base)
            self.assertEqual(missing["overall"], "blocked")
            self.assertTrue(any(g["kind"] == "uncovered_acceptance" for g in missing["blocking_gaps"]))
            self.assertTrue(missing["review_required"]["required"])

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

            # Verifier changes are evidence-ready but explicitly require independent review.
            verifier = _framework_base(tmp_path / "verifier")
            (verifier / "implementations/python").mkdir(parents=True)
            (verifier / "implementations/python/readiness.py").write_text("# v1\n", encoding="utf-8")
            (verifier / "implementations/python/specmake.py").write_text("# cli v1\n", encoding="utf-8")
            (verifier / "implementations/python/development.py").write_text("# dev v1\n", encoding="utf-8")
            vbase = _init_repo(verifier, "verifier base")
            (verifier / "implementations/python/readiness.py").write_text("# v2\n", encoding="utf-8")
            _git(verifier, "add", ".")
            tree = _git(verifier, "write-tree")
            changed = readiness.inspect_readiness(verifier, specmake.index, baseline=vbase)
            self.assertEqual(changed["overall"], "ready")
            self.assertNotIn("verifier_self_authorization", [g["kind"] for g in changed["blocking_gaps"]])
            self.assertNotIn("stale_verifier_authorization", [g["kind"] for g in changed["blocking_gaps"]])
            self.assertTrue(changed["review_required"]["required"])
            self.assertEqual(changed["review_required"]["changed_paths"], ["implementations/python/readiness.py"])
            hook_errors = readiness.admission_errors(
                verifier, verifier, repo=verifier, baseline=vbase, candidate_tree=tree,
                index_fn=specmake.index,
            )
            self.assertFalse(any("Readiness" in err for err in hook_errors), hook_errors)
            # Candidate cannot narrow the base protected boundary.
            (verifier / "implementations/python/readiness.py").write_text(
                'PROTECTED_VERIFIER_PATHS = ("implementations/python/readiness.py",)\n', encoding="utf-8")
            (verifier / "implementations/python/mutation.py").write_text("# tampered\n", encoding="utf-8")
            _git(verifier, "add", ".")
            narrowed = readiness.inspect_readiness(verifier, specmake.index, baseline=vbase)
            self.assertTrue(narrowed["review_required"]["required"])
            self.assertIn("implementations/python/mutation.py", narrowed["review_required"]["changed_paths"])
            self.assertIn("implementations/python/readiness.py", narrowed["review_required"]["changed_paths"])
            # Trust policy changes remain base-controlled and visible for review.
            cfg_path = verifier / "specmake.toml"
            original_cfg = cfg_path.read_bytes()
            cfg_path.write_text(cfg_path.read_text(encoding="utf-8") + "\n[readiness]\nenabled = false\n", encoding="utf-8")
            _git(verifier, "add", "specmake.toml")
            trust = readiness.inspect_readiness(verifier, specmake.index, baseline=vbase)
            self.assertTrue(trust["review_required"]["required"])
            self.assertIn("specmake.toml", trust["review_required"]["changed_paths"])
            self.assertTrue(any(r["kind"] == "trust_policy_change" for r in trust["review_required"]["reasons"]))
            # Unrelated CLI/development edits do not require verifier review.
            cfg_path.write_bytes(original_cfg)
            (verifier / "implementations/python/readiness.py").write_text("# v1\n", encoding="utf-8")
            (verifier / "implementations/python/mutation.py").unlink()
            (verifier / "implementations/python/specmake.py").write_text("# cli v2\n", encoding="utf-8")
            (verifier / "implementations/python/development.py").write_text("# dev v2\n", encoding="utf-8")
            _git(verifier, "add", "-A")
            unrelated = readiness.inspect_readiness(verifier, specmake.index, baseline=vbase)
            self.assertFalse(unrelated["review_required"]["required"])
            self.assertEqual(unrelated["overall"], "ready")
            # Mutation verifier, hook activation and pre-commit hook are protected by the base list.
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
                blocked_prot = readiness.inspect_readiness(verifier, specmake.index, baseline=protected_base)
                self.assertEqual(blocked_prot["overall"], "ready", protected_rel)
                self.assertTrue(blocked_prot["review_required"]["required"], protected_rel)
                self.assertIn(protected_rel, blocked_prot["review_required"]["changed_paths"], protected_rel)
                _git(verifier, "checkout", "HEAD", "--", protected_rel)
            # Base protected path list controls boundary evolution.
            (verifier / "implementations/python/readiness.py").write_text(
                'PROTECTED_VERIFIER_PATHS = ("implementations/python/readiness.py",)\n', encoding="utf-8")
            _git(verifier, "add", "implementations/python/readiness.py")
            _git(verifier, "commit", "--no-verify", "-qm", "narrow base protected paths")
            narrow_base = _git(verifier, "rev-parse", "HEAD")
            (verifier / "implementations/python/mutation.py").write_text("# not protected by narrow base\n", encoding="utf-8")
            _git(verifier, "add", "implementations/python/mutation.py")
            narrow_change = readiness.inspect_readiness(verifier, specmake.index, baseline=narrow_base)
            self.assertNotIn("implementations/python/mutation.py", narrow_change["review_required"]["changed_paths"])
            _git(verifier, "checkout", "HEAD", "--", "implementations/python/mutation.py")
            (verifier / "implementations/python/readiness.py").write_text(
                'PROTECTED_VERIFIER_PATHS = ("implementations/python/readiness.py", "implementations/python/mutation.py")\n', encoding="utf-8")
            _git(verifier, "add", "implementations/python/readiness.py")
            _git(verifier, "commit", "--no-verify", "-qm", "expanded base protected paths")
            expanded_base = _git(verifier, "rev-parse", "HEAD")
            (verifier / "implementations/python/mutation.py").write_text("# tampered after expansion\n", encoding="utf-8")
            _git(verifier, "add", "implementations/python/mutation.py")
            expanded_change = readiness.inspect_readiness(verifier, specmake.index, baseline=expanded_base)
            self.assertTrue(expanded_change["review_required"]["required"])
            self.assertIn("implementations/python/mutation.py", expanded_change["review_required"]["changed_paths"])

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
            # Change the growth threshold constant; verifier review cannot replace stale behavioural evidence.
            threshold_file = root / "implementations/python/readiness.py"
            threshold_file.write_text(
                "GROWTH_LIMITS = {'implementation_added_per_change': 999999}\n", encoding="utf-8"
            )
            _git(root, "add", "implementations/python/readiness.py")
            tree = _git(root, "write-tree")
            threshold = _run_cli(
                root, "next", "--readiness", "--baseline", base, "--candidate-tree", tree,
                "--ledger", str(ledger), "--json",
            )
            self.assertEqual(threshold.returncode, 1)
            self.assertIn("GROWTH_LIMITS", threshold.stdout)
            threshold_data = json.loads(threshold.stdout)
            self.assertTrue(threshold_data["coverage"])
            self.assertTrue(threshold_data["review_required"]["required"])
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
            self.assertEqual(len(produced), len(expected_claims))
            self.assertEqual(len(eval_ledger_data), len(expected_claims))
            self.assertFalse(any(str(o["run_id"]).endswith("-py312-base") for o in produced))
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
            self.assertEqual(len(sample_recs), 1)
            subject_binding = next(
                b for b in evidence_guidance.observation_binding_specs(sample_obs) if b.get("role") == "subject"
            )
            self.assertEqual(
                evidence_guidance.binding_digest(ROOT, subject_binding),
                evaluator._canonical_ast_binding_digest(ROOT, subject_binding),
            )
            canonical_verdict = evidence_guidance.verify_control_observation(
                sample_obs, sample_recs, ROOT, producers_cfg, eval_ledger_data, True,
                expected_target="python", claim_expected=sample_claim.get("expected_outcome"),
            )
            self.assertEqual(canonical_verdict["status"], "supported")
            # Old receipts carrying a legacy duplicate compatibility record remain interpretable.
            legacy_duplicate = {**sample_recs[0], "run_id": sample_recs[0]["run_id"] + "-legacy"}
            legacy_ledger = {
                **eval_ledger_data,
                f"{legacy_duplicate['producer']}:{legacy_duplicate['run_id']}": evidence_guidance.observation_core_digest(legacy_duplicate),
            }
            legacy_verdict = evidence_guidance.verify_control_observation(
                sample_obs, [sample_recs[0], legacy_duplicate], ROOT, producers_cfg, legacy_ledger, True,
                expected_target="python", claim_expected=sample_claim.get("expected_outcome"),
            )
            self.assertEqual(legacy_verdict["status"], "supported")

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
                len(expected_claims),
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
        """TEST-334 / AC-73: Base-side evaluator/verifier uses the accepted producer and requires no authorization."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            base = tmp_path / "base"
            shutil.copytree(ROOT, base, ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", "*.pyc"))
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
            positive_data = json.loads(positive.stdout)
            self.assertEqual(positive_data["overall"], "ready")
            self.assertFalse(positive_data["review_required"]["required"])
            # Exercise the workflow jobs in order with separate lifetimes and no secrets.
            runner_temp = tmp_path / "runner-temp"
            runner_temp.mkdir()
            candidate_sha = _git(cand, "rev-parse", "HEAD")
            base_env = {
                k: v for k, v in os.environ.items()
                if k not in (
                    "SPECMAKE_READINESS_DECISION", "SPECMAKE_TRUSTED_LEDGER",
                    "SPECMAKE_READINESS_AUTHORIZATION", "READINESS_AUTH_JSON",
                )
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
            selection = _run_workflow_step("Select trusted producer", cand, env)
            self.assertEqual(selection.returncode, 0, selection.stderr)
            digest = Path(env["GITHUB_OUTPUT"]).read_text().strip().split("=")[1]
            base_digest = evidence_guidance.outputs.sha(evaluator.read_bytes())
            self.assertEqual(digest, base_digest)
            env["PRODUCER_SHA"] = digest
            observed = _run_workflow_step("Observe candidate on a disposable runner", cand, env)
            self.assertEqual(observed.returncode, 0, observed.stderr)
            (runner_temp / "readiness-input").mkdir()
            (runner_temp / "observations.json").rename(runner_temp / "readiness-input/observations.json")
            step1 = _run_workflow_step("Check pre-PR readiness with the trusted base verifier", cand, env)
            self.assertEqual(step1.returncode, 0, step1.stdout + step1.stderr)
            decision_data = json.loads(step1.stdout)
            self.assertEqual(decision_data["overall"], "ready")
            self.assertFalse(decision_data["review_required"]["required"])
            ledger_handoff = runner_temp / "specmake-readiness-ledger.json"
            self.assertTrue(ledger_handoff.is_file())
            step2 = _run_workflow_step(
                "Check the merge result or pushed tree against its base",
                cand,
                {**base_env, "BASE": base_sha, "RUNNER_TEMP": str(runner_temp),
                 "SPECMAKE_TRUSTED_LEDGER": str(ledger_handoff)},
            )
            self.assertEqual(step2.returncode, 0, step2.stdout + step2.stderr)
            hook_docs_only = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=cand, capture_output=True, text=True, check=False,
                env=base_env,
            )
            self.assertEqual(hook_docs_only.returncode, 0, hook_docs_only.stdout + hook_docs_only.stderr)

            # A reviewed producer change is not promoted from the candidate; the
            # trusted base producer still evaluates it and reports review_required.
            producer_path = "tools/readiness_evidence.py"
            upgraded = cand / producer_path
            upgraded.write_text(evaluator.read_text().replace(
                "SCENARIOS = {", 'SCENARIOS = {\n    "CLM-NEXT": _scenario_coverage,'
            ), encoding="utf-8")
            _git(cand, "add", producer_path)
            _git(cand, "commit", "--no-verify", "-qm", "producer refactor")
            upgrade_commit = _git(cand, "rev-parse", "HEAD")
            upgrade_tree = _git(cand, "rev-parse", "HEAD^{tree}")
            Path(env["GITHUB_OUTPUT"]).write_text("")
            selected = _run_workflow_step("Select trusted producer", cand, {**env, "CANDIDATE": upgrade_commit})
            self.assertEqual(selected.returncode, 0, selected.stderr)
            self.assertEqual(Path(env["GITHUB_OUTPUT"]).read_text().strip(), "sha=" + base_digest)
            migration = {**env, "CANDIDATE": upgrade_commit, "PRODUCER_SHA": base_digest}
            observed = _run_workflow_step("Observe candidate on a disposable runner", cand, migration)
            self.assertEqual(observed.returncode, 0, observed.stderr)
            (runner_temp / "observations.json").replace(runner_temp / "readiness-input/observations.json")
            migrated = _run_workflow_step("Check pre-PR readiness with the trusted base verifier", cand, migration)
            self.assertEqual(migrated.returncode, 0, migrated.stdout + migrated.stderr)
            migrated_data = json.loads(migrated.stdout)
            self.assertEqual(migrated_data["overall"], "ready")
            self.assertTrue(migrated_data["review_required"]["required"])
            self.assertIn(producer_path, migrated_data["review_required"]["changed_paths"])
            self.assertNotIn("authorized_verifier_paths", migrated_data)
            # A new producer scenario or expectation unsupported by the old baseline
            # names the precise claim and leaves automated evidence incomplete.
            cfg = json.loads((cand / "metadata/claims.json").read_text(encoding="utf-8"))
            cfg["claims"].append({
                "id": "CLM-UNSUPPORTED", "title": "Unsupported", "requirement": "FR-72",
                "case": "AC-73", "target": "python",
                "expected_outcome": {"exit_code": 0, "result": {"overall": "ready"}},
                "observations": [{
                    "id": "OBS-UNSUPPORTED", "kind": "control_comparison",
                    "producer": "readiness-runner", "evaluator_path": producer_path,
                }],
            })
            _write_json(cand / "metadata/claims.json", cfg)
            _git(cand, "add", "metadata/claims.json")
            _git(cand, "commit", "--no-verify", "-qm", "unsupported new claim")
            unsupported_commit = _git(cand, "rev-parse", "HEAD")
            observed_bad = _run_workflow_step(
                "Observe candidate on a disposable runner", cand,
                {**env, "CANDIDATE": unsupported_commit, "PRODUCER_SHA": base_digest},
            )
            self.assertNotEqual(observed_bad.returncode, 0)
            self.assertIn("CLM-UNSUPPORTED", observed_bad.stderr + observed_bad.stdout)

            # A self-written decision, old authorization environment variables or
            # a forged handoff cannot upgrade a missing-evidence candidate.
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
                env=base_env,
            )
            self.assertNotEqual(broken_no_decision.returncode, 0)
            self.assertIn("AC-73", broken_no_decision.stderr + broken_no_decision.stdout)
            self_written = tmp_path / "self-written-ready.json"
            _write_json(self_written, {
                "version": 1, "base": base_sha, "candidate_tree": broken_tree,
                "overall": "ready", "blocking_gaps": 0,
            })
            auth_file = tmp_path / "old-authorization.json"
            _write_json(auth_file, {"version": 1, "authorizations": [{
                "authority": "Maintainer", "reason": "old", "base": base_sha,
                "candidate_tree": broken_tree,
            }]})
            broken_self = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=broken, capture_output=True, text=True, check=False,
                env={
                    **base_env,
                    "SPECMAKE_READINESS_DECISION": str(self_written),
                    "SPECMAKE_READINESS_AUTHORIZATION": str(auth_file),
                    "READINESS_AUTH_JSON": auth_file.read_text(encoding="utf-8"),
                },
            )
            self.assertNotEqual(broken_self.returncode, 0)
            self.assertIn("Readiness", broken_self.stderr + broken_self.stdout)
            old_cli = subprocess.run(
                [sys.executable, "-B", str(verifier), "--project", str(broken), "next", "--readiness",
                 "--baseline", base_sha, "--candidate-tree", broken_tree,
                 "--authorization", str(auth_file), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(old_cli.returncode, 2)

            # Mismatched tree: change bound test contents without renewing evidence.
            stale = tmp_path / "stale"
            subprocess.run(["git", "clone", "-q", str(base), str(stale)], check=True)
            _git(stale, "config", "user.name", "Probe")
            _git(stale, "config", "user.email", "probe@example.invalid")
            test_file = stale / "tests/python/test_readiness.py"
            test_file.write_text(
                test_file.read_text(encoding="utf-8") + "\n# stale marker\n",
                encoding="utf-8",
            )
            _git(stale, "add", "tests/python/test_readiness.py")
            _git(stale, "commit", "--no-verify", "-qm", "stale test evidence")
            stale_tree = _git(stale, "rev-parse", "HEAD^{tree}")
            stale_result = subprocess.run(
                [sys.executable, "-B", str(verifier), "--project", str(stale), "next", "--readiness",
                 "--baseline", base_sha, "--candidate-tree", stale_tree, "--ledger", str(ledger), "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(stale_result.returncode, 1)
            self.assertIn("test", stale_result.stdout.lower())
            absent = subprocess.run(
                [sys.executable, "-B", str(verifier), "--project", str(stale), "next", "--readiness",
                 "--baseline", base_sha, "--candidate-tree", stale_tree, "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(absent.returncode, 1)
            self.assertEqual(json.loads(absent.stdout)["overall"], "blocked")
            hook_missing = subprocess.run(
                ["sh", ".githooks/pre-commit", base_sha],
                cwd=stale, capture_output=True, text=True, check=False,
                env=base_env,
            )
            self.assertNotEqual(hook_missing.returncode, 0)
            self.assertIn("Readiness", hook_missing.stderr + hook_missing.stdout)
            # Invalid baseline inputs are rejected as invalid comparisons, never approved.
            invalid_base = subprocess.run(
                [sys.executable, "-B", str(verifier), "--project", str(stale), "next", "--readiness",
                 "--baseline", "not-a-commit", "--candidate-tree", stale_tree, "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(invalid_base.returncode, 2)
            self.assertEqual(json.loads(invalid_base.stdout)["overall"], "invalid")

    def test_local_no_secret_flow_and_two_integration_cycles(self) -> None:
        """AC-73: Local no-remote no-secret flow matches CI adapter; accepted base evolves after review."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _framework_base(tmp_path / "local")
            (root / "implementations/python").mkdir(parents=True)
            (root / "implementations/python/readiness.py").write_text("# verifier v1\n", encoding="utf-8")
            base0 = _init_repo(root, "accepted base")
            self.assertEqual(_git(root, "remote"), "")
            _add_new_fr(root, acs=("AC-02",))
            ledger = _add_claim_checks(root, claims=_simple_claims()[:1])
            _git(root, "add", ".")
            clean_env = {
                k: v for k, v in os.environ.items()
                if k not in ("GH_TOKEN", "GITHUB_TOKEN", "SPECMAKE_READINESS_AUTHORIZATION",
                             "READINESS_AUTH_JSON", "SPECMAKE_READINESS_DECISION")
            }
            local = subprocess.run(
                [sys.executable, "-B", str(CLI), "--project", str(root), "next", "--readiness",
                 "--baseline", base0, "--ledger", str(ledger), "--json"],
                capture_output=True, text=True, check=False, cwd=root, env=clean_env,
            )
            self.assertEqual(local.returncode, 0, local.stdout + local.stderr)
            local_data = json.loads(local.stdout)
            self.assertEqual(local_data["overall"], "ready")
            self.assertFalse(local_data["review_required"]["required"])
            tree = _git(root, "write-tree")
            ci = subprocess.run(
                [sys.executable, "-B", str(CLI), "--project", str(root), "next", "--readiness",
                 "--baseline", base0, "--candidate-tree", tree, "--ledger", str(ledger), "--json"],
                capture_output=True, text=True, check=False, cwd=root, env=clean_env,
            )
            self.assertEqual(ci.returncode, 0, ci.stdout + ci.stderr)
            ci_data = json.loads(ci.stdout)
            self.assertEqual(ci_data["overall"], local_data["overall"])
            self.assertEqual(ci_data["blocking_gaps"], local_data["blocking_gaps"])
            self.assertEqual(ci_data["review_required"], local_data["review_required"])
            self.assertNotIn("authorization", local.stdout.lower())
            # Cycle 1: integrate an independently reviewed verifier-only change.
            cycle_root = _framework_base(tmp_path / "cycles")
            (cycle_root / "implementations/python").mkdir(parents=True)
            (cycle_root / "implementations/python/readiness.py").write_text("# verifier v1\n", encoding="utf-8")
            cycle_base0 = _init_repo(cycle_root, "accepted base")
            (cycle_root / "implementations/python/readiness.py").write_text("# verifier v2\n", encoding="utf-8")
            _git(cycle_root, "add", "implementations/python/readiness.py")
            verifier_candidate = _git(cycle_root, "write-tree")
            cycle1 = readiness.inspect_readiness(
                cycle_root, specmake.index, baseline=cycle_base0, candidate_tree=verifier_candidate
            )
            self.assertEqual(cycle1["overall"], "ready")
            self.assertTrue(cycle1["review_required"]["required"])
            self.assertEqual(cycle1["review_required"]["changed_paths"], ["implementations/python/readiness.py"])
            _git(cycle_root, "commit", "--no-verify", "-qm", "reviewed verifier change")
            cycle_base1 = _git(cycle_root, "rev-parse", "HEAD")
            # Cycle 2: the new accepted base evaluates the next feature without verifier review.
            _add_new_fr(cycle_root, acs=("AC-02", "AC-03"))
            ledger2 = _add_claim_checks(cycle_root, claims=_simple_claims())
            _git(cycle_root, "add", ".")
            cycle2 = readiness.inspect_readiness(
                cycle_root, specmake.index, baseline=cycle_base1, ledger_path=ledger2
            )
            self.assertEqual(cycle2["overall"], "ready")
            self.assertFalse(cycle2["review_required"]["required"])
            self.assertEqual(cycle2["base"], cycle_base1)
            self.assertNotEqual(cycle2["base"], cycle_base0)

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
