"""AC-66 through AC-69. Independent fixtures, replay perturbations and read-only guidance."""
from __future__ import annotations

import ast
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import development, evidence_guidance, outputs, python_facts, specmake

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "implementations/python/specmake.py"


def _sha(data: bytes | str) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def _canonical_sha(value: object) -> str:
    return _sha(json.dumps(value, sort_keys=True, separators=(",", ":")))


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _make_consumer_project(base_dir: Path, *, with_git: bool = True) -> Path:
    """Create a minimal independent consumer project without depending on FR-63 on main."""
    root = base_dir / "consumer"
    root.mkdir(parents=True, exist_ok=True)
    (root / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (root / "specmake.toml").write_text(
        '[project]\nname = "ConsumerFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n',
        encoding="utf-8",
    )
    (root / "specs").mkdir()
    (root / "specs/clauses.md").write_text(
        "# Clauses\n\n"
        "## BR-01 Preserve consumer rules\n\nKeep consumer behaviour traceable.\n\n"
        "## FR-90 Boundary classification and mutation replay\n\n"
        "Verify classifier unit logic and independent boundary mutation execution.\n\n"
        "## FM-90 Boundary mutation contract\n\n"
        "Require independent execution evidence for `adult(age)` at age 18.\n\n"
        "## AC-90 Boundary mutation and report continuity\n\n"
        "Check classifier unit behaviour, boundary mutation replay and public report output.\n\n"
        "## FR-91 Public summary CLI continuity\n\n"
        "Emit reviewed summary counts via fresh-process CLI without private diagnostics.\n\n"
        "## FM-91 Public summary contract\n\n"
        "Allowlist public summary fields and redact private markers.\n\n"
        "## AC-91 Public summary verification\n\n"
        "Invoke the summary CLI in a fresh process and inspect public outputs.\n",
        encoding="utf-8",
    )
    _write_json(
        root / "metadata/dependencies/trace.json",
        {
            "FR-90": ["BR-01"],
            "FM-90": ["FR-90"],
            "AC-90": ["FM-90"],
            "FR-91": ["BR-01"],
            "FM-91": ["FR-91"],
            "AC-91": ["FM-91"],
        },
    )
    (root / "src").mkdir()
    (root / "src/adult.py").write_text(
        "def adult(age: int) -> bool:\n    return age >= 18\n\n"
        "def classify_supplied(label: str) -> str:\n    return 'detected' if label == 'killed' else 'open'\n",
        encoding="utf-8",
    )
    (root / "cases").mkdir()
    _write_json(
        root / "cases/ac90.json",
        {"subject": "src/adult.py", "boundary": 18, "operator": "ge_to_gt"},
    )
    (root / "tools").mkdir()
    (root / "tools/evaluator.py").write_text(
        "# Independent fixture evaluator marker v1\nVERSION = 1\n",
        encoding="utf-8",
    )
    (root / "tests/python").mkdir(parents=True)
    (root / "tests/python/test_classifier.py").write_text(
        "import unittest\nfrom src.adult import classify_supplied\n\n"
        "class ClassifierTests(unittest.TestCase):\n"
        "    def test_supplied_killed(self) -> None:\n"
        "        self.assertEqual(classify_supplied('killed'), 'detected')\n",
        encoding="utf-8",
    )
    (root / "tests/python/test_adult.py").write_text(
        "import unittest\nfrom src.adult import adult\n\n"
        "class AdultTests(unittest.TestCase):\n"
        "    def test_above_and_below(self) -> None:\n"
        "        self.assertTrue(adult(19))\n"
        "        self.assertFalse(adult(17))\n\n"
        "    def test_boundary_eighteen(self) -> None:\n"
        "        self.assertTrue(adult(18))\n",
        encoding="utf-8",
    )
    _write_json(
        root / "metadata/development.json",
        {
            "evidence_inputs": ["src/*.py", "tests/python/test*.py", "cases/*.json", "tools/*.py"],
            "requirements": {
                "FR-90": [
                    "verified",
                    "Classifier unit check and mutation execution.",
                    ["AC-90"],
                    ["test_classifier.ClassifierTests.test_supplied_killed"],
                ],
                "FR-91": [
                    "verified",
                    "CLI and public summary verification.",
                    ["AC-91"],
                    ["test_classifier.ClassifierTests.test_supplied_killed"],
                ],
            },
            "milestones": [["M1", "Pass AC-90 and AC-91", [], ["FR-90", "FR-91"]]],
        },
    )
    # Record a valid current unit-test receipt where the supplied-"killed" classifier test passed.
    rows = specmake.index(root)
    dev_cfg = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
    digest = development.inputs(root, dev_cfg, rows)
    _write_json(
        root / "metadata/provenance/tests.json",
        {
            "inputs": digest,
            "result": "passed",
            "passed": ["test_classifier.ClassifierTests.test_supplied_killed"],
        },
    )
    if with_git:
        _git(root, "init", "-q")
        _git(root, "config", "user.name", "Tester")
        _git(root, "config", "user.email", "tester@example.invalid")
        _git(root, "add", ".")
        _git(root, "commit", "-qm", "initial consumer fixture")
    return root


def _run_cli(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(CLI), "--project", str(root), *args],
        capture_output=True,
        text=True,
        cwd=root,
        check=False,
    )


def _accept_review(root: Path, req: str, token: object, reason: str) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        development.review(root, specmake.index, req, token, reason)  # type: ignore[arg-type]


def _independent_ast_digest(source: str, class_name: str | None, name: str) -> str:
    tree = ast.parse(source)
    if class_name is None:
        node = next(
            n for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
        )
    else:
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
        node = next(
            n for n in cls.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
        )
    payload = json.dumps(
        python_facts.canonical_ast(node), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _independent_constant_digest(source: str, name: str) -> str:
    tree = ast.parse(source)
    node = next(
        n for n in tree.body
        if isinstance(n, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == name for target in n.targets)
    )
    payload = json.dumps(
        python_facts.canonical_ast(node), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _independent_node_digest(node: ast.AST) -> str:
    payload = json.dumps(
        python_facts.canonical_ast(node), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _independent_walk_ast_digest(source: str, kind: str, name: str) -> str:
    tree = ast.parse(source)
    if kind == "function":
        matches = [
            n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
        ]
    else:
        matches = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == name for target in n.targets)
        ]
    if len(matches) != 1:
        raise AssertionError(f"expected one {kind} named {name}, got {len(matches)}")
    return _independent_node_digest(matches[0])


def _independent_class_path_ast_digest(source: str, class_path: tuple[str, ...], name: str) -> str:
    body = ast.parse(source).body
    for class_name in class_path:
        cls = next(n for n in body if isinstance(n, ast.ClassDef) and n.name == class_name)
        body = cls.body
    node = next(
        n for n in body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name
    )
    return _independent_node_digest(node)


def _independent_clause_digest(raw: bytes, clause_id: str) -> str:
    text = raw.decode("utf-8")
    start = text.index(f"## {clause_id}")
    next_heading = text.find("\n## ", start + 3)
    section = text[start:] if next_heading < 0 else text[start:next_heading + 1]
    return hashlib.sha256(section.encode("utf-8")).hexdigest()


class EvidenceGuidanceTests(unittest.TestCase):
    def test_unconfigured_project_preserved(self) -> None:
        """TEST-300 / AC-66: Projects without metadata/claims.json keep existing behaviour."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            # Accept FR-90 and FR-91 reviews under ordinary workflow.
            for req, ac in (("FR-90", "AC-90"), ("FR-91", "AC-91")):
                rows = specmake.index(root)
                token = development.assess(root, rows, {})["requirements"][req]["token"]
                _accept_review(
                    root,
                    req,
                    token,
                    f"Verified {ac} via test_classifier.ClassifierTests.test_supplied_killed on baseline.",
                )
            rows = specmake.index(root)
            assessed = development.assess(root, rows, {})
            self.assertEqual(assessed["requirements"]["FR-90"]["stage"], "verified")
            self.assertEqual(assessed["requirements"]["FR-90"]["evidence"], "passed")
            self.assertNotIn("claim_gaps", assessed["requirements"]["FR-90"])

            proc_json = _run_cli(root, "next", "FR-90", "--json")
            self.assertEqual(proc_json.returncode, 0, proc_json.stderr)
            payload = json.loads(proc_json.stdout)
            self.assertEqual(payload["status"], "unconfigured")
            self.assertEqual(payload["claims"], [])
            self.assertEqual(payload["acceptance"], "current")

            proc_text = _run_cli(root, "next", "FR-90")
            self.assertEqual(proc_text.returncode, 0, proc_text.stderr)
            self.assertIn("unconfigured", proc_text.stdout.lower())

    def test_claim_schema_validation(self) -> None:
        """TEST-301 / AC-66: Reject unknown IDs, duplicate keys, cycles and bad versions."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp), with_git=False)
            rows = specmake.index(root)
            base_cfg = {
                "version": 1,
                "producers": {"runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}},
                "claims": [
                    {
                        "id": "CLM-1",
                        "title": "Mutation replay",
                        "requirement": "FR-90",
                        "case": "AC-90",
                        "target": "python",
                        "prerequisites": [],
                        "observations": [
                            {
                                "id": "OBS-1",
                                "kind": "classifier_check",
                                "test": "test_classifier.ClassifierTests.test_supplied_killed",
                            }
                        ],
                    }
                ],
            }
            # Bad version
            bad_ver = dict(base_cfg, version=2)
            _write_json(root / "metadata/claims.json", bad_ver)
            with self.assertRaisesRegex(ValueError, "version"):
                evidence_guidance.load_claims(root, rows)

            # Unknown FR
            bad_fr = copy.deepcopy(base_cfg)
            bad_fr["claims"][0]["requirement"] = "FR-999"
            _write_json(root / "metadata/claims.json", bad_fr)
            with self.assertRaisesRegex(ValueError, "FR-999"):
                evidence_guidance.load_claims(root, rows)

            # Unknown AC
            bad_ac = copy.deepcopy(base_cfg)
            bad_ac["claims"][0]["case"] = "AC-999"
            _write_json(root / "metadata/claims.json", bad_ac)
            with self.assertRaisesRegex(ValueError, "AC-999"):
                evidence_guidance.load_claims(root, rows)

            # Duplicate claim ID
            dup_claim = copy.deepcopy(base_cfg)
            dup_claim["claims"].append(copy.deepcopy(base_cfg["claims"][0]))
            _write_json(root / "metadata/claims.json", dup_claim)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                evidence_guidance.load_claims(root, rows)

            # Cycle in prerequisites
            cyc = copy.deepcopy(base_cfg)
            c2 = copy.deepcopy(base_cfg["claims"][0])
            c2["id"] = "CLM-2"
            c2["prerequisites"] = ["CLM-1"]
            cyc["claims"][0]["prerequisites"] = ["CLM-2"]
            cyc["claims"].append(c2)
            _write_json(root / "metadata/claims.json", cyc)
            with self.assertRaisesRegex(ValueError, "cycle"):
                evidence_guidance.load_claims(root, rows)
            bad_cli = _run_cli(root, "next", "FR-90", "--json")
            self.assertEqual(bad_cli.returncode, 2)

    def test_green_classifier_vs_missing_execution_and_promotion_gate(self) -> None:
        """TEST-302 / AC-66: Green unit classifier keeps unit pass visible while holding execution pending."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            claims_cfg = {
                "version": 1,
                "producers": {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}},
                "claims": [
                    {
                        "id": "CLM-MUT",
                        "title": "Mutation detection",
                        "requirement": "FR-90",
                        "case": "AC-90",
                        "target": "python",
                        "prerequisites": [],
                        "next_action": {
                            "summary": "run the inclusive-boundary fixture in an isolated trusted checkout",
                            "command": "python3 tools/run_mutation.py --case AC-90",
                            "effects": ["read", "execute", "write"],
                        },
                        "observations": [
                            {
                                "id": "OBS-UNIT",
                                "kind": "classifier_check",
                                "test": "test_classifier.ClassifierTests.test_supplied_killed",
                            },
                            {
                                "id": "OBS-EXEC",
                                "kind": "mutation_execution",
                                "producer": "trusted-runner",
                                "subject": "src/adult.py",
                                "family": "relational_boundary",
                                "operator": "ge_to_gt",
                                "case_path": "cases/ac90.json",
                                "evaluator_path": "tools/evaluator.py",
                                "test_paths": ["tests/python/test_adult.py"],
                                "config": {"replay": "full"},
                                "obligations": [
                                    {
                                        "id": "MUT-1",
                                        "subject": "src/adult.py",
                                        "family": "relational_boundary",
                                        "operator": "ge_to_gt",
                                    }
                                ],
                                "require_full_replay": True,
                            },
                        ],
                    }
                ],
            }
            _write_json(root / "metadata/claims.json", claims_cfg)
            rows = specmake.index(root)
            assessed = development.assess(root, rows, {})
            # Unit pass remains visible, but verified stage is gated to review required!
            self.assertEqual(assessed["requirements"]["FR-90"]["evidence"], "passed")
            self.assertFalse(assessed["requirements"]["FR-90"]["ready"])
            self.assertEqual(assessed["requirements"]["FR-90"]["stage"], "review required")

            report = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90")
            self.assertEqual(report["status"], "pending")
            self.assertEqual(
                report["mapped_tests"],
                [{"id": "test_classifier.ClassifierTests.test_supplied_killed", "status": "passed"}],
            )
            self.assertEqual(report["claims"][0]["status"], "pending")
            self.assertIn("OBS-EXEC", " ".join(report["claims"][0]["missing"]))
            self.assertEqual(report["acceptance"], "pending")
            text = evidence_guidance.format_next_text(report)
            self.assertIn("FR-90 / AC-90", text)
            self.assertIn("passed", text)
            self.assertIn("pending", text)
            self.assertIn("run the inclusive-boundary fixture in an isolated trusted checkout", text)

            # Self-declared "killed" / "authenticated": True without real execution & ledger cannot clear it.
            _write_json(
                root / "metadata/provenance/claims.json",
                {
                    "version": 1,
                    "observations": [
                        {
                            "observation_id": "OBS-EXEC",
                            "claim_id": "CLM-MUT",
                            "kind": "mutation_execution",
                            "run_id": "forged-1",
                            "producer": "trusted-runner",
                            "target": "python",
                            "result": "killed",
                            "success": True,
                            "authenticated": True,
                            "full_replay": True,
                        }
                    ],
                },
            )
            forged_report = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90")
            self.assertNotEqual(forged_report["claims"][0]["status"], "supported")
            self.assertNotEqual(forged_report["status"], "complete")

    def test_partial_clearance_withdrawal_and_contradictions(self) -> None:
        """TEST-303 / AC-66: Partial clearance, digest bindings, unauthenticated copy and conflicting records."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            ledger_path = root / ".build/trusted-claims.json"
            claims_cfg = {
                "version": 1,
                "producers": {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}},
                "claims": [
                    {
                        "id": "CLM-MUT",
                        "title": "Mutation execution",
                        "requirement": "FR-90",
                        "case": "AC-90",
                        "target": "python",
                        "prerequisites": [],
                        "next_action": {
                            "summary": "run isolated boundary mutation replay",
                            "command": "python3 tools/run_mutation.py",
                            "effects": ["read", "execute", "write"],
                        },
                        "observations": [
                            {
                                "id": "OBS-MUT",
                                "kind": "mutation_execution",
                                "producer": "trusted-runner",
                                "subject": "src/adult.py",
                                "family": "relational_boundary",
                                "operator": "ge_to_gt",
                                "case_path": "cases/ac90.json",
                                "evaluator_path": "tools/evaluator.py",
                                "test_paths": ["tests/python/test_adult.py"],
                                "config": {"replay": "full"},
                                "obligations": [
                                    {
                                        "id": "MUT-1",
                                        "subject": "src/adult.py",
                                        "family": "relational_boundary",
                                        "operator": "ge_to_gt",
                                    }
                                ],
                                "require_full_replay": True,
                            }
                        ],
                    },
                    {
                        "id": "CLM-PUBLIC",
                        "title": "Public report rendering",
                        "requirement": "FR-90",
                        "case": "AC-90",
                        "target": "python",
                        "prerequisites": ["CLM-MUT"],
                        "next_action": {
                            "summary": "verify public output rendering",
                            "command": "python3 tools/check_public.py",
                            "effects": ["read", "execute"],
                        },
                        "observations": [
                            {
                                "id": "OBS-PUB",
                                "kind": "public_render",
                                "producer": "trusted-runner",
                                "subject": "src/adult.py",
                                "evaluator_path": "tools/evaluator.py",
                                "config": {"format": "html"},
                                "expected_counts": {"killed": 1, "confirmed_survivors": 0},
                            }
                        ],
                    },
                ],
            }
            _write_json(root / "metadata/claims.json", claims_cfg)

            # Produce a real authenticated mutation campaign observation via isolated runner.
            campaign = evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-MUT",
                    "claim_id": "CLM-MUT",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": [
                        {
                            "id": "MUT-1",
                            "subject": "src/adult.py",
                            "family": "relational_boundary",
                            "operator": "ge_to_gt",
                        }
                    ],
                },
                ledger_path=ledger_path,
            )
            self.assertEqual(campaign["counts"]["killed"], 1)

            # Frozen Control 2: Only CLM-MUT clears; CLM-PUBLIC and human Acceptance remain pending!
            rep = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=ledger_path)
            by_id = {c["claim"]: c for c in rep["claims"]}
            self.assertEqual(by_id["CLM-MUT"]["status"], "supported")
            self.assertEqual(by_id["CLM-PUBLIC"]["status"], "pending")
            self.assertEqual(rep["acceptance"], "pending")
            self.assertEqual(rep["status"], "pending")

            # Even a matching ledger bundled with the candidate is not a trust root.
            with patch.dict(os.environ, {"SPECMAKE_TRUSTED_LEDGER": ""}):
                bundled = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90")
            self.assertEqual(bundled["claims"][0]["status"], "unverifiable")

            # Plausible JSON copied without trusted ledger witness -> unverifiable (offline digests ok, auth missing).
            empty_ledger = root / ".build/empty-ledger.json"
            _write_json(empty_ledger, {})
            unauth = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=empty_ledger)
            self.assertEqual(unauth["claims"][0]["status"], "unverifiable")
            self.assertIn("ledger", unauth["claims"][0]["reason"].lower())

            # Offline checkout with no ledger file at all exposes offline verification vs missing producer ledger.
            missing_ledger = root / ".build/absent-ledger.json"
            offline = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=missing_ledger)
            self.assertEqual(offline["claims"][0]["status"], "unverifiable")
            self.assertIn("offline", offline["claims"][0]["reason"].lower())

            # Edit only test assertion in test_adult.py while preserving test IDs and code -> becomes stale!
            test_file = root / "tests/python/test_adult.py"
            orig_test = test_file.read_text(encoding="utf-8")
            test_file.write_text(
                orig_test.replace("self.assertTrue(adult(18))", "self.assertIsNotNone(adult(18))"),
                encoding="utf-8",
            )
            stale_test = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=ledger_path)
            self.assertEqual(stale_test["claims"][0]["status"], "stale")
            self.assertIn("test_adult.py", stale_test["claims"][0]["reason"])
            test_file.write_text(orig_test, encoding="utf-8")

            # Edit subject source -> stale
            src_file = root / "src/adult.py"
            orig_src = src_file.read_text(encoding="utf-8")
            src_file.write_text(orig_src + "\n# comment edit changes source snapshot\n", encoding="utf-8")
            stale_src = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=ledger_path)
            self.assertEqual(stale_src["claims"][0]["status"], "stale")
            src_file.write_text(orig_src, encoding="utf-8")

            # Edit case expectation -> stale
            case_file = root / "cases/ac90.json"
            orig_case = case_file.read_text(encoding="utf-8")
            _write_json(case_file, {"subject": "src/adult.py", "boundary": 21, "operator": "ge_to_gt"})
            stale_case = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=ledger_path)
            self.assertEqual(stale_case["claims"][0]["status"], "stale")
            case_file.write_text(orig_case, encoding="utf-8")

            # Edit evaluator -> stale
            eval_file = root / "tools/evaluator.py"
            orig_eval = eval_file.read_text(encoding="utf-8")
            eval_file.write_text(orig_eval + "VERSION = 2\n", encoding="utf-8")
            stale_eval = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=ledger_path)
            self.assertEqual(stale_eval["claims"][0]["status"], "stale")
            eval_file.write_text(orig_eval, encoding="utf-8")

            # Wrong target, failed baseline, absent witness test, swapped baseline/mutant runs
            prov_orig = json.loads((root / "metadata/provenance/claims.json").read_text(encoding="utf-8"))
            ledger_orig = json.loads(ledger_path.read_text(encoding="utf-8"))
            for label, tamper in (
                ("wrong-target", lambda r: r.__setitem__("target", "rust")),
                (
                    "failed-baseline",
                    lambda r: r["mutants"][0]["attempts"][-1]["baseline_run"]["completed"][
                        "test_adult.AdultTests.test_boundary_eighteen"
                    ].__setitem__("status", "failed"),
                ),
                (
                    "absent-witness",
                    lambda r: r["mutants"][0].__setitem__("witnesses", ["test_adult.AdultTests.test_nonexistent"]),
                ),
                (
                    "swapped-runs",
                    lambda r: (
                        r["mutants"][0]["attempts"][-1].__setitem__(
                            "baseline_run", copy.deepcopy(r["mutants"][0]["attempts"][-1]["mutant_run"])
                        )
                    ),
                ),
            ):
                bad_rec = copy.deepcopy(prov_orig["observations"][0])
                bad_rec["run_id"] = f"tamper-{label}"
                tamper(bad_rec)
                _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": [bad_rec]})
                _write_json(
                    ledger_path,
                    {f"trusted-runner:tamper-{label}": evidence_guidance.observation_core_digest(bad_rec)},
                )
                tampered_rep = evidence_guidance.inspect_requirement(
                    root, specmake.index, "FR-90", ledger_path=ledger_path
                )
                self.assertNotEqual(tampered_rep["claims"][0]["status"], "supported", label)

            # Explicit withdrawal (empty observations) restores pending
            _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": []})
            withdrawn = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=ledger_path)
            self.assertEqual(withdrawn["claims"][0]["status"], "pending")

            # Restore original valid observation before contradiction test
            _write_json(root / "metadata/provenance/claims.json", prov_orig)
            _write_json(ledger_path, ledger_orig)

            # Contradicting second observation for the same immutable case -> disputed citing BOTH run IDs!
            prov_path = root / "metadata/provenance/claims.json"
            prov = json.loads(prov_path.read_text(encoding="utf-8"))
            second = copy.deepcopy(prov["observations"][0])
            second["run_id"] = "contradicting-run-2"
            # Flip mutant run witness in second record to all-passed (survived) and register in ledger
            mut_rec = second["mutants"][0]
            mut_rec["witnesses"] = []
            for tid, entry in mut_rec["attempts"][-1]["mutant_run"]["completed"].items():
                entry["status"] = "passed"
                entry["subtests"] = []
            mut_rec["attempts"][-1]["mutant_run"]["totals"]["failed"] = 0
            mut_rec["attempts"][-1]["mutant_run"]["totals"]["passed"] = len(
                mut_rec["attempts"][-1]["mutant_run"]["completed"]
            )
            prov["observations"].append(second)
            _write_json(prov_path, prov)
            ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
            ledger[f"trusted-runner:{second['run_id']}"] = evidence_guidance.observation_core_digest(second)
            _write_json(ledger_path, ledger)

            disputed = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90", ledger_path=ledger_path)
            self.assertEqual(disputed["claims"][0]["status"], "disputed")
            refs = " ".join(disputed["claims"][0]["evidence_references"])
            self.assertIn(prov["observations"][0]["run_id"], refs)
            self.assertIn("contradicting-run-2", refs)

    def test_stage2_adult_boundary_campaign_progression(self) -> None:
        """TEST-304 / AC-67: Independent adult(age) >= 18 -> > 18 progression across 4 fixtures."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp), with_git=False)
            ledger = root / ".build/trusted-claims.json"
            test_file = root / "tests/python/test_adult.py"
            spec = {
                "observation_id": "OBS-MUT",
                "claim_id": "CLM-MUT",
                "producer": "trusted-runner",
                "target": "python",
                "subject": "src/adult.py",
                "family": "relational_boundary",
                "operator": "ge_to_gt",
                "case_path": "cases/ac90.json",
                "evaluator_path": "tools/evaluator.py",
                "test_paths": ["tests/python/test_adult.py"],
                "config": {"replay": "full"},
                "obligations": [
                    {
                        "id": "MUT-1",
                        "subject": "src/adult.py",
                        "family": "relational_boundary",
                        "operator": "ge_to_gt",
                    }
                ],
            }

            # 1. Assert age 19 only -> branches [True], survives full replay
            test_file.write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_nineteen(self) -> None:\n"
                "        self.assertTrue(adult(19))\n",
                encoding="utf-8",
            )
            r1 = evidence_guidance.run_reference_campaign(root, spec, ledger_path=ledger)
            self.assertEqual(r1["branches_observed"], [True])
            self.assertEqual(r1["counts"]["killed"], 0)
            self.assertEqual(r1["counts"]["confirmed_survivors"], 1)

            # 2. Add age 17 in same test -> branches [True, False], still survives
            test_file.write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_nineteen_and_seventeen(self) -> None:\n"
                "        self.assertTrue(adult(19))\n"
                "        self.assertFalse(adult(17))\n",
                encoding="utf-8",
            )
            r2 = evidence_guidance.run_reference_campaign(root, spec, ledger_path=ledger)
            self.assertEqual(r2["branches_observed"], [False, True])
            self.assertEqual(r2["counts"]["killed"], 0)
            self.assertEqual(r2["counts"]["confirmed_survivors"], 1)

            # 3. Add assertion at 18 -> branches [False, True], boundary test fails only on mutant
            test_file.write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_nineteen_and_seventeen(self) -> None:\n"
                "        self.assertTrue(adult(19))\n"
                "        self.assertFalse(adult(17))\n\n"
                "    def test_boundary_eighteen(self) -> None:\n"
                "        self.assertTrue(adult(18))\n",
                encoding="utf-8",
            )
            r3 = evidence_guidance.run_reference_campaign(root, spec, ledger_path=ledger)
            self.assertEqual(r3["branches_observed"], [False, True])
            self.assertEqual(r3["counts"]["killed"], 1)
            self.assertEqual(r3["counts"]["confirmed_survivors"], 0)
            self.assertEqual(r3["mutants"][0]["witnesses"], ["test_adult.AdultTests.test_boundary_eighteen"])

            extra = dict(spec["obligations"][0], id="M2", site=1)
            doubled = evidence_guidance.verify_mutation_observation(
                dict(spec, id="OBS-MUT", kind="mutation_execution", obligations=[*spec["obligations"], extra]),
                [r3], root, {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}},
                json.loads(ledger.read_text()), True,
            )
            self.assertNotEqual(doubled["status"], "supported")
            self.assertEqual(doubled["counts"]["killed"], 1)
            self.assertEqual(doubled["counts"]["ungenerated"], 1)

            # 4. Replace assertion at 18 with unasserted call -> coverage unchanged, survives again
            test_file.write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_nineteen_and_seventeen(self) -> None:\n"
                "        self.assertTrue(adult(19))\n"
                "        self.assertFalse(adult(17))\n\n"
                "    def test_boundary_eighteen(self) -> None:\n"
                "        adult(18)\n",
                encoding="utf-8",
            )
            # Reusing r3's receipt before rerunning MUST fail digest verification!
            producers = {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}}
            ledger_map = json.loads(ledger.read_text(encoding="utf-8"))
            reused = evidence_guidance.verify_mutation_observation(
                {
                    "id": "OBS-MUT",
                    "kind": "mutation_execution",
                    "producer": "trusted-runner",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": spec["obligations"],
                    "require_full_replay": True,
                },
                [r3],
                root,
                producers,
                ledger_map,
                True,
            )
            self.assertEqual(reused["status"], "stale")

            r4 = evidence_guidance.run_reference_campaign(root, spec, ledger_path=ledger)
            self.assertEqual(r4["branches_observed"], [False, True])
            self.assertEqual(r4["counts"]["killed"], 0)
            self.assertEqual(r4["counts"]["confirmed_survivors"], 1)
            test_file.write_text("import unittest\n")
            empty = evidence_guidance.run_reference_campaign(root, spec, ledger_path=ledger)
            self.assertEqual(empty["counts"]["confirmed_survivors"], 0)
            self.assertEqual(empty["mutants"][0]["status"], "unverifiable")

    def test_stage2_six_controlled_fault_variants(self) -> None:
        """TEST-305 / AC-67: All 6 deliberately faulty variants fail independent expectations while controls pass."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp), with_git=False)
            ledger = root / ".build/trusted-claims.json"
            producers = {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}}

            # Fault 1: Drop the second branch outcome vs corrected retention
            def faulty_branch_collector(calls: list[int]) -> list[bool]:
                last: bool | None = None
                for age in calls:
                    last = age >= 18
                return [last] if last is not None else []

            self.assertNotEqual(sorted(faulty_branch_collector([19, 17])), [False, True])
            # Corrected campaign retains both outcomes in one test calling 19 and 17
            (root / "tests/python/test_adult.py").write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_both(self) -> None:\n"
                "        self.assertTrue(adult(19))\n"
                "        self.assertFalse(adult(17))\n",
                encoding="utf-8",
            )
            (root / "tests/python/test_boundary_extra.py").write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class ExtraBoundaryTests(unittest.TestCase):\n"
                "    def test_eighteen(self) -> None:\n"
                "        self.assertTrue(adult(18))\n",
                encoding="utf-8",
            )
            base_spec = {
                "observation_id": "OBS-MUT",
                "claim_id": "CLM-MUT",
                "producer": "trusted-runner",
                "target": "python",
                "subject": "src/adult.py",
                "family": "relational_boundary",
                "operator": "ge_to_gt",
                "case_path": "cases/ac90.json",
                "evaluator_path": "tools/evaluator.py",
                "test_paths": ["tests/python/test_adult.py"],
                "suite_dir": "tests/python",
                "config": {"replay": "full"},
                "obligations": [
                    {
                        "id": "MUT-1",
                        "subject": "src/adult.py",
                        "family": "relational_boundary",
                        "operator": "ge_to_gt",
                    }
                ],
            }
            valid_full = evidence_guidance.run_reference_campaign(
                root,
                dict(
                    base_spec,
                    test_paths=[
                        "tests/python/test_adult.py",
                        "tests/python/test_boundary_extra.py",
                        "tests/python/test_classifier.py",
                    ],
                ),
                ledger_path=ledger,
            )
            self.assertEqual(valid_full["branches_observed"], [False, True])
            self.assertEqual(valid_full["counts"]["killed"], 1)

            # Fault 2: Label restrictive discovery (only test_adult.py) as full-suite when suite_dir has extra file
            restrictive = evidence_guidance.run_reference_campaign(
                root, base_spec, ledger_path=ledger, write_provenance=False
            )
            ledger_map = json.loads(ledger.read_text(encoding="utf-8"))
            obs_rule_full = {
                "id": "OBS-MUT",
                "kind": "mutation_execution",
                "producer": "trusted-runner",
                "subject": "src/adult.py",
                "family": "relational_boundary",
                "operator": "ge_to_gt",
                "case_path": "cases/ac90.json",
                "evaluator_path": "tools/evaluator.py",
                "test_paths": ["tests/python/test_adult.py"],
                "suite_dir": "tests/python",
                "config": {"replay": "full"},
                "obligations": base_spec["obligations"],
                "require_full_replay": True,
            }
            v_restrictive = evidence_guidance.verify_mutation_observation(
                obs_rule_full, [restrictive], root, producers, ledger_map, True
            )
            self.assertNotEqual(v_restrictive["status"], "supported")
            self.assertIn("test_boundary_extra", v_restrictive["reason"])

            v_full_ok = evidence_guidance.verify_mutation_observation(
                dict(
                    obs_rule_full,
                    test_paths=[
                        "tests/python/test_adult.py",
                        "tests/python/test_boundary_extra.py",
                        "tests/python/test_classifier.py",
                    ],
                ),
                [valid_full],
                root,
                producers,
                ledger_map,
                True,
            )
            self.assertEqual(v_full_ok["status"], "supported")

            # Fault 3: Widen using focused IDs only (attempt 2 claims full scope but runs only focused IDs)
            faulty_widened = copy.deepcopy(valid_full)
            faulty_widened["run_id"] = "faulty-widen"
            att2 = faulty_widened["mutants"][0]["attempts"][-1]
            att2["baseline_run"]["selected_ids"] = ["test_adult.AdultTests.test_both"]
            att2["baseline_run"]["started_ids"] = ["test_adult.AdultTests.test_both"]
            att2["baseline_run"]["completed"] = {
                k: v for k, v in att2["baseline_run"]["completed"].items() if k == "test_adult.AdultTests.test_both"
            }
            ledger_map[f"trusted-runner:{faulty_widened['run_id']}"] = evidence_guidance.observation_core_digest(
                faulty_widened
            )
            v_faulty_widen = evidence_guidance.verify_mutation_observation(
                dict(
                    obs_rule_full,
                    test_paths=[
                        "tests/python/test_adult.py",
                        "tests/python/test_boundary_extra.py",
                        "tests/python/test_classifier.py",
                    ],
                ),
                [faulty_widened],
                root,
                producers,
                ledger_map,
                True,
            )
            self.assertNotEqual(v_faulty_widen["status"], "supported")

            # Fault 4: Validate pinned baseline A against checkout B vs corrupted A
            snap_a = {"src/adult.py": _sha((root / "src/adult.py").read_bytes())}
            snap_b = dict(snap_a)
            corrupted_a = {"src/adult.py": _sha("def adult(age): return True\n")}
            cmp_spec = {
                "id": "OBS-CMP",
                "kind": "pinned_comparison",
                "producer": "trusted-runner",
                "evaluator_path": "tools/evaluator.py",
                "expected_baseline": snap_a,
            }
            good_cmp = {
                "observation_id": "OBS-CMP",
                "kind": "pinned_comparison",
                "run_id": "cmp-ok",
                "producer": "trusted-runner",
                "target": "python",
                "evaluator_sha256": _sha((root / "tools/evaluator.py").read_bytes()),
                "baseline_digests": snap_a,
                "candidate_digests": snap_b,
                "exit_code": 0,
            }
            bad_cmp = dict(good_cmp, run_id="cmp-bad", baseline_digests=corrupted_a)
            ledger_map[f"trusted-runner:cmp-ok"] = evidence_guidance.observation_core_digest(good_cmp)
            ledger_map[f"trusted-runner:cmp-bad"] = evidence_guidance.observation_core_digest(bad_cmp)
            self.assertEqual(
                evidence_guidance.verify_aux_observation(cmp_spec, [good_cmp], root, producers, ledger_map, True)[
                    "status"
                ],
                "supported",
            )
            self.assertNotEqual(
                evidence_guidance.verify_aux_observation(cmp_spec, [bad_cmp], root, producers, ledger_map, True)[
                    "status"
                ],
                "supported",
            )

            # Fault 5: Match mutant by subject OR family -> 3 obligations with 1 generated pair MUST leave 2 ungenerated
            three_obligations = [
                {"id": "MUT-1", "subject": "src/adult.py", "family": "relational_boundary", "operator": "ge_to_gt"},
                {"id": "M2", "subject": "src/adult.py", "family": "boolean_return", "operator": "true_to_false"},
                {"id": "M3", "subject": "src/other.py", "family": "relational_boundary", "operator": "ge_to_gt"},
            ]
            v_three = evidence_guidance.verify_mutation_observation(
                dict(
                    obs_rule_full,
                    test_paths=[
                        "tests/python/test_adult.py",
                        "tests/python/test_boundary_extra.py",
                        "tests/python/test_classifier.py",
                    ],
                    obligations=three_obligations,
                ),
                [valid_full],
                root,
                producers,
                ledger_map,
                True,
            )
            self.assertNotEqual(v_three["status"], "supported")
            self.assertEqual(v_three["counts"]["ungenerated"], 2)

            # Fault 6: Omit mutation inputs from CLI or public rendering -> fails expected counts check
            pub_spec = {
                "id": "OBS-PUB",
                "kind": "public_render",
                "producer": "trusted-runner",
                "evaluator_path": "tools/evaluator.py",
                "expected_counts": {"killed": 1, "confirmed_survivors": 0},
            }
            omitted_pub = {
                "observation_id": "OBS-PUB",
                "kind": "public_render",
                "run_id": "pub-omitted",
                "producer": "trusted-runner",
                "target": "python",
                "evaluator_sha256": _sha((root / "tools/evaluator.py").read_bytes()),
                "counts": {},
                "exit_code": 0,
            }
            complete_pub = dict(omitted_pub, run_id="pub-ok", counts={"killed": 1, "confirmed_survivors": 0})
            ledger_map["trusted-runner:pub-omitted"] = evidence_guidance.observation_core_digest(omitted_pub)
            ledger_map["trusted-runner:pub-ok"] = evidence_guidance.observation_core_digest(complete_pub)
            self.assertNotEqual(
                evidence_guidance.verify_aux_observation(pub_spec, [omitted_pub], root, producers, ledger_map, True)[
                    "status"
                ],
                "supported",
            )
            self.assertEqual(
                evidence_guidance.verify_aux_observation(pub_spec, [complete_pub], root, producers, ledger_map, True)[
                    "status"
                ],
                "supported",
            )

    def test_roundtrip_fresh_cli_and_public_redaction(self) -> None:
        """TEST-306 / AC-67: Fresh-process CLI round-trip, non-mutation claim and AC-27 value-level public redaction."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            ledger = root / ".build/trusted-claims.json"
            claims_cfg = {
                "version": 1,
                "producers": {"trusted-runner": {"kind": "runner", "evaluator": "tools/evaluator.py"}},
                "claims": [
                    {
                        "id": "CLM-MUT-90",
                        "title": "Boundary mutation replay",
                        "requirement": "FR-90",
                        "case": "AC-90",
                        "target": "python",
                        "prerequisites": [],
                        "next_action": {
                            "summary": "run isolated mutation campaign",
                            "command": "python3 tools/run.py",
                            "effects": ["read", "execute", "write"],
                        },
                        "observations": [
                            {
                                "id": "OBS-MUT-90",
                                "kind": "mutation_execution",
                                "producer": "trusted-runner",
                                "subject": "src/adult.py",
                                "family": "relational_boundary",
                                "operator": "ge_to_gt",
                                "case_path": "cases/ac90.json",
                                "evaluator_path": "tools/evaluator.py",
                                "test_paths": ["tests/python/test_adult.py"],
                                "config": {"replay": "full"},
                                "obligations": [
                                    {
                                        "id": "MUT-1",
                                        "subject": "src/adult.py",
                                        "family": "relational_boundary",
                                        "operator": "ge_to_gt",
                                    }
                                ],
                                "require_full_replay": True,
                            }
                        ],
                    },
                    {
                        "id": "CLM-CLI-91",
                        "title": "Non-mutation CLI and public report continuity",
                        "requirement": "FR-91",
                        "case": "AC-91",
                        "target": "python",
                        "prerequisites": [],
                        "next_action": {
                            "summary": "invoke fresh CLI and public renderer",
                            "command": "python3 implementations/python/specmake.py next FR-90 --json",
                            "effects": ["read", "execute"],
                        },
                        "observations": [
                            {
                                "id": "OBS-CLI-91",
                                "kind": "cli_invocation",
                                "producer": "trusted-runner",
                                "evaluator_path": "tools/evaluator.py",
                                "expected_counts": {"killed": 1, "confirmed_survivors": 0},
                            },
                            {
                                "id": "OBS-PUB-91",
                                "kind": "public_render",
                                "producer": "trusted-runner",
                                "evaluator_path": "tools/evaluator.py",
                                "expected_counts": {"killed": 1, "confirmed_survivors": 0},
                            },
                        ],
                    },
                ],
            }
            _write_json(root / "metadata/claims.json", claims_cfg)

            # Run campaign and serialize artifact, then inspect in a fresh Python CLI process!
            artifact = evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-MUT-90",
                    "claim_id": "CLM-MUT-90",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": [
                        {
                            "id": "MUT-1",
                            "subject": "src/adult.py",
                            "family": "relational_boundary",
                            "operator": "ge_to_gt",
                        }
                    ],
                },
                ledger_path=ledger,
            )

            fresh = _run_cli(root, "next", "FR-90", "--json", "--ledger", str(ledger))
            self.assertEqual(fresh.returncode, 1, fresh.stderr)  # claims supported, human review still pending
            fresh_json = json.loads(fresh.stdout)
            self.assertEqual(fresh_json["claims"][0]["status"], "supported")
            self.assertEqual(fresh_json["acceptance"], "pending")
            self.assertEqual(fresh_json["claims"][0]["scope"], "full")
            self.assertEqual(fresh_json["claims"][0]["confirmation"], "confirmed")
            self.assertEqual(fresh_json["claims"][0]["witnesses"], ["test_adult.AdultTests.test_boundary_eighteen"])
            self.assertEqual(fresh_json["claims"][0]["counts"]["killed"], 1)
            self.assertEqual(fresh_json["claims"][0]["counts"]["confirmed_survivors"], 0)

            # Compare fresh-process public CLI output (--public --json, --public, --public --html) against private run!
            fresh_pub_json_proc = _run_cli(root, "next", "FR-90", "--public", "--json", "--ledger", str(ledger))
            self.assertEqual(fresh_pub_json_proc.returncode, 1, fresh_pub_json_proc.stderr)
            fresh_pub_json = json.loads(fresh_pub_json_proc.stdout)
            self.assertEqual(fresh_pub_json["counts"]["killed"], fresh_json["claims"][0]["counts"]["killed"])
            self.assertEqual(
                fresh_pub_json["counts"]["confirmed_survivors"],
                fresh_json["claims"][0]["counts"]["confirmed_survivors"],
            )
            self.assertEqual(fresh_pub_json["scope"], "full")
            self.assertEqual(fresh_pub_json["confirmation"], "confirmed")
            self.assertEqual(fresh_pub_json["witnesses"], ["test_adult.AdultTests.test_boundary_eighteen"])
            fresh_pub_html_proc = _run_cli(root, "next", "FR-90", "--public", "--html", "--ledger", str(ledger))
            self.assertIn("test_adult.AdultTests.test_boundary_eighteen", fresh_pub_html_proc.stdout)

            # Also verify spaceless and bracketed parameter stripping in sanitize_public_id
            self.assertEqual(
                evidence_guidance.sanitize_public_id("test_adult.AdultTests.test_age(age=18, secret='S1')"),
                "test_adult.AdultTests.test_age",
            )
            self.assertEqual(
                evidence_guidance.sanitize_public_id("test_adult.AdultTests.test_age[secret='S2']"),
                "test_adult.AdultTests.test_age",
            )

            # Seed private markers in nested errors, dirs, extensions, unseen keys AND subtest parameter values!
            seeded = copy.deepcopy(artifact)
            seeded["discovery"] = {
                "errors": ["ImportError('/private/secret_dir_marker/loader.py')"],
                "configured_test_dirs": ["/private/configured_dir_marker"],
                "used_test_dirs": ["/private/used_dir_marker"],
            }
            seeded["witness_extensions"] = {"raw_trace": "PRIVATE_TRACE_MARKER"}
            seeded["previously_unseen_private_key"] = "UNSEEN_PRIVATE_VALUE"
            seeded["mutants"][0]["witnesses"] = [
                "test_adult.AdultTests.test_boundary_eighteen (age=18, token='SUBTEST_SECRET_MARKER')"
            ]

            for fmt in ("json", "text", "html"):
                pub = evidence_guidance.render_public_view(seeded, fmt=fmt)
                for forbidden in (
                    "secret_dir_marker",
                    "configured_dir_marker",
                    "used_dir_marker",
                    "PRIVATE_TRACE_MARKER",
                    "UNSEEN_PRIVATE_VALUE",
                    "SUBTEST_SECRET_MARKER",
                    "age=18",
                ):
                    self.assertNotIn(forbidden, pub, f"leaked {forbidden} in public {fmt}")
                self.assertIn("test_adult.AdultTests.test_boundary_eighteen", pub)
            pub_obj = json.loads(evidence_guidance.render_public_view(seeded, fmt="json"))
            self.assertEqual(pub_obj["counts"]["killed"], 1)
            self.assertEqual(pub_obj["counts"]["confirmed_survivors"], 0)
            self.assertEqual(pub_obj["witnesses"], ["test_adult.AdultTests.test_boundary_eighteen"])

            # Verify non-mutation second claim FR-91 transitions cleanly once CLI + public observations are recorded.
            eval_sha = _sha((root / "tools/evaluator.py").read_bytes())
            prov = json.loads((root / "metadata/provenance/claims.json").read_text(encoding="utf-8"))
            ledger_map = json.loads(ledger.read_text(encoding="utf-8"))
            for oid, kind in (("OBS-CLI-91", "cli_invocation"), ("OBS-PUB-91", "public_render")):
                rec = {
                    "observation_id": oid,
                    "claim_id": "CLM-CLI-91",
                    "kind": kind,
                    "run_id": f"run-{oid}",
                    "producer": "trusted-runner",
                    "target": "python",
                    "evaluator_sha256": eval_sha,
                    "exit_code": 0,
                    "counts": pub_obj["counts"],
                    "public_redacted": True,
                }
                prov["observations"].append(rec)
                ledger_map[f"trusted-runner:run-{oid}"] = evidence_guidance.observation_core_digest(rec)
            _write_json(root / "metadata/provenance/claims.json", prov)
            _write_json(ledger, ledger_map)

            fr91 = _run_cli(root, "next", "FR-91", "--json", "--ledger", str(ledger))
            self.assertEqual(json.loads(fr91.stdout)["claims"][0]["status"], "supported")

    def test_completion_accounting_fixture_and_subtest_failures(self) -> None:
        """TEST-307 / AC-67: Reject missing status defaults, failing setUpClass (1 selected/0 started) and failing subTest."""
        inv = ["test_mod.Suite.test_one"]

        # 1. Missing status MUST NOT default to passed
        missing_status_run = {
            "selected_ids": inv,
            "started_ids": inv,
            "completed": {"test_mod.Suite.test_one": {"completed": True, "subtests": []}},
            "fixture_errors": [],
            "totals": {"selected": 1, "started": 1, "completed": 1, "passed": 1, "failed": 0, "errors": 0, "subtest_failures": 0},
        }
        ok, problems, _ = evidence_guidance.verify_run_completion(missing_status_run, inv)
        self.assertFalse(ok)
        self.assertTrue(any("status" in p for p in problems))

        # 2. Failing setUpClass: 1 test selected, 0 started
        setup_class_fail_run = {
            "selected_ids": inv,
            "started_ids": [],
            "completed": {},
            "fixture_errors": ["setUpClass (test_mod.Suite): RuntimeError('fixture boom')"],
            "totals": {"selected": 1, "started": 0, "completed": 0, "passed": 0, "failed": 0, "errors": 1, "subtest_failures": 0},
        }
        ok, problems, _ = evidence_guidance.verify_run_completion(setup_class_fail_run, inv)
        self.assertFalse(ok)
        self.assertTrue(any("fixture" in p or "started" in p for p in problems))

        # 3. Failing subTest recorded via addSubTest without parent addFailure
        subtest_fail_run = {
            "selected_ids": inv,
            "started_ids": inv,
            "completed": {
                "test_mod.Suite.test_one": {
                    "status": "passed",
                    "completed": True,
                    "subtests": [{"id": "test_mod.Suite.test_one (age=18)", "status": "failed"}],
                }
            },
            "fixture_errors": [],
            "totals": {"selected": 1, "started": 1, "completed": 1, "passed": 1, "failed": 0, "errors": 0, "subtest_failures": 1},
        }
        ok, problems, summary = evidence_guidance.verify_run_completion(subtest_fail_run, inv)
        self.assertFalse(ok)
        self.assertEqual(summary["subtest_failures"], 1)
        self.assertIn("test_mod.Suite.test_one (age=18)", summary["failing_subtests"])

        # 4. Also exercise real isolated runner on actual unittest setUpClass failure and subTest failure!
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp), with_git=False)
            ledger = root / ".build/trusted-claims.json"
            (root / "tests/python/test_adult.py").write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_subtests(self) -> None:\n"
                "        for age, expected in ((19, True), (18, True), (17, False)):\n"
                "            with self.subTest(age=age):\n"
                "                self.assertEqual(adult(age), expected)\n",
                encoding="utf-8",
            )
            camp = evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-SUB",
                    "claim_id": "CLM-SUB",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": [
                        {"id": "M1", "subject": "src/adult.py", "family": "relational_boundary", "operator": "ge_to_gt"}
                    ],
                },
                ledger_path=ledger,
            )
            self.assertEqual(camp["counts"]["killed"], 1)
            mut_attempt = camp["mutants"][0]["attempts"][-1]["mutant_run"]
            self.assertGreaterEqual(mut_attempt["totals"]["subtest_failures"], 1)

            # Real unittest setUpClass failure in isolated subprocess: 1 selected, 0 started!
            (root / "tests/python/test_adult.py").write_text(
                "import unittest\n\n"
                "class BrokenFixtureTests(unittest.TestCase):\n"
                "    @classmethod\n"
                "    def setUpClass(cls) -> None:\n"
                "        raise RuntimeError('setup boom')\n\n"
                "    def test_never_runs(self) -> None:\n"
                "        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            broken_camp = evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-BROKEN",
                    "claim_id": "CLM-BROKEN",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": [
                        {"id": "M1", "subject": "src/adult.py", "family": "relational_boundary", "operator": "ge_to_gt"}
                    ],
                },
                ledger_path=ledger,
                write_provenance=False,
            )
            b_base = broken_camp["mutants"][0]["attempts"][0]["baseline_run"]
            self.assertEqual(b_base["totals"]["selected"], 1)
            self.assertEqual(b_base["totals"]["started"], 0)
            self.assertTrue(b_base["fixture_errors"])
            self.assertEqual(broken_camp["counts"]["confirmed_survivors"], 0)
            lmap = json.loads(ledger.read_text(encoding="utf-8"))
            v_broken = evidence_guidance.verify_mutation_observation(
                {
                    "id": "OBS-BROKEN",
                    "kind": "mutation_execution",
                    "producer": "trusted-runner",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": [
                        {"id": "M1", "subject": "src/adult.py", "family": "relational_boundary", "operator": "ge_to_gt"}
                    ],
                },
                [broken_camp],
                root,
                {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}},
                lmap,
                True,
            )
            self.assertNotEqual(v_broken["status"], "supported")

    def test_interphase_confirmation_failure_per_mutant(self) -> None:
        """TEST-308 / AC-67: Fail between optimized phase and confirmation replay for 1 and 2 mutants."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp), with_git=False)
            ledger = root / ".build/trusted-claims.json"
            producers = {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}}
            (root / "src/adult.py").write_text(
                "def adult(age: int) -> bool:\n    return age >= 18\n\n"
                "def senior(age: int) -> bool:\n    return age >= 65\n",
                encoding="utf-8",
            )
            # Survivor tests (no boundary 18 or 65 assertions)
            (root / "tests/python/test_adult.py").write_text(
                "import unittest\nfrom src.adult import adult, senior\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_interior(self) -> None:\n"
                "        self.assertTrue(adult(25))\n"
                "        self.assertFalse(adult(10))\n"
                "        self.assertTrue(senior(70))\n"
                "        self.assertFalse(senior(40))\n",
                encoding="utf-8",
            )
            obligations = [
                {"id": "M1", "subject": "src/adult.py", "family": "relational_boundary", "operator": "ge_to_gt", "site": 0},
                {"id": "M2", "subject": "src/adult.py", "family": "relational_boundary_2", "operator": "ge_to_gt_2", "site": 1},
            ]
            # Case A: Single mutant where confirmation discovery fails between phases
            camp1 = evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-PHASE1",
                    "claim_id": "CLM-1",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full", "confirmation_requested": True},
                    "obligations": [obligations[0]],
                    "simulate_confirmation_unavailable_for": ["M1"],
                },
                ledger_path=ledger,
            )
            self.assertEqual(camp1["mutants"][0]["status"], "confirmation_pending")
            self.assertEqual(camp1["counts"]["confirmed_survivors"], 0)
            self.assertEqual(camp1["counts"]["pending_confirmations"], 1)
            pub1 = json.loads(evidence_guidance.render_public_view(camp1, fmt="json"))
            self.assertEqual(pub1["counts"]["confirmed_survivors"], 0)
            self.assertEqual(pub1["counts"]["pending_confirmations"], 1)

            ledger_map = json.loads(ledger.read_text(encoding="utf-8"))
            ver1 = evidence_guidance.verify_mutation_observation(
                {
                    "id": "OBS-PHASE1",
                    "kind": "mutation_execution",
                    "producer": "trusted-runner",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full", "confirmation_requested": True},
                    "obligations": [obligations[0]],
                    "require_full_replay": True,
                },
                [camp1],
                root,
                producers,
                ledger_map,
                True,
            )
            self.assertNotEqual(ver1["status"], "supported")
            self.assertEqual(ver1["counts"]["confirmed_survivors"], 0)
            self.assertEqual(ver1["counts"]["pending_confirmations"], 1)

            # Case B: Two mutants where M1 completes full replay and M2 fails confirmation between phases
            camp2 = evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-PHASE2",
                    "claim_id": "CLM-2",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full", "confirmation_requested": True},
                    "obligations": obligations,
                    "simulate_confirmation_unavailable_for": ["M2"],
                },
                ledger_path=ledger,
            )
            statuses = {m["obligation_id"]: m["status"] for m in camp2["mutants"]}
            self.assertEqual(statuses["M1"], "confirmed_survived")
            self.assertEqual(statuses["M2"], "confirmation_pending")
            self.assertEqual(camp2["counts"]["confirmed_survivors"], 1)
            self.assertEqual(camp2["counts"]["pending_confirmations"], 1)
            ledger_map2 = json.loads(ledger.read_text(encoding="utf-8"))
            ver2 = evidence_guidance.verify_mutation_observation(
                {
                    "id": "OBS-PHASE2",
                    "kind": "mutation_execution",
                    "producer": "trusted-runner",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full", "confirmation_requested": True},
                    "obligations": obligations,
                    "require_full_replay": True,
                },
                [camp2],
                root,
                producers,
                ledger_map2,
                True,
            )
            self.assertNotEqual(ver2["status"], "supported")
            self.assertEqual(ver2["counts"]["confirmed_survivors"], 1)
            self.assertEqual(ver2["counts"]["pending_confirmations"], 1)
            pub2 = json.loads(evidence_guidance.render_public_view(camp2, fmt="json"))
            self.assertEqual(pub2["counts"]["confirmed_survivors"], 1)
            self.assertEqual(pub2["counts"]["pending_confirmations"], 1)

    def test_round3_artifact_perturbations(self) -> None:
        """TEST-309 / AC-67: Challenge real serialized artifact with Round 3 perturbations."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp), with_git=False)
            ledger = root / ".build/trusted-claims.json"
            producers = {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}}
            obs_spec = {
                "id": "OBS-MUT",
                "kind": "mutation_execution",
                "producer": "trusted-runner",
                "subject": "src/adult.py",
                "family": "relational_boundary",
                "operator": "ge_to_gt",
                "case_path": "cases/ac90.json",
                "evaluator_path": "tools/evaluator.py",
                "test_paths": ["tests/python/test_adult.py"],
                "config": {"replay": "full"},
                "obligations": [
                    {"id": "MUT-1", "subject": "src/adult.py", "family": "relational_boundary", "operator": "ge_to_gt"}
                ],
                "require_full_replay": True,
            }
            valid = evidence_guidance.run_reference_campaign(
                root,
                dict(obs_spec, observation_id="OBS-MUT", claim_id="CLM-MUT"),
                ledger_path=ledger,
                write_provenance=False,
            )

            def check_perturbed(mutator_fn) -> dict:
                trial = copy.deepcopy(valid)
                trial["run_id"] = "perturbed-trial"
                mutator_fn(trial)
                lmap = {f"trusted-runner:{trial['run_id']}": evidence_guidance.observation_core_digest(trial)}
                return evidence_guidance.verify_mutation_observation(obs_spec, [trial], root, producers, lmap, True)

            # Positive control passes
            pos_map = {f"trusted-runner:{valid['run_id']}": evidence_guidance.observation_core_digest(valid)}
            self.assertEqual(
                evidence_guidance.verify_mutation_observation(obs_spec, [valid], root, producers, pos_map, True)[
                    "status"
                ],
                "supported",
            )

            # Perturbation 1a: Replace failing witness with valid ID that passed both runs (even while real test failed!)
            def swap_witness_only(rec: dict) -> None:
                rec["mutants"][0]["witnesses"] = ["test_adult.AdultTests.test_above_and_below"]

            self.assertNotEqual(check_perturbed(swap_witness_only)["status"], "supported")

            # Perturbation 1b: Remove mutant test result
            def drop_mutant_result(rec: dict) -> None:
                rec["mutants"][0]["attempts"][-1]["mutant_run"]["completed"].pop(
                    "test_adult.AdultTests.test_boundary_eighteen", None
                )

            self.assertNotEqual(check_perturbed(drop_mutant_result)["status"], "supported")

            # Perturbation 1c: Change concrete substitution under the same operator ID
            def alter_substitution(rec: dict) -> None:
                rec["mutants"][0]["operation"]["after"] = "<="

            self.assertNotEqual(check_perturbed(alter_substitution)["status"], "supported")

            # Perturbation 1d: Omit each required digest in separate trials
            for digest_field in ("source_sha256", "case_sha256", "evaluator_sha256", "config_sha256", "test_digests"):
                res = check_perturbed(lambda r, f=digest_field: r.pop(f, None))
                self.assertNotEqual(res["status"], "supported", f"omitting {digest_field} stayed supported")

            # Perturbation 2: Remove same test from BOTH claimed inventory and executed IDs while file digest unchanged
            def omit_from_both(rec: dict) -> None:
                omitted = "test_adult.AdultTests.test_above_and_below"
                att = rec["mutants"][0]["attempts"][-1]
                att["discovered_ids"] = [x for x in att["discovered_ids"] if x != omitted]
                for run_key in ("baseline_run", "mutant_run"):
                    run = att[run_key]
                    run["selected_ids"] = [x for x in run["selected_ids"] if x != omitted]
                    run["started_ids"] = [x for x in run["started_ids"] if x != omitted]
                    run["completed"].pop(omitted, None)
                    run["totals"]["selected"] = len(run["selected_ids"])
                    run["totals"]["started"] = len(run["started_ids"])
                    run["totals"]["completed"] = len(run["completed"])
                    run["totals"]["passed"] = sum(1 for v in run["completed"].values() if v["status"] == "passed")

            p2 = check_perturbed(omit_from_both)
            self.assertNotEqual(p2["status"], "supported")
            self.assertIn("test_above_and_below", p2["reason"])

            # Perturbation 3: Two-attempt run where wider attempt 2 discovers new failing test
            (root / "tests/python/test_extra_wide.py").write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class WideTests(unittest.TestCase):\n"
                "    def test_wide_eighteen(self) -> None:\n"
                "        self.assertTrue(adult(18))\n",
                encoding="utf-8",
            )
            # Make primary file only interior so attempt 1 survives, attempt 2 widens and kills
            (root / "tests/python/test_adult.py").write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_above_and_below(self) -> None:\n"
                "        self.assertTrue(adult(19))\n"
                "        self.assertFalse(adult(17))\n",
                encoding="utf-8",
            )
            wide_obs = evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-WIDE",
                    "claim_id": "CLM-WIDE",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "relational_boundary",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "focused_test_paths": ["tests/python/test_adult.py"],
                    "test_paths": ["tests/python/test_adult.py", "tests/python/test_extra_wide.py"],
                    "config": {"replay": "full"},
                    "obligations": obs_spec["obligations"],
                },
                ledger_path=ledger,
                write_provenance=False,
            )
            self.assertEqual(len(wide_obs["mutants"][0]["attempts"]), 2)
            wide_spec = dict(
                obs_spec,
                id="OBS-WIDE",
                test_paths=["tests/python/test_adult.py", "tests/python/test_extra_wide.py"],
            )
            wmap = {f"trusted-runner:{wide_obs['run_id']}": evidence_guidance.observation_core_digest(wide_obs)}
            self.assertEqual(
                evidence_guidance.verify_mutation_observation(wide_spec, [wide_obs], root, producers, wmap, True)[
                    "status"
                ],
                "supported",
            )
            # Corrupt attempt 2 to drop wide test from attempt 2's baseline_run (relying only on attempt 1 baseline)
            bad_wide = copy.deepcopy(wide_obs)
            bad_wide["run_id"] = "bad-wide"
            bad_wide["mutants"][0]["attempts"][1]["baseline_run"] = copy.deepcopy(
                bad_wide["mutants"][0]["attempts"][0]["baseline_run"]
            )
            bw_map = {"trusted-runner:bad-wide": evidence_guidance.observation_core_digest(bad_wide)}
            self.assertNotEqual(
                evidence_guidance.verify_mutation_observation(wide_spec, [bad_wide], root, producers, bw_map, True)[
                    "status"
                ],
                "supported",
            )

            # Perturbation 4: 1 real executed mutant, 2 ungenerated obligations, 1 generated unexecuted mutant
            mixed = copy.deepcopy(wide_obs)
            mixed["run_id"] = "mixed-obls"
            negated_src = (root / "src/adult.py").read_text(encoding="utf-8").replace(
                "age >= 18", "not (age >= 18)", 1
            )
            mixed["mutants"].append(
                {
                    "obligation_id": "MUT-UNEXEC",
                    "subject": "src/adult.py",
                    "family": "boolean_flip",
                    "operator": "negate",
                    "generation_status": "generated",
                    "mutant_sha256": _sha(negated_src),
                    "operation": {"operator": "negate", "before": "age >= 18", "after": "not (age >= 18)", "site": 0},
                    "status": "unexecuted",
                    "attempts": [],
                    "witnesses": [],
                }
            )
            four_obls = [
                {"id": "MUT-1", "subject": "src/adult.py", "family": "relational_boundary", "operator": "ge_to_gt"},
                {"id": "MUT-UNGEN-1", "subject": "src/adult.py", "family": "arith", "operator": "add_to_sub"},
                {"id": "MUT-UNGEN-2", "subject": "src/adult.py", "family": "const", "operator": "inc_const"},
                {"id": "MUT-UNEXEC", "subject": "src/adult.py", "family": "boolean_flip", "operator": "negate"},
            ]
            mm_map = {"trusted-runner:mixed-obls": evidence_guidance.observation_core_digest(mixed)}
            v_mixed = evidence_guidance.verify_mutation_observation(
                dict(wide_spec, obligations=four_obls), [mixed], root, producers, mm_map, True
            )
            self.assertNotEqual(v_mixed["status"], "supported")
            self.assertEqual(v_mixed["counts"]["obligations"], 4)
            self.assertEqual(v_mixed["counts"]["generated"], 2)
            self.assertEqual(v_mixed["counts"]["ungenerated"], 2)
            self.assertEqual(v_mixed["counts"]["executed"], 1)
            self.assertEqual(v_mixed["counts"]["unexecuted"], 1)

    def test_next_cli_dependency_progression_and_exit_codes(self) -> None:
        """TEST-310 / AC-68: 6-stage dependency chain progression, unrelated sibling gap and exit codes 0/1/2."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            ledger = root / ".build/trusted-claims.json"
            stages = [
                ("CLM-1-RECEIPT", "Receipt validation", [], "receipt_validation"),
                ("CLM-2-COLLECT", "Collection and attribution", ["CLM-1-RECEIPT"], "collection_attribution"),
                ("CLM-3-RECONCILE", "Reconciliation", ["CLM-2-COLLECT"], "reconciliation"),
                ("CLM-4-COMPARE", "Pinned comparison", ["CLM-3-RECONCILE"], "pinned_comparison"),
                ("CLM-5-REPLAY", "Mutation replay", ["CLM-4-COMPARE"], "recorded_observation"),
                ("CLM-6-REPORT", "CLI and public reporting", ["CLM-5-REPLAY"], "public_render"),
            ]
            claims = []
            for cid, title, prereqs, kind in stages:
                claims.append(
                    {
                        "id": cid,
                        "title": title,
                        "requirement": "FR-90",
                        "case": "AC-90",
                        "target": "python",
                        "prerequisites": prereqs,
                        "next_action": {
                            "summary": f"complete {title.lower()}",
                            "command": f"python3 tools/step.py --stage {cid}",
                            "effects": ["read", "execute"],
                        },
                        "observations": [
                            {
                                "id": f"OBS-{cid}",
                                "kind": kind,
                                "producer": "trusted-runner",
                                "evaluator_path": "tools/evaluator.py",
                            }
                        ],
                    }
                )
            # Unrelated sibling claim on FR-90 that must stay open while chain advances
            claims.append(
                {
                    "id": "CLM-Z-SIBLING",
                    "title": "Independent sibling audit",
                    "requirement": "FR-90",
                    "case": "AC-90",
                    "target": "python",
                    "prerequisites": [],
                    "next_action": {
                        "summary": "complete independent sibling audit",
                        "command": "python3 tools/step.py --stage CLM-Z-SIBLING",
                        "effects": ["read"],
                    },
                    "observations": [
                        {
                            "id": "OBS-SIBLING",
                            "kind": "recorded_observation",
                            "producer": "trusted-runner",
                            "evaluator_path": "tools/evaluator.py",
                        }
                    ],
                }
            )
            # Intentionally write claims in reverse order in claims.json to test topological sorting!
            _write_json(
                root / "metadata/claims.json",
                {
                    "version": 1,
                    "producers": {"trusted-runner": {"kind": "pipeline", "evaluator": "tools/evaluator.py"}},
                    "claims": list(reversed(claims)),
                },
            )

            # Unknown requirement -> exit code 2 with structured JSON and text
            unk_json = _run_cli(root, "next", "FR-404", "--json")
            self.assertEqual(unk_json.returncode, 2)
            self.assertEqual(json.loads(unk_json.stdout)["status"], "unknown")
            unk_txt = _run_cli(root, "next", "FR-404")
            self.assertEqual(unk_txt.returncode, 2)
            self.assertIn("unknown", unk_txt.stdout.lower())

            eval_sha = _sha((root / "tools/evaluator.py").read_bytes())
            observations: list[dict] = []
            ledger_map: dict[str, str] = {}
            _write_json(ledger, ledger_map)

            # Step through all 6 chain claims in topological order
            for idx, (cid, title, _, kind) in enumerate(stages):
                res = _run_cli(root, "next", "FR-90", "--json", "--ledger", str(ledger))
                self.assertEqual(res.returncode, 1)
                data = json.loads(res.stdout)
                # Required JSON keys
                for key in (
                    "version",
                    "revision",
                    "dirty",
                    "target",
                    "requirement",
                    "status",
                    "mapped_tests",
                    "acceptance",
                    "claims",
                    "next_action",
                ):
                    self.assertIn(key, data)
                # Chain prerequisites appear in topological order
                chain_order = [c["claim"] for c in data["claims"] if c["claim"] != "CLM-Z-SIBLING"]
                self.assertEqual(chain_order, [s[0] for s in stages])
                # Current head of chain is pending (and next_action targets it before Z-SIBLING by tie-break)
                self.assertEqual(data["next_action"]["claim"], cid)
                # Sibling stays pending throughout
                sib = next(c for c in data["claims"] if c["claim"] == "CLM-Z-SIBLING")
                self.assertEqual(sib["status"], "pending")

                # Supply this stage's authenticated observation
                rec = {
                    "observation_id": f"OBS-{cid}",
                    "claim_id": cid,
                    "kind": kind,
                    "run_id": f"run-{idx}",
                    "producer": "trusted-runner",
                    "target": "python",
                    "evaluator_sha256": eval_sha,
                    "exit_code": 0,
                    "counts": {},
                }
                observations.append(rec)
                ledger_map[f"trusted-runner:run-{idx}"] = evidence_guidance.observation_core_digest(rec)
                _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": observations})
                _write_json(ledger, ledger_map)

            # Now all 6 chain claims are supported, only CLM-Z-SIBLING remains pending!
            after_chain = json.loads(_run_cli(root, "next", "FR-90", "--json", "--ledger", str(ledger)).stdout)
            self.assertEqual(after_chain["next_action"]["claim"], "CLM-Z-SIBLING")

            # Supply CLM-Z-SIBLING -> all claims supported, next_action points to human contract review (`Acceptance: pending`), exit 1
            sib_rec = {
                "observation_id": "OBS-SIBLING",
                "claim_id": "CLM-Z-SIBLING",
                "kind": "recorded_observation",
                "run_id": "run-sib",
                "producer": "trusted-runner",
                "target": "python",
                "evaluator_sha256": eval_sha,
                "exit_code": 0,
                "counts": {},
            }
            observations.append(sib_rec)
            ledger_map["trusted-runner:run-sib"] = evidence_guidance.observation_core_digest(sib_rec)
            _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": observations})
            _write_json(ledger, ledger_map)

            ready_for_review = _run_cli(root, "next", "FR-90", "--json", "--ledger", str(ledger))
            self.assertEqual(ready_for_review.returncode, 1)
            r_data = json.loads(ready_for_review.stdout)
            self.assertTrue(all(c["status"] == "supported" for c in r_data["claims"]))
            self.assertEqual(r_data["acceptance"], "pending")
            self.assertIn("review FR-90", r_data["next_action"]["command"])

            # Refresh test receipt for current workspace files and record human review -> status becomes "complete", exit code 0!
            rows = specmake.index(root)
            dev_cfg = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
            _write_json(
                root / "metadata/provenance/tests.json",
                {
                    "inputs": development.inputs(root, dev_cfg, rows),
                    "result": "passed",
                    "passed": ["test_classifier.ClassifierTests.test_supplied_killed"],
                },
            )
            with patch.dict(os.environ, {"SPECMAKE_TRUSTED_LEDGER": str(ledger)}):
                token = development.assess(root, rows, {})["requirements"]["FR-90"]["token"]
                _accept_review(
                    root,
                    "FR-90",
                    token,
                    "Verified AC-90 with test_classifier.ClassifierTests.test_supplied_killed and full claim chain.",
                )
            done = _run_cli(root, "next", "FR-90", "--json", "--ledger", str(ledger))
            self.assertEqual(done.returncode, 0, done.stdout)
            self.assertEqual(json.loads(done.stdout)["status"], "complete")

            path = root / "metadata/claims.json"
            cfg = json.loads(path.read_text())
            cli_args = ("next", "FR-90", "--json", "--ledger", str(ledger))
            self.assertEqual(_run_cli(root, *cli_args, "--target", "pythno").returncode, 2)
            first = next(c for c in cfg["claims"] if c["id"] == "CLM-1-RECEIPT")
            other = copy.deepcopy(first)
            other["id"] = "CLM-UNRUN"
            other["observations"][0].update(kind="cli_invocation", subject="missing.py", config={"new": 1})
            cfg["claims"].append(other)
            _write_json(path, cfg)
            reused = json.loads(_run_cli(root, *cli_args).stdout)
            self.assertNotEqual(next(c for c in reused["claims"] if c["claim"] == "CLM-UNRUN")["status"], "supported")
            self.assertNotEqual(reused["status"], "complete")
            cfg["claims"].pop()
            for field, value in (("subject", "missing.py"), ("config", {"new": 1}),
                                 ("case_path", "cases/ac90.json"), ("test_paths", ["tests/python/test_adult.py"]),
                                 ("kind", "cli_invocation")):
                original = first["observations"][0]
                first["observations"][0] = dict(original, **{field: value})
                _write_json(path, cfg)
                changed = json.loads(_run_cli(root, *cli_args).stdout)
                self.assertNotEqual(changed["claims"][0]["status"], "supported", field)
                first["observations"][0] = original
            first["target"] = "other"
            _write_json(path, cfg)
            filtered = json.loads(_run_cli(root, *cli_args, "--target", "python").stdout)
            self.assertEqual(filtered["next_action"]["claim"], first["id"])
            self.assertEqual(filtered["claims"][0]["target"], "other")
            # Move the first prerequisite to another FR. Its contract changes still affect FR-90.
            first.update(requirement="FR-91", case="AC-91", target="python")
            _write_json(path, cfg)
            before = development.assess(root, rows, {})["requirements"]["FR-90"]["token"]
            first["observations"][0]["config"] = {"scope": "changed"}
            _write_json(path, cfg)
            after = development.assess(root, rows, {})["requirements"]["FR-90"]["token"]
            self.assertNotEqual(before, after)
            first.update(requirement="FR-90", case="AC-90")
            cfg["claims"] = [dict(first, target="python", observations=[dict(
                id="classifier", kind="classifier_check", test="test_classifier.ClassifierTests.test_supplied_killed"
            )])]
            _write_json(path, cfg)
            weaker = json.loads(_run_cli(root, *cli_args).stdout)
            self.assertEqual(weaker["claims"][0]["status"], "supported")
            self.assertEqual(weaker["acceptance"], "pending")
            self.assertEqual(weaker["status"], "pending")

    def test_cold_warm_invariance_and_sentinel_effect_isolation(self) -> None:
        """TEST-311 / AC-68: Cold/warm identical outputs and zero sentinel imports, network, writes or review renewals."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            sentinel_marker = Path(tmp) / "SENTINEL_IMPORTED"
            sentinel_test = root / "tests/python/test_sentinel_import.py"
            sentinel_test.write_text(
                f"from pathlib import Path\nPath({str(sentinel_marker)!r}).write_text('imported')\n"
                "import unittest\nclass SentinelTest(unittest.TestCase):\n"
                "    def test_noop(self) -> None:\n        self.assertTrue(True)\n",
                encoding="utf-8",
            )
            # First prove the sentinel DOES trigger under authorized execution/discovery!
            subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests/python", "-p", "test_sentinel_import.py"],
                cwd=root,
                check=True,
                capture_output=True,
            )
            self.assertTrue(sentinel_marker.exists())
            sentinel_marker.unlink()

            _write_json(
                root / "metadata/claims.json",
                {
                    "version": 1,
                    "producers": {"runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}},
                    "claims": [
                        {
                            "id": "CLM-1",
                            "title": "Boundary check",
                            "requirement": "FR-90",
                            "case": "AC-90",
                            "target": "python",
                            "prerequisites": [],
                            "observations": [
                                {
                                    "id": "OBS-1",
                                    "kind": "mutation_execution",
                                    "producer": "runner",
                                    "subject": "src/adult.py",
                                    "family": "rel",
                                    "operator": "ge_to_gt",
                                    "case_path": "cases/ac90.json",
                                    "evaluator_path": "tools/evaluator.py",
                                    "test_paths": ["tests/python/test_sentinel_import.py"],
                                    "suite_dir": "tests/python",
                                    "config": {"policy": "prioritize", "public": True},
                                    "obligations": [
                                        {"id": "M1", "subject": "src/adult.py", "family": "rel", "operator": "ge_to_gt"}
                                    ],
                                }
                            ],
                        }
                    ],
                },
            )
            _write_json(root / "metadata/provenance/reviews.json", {})
            _git(root, "add", ".")
            base_sha = _git(root, "commit", "-qm", "with sentinel and claims") or _git(root, "rev-parse", "HEAD")

            tracked_before = {
                p.relative_to(root).as_posix(): outputs.sha(p.read_bytes())
                for p in root.rglob("*")
                if p.is_file() and ".build" not in p.parts and ".git" not in p.parts
            }

            # Deny network sockets in-process while inspecting cold & warm
            real_socket = socket.socket

            def deny_socket(*_a, **_kw):
                raise AssertionError("network access attempted during read-only inspection")

            try:
                socket.socket = deny_socket  # type: ignore[assignment]
                # Cold run (remove .build first)
                if (root / ".build").exists():
                    import shutil

                    shutil.rmtree(root / ".build")
                cold_rep = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90")
                cold_text = evidence_guidance.format_next_text(cold_rep)
                cold_json = json.dumps(cold_rep, sort_keys=True)

                self.assertFalse((root / ".build").exists())
                specmake.index(root)
                cache = root / ".build/index.sqlite"
                original_index = cache.read_bytes()
                # A warm run must preserve the existing cache.
                self.assertTrue((root / ".build/index.sqlite").exists())
                warm_rep = evidence_guidance.inspect_requirement(root, specmake.index, "FR-90")
                warm_text = evidence_guidance.format_next_text(warm_rep)
                warm_json = json.dumps(warm_rep, sort_keys=True)

                # Renewal & public rendering with baseline and policy options enabled
                renew_rep = evidence_guidance.inspect_renewals(root, specmake.index, baseline=base_sha)
                _ = evidence_guidance.render_public_view(cold_rep, fmt="html")
                self.assertEqual(cache.read_bytes(), original_index)
                _ = specmake.plan(root)
            finally:
                socket.socket = real_socket  # type: ignore[assignment]

            self.assertEqual(cold_text, warm_text)
            self.assertEqual(cold_json, warm_json)
            self.assertEqual(renew_rep["baseline_status"], "ok")
            self.assertFalse(sentinel_marker.exists(), "sentinel test module was imported during inspection!")

            tracked_after = {
                p.relative_to(root).as_posix(): outputs.sha(p.read_bytes())
                for p in root.rglob("*")
                if p.is_file() and ".build" not in p.parts and ".git" not in p.parts
            }
            self.assertEqual(tracked_before, tracked_after)

    def test_renewal_snapshot_comparison_and_missing_baseline(self) -> None:
        """TEST-312 / AC-69: Compare review renewals with pinned prior Git review snapshot and missing baseline."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            rows = specmake.index(root)
            for req, ac in (("FR-90", "AC-90"), ("FR-91", "AC-91")):
                tok = development.assess(root, rows, {})["requirements"][req]["token"]
                _accept_review(
                    root,
                    req,
                    tok,
                    f"Initial review of {ac} via test_classifier.ClassifierTests.test_supplied_killed.",
                )
            _git(root, "add", ".")
            _git(root, "commit", "-qm", "pinned prior reviews")
            prior_sha = _git(root, "rev-parse", "HEAD")

            # Change src/adult.py, refresh test receipt, and renew FR-90 with a new reason
            (root / "src/adult.py").write_text(
                (root / "src/adult.py").read_text(encoding="utf-8") + "\n# boundary note\n",
                encoding="utf-8",
            )
            rows = specmake.index(root)
            dev_cfg = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
            _write_json(
                root / "metadata/provenance/tests.json",
                {
                    "inputs": development.inputs(root, dev_cfg, rows),
                    "result": "passed",
                    "passed": ["test_classifier.ClassifierTests.test_supplied_killed"],
                },
            )
            tok90 = development.assess(root, rows, {})["requirements"]["FR-90"]["token"]
            _accept_review(
                root,
                "FR-90",
                tok90,
                "Renewed AC-90 after boundary note with test_classifier.ClassifierTests.test_supplied_killed.",
            )

            rep = evidence_guidance.inspect_renewals(root, specmake.index, baseline=prior_sha)
            self.assertEqual(rep["baseline_status"], "ok")
            r90 = rep["renewals"]["FR-90"]
            self.assertIn("Initial review of AC-90", r90["previous_reason"])
            self.assertIn("Renewed AC-90", r90["current_reason"])
            self.assertTrue(any("src/adult.py" in k for k in r90["changed_inputs"]["changed"]))

            # Missing prior snapshot exposes limitation cleanly
            no_base = evidence_guidance.inspect_renewals(root, specmake.index, baseline=None)
            self.assertEqual(no_base["baseline_status"], "missing_prior_snapshot")

    def test_advisory_template_and_shared_suffix_grouping(self) -> None:
        """TEST-313 / AC-69: Frozen Control 5 template batch, 23-reason shared-suffix batch, distinct reasons and missing witness."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "grouping"
            root.mkdir(parents=True)
            (root / "specmake.toml").write_text(
                '[project]\nname = "GroupingFixture"\nschema = 1\nworkspace = "."\n\n'
                '[sources]\nsections = ["specs/*.md"]\n',
                encoding="utf-8",
            )
            (root / "specs").mkdir()
            (root / "src").mkdir()
            (root / "src/shared.py").write_text("SHARED = 1\n", encoding="utf-8")
            (root / "tests/python").mkdir(parents=True)

            # Build 26 requirements:
            # - FR-01..FR-02: differ ONLY in AC and check citations (Frozen Control 5)
            # - FR-03..FR-25 (23 items): distinct prefix + identical suffix after check citation (Round 2 bullet 7)
            # - FR-26: unique rationale, but has an unresolved configured claim (missing required witness!)
            md_lines = ["# Grouping specs\n"]
            trace: dict[str, list[str]] = {}
            dev_reqs: dict[str, list] = {}
            test_lines = ["import unittest\n\nclass BatchTests(unittest.TestCase):\n"]
            passed_tests: list[str] = []
            for i in range(1, 27):
                fr = f"FR-{i:02d}"
                fm = f"FM-{i:02d}"
                ac = f"AC-{i:02d}"
                tname = f"test_case_{i:02d}"
                fq_test = f"test_batch.BatchTests.{tname}"
                md_lines.append(f"\n## {fr} Requirement {i}\n\nClause {i}.\n")
                md_lines.append(f"\n## {fm} Formal {i}\n\nRule {i}.\n")
                md_lines.append(f"\n## {ac} Acceptance {i}\n\nCase {i}.\n")
                trace[fm] = [fr]
                trace[ac] = [fm]
                dev_reqs[fr] = ["verified", f"Scope {i}.", [ac], [fq_test]]
                test_lines.append(f"    def {tname}(self) -> None:\n        self.assertTrue(True)\n\n")
                passed_tests.append(fq_test)

            (root / "specs/all.md").write_text("".join(md_lines), encoding="utf-8")
            (root / "tests/python/test_batch.py").write_text("".join(test_lines), encoding="utf-8")
            _write_json(root / "metadata/dependencies/trace.json", trace)
            _write_json(
                root / "metadata/development.json",
                {"evidence_inputs": ["src/*.py", "tests/python/test*.py"], "requirements": dev_reqs, "milestones": []},
            )

            rows = specmake.index(root)
            dev_cfg = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
            _write_json(
                root / "metadata/provenance/tests.json",
                {"inputs": development.inputs(root, dev_cfg, rows), "result": "passed", "passed": passed_tests},
            )
            prior_reviews: dict[str, dict] = {}
            assessed0 = development.assess(root, rows, {})
            for i in range(1, 27):
                fr, ac = f"FR-{i:02d}", f"AC-{i:02d}"
                chk = f"test_batch.BatchTests.test_case_{i:02d}"
                prior_reviews[fr] = {
                    "inputs": assessed0["requirements"][fr]["token"],
                    "reason": f"Baseline distinct verification #{i * 17} for {ac} using {chk}.",
                }
            _write_json(root / "metadata/provenance/reviews.json", prior_reviews)

            # Edit shared.py so all 26 manifests advance, refresh receipt, and write renewed reasons
            (root / "src/shared.py").write_text("SHARED = 2\n", encoding="utf-8")
            rows = specmake.index(root)
            _write_json(
                root / "metadata/provenance/tests.json",
                {"inputs": development.inputs(root, dev_cfg, rows), "result": "passed", "passed": passed_tests},
            )
            assessed1 = development.assess(root, rows, {})
            new_reviews: dict[str, dict] = {}
            for i in range(1, 3):
                fr, ac = f"FR-{i:02d}", f"AC-{i:02d}"
                chk = f"test_batch.BatchTests.test_case_{i:02d}"
                new_reviews[fr] = {
                    "inputs": assessed1["requirements"][fr]["token"],
                    "reason": f"Verified {ac} passes {chk} with unchanged semantics after shared constant update.",
                }
            for i in range(3, 26):
                fr, ac = f"FR-{i:02d}", f"AC-{i:02d}"
                chk = f"test_batch.BatchTests.test_case_{i:02d}"
                new_reviews[fr] = {
                    "inputs": assessed1["requirements"][fr]["token"],
                    "reason": (
                        f"Checked domain rule variant {i * 31} under {ac} via {chk}; "
                        "shared collector constant edit preserves externally observable contract behaviour."
                    ),
                }
            # FR-26 gets a completely unique reason, PLUS an unresolved configured behavioural claim!
            new_reviews["FR-26"] = {
                "inputs": assessed1["requirements"]["FR-26"]["token"],
                "reason": "Unique bespoke audit of AC-26 boundary state machine via test_batch.BatchTests.test_case_26.",
            }
            _write_json(root / "metadata/provenance/reviews.json", new_reviews)
            _write_json(
                root / "metadata/claims.json",
                {
                    "version": 1,
                    "producers": {"p": {"kind": "check"}},
                    "claims": [
                        {
                            "id": "CLM-26",
                            "title": "Required live replay",
                            "requirement": "FR-26",
                            "case": "AC-26",
                            "target": "python",
                            "prerequisites": [],
                            "observations": [{"id": "OBS-26", "kind": "recorded_observation", "producer": "p"}],
                        }
                    ],
                },
            )
            reviews_bytes_before = (root / "metadata/provenance/reviews.json").read_bytes()

            report = evidence_guidance.inspect_renewals(root, specmake.index, prior_reviews=prior_reviews)
            groups = report["advisory_groups"]
            kinds = {g["kind"]: g for g in groups}
            self.assertIn("substituted_template", kinds)
            self.assertEqual(sorted(m["requirement"] for m in kinds["substituted_template"]["members"]), ["FR-01", "FR-02"])
            self.assertTrue(kinds["substituted_template"]["advisory"])

            self.assertIn("shared_suffix", kinds)
            self.assertEqual(len(kinds["shared_suffix"]["members"]), 23)
            self.assertTrue(kinds["shared_suffix"]["advisory"])

            # Unique rationale FR-26 is NOT in any similarity group, yet its missing claim witness IS flagged!
            grouped_reqs = {m["requirement"] for g in groups for m in g["members"]}
            self.assertNotIn("FR-26", grouped_reqs)
            self.assertTrue(report["renewals"]["FR-26"]["missing_witnesses"])

            # Distinct-only control produces zero similarity groups
            distinct_only = {k: prior_reviews[k] for k in ("FR-01", "FR-02", "FR-03")}
            _write_json(root / "metadata/provenance/reviews.json", distinct_only)
            rep_distinct = evidence_guidance.inspect_renewals(root, specmake.index, prior_reviews=prior_reviews)
            self.assertEqual(rep_distinct["advisory_groups"], [])

            # Restore and verify reviews.json is never edited by inspection
            (root / "metadata/provenance/reviews.json").write_bytes(reviews_bytes_before)
            _ = evidence_guidance.inspect_renewals(root, specmake.index, prior_reviews=prior_reviews)
            self.assertEqual((root / "metadata/provenance/reviews.json").read_bytes(), reviews_bytes_before)

    def test_revision_specific_execution_summaries(self) -> None:
        """TEST-314 / AC-68 & AC-69: Keep discovered, selected, started, completed, skipped and passed revision-specific."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp))
            ledger = root / ".build/trusted-claims.json"
            _write_json(
                root / "metadata/claims.json",
                {
                    "version": 1,
                    "producers": {"trusted-runner": {"kind": "mutation", "evaluator": "tools/evaluator.py"}},
                    "claims": [
                        {
                            "id": "CLM-REV",
                            "title": "Revision-tracked boundary check",
                            "requirement": "FR-90",
                            "case": "AC-90",
                            "target": "python",
                            "prerequisites": [],
                            "observations": [
                                {
                                    "id": "OBS-REV",
                                    "kind": "mutation_execution",
                                    "producer": "trusted-runner",
                                    "subject": "src/adult.py",
                                    "family": "rel",
                                    "operator": "ge_to_gt",
                                    "case_path": "cases/ac90.json",
                                    "evaluator_path": "tools/evaluator.py",
                                    "test_paths": ["tests/python/test_adult.py"],
                                    "config": {"replay": "full"},
                                    "obligations": [
                                        {"id": "M1", "subject": "src/adult.py", "family": "rel", "operator": "ge_to_gt"}
                                    ],
                                }
                            ],
                        }
                    ],
                },
            )
            # Revision 1: 2 discovered tests, 1 skipped, 1 passed
            (root / "tests/python/test_adult.py").write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_eighteen(self) -> None:\n"
                "        self.assertTrue(adult(18))\n\n"
                "    @unittest.skip('deferred case')\n"
                "    def test_skipped_case(self) -> None:\n"
                "        self.assertTrue(adult(20))\n",
                encoding="utf-8",
            )
            evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-REV",
                    "claim_id": "CLM-REV",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "rel",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": [{"id": "M1", "subject": "src/adult.py", "family": "rel", "operator": "ge_to_gt"}],
                },
                ledger_path=ledger,
            )
            _git(root, "add", ".")
            _git(root, "commit", "-qm", "rev1 with 1 skipped and 1 passed")
            rev1 = _git(root, "rev-parse", "HEAD")
            rep1 = json.loads(_run_cli(root, "next", "FR-90", "--json", "--ledger", str(ledger)).stdout)
            self.assertEqual(rep1["revision"], rev1)
            self.assertEqual(
                rep1["execution_summary"],
                {"discovered": 2, "selected": 2, "started": 2, "completed": 2, "skipped": 1, "passed": 1},
            )

            # Revision 2: 3 discovered tests, 1 skipped, 2 passed
            (root / "tests/python/test_adult.py").write_text(
                "import unittest\nfrom src.adult import adult\n\n"
                "class AdultTests(unittest.TestCase):\n"
                "    def test_eighteen(self) -> None:\n"
                "        self.assertTrue(adult(18))\n\n"
                "    def test_seventeen(self) -> None:\n"
                "        self.assertFalse(adult(17))\n\n"
                "    @unittest.skip('deferred case')\n"
                "    def test_skipped_case(self) -> None:\n"
                "        self.assertTrue(adult(20))\n",
                encoding="utf-8",
            )
            evidence_guidance.run_reference_campaign(
                root,
                {
                    "observation_id": "OBS-REV",
                    "claim_id": "CLM-REV",
                    "producer": "trusted-runner",
                    "target": "python",
                    "subject": "src/adult.py",
                    "family": "rel",
                    "operator": "ge_to_gt",
                    "case_path": "cases/ac90.json",
                    "evaluator_path": "tools/evaluator.py",
                    "test_paths": ["tests/python/test_adult.py"],
                    "config": {"replay": "full"},
                    "obligations": [{"id": "M1", "subject": "src/adult.py", "family": "rel", "operator": "ge_to_gt"}],
                },
                ledger_path=ledger,
            )
            _git(root, "add", ".")
            _git(root, "commit", "-qm", "rev2 with 1 skipped and 2 passed")
            rev2 = _git(root, "rev-parse", "HEAD")
            rep2 = json.loads(_run_cli(root, "next", "FR-90", "--json", "--ledger", str(ledger)).stdout)
            self.assertNotEqual(rev1, rev2)
            self.assertEqual(rep2["revision"], rev2)
            self.assertEqual(
                rep2["execution_summary"],
                {"discovered": 3, "selected": 3, "started": 3, "completed": 3, "skipped": 1, "passed": 2},
            )

    def test_shared_preservation_witness_in_renewal_inspection(self) -> None:
        """TEST-315 / AC-69: Legitimate shared transition with verifiable shared-review preservation witness."""
        from implementations.python import project as proj_mod

        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "shared_pres").resolve()
            root.mkdir(parents=True)
            proj_mod.initialize(root, False)
            (root / ".gitignore").write_text(".build/\nspecmake-data/.build/\n__pycache__/\n", encoding="utf-8")
            area = root / "specmake-data"
            meta = area / "metadata"
            (meta / "provenance").mkdir(parents=True, exist_ok=True)
            (root / "tests/python").mkdir(parents=True, exist_ok=True)
            (area / "specifications/a.md").write_text(
                "## FR-01 Rule one\nA\n## AC-01 Case one\nB\n## FR-02 Rule two\nC\n## AC-02 Case two\nD\n",
                encoding="utf-8",
            )
            (root / "f1.py").write_text("def f1(): pass\n", encoding="utf-8")
            (root / "f2.py").write_text("def f2(): pass\n", encoding="utf-8")
            (root / "shared_note.py").write_text("# v1\n", encoding="utf-8")
            for idx in (1, 2):
                (root / f"tests/python/test_{idx}.py").write_text(
                    "class Checks(unittest.TestCase):\n    def test_ok(self): pass\n",
                    encoding="utf-8",
                )
            _write_json(
                meta / "semantic.json",
                {
                    "version": "1",
                    "nodes": {
                        "f1": {
                            "kind": "Function",
                            "regions": [{"path": "f1.py", "role": "declaration", "ordinal": 0, "suffix": "\n", "text": "def f1(): pass"}],
                        },
                        "f2": {
                            "kind": "Function",
                            "regions": [{"path": "f2.py", "role": "declaration", "ordinal": 0, "suffix": "\n", "text": "def f2(): pass"}],
                        },
                        "T1": {
                            "kind": "Test",
                            "regions": [{"path": "tests/python/test_1.py", "role": "declaration", "ordinal": 0, "suffix": "\n", "text": "def test_ok(self): pass"}],
                        },
                        "T2": {
                            "kind": "Test",
                            "regions": [{"path": "tests/python/test_2.py", "role": "declaration", "ordinal": 0, "suffix": "\n", "text": "def test_ok(self): pass"}],
                        },
                    },
                    "edges": [
                        {"id": "e1", "source": "f1", "target": "FR-01", "relation": "implements", "property": "whole@1", "context": {}, "standing": "accepted", "origin": "authored", "basis": {"case": "fixture"}},
                        {"id": "e2", "source": "f2", "target": "FR-02", "relation": "implements", "property": "whole@1", "context": {}, "standing": "accepted", "origin": "authored", "basis": {"case": "fixture"}},
                        {"id": "e3", "source": "T1", "target": "FR-01", "relation": "verifies", "property": "whole@1", "context": {}, "standing": "accepted", "origin": "authored", "basis": {"case": "fixture"}},
                        {"id": "e4", "source": "T2", "target": "FR-02", "relation": "verifies", "property": "whole@1", "context": {}, "standing": "accepted", "origin": "authored", "basis": {"case": "fixture"}},
                    ],
                },
            )
            dev_cfg = {
                "test_links": "semantic",
                "evidence_inputs": ["*.py"],
                "requirements": {
                    "FR-01": ["verified", "First scope.", ["AC-01"]],
                    "FR-02": ["verified", "Second scope.", ["AC-02"]],
                },
                "milestones": [],
            }
            _write_json(meta / "development.json", dev_cfg)
            rows = specmake.index(root)
            _write_json(
                meta / "provenance/tests.json",
                {
                    "inputs": development.inputs(root, dev_cfg, rows),
                    "result": "passed",
                    "passed": ["test_1.Checks.test_ok", "test_2.Checks.test_ok"],
                },
            )
            for req, ac, chk in (
                ("FR-01", "AC-01", "test_1.Checks.test_ok"),
                ("FR-02", "AC-02", "test_2.Checks.test_ok"),
            ):
                tok = development.assess(root, rows, {})["requirements"][req]["token"]
                _accept_review(root, req, tok, f"Approved {ac} via {chk} on initial inputs.")
            _git(root, "init", "-q")
            _git(root, "config", "user.name", "Tester")
            _git(root, "config", "user.email", "tester@example.invalid")
            _git(root, "add", ".")
            _git(root, "commit", "-qm", "initial semantic reviews")
            base_rev = _git(root, "rev-parse", "HEAD")

            # Shared change to unowned shared_note.py -> shared:shared_note.py transition in both manifests!
            (root / "shared_note.py").write_text("# v2\n", encoding="utf-8")
            rows = specmake.index(root)
            _write_json(
                meta / "provenance/tests.json",
                {
                    "inputs": development.inputs(root, dev_cfg, rows),
                    "result": "passed",
                    "passed": ["test_1.Checks.test_ok", "test_2.Checks.test_ok"],
                },
            )
            plan_out = json.loads(_run_cli(root, "shared-review").stdout)
            grp_id = next(iter(plan_out["groups"]))
            accept_res = _run_cli(
                root,
                "shared-review",
                "--group",
                grp_id,
                "--accept",
                plan_out["token"],
                "--authority",
                "Maintainer",
                "--reason",
                "Shared note v2 does not affect runtime contracts.",
                "--evidence",
                "T1 and T2 passed unchanged.",
            )
            self.assertEqual(accept_res.returncode, 0, accept_res.stderr)

            renew = json.loads(_run_cli(root, "next", "--renewals", "--baseline", base_rev, "--json").stdout)
            self.assertEqual(renew["baseline_status"], "ok")
            self.assertTrue(renew["active_preservation_decisions"])
            for req in ("FR-01", "FR-02"):
                self.assertEqual(renew["renewals"][req]["review_state"], "retained")
                self.assertTrue(renew["renewals"][req]["shared_preservation"]["support"])
                self.assertIn("shared:shared_note.py", renew["renewals"][req]["changed_inputs"]["changed"])

    def test_binding_digest_memo_exact_values_parse_counts_and_errors(self) -> None:
        """TEST-391 / AC-73: Memoized bindings match independent canonical digests and parse once per bytes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = (
                "LIMIT = 7\n\n"
                "class A:\n"
                "    def run(self, x: int = 1) -> int:\n"
                "        return x + LIMIT\n\n"
                "class B:\n"
                "    def run(self) -> int:\n"
                "        return 2\n"
            )
            (root / "pkg").mkdir()
            py_file = root / "pkg/mod.py"
            py_file.write_text(source, encoding="utf-8")
            md = root / "specs/note.md"
            md.parent.mkdir()
            md.write_text(
                "# Note\n\n## AC-01 First\nKeep me.\n\n## AC-02 Second\nOther.\n",
                encoding="utf-8",
            )
            bindings = [
                {"role": "subject", "path": "pkg/mod.py", "kind": "file", "id": ""},
                {"role": "subject", "path": "pkg/mod.py", "kind": "function", "id": "A.run"},
                {"role": "input", "path": "pkg/mod.py", "kind": "function", "id": "A.run"},
                {"role": "input", "path": "pkg/mod.py", "kind": "constant", "id": "LIMIT"},
                {"role": "subject", "path": "pkg/mod.py", "kind": "function", "id": "B.run"},
                {"role": "input", "path": "pkg/mod.py", "kind": "function", "id": "run"},
                {"role": "input", "path": "specs/note.md", "kind": "clause", "id": "AC-01"},
                {"role": "input", "path": "pkg/mod.py", "kind": "unknown", "id": "x"},
                {"role": "input", "path": "pkg/mod.py", "kind": "function", "id": "missing"},
            ]
            expected = [
                hashlib.sha256(py_file.read_bytes()).hexdigest(),
                _independent_ast_digest(source, "A", "run"),
                _independent_ast_digest(source, "A", "run"),
                _independent_constant_digest(source, "LIMIT"),
                _independent_ast_digest(source, "B", "run"),
                None,
                _independent_clause_digest(md.read_bytes(), "AC-01"),
                None,
                None,
            ]
            for binding, want in zip(bindings, expected):
                self.assertEqual(evidence_guidance.binding_digest(root, binding), want, binding)

            original_parse = ast.parse
            standalone_sources: list[str] = []

            def count_standalone(*args: object, **kwargs: object) -> ast.AST:
                standalone_sources.append(str(args[0]))
                return original_parse(*args, **kwargs)  # type: ignore[arg-type]

            with patch.object(evidence_guidance.ast, "parse", side_effect=count_standalone):
                for index in (1, 3, 1, 4):
                    evidence_guidance.binding_digest(root, bindings[index])
            self.assertEqual(len(standalone_sources), 4)

            memo = evidence_guidance._BindingDigestMemo()
            memo_sources: list[str] = []

            def count_memo(*args: object, **kwargs: object) -> ast.AST:
                memo_sources.append(str(args[0]))
                return original_parse(*args, **kwargs)  # type: ignore[arg-type]

            with patch.object(evidence_guidance.ast, "parse", side_effect=count_memo):
                first = [
                    evidence_guidance.binding_digest(root, binding, _memo=memo)
                    for binding in bindings
                ]
                second = [
                    evidence_guidance.binding_digest(root, binding, _memo=memo)
                    for binding in bindings
                ]
            self.assertEqual(first, expected)
            self.assertEqual(second, expected)
            self.assertEqual(len(memo_sources), 1)
            self.assertNotEqual(
                evidence_guidance.binding_key(bindings[1]),
                evidence_guidance.binding_key(bindings[2]),
            )
            self.assertEqual(first[1], first[2])

            spec = {
                "case_path": "specs/note.md",
                "case_id": "AC-01",
                "subject": "pkg/mod.py",
                "subject_kind": "function",
                "subject_selector": "A.run",
                "inputs": [
                    {"path": "pkg/mod.py", "kind": "function", "id": "A.run"},
                    {"path": "pkg/mod.py", "kind": "constant", "id": "LIMIT"},
                    {"path": "pkg/mod.py", "kind": "function", "id": "run"},
                    {"path": "pkg/mod.py", "kind": "function", "id": "missing"},
                ],
            }
            batch_sources: list[str] = []

            def count_batch(*args: object, **kwargs: object) -> ast.AST:
                batch_sources.append(str(args[0]))
                return original_parse(*args, **kwargs)  # type: ignore[arg-type]

            with patch.object(evidence_guidance.ast, "parse", side_effect=count_batch):
                batch = evidence_guidance.observation_binding_digests(root, spec)
            self.assertEqual(len(batch_sources), 1)
            self.assertEqual(
                batch,
                {
                    "case:specs/note.md:clause:AC-01": expected[6],
                    "subject:pkg/mod.py:function:A.run": expected[1],
                    "input:pkg/mod.py:function:A.run": expected[2],
                    "input:pkg/mod.py:constant:LIMIT": expected[3],
                },
            )

            bad = root / "pkg/bad.py"
            bad.write_text("def broken(:\n", encoding="utf-8")
            nonutf = root / "pkg/nonutf.py"
            nonutf.write_bytes(b"\xff\xfe")
            self.assertIsNone(
                evidence_guidance.binding_digest(
                    root, {"path": "pkg/bad.py", "kind": "function", "id": "broken"}, _memo=memo
                )
            )
            self.assertIsNone(
                evidence_guidance.binding_digest(
                    root, {"path": "pkg/nonutf.py", "kind": "constant", "id": "X"}, _memo=memo
                )
            )
            self.assertIsNone(
                evidence_guidance.binding_digest(
                    root, {"path": "pkg/missing.py", "kind": "file", "id": ""}, _memo=memo
                )
            )

            structured_source = (
                "def outer():\n"
                "    def inner():\n"
                "        return 1\n"
                "    class InnerClass:\n"
                "        CLASS_VALUE = 2\n"
                "        def inner_method(self):\n"
                "            return 3\n"
                "    OUTER_VALUE = 4\n"
                "    return inner\n\n"
                "class OuterClass:\n"
                "    class NestedClass:\n"
                "        def deep(self):\n"
                "            return 5\n"
                "    def outer_method(self):\n"
                "        return 6\n\n"
                "try:\n"
                "    def in_try():\n"
                "        return 7\n"
                "    TRY_VALUE = 7\n"
                "    DUPLICATE_VALUE = 7\n"
                "except ValueError:\n"
                "    def in_except():\n"
                "        return 8\n"
                "    EXCEPT_VALUE = 8\n"
                "else:\n"
                "    def in_else():\n"
                "        return 9\n"
                "    ELSE_VALUE = 9\n"
                "finally:\n"
                "    def in_finally():\n"
                "        return 10\n"
                "    FINALLY_VALUE = 10\n\n"
                "match 1:\n"
                "    case 1:\n"
                "        def in_match():\n"
                "            return 11\n"
                "        MATCH_VALUE = 11\n"
                "        DUPLICATE_VALUE = 11\n"
                "    case _:\n"
                "        class MatchClass:\n"
                "            def match_method(self):\n"
                "                return 12\n\n"
                "class DuplicateA:\n"
                "    def duplicate(self):\n"
                "        return 13\n\n"
                "class DuplicateB:\n"
                "    def duplicate(self):\n"
                "        return 14\n\n"
                "class AmbiguousA:\n"
                "    class Nested:\n"
                "        def run(self):\n"
                "            return 15\n\n"
                "class AmbiguousB:\n"
                "    class Nested:\n"
                "        def run(self):\n"
                "            return 16\n\n"
            )
            if sys.version_info >= (3, 11):
                structured_source += (
                    "try:\n"
                    "    def in_trystar():\n"
                    "        return 17\n"
                    "    TRYSTAR_VALUE = 17\n"
                    "except* ValueError:\n"
                    "    def in_except_star():\n"
                    "        return 18\n"
                    "    EXCEPTSTAR_VALUE = 18\n\n"
                )
            if sys.version_info >= (3, 12):
                structured_source += (
                    "type Alias[T] = list[T]\n\n"
                    "def generic[T](value: T) -> T:\n"
                    "    def nested_generic() -> T:\n"
                    "        return value\n"
                    "    return value\n\n"
                    "class GenericBox[T]:\n"
                    "    def get(self) -> T:\n"
                    "        return self.value\n\n"
                )
            (root / "pkg/structured.py").write_text(structured_source, encoding="utf-8")
            structured_cases: list[tuple[str, str, str | None]] = [
                ("function", "inner", _independent_walk_ast_digest(structured_source, "function", "inner")),
                ("function", "outer.inner", _independent_walk_ast_digest(structured_source, "function", "inner")),
                ("function", "InnerClass.inner_method", _independent_walk_ast_digest(structured_source, "function", "inner_method")),
                ("function", "outer.InnerClass.inner_method", _independent_walk_ast_digest(structured_source, "function", "inner_method")),
                ("function", "NestedClass.deep", _independent_walk_ast_digest(structured_source, "function", "deep")),
                ("function", "OuterClass.NestedClass.deep", _independent_walk_ast_digest(structured_source, "function", "deep")),
                ("function", "outer_method", _independent_walk_ast_digest(structured_source, "function", "outer_method")),
                ("function", "in_try", _independent_walk_ast_digest(structured_source, "function", "in_try")),
                ("function", "in_except", _independent_walk_ast_digest(structured_source, "function", "in_except")),
                ("function", "in_else", _independent_walk_ast_digest(structured_source, "function", "in_else")),
                ("function", "in_finally", _independent_walk_ast_digest(structured_source, "function", "in_finally")),
                ("function", "in_match", _independent_walk_ast_digest(structured_source, "function", "in_match")),
                ("function", "MatchClass.match_method", _independent_walk_ast_digest(structured_source, "function", "match_method")),
                ("constant", "CLASS_VALUE", _independent_walk_ast_digest(structured_source, "constant", "CLASS_VALUE")),
                ("constant", "OUTER_VALUE", _independent_walk_ast_digest(structured_source, "constant", "OUTER_VALUE")),
                ("constant", "TRY_VALUE", _independent_walk_ast_digest(structured_source, "constant", "TRY_VALUE")),
                ("constant", "EXCEPT_VALUE", _independent_walk_ast_digest(structured_source, "constant", "EXCEPT_VALUE")),
                ("constant", "ELSE_VALUE", _independent_walk_ast_digest(structured_source, "constant", "ELSE_VALUE")),
                ("constant", "FINALLY_VALUE", _independent_walk_ast_digest(structured_source, "constant", "FINALLY_VALUE")),
                ("constant", "MATCH_VALUE", _independent_walk_ast_digest(structured_source, "constant", "MATCH_VALUE")),
                ("function", "duplicate", None),
                ("function", "DuplicateA.duplicate", _independent_class_path_ast_digest(structured_source, ("DuplicateA",), "duplicate")),
                ("function", "DuplicateB.duplicate", _independent_class_path_ast_digest(structured_source, ("DuplicateB",), "duplicate")),
                ("function", "Nested.run", None),
                ("function", "AmbiguousA.Nested.run", _independent_class_path_ast_digest(structured_source, ("AmbiguousA", "Nested"), "run")),
                ("function", "AmbiguousB.Nested.run", _independent_class_path_ast_digest(structured_source, ("AmbiguousB", "Nested"), "run")),
                ("constant", "DUPLICATE_VALUE", None),
            ]
            if sys.version_info >= (3, 11):
                structured_cases.extend([
                    ("function", "in_trystar", _independent_walk_ast_digest(structured_source, "function", "in_trystar")),
                    ("function", "in_except_star", _independent_walk_ast_digest(structured_source, "function", "in_except_star")),
                    ("constant", "TRYSTAR_VALUE", _independent_walk_ast_digest(structured_source, "constant", "TRYSTAR_VALUE")),
                    ("constant", "EXCEPTSTAR_VALUE", _independent_walk_ast_digest(structured_source, "constant", "EXCEPTSTAR_VALUE")),
                ])
            if sys.version_info >= (3, 12):
                structured_cases.extend([
                    ("function", "generic", _independent_walk_ast_digest(structured_source, "function", "generic")),
                    ("function", "generic.nested_generic", _independent_walk_ast_digest(structured_source, "function", "nested_generic")),
                    ("function", "GenericBox.get", _independent_walk_ast_digest(structured_source, "function", "get")),
                    ("constant", "Alias", None),
                ])
            for kind, selector, want in structured_cases:
                binding = {
                    "role": "input",
                    "path": "pkg/structured.py",
                    "kind": kind,
                    "id": selector,
                }
                self.assertEqual(evidence_guidance.binding_digest(root, binding), want, binding)

    def test_binding_digest_memo_rechecks_current_bytes_and_rejects_unsafe_paths(self) -> None:
        """TEST-392 / AC-73: Memoized reads stay fresh across edits, deletion, roots and symlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root1 = base / "one"
            root2 = base / "two"
            outside = base / "outside.py"
            (root1 / "pkg").mkdir(parents=True)
            (root2 / "pkg").mkdir(parents=True)
            original = "LIMIT = 1\n\ndef f(x=1):\n    return x + LIMIT\n"
            changed_same = "LIMIT = 1\n\ndef f(x=1):\n    return x - LIMIT\n"
            self.assertEqual(len(original), len(changed_same))
            p1 = root1 / "pkg/mod.py"
            p2 = root2 / "pkg/mod.py"
            p1.write_text(original, encoding="utf-8")
            p2.write_text(changed_same, encoding="utf-8")
            outside.write_text(original, encoding="utf-8")
            binding = {"role": "subject", "path": "pkg/mod.py", "kind": "function", "id": "f"}
            memo = evidence_guidance._BindingDigestMemo()
            first = evidence_guidance.binding_digest(root1, binding, _memo=memo)
            self.assertIsNotNone(first)
            other_root = evidence_guidance.binding_digest(root2, binding, _memo=memo)
            self.assertIsNotNone(other_root)
            self.assertNotEqual(first, other_root)
            self.assertEqual(evidence_guidance.binding_digest(root1, binding, _memo=memo), first)

            stat = p1.stat()
            p1.write_text(changed_same, encoding="utf-8")
            os.utime(p1, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.assertEqual(p1.stat().st_size, stat.st_size)
            self.assertEqual(p1.stat().st_mtime_ns, stat.st_mtime_ns)
            changed = evidence_guidance.binding_digest(root1, binding, _memo=memo)
            self.assertIsNotNone(changed)
            self.assertNotEqual(changed, first)
            p1.write_text(original, encoding="utf-8")
            os.utime(p1, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.assertEqual(evidence_guidance.binding_digest(root1, binding, _memo=memo), first)

            p1.unlink()
            self.assertIsNone(evidence_guidance.binding_digest(root1, binding, _memo=memo))
            p1.write_text(original, encoding="utf-8")
            self.assertEqual(evidence_guidance.binding_digest(root1, binding, _memo=memo), first)
            p1.write_text(changed_same, encoding="utf-8")
            self.assertEqual(evidence_guidance.binding_digest(root1, binding, _memo=memo), changed)

            p1.write_text(
                "LIMIT = 1\n\n@staticmethod\ndef f(x=1):\n    return x + LIMIT\n",
                encoding="utf-8",
            )
            decorated = evidence_guidance.binding_digest(root1, binding, _memo=memo)
            self.assertIsNotNone(decorated)
            self.assertNotEqual(decorated, first)
            p1.write_text(
                "LIMIT = 1\n\ndef f(x=2):\n    return x + LIMIT\n",
                encoding="utf-8",
            )
            default_changed = evidence_guidance.binding_digest(root1, binding, _memo=memo)
            self.assertNotEqual(default_changed, first)
            self.assertNotEqual(default_changed, decorated)
            p1.write_text(
                "# comment\nLIMIT = 1  # note\n\ndef f(x=1):\n    # inside\n    return x + LIMIT\n",
                encoding="utf-8",
            )
            self.assertEqual(evidence_guidance.binding_digest(root1, binding, _memo=memo), first)

            link = root1 / "pkg/link.py"
            link.symlink_to(outside)

            def snapshot() -> dict[str, bytes]:
                return {
                    path.relative_to(base).as_posix(): path.read_bytes()
                    for path in base.rglob("*")
                    if path.is_file()
                }

            before = snapshot()
            self.assertIsNone(
                evidence_guidance.binding_digest(
                    root1,
                    {"role": "subject", "path": "pkg/link.py", "kind": "function", "id": "f"},
                    _memo=memo,
                )
            )
            self.assertIsNone(
                evidence_guidance.binding_digest(
                    root1,
                    {"role": "subject", "path": "../outside.py", "kind": "function", "id": "f"},
                    _memo=memo,
                )
            )
            self.assertIsNone(
                evidence_guidance.binding_digest(
                    root1, {"role": "subject", "path": "pkg", "kind": "file", "id": ""}, _memo=memo
                )
            )
            self.assertEqual(evidence_guidance.binding_digest(root1, binding, _memo=memo), first)
            self.assertEqual(before, snapshot())

    def test_evaluate_claims_memo_determinism_and_stale_inputs(self) -> None:
        """TEST-393 / AC-66: Claim evaluation uses a fresh exact-byte memo and stays stale-safe."""
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_consumer_project(Path(tmp), with_git=False)
            adult_file = root / "src/adult.py"
            adult_source = (
                "LIMIT = 18\n\n"
                "def adult(age: int) -> bool:\n"
                "    return age >= LIMIT\n\n"
                "def classify_supplied(label: str) -> str:\n"
                "    return 'detected' if label == 'killed' else 'open'\n"
            )
            adult_file.write_text(adult_source, encoding="utf-8")
            expected_outcome = {"exit_code": 0, "result": {"blockers": [], "fallback": []}}
            faulty_control = {
                "test": "test_classifier.ClassifierTests.test_supplied_killed",
                "intended_reason": "weakened assertion fails",
            }
            observation = {
                "id": "OBS-90",
                "kind": "control_comparison",
                "producer": "runner",
                "evaluator_path": "tools/evaluator.py",
                "test_paths": ["tests/python/test_classifier.py"],
                "config": {"claim": "CLM-90"},
                "case_path": "specs/clauses.md",
                "case_id": "AC-90",
                "subject": "src/adult.py",
                "subject_kind": "function",
                "subject_selector": "adult",
                "inputs": [
                    {"path": "src/adult.py", "kind": "function", "id": "adult"},
                    {"path": "src/adult.py", "kind": "constant", "id": "LIMIT"},
                    {"path": "src/adult.py", "kind": "function", "id": "classify_supplied"},
                ],
            }
            claim = {
                "id": "CLM-90",
                "title": "Boundary behaviour",
                "requirement": "FR-90",
                "case": "AC-90",
                "target": "python",
                "expected_outcome": expected_outcome,
                "faulty_control": faulty_control,
                "observations": [observation],
            }
            _write_json(
                root / "metadata/claims.json",
                {
                    "version": 1,
                    "producers": {"runner": {"kind": "runner", "evaluator": "tools/evaluator.py"}},
                    "claims": [claim],
                },
            )
            bindings = evidence_guidance.observation_binding_digests(root, observation)
            record = {
                "observation_id": "OBS-90",
                "claim_id": "CLM-90",
                "kind": "control_comparison",
                "run_id": "run-OBS-90",
                "producer": "runner",
                "target": "python",
                "evaluator_sha256": outputs.sha((root / "tools/evaluator.py").read_bytes()),
                "test_digests": {
                    "tests/python/test_classifier.py": outputs.sha(
                        (root / "tests/python/test_classifier.py").read_bytes()
                    )
                },
                "case_sha256": next(v for k, v in bindings.items() if k.startswith("case:")),
                "source_sha256": next(v for k, v in bindings.items() if k.startswith("subject:")),
                "input_digests": bindings,
                "config_sha256": outputs.sha(evidence_guidance.canonical(observation["config"]).encode()),
                "expectation_sha256": outputs.sha(
                    evidence_guidance.canonical(expected_outcome).encode()
                ),
                "control_sha256": outputs.sha(
                    evidence_guidance.canonical(faulty_control).encode()
                ),
                "check": "test_classifier.ClassifierTests.test_supplied_killed",
                "exit_code": 0,
                "good": {
                    "passed": True,
                    "exit_code": 0,
                    "stdout": "same",
                    "stderr": "same",
                    "result": {"blockers": [], "fallback": []},
                },
                "faulty": {
                    "passed": False,
                    "exit_code": 1,
                    "reason": "weakened assertion fails",
                    "stdout": "same",
                    "stderr": "same",
                    "result": {"blockers": ["unexpected"], "fallback": []},
                },
            }
            _write_json(
                root / "metadata/provenance/claims.json",
                {"version": 1, "observations": [record]},
            )
            ledger_path = root / ".build/trusted-claims.json"
            _write_json(
                ledger_path,
                {"runner:run-OBS-90": evidence_guidance.observation_core_digest(record)},
            )
            rows = specmake.index(root)

            original_parse = ast.parse
            parse_sources: list[str] = []

            def count_parse(*args: object, **kwargs: object) -> ast.AST:
                parse_sources.append(str(args[0]))
                return original_parse(*args, **kwargs)  # type: ignore[arg-type]

            with patch.object(evidence_guidance.ast, "parse", side_effect=count_parse):
                first = evidence_guidance.evaluate_claims(
                    root, rows, ledger_path=ledger_path, passed_tests=set()
                )
                second = evidence_guidance.evaluate_claims(
                    root, rows, ledger_path=ledger_path, passed_tests=set()
                )
            self.assertEqual(first, second)
            self.assertEqual(first["claims"][0]["status"], "supported")
            self.assertEqual(set(parse_sources), {adult_source})
            self.assertEqual(len(parse_sources), 2)

            original_binding = evidence_guidance.binding_digest

            def uncached(root_arg: object, binding: object, *, _memo: object = None) -> str | None:
                return original_binding(root_arg, binding)  # type: ignore[arg-type]

            with patch.object(evidence_guidance, "binding_digest", side_effect=uncached):
                reference = evidence_guidance.evaluate_claims(
                    root, rows, ledger_path=ledger_path, passed_tests=set()
                )
            self.assertEqual(first, reference)

            adult_file.write_text(
                adult_source.replace(
                    "return 'detected' if label == 'killed' else 'open'", "return 'open'"
                ),
                encoding="utf-8",
            )
            perturbed = evidence_guidance.evaluate_claims(
                root, rows, ledger_path=ledger_path, passed_tests=set()
            )
            with patch.object(evidence_guidance, "binding_digest", side_effect=uncached):
                perturbed_reference = evidence_guidance.evaluate_claims(
                    root, rows, ledger_path=ledger_path, passed_tests=set()
                )
            self.assertEqual(perturbed, perturbed_reference)
            self.assertEqual(perturbed["claims"][0]["status"], "stale")
            self.assertIn("input binding", perturbed["claims"][0]["reason"])
            self.assertIn("classify_supplied", perturbed["claims"][0]["reason"])

            adult_file.write_text(adult_source, encoding="utf-8")
            restored = evidence_guidance.evaluate_claims(
                root, rows, ledger_path=ledger_path, passed_tests=set()
            )
            self.assertEqual(restored, first)


if __name__ == "__main__":
    unittest.main()
