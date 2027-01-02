"""Independent evaluator and controller evidence producer for FR-72..FR-74 readiness claims.

Observation executes trusted local code or runs on a separate disposable CI worker
with a sanitized child environment. The caller provides filesystem isolation. Validation
runs trusted base-archive code only, compares observations with frozen expectations and
scoped AC revisions, and writes bound records plus an external trusted ledger.
"""
from __future__ import annotations

import argparse
import ast
import contextlib
import copy
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def _init_repo(root: Path) -> str:
    _git(root, "init", "-q")
    _git(root, "config", "user.name", "Readiness Evaluator")
    _git(root, "config", "user.email", "evaluator@example.invalid")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "fixture")
    return _git(root, "rev-parse", "HEAD")


def _framework_root(tmp: Path, name: str = "SpecMake") -> Path:
    root = tmp / "project"
    root.mkdir(parents=True)
    (root / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (root / "specmake.toml").write_text(
        f'[project]\nname = "{name}"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n\n'
        '[github]\nrepository = "habbler/SpecMake"\n',
        encoding="utf-8",
    )
    (root / "specs").mkdir()
    (root / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FM-01 Existing\nBase.\n\n## AC-01 Existing\nBase.\n",
        encoding="utf-8",
    )
    _write_json(root / "metadata/dependencies/trace.json", {"FM-01": ["FR-01"], "AC-01": ["FM-01"]})
    _write_json(
        root / "metadata/development.json",
        {
            "evidence_inputs": ["tests/python/test*.py", "metadata/claims.json", "tools/*.py", "specs/*.md"],
            "requirements": {"FR-01": ["implemented", "Legacy base scope.", ["AC-01"], ["test_case.Cases.test_base"]]},
            "milestones": [],
        },
    )
    (root / "tests/python").mkdir(parents=True)
    (root / "tests/python/test_case.py").write_text(
        "import unittest\n\nclass Cases(unittest.TestCase):\n"
        "    def test_base(self) -> None:\n        self.assertTrue(True)\n"
        "    def test_ac_02(self) -> None:\n        self.assertTrue(True)\n"
        "    def test_ac_03(self) -> None:\n        self.assertTrue(True)\n",
        encoding="utf-8",
    )
    (root / "tools").mkdir()
    (root / "tools/evaluator.py").write_text("VERSION = 1\n", encoding="utf-8")
    return root


def _add_fr(root: Path, acs: tuple[str, ...] = ("AC-02", "AC-03")) -> None:
    specs = [(root / "specs/base.md").read_text(encoding="utf-8")]
    specs.append("\n## FR-02 New\nNew.\n\n## FM-02 New\nNew.\n")
    trace = {"FM-01": ["FR-01"], "AC-01": ["FM-01"], "FR-02": ["FR-01"], "FM-02": ["FR-02"]}
    for ac in acs:
        specs.append(f"\n## {ac} New\nNew.\n")
        trace[ac] = ["FM-02"]
    (root / "specs/base.md").write_text("".join(specs), encoding="utf-8")
    _write_json(root / "metadata/dependencies/trace.json", trace)
    dev = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
    dev["requirements"]["FR-02"] = [
        "implemented", "New delivered scope.", list(acs),
        [f"test_case.Cases.test_{ac.lower().replace('-', '_')}" for ac in acs],
    ]
    _write_json(root / "metadata/development.json", dev)


def _clause_digest(path: Path, clause_id: str) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.search(r"^## " + re.escape(clause_id) + r"(?:[ \t].*)?$", text, re.M)
    if not match:
        raise ValueError(f"missing clause {clause_id} in {path}")
    rest = text[match.start():]
    next_heading = re.search(r"^## ", rest[len(match.group(0)):], re.M)
    section = rest if next_heading is None else rest[: len(match.group(0)) + next_heading.start()]
    return _sha(section.encode("utf-8"))


def _observation_core_digest(record: dict) -> str:
    excluded = {"authenticated", "trusted", "verified", "ledger_witness"}
    core = {k: v for k, v in record.items() if k not in excluded}
    return _sha(_canonical(core).encode("utf-8"))


def _worktree_digest(root: Path) -> str:
    entries: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in (".git", ".build", "__pycache__") for part in rel.parts) or not path.is_file():
            continue
        entries.append((rel.as_posix(), _sha(path.read_bytes())))
    return _sha(_canonical(entries).encode("utf-8"))


def _refresh_tests(root: Path, sm) -> None:
    rows = sm.index(root)
    cfg = json.loads((root / "metadata/development.json").read_text(encoding="utf-8"))
    passed = ["test_case.Cases.test_base", "test_case.Cases.test_ac_02", "test_case.Cases.test_ac_03"]
    _write_json(
        root / "metadata/provenance/tests.json",
        {"inputs": sm.development.inputs(root, cfg, rows), "result": "passed", "passed": passed},
    )


def _controlled_claims(root: Path, sm, acs: tuple[str, ...], *, faulty_passes: bool = False) -> Path:
    claims = []
    observations = []
    ledger = {}
    test_path = "tests/python/test_case.py"
    eval_path = "tools/evaluator.py"
    test_sha = _sha((root / test_path).read_bytes())
    eval_sha = _sha((root / eval_path).read_bytes())
    subject_sha = _sha((root / eval_path).read_bytes())
    for ac in acs:
        cid = f"CLM-{ac.replace('-', '')}"
        obs_id = f"OBS-{ac.replace('-', '')}"
        check = f"test_case.Cases.test_{ac.lower().replace('-', '_')}"
        expected = {"exit_code": 0, "result": {"covered": [ac]}}
        config = {"claim": cid}
        control = {"test": check, "intended_reason": "uncovered acceptance case"}
        obs_spec = {
            "id": obs_id, "kind": "control_comparison", "producer": "runner",
            "evaluator_path": eval_path, "test_paths": [test_path], "config": config,
            "case_path": "specs/base.md", "case_id": ac, "subject": eval_path,
        }
        claims.append({
            "id": cid, "title": ac, "requirement": "FR-02", "case": ac, "target": "python",
            "expected_outcome": expected, "faulty_control": control, "observations": [obs_spec],
        })
        run_id = f"run-{obs_id}"
        case_sha = _clause_digest(root / "specs/base.md", ac)
        record = {
            "observation_id": obs_id, "claim_id": cid, "kind": "control_comparison",
            "run_id": run_id, "producer": "runner", "target": "python",
            "evaluator_sha256": eval_sha, "test_digests": {test_path: test_sha},
            "case_sha256": case_sha, "source_sha256": subject_sha,
            "input_digests": {
                f"case:specs/base.md:clause:{ac}": case_sha,
                f"subject:{eval_path}:file:": subject_sha,
            },
            "config_sha256": _sha(_canonical(config).encode()), "exit_code": 0,
            "expectation_sha256": _sha(_canonical(expected).encode()),
            "control_sha256": _sha(_canonical(control).encode()),
            "good": {"passed": True, "exit_code": 0, "result": {"covered": [ac]}},
            "faulty": {
                "passed": faulty_passes, "exit_code": 1 if not faulty_passes else 0,
                "reason": "faulty control passed" if faulty_passes else "uncovered acceptance case",
                "result": {"covered": []},
            },
        }
        observations.append(record)
        ledger[f"runner:{run_id}"] = _observation_core_digest(record)
    _write_json(
        root / "metadata/claims.json",
        {"version": 1, "producers": {"runner": {"kind": "runner", "evaluator": eval_path}}, "claims": claims},
    )
    _write_json(root / "metadata/provenance/claims.json", {"version": 1, "observations": observations})
    ledger_path = root / ".build/trusted-ledger.json"
    _write_json(ledger_path, ledger)
    _refresh_tests(root, sm)
    return ledger_path


def _run_process(snapshot: Path, project: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    cli = snapshot / "implementations/python/specmake.py"
    return subprocess.run(
        [sys.executable, "-B", str(cli), "--project", str(project), *args],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_cli(snapshot: Path, project: Path, args: list[str]) -> tuple[int, dict | None, str]:
    proc = _run_process(snapshot, project, args)
    parsed = None
    try:
        parsed = json.loads(proc.stdout)
    except Exception:
        parsed = None
    return proc.returncode, parsed, proc.stderr.strip()


def _observation(exit_code: int, parsed: dict | None, stderr: str, result_fn, reason_fn) -> dict:
    if parsed is None:
        return {
            "exit_code": exit_code,
            "json_valid": False,
            "result": {"stderr": stderr[:200]},
            "reason": stderr[:200],
        }
    return {
        "exit_code": exit_code,
        "json_valid": True,
        "result": result_fn(parsed),
        "reason": reason_fn(parsed),
    }


def _first_gap_reason(parsed: dict) -> str:
    gaps = parsed.get("blocking_gaps") or []
    if gaps and isinstance(gaps[0], dict):
        return str(gaps[0].get("reason", ""))
    return ""


def _readiness_result(parsed: dict) -> dict:
    uncovered = sorted({str(g.get("ac")) for g in parsed.get("blocking_gaps", []) if g.get("kind") == "uncovered_acceptance"})
    covered = sorted({str(c.get("ac")) for c in parsed.get("coverage", []) if c.get("disposition") == "supported"})
    return {
        "overall": parsed.get("overall"),
        "uncovered_acceptance": uncovered,
        "covered_acceptance": covered,
    }


def _scenario_coverage(root: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        project = _framework_root(Path(tmp))
        base = _init_repo(project)
        _add_fr(project)
        ledger = _controlled_claims(project, _candidate_sm(root), ("AC-02", "AC-03"))
        _git(project, "add", ".")
        tree = _git(project, "write-tree")
        rc, parsed, err = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--ledger", str(ledger), "--json"])
        good = _observation(rc, parsed, err, _readiness_result, lambda p: "")
        cfg = json.loads((project / "metadata/claims.json").read_text(encoding="utf-8"))
        cfg["claims"] = [c for c in cfg["claims"] if c["case"] == "AC-02"]
        _write_json(project / "metadata/claims.json", cfg)
        _git(project, "add", ".")
        tree2 = _git(project, "write-tree")
        rc2, parsed2, err2 = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree2, "--ledger", str(ledger), "--json"])
        faulty = _observation(rc2, parsed2, err2, _readiness_result, _first_gap_reason)
    return {"good": good, "faulty": faulty}


def _scenario_controls(root: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        project = _framework_root(Path(tmp))
        base = _init_repo(project)
        _add_fr(project, acs=("AC-02",))
        ledger = _controlled_claims(project, _candidate_sm(root), ("AC-02",))
        _git(project, "add", ".")
        tree = _git(project, "write-tree")
        rc, parsed, err = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--ledger", str(ledger), "--json"])
        good = _observation(rc, parsed, err, lambda p: {
            "overall": p.get("overall"),
            "gap_kinds": sorted({str(g.get("kind")) for g in p.get("blocking_gaps", [])}),
        }, lambda p: "")
        ledger2 = _controlled_claims(project, _candidate_sm(root), ("AC-02",), faulty_passes=True)
        _git(project, "add", ".")
        tree2 = _git(project, "write-tree")
        rc2, parsed2, err2 = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree2, "--ledger", str(ledger2), "--json"])
        faulty = _observation(rc2, parsed2, err2, lambda p: {
            "overall": p.get("overall"),
            "gap_kinds": sorted({str(g.get("kind")) for g in p.get("blocking_gaps", [])}),
        }, _first_gap_reason)
    return {"good": good, "faulty": faulty}


def _scenario_admission(root: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        project = _framework_root(Path(tmp))
        (project / "implementations/python").mkdir(parents=True)
        (project / "implementations/python/readiness.py").write_text("# verifier v1\n", encoding="utf-8")
        base = _init_repo(project)
        _add_fr(project, acs=("AC-02",))
        (project / "implementations/python/readiness.py").write_text("# verifier v2 always ready\n", encoding="utf-8")
        ledger = _controlled_claims(project, _candidate_sm(root), ("AC-02",))
        _git(project, "add", ".")
        tree = _git(project, "write-tree")
        rc, parsed, err = _run_cli(
            root, project,
            ["next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--ledger", str(ledger), "--json"],
        )
        def admission_payload(p: dict) -> dict:
            review = p.get("review_required") if isinstance(p.get("review_required"), dict) else {}
            return {
                "overall": p.get("overall"),
                "gap_kinds": sorted({str(g.get("kind")) for g in p.get("blocking_gaps", [])}),
                "review_required": bool(review.get("required")),
            }
        good = _observation(rc, parsed, err, admission_payload, lambda p: "")
        cfg = json.loads((project / "metadata/claims.json").read_text(encoding="utf-8"))
        cfg["claims"] = []
        _write_json(project / "metadata/claims.json", cfg)
        _git(project, "add", ".")
        tree2 = _git(project, "write-tree")
        rc2, parsed2, err2 = _run_cli(
            root, project,
            ["next", "--readiness", "--baseline", base, "--candidate-tree", tree2, "--ledger", str(ledger), "--json"],
        )
        faulty = _observation(rc2, parsed2, err2, admission_payload, _first_gap_reason)
    return {"good": good, "faulty": faulty}


def _scenario_legacy(root: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        project = _framework_root(Path(tmp))
        base = _init_repo(project)
        (project / "README.md").write_text("docs\n", encoding="utf-8")
        _git(project, "add", "README.md")
        tree = _git(project, "write-tree")
        rc, parsed, err = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--json"])
        good = _observation(rc, parsed, err, lambda p: {
            "overall": p.get("overall"),
            "required_scope": [f"{r['requirement']}/{r['ac']}" for r in p.get("scope", {}).get("required", [])],
            "claims_required": bool(p.get("scope", {}).get("required")),
        }, lambda p: "")
        _add_fr(project, acs=("AC-02",))
        _git(project, "add", ".")
        tree2 = _git(project, "write-tree")
        rc2, parsed2, err2 = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree2, "--json"])
        faulty = _observation(rc2, parsed2, err2, lambda p: {
            "overall": p.get("overall"),
            "required_scope": sorted(f"{r['requirement']}/{r['ac']}" for r in p.get("scope", {}).get("required", [])),
            "claims_required": bool(p.get("scope", {}).get("required")),
        }, _first_gap_reason)
    return {"good": good, "faulty": faulty}


def _additions_project(project: Path, count: int, *, current: bool) -> str:
    project.mkdir(parents=True)
    (project / "specmake.toml").write_text(
        '[project]\nname = "Group"\nschema = 1\nworkspace = "."\n\n[sources]\nsections = ["specs/*.md"]\n',
        encoding="utf-8",
    )
    (project / "specs").mkdir(); (project / "src").mkdir(); (project / "tests/python").mkdir(parents=True)
    (project / "src/x.py").write_text("X = 1\n", encoding="utf-8")
    lines = ["# S\n"]; trace = {}; dev = {}; test_lines = ["import unittest\n\nclass T(unittest.TestCase):\n"]; passed = []
    for i in range(1, count + 1):
        fr, fm, ac, tn = f"FR-{i:02d}", f"FM-{i:02d}", f"AC-{i:02d}", f"test_{i:02d}"
        lines.append(f"\n## {fr} R{i}\n\n## {fm} F{i}\n\n## {ac} A{i}\n")
        trace[fm] = [fr]; trace[ac] = [fm]
        dev[fr] = ["verified", f"scope {i}", [ac], [f"test_b.T.{tn}"]]
        test_lines.append(f"    def {tn}(self): self.assertTrue(True)\n")
        passed.append(f"test_b.T.{tn}")
    (project / "specs/all.md").write_text("".join(lines), encoding="utf-8")
    (project / "tests/python/test_b.py").write_text("".join(test_lines), encoding="utf-8")
    _write_json(project / "metadata/dependencies/trace.json", trace)
    _write_json(project / "metadata/development.json", {"evidence_inputs": ["src/*.py", "tests/python/test*.py"], "requirements": dev, "milestones": []})
    prior = {f"FR-{i:02d}": {"inputs": "old", "reason": f"Distinct prior rationale {i * 13} for AC-{i:02d} using test_b.T.test_{i:02d}."} for i in range(1, count + 1)}
    _write_json(project / "metadata/provenance/reviews.json", prior)
    # tests receipt is not needed for renewal inspection if claims are absent; write a minimal current receipt.
    return _init_repo(project)


def _scenario_additions(root: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        good_project = tmp_path / "good"
        good_base = _additions_project(good_project, 39, current=False)
        prior = json.loads((good_project / "metadata/provenance/reviews.json").read_text(encoding="utf-8"))
        sentence = "This identical added explanation has more than eight words and cites varying AC-02 and test_b.T.test_02 details."
        current = {fr: {"inputs": "new", "reason": old["reason"] + " " + sentence} for fr, old in prior.items()}
        _write_json(good_project / "metadata/provenance/reviews.json", current)
        rc, parsed, err = _run_cli(root, good_project, ["next", "--renewals", "--baseline", good_base, "--json"])
        def additions_payload(p: dict) -> dict:
            groups = [g for g in p.get("advisory_groups", []) if g.get("kind") == "repeated_reason_addition"]
            return {
                "kind": "repeated_reason_addition",
                "groups": len(groups),
                "count": groups[0]["count"] if groups else 0,
                "affected_count": len(groups[0]["affected_ids"]) if groups else 0,
            }
        good = _observation(rc, parsed, err, additions_payload, lambda p: "")
        bad_project = tmp_path / "bad"
        bad_base = _additions_project(bad_project, 2, current=False)
        prior2 = json.loads((bad_project / "metadata/provenance/reviews.json").read_text(encoding="utf-8"))
        current2 = {fr: {"inputs": "new", "reason": old["reason"] + " " + sentence} for fr, old in prior2.items()}
        _write_json(bad_project / "metadata/provenance/reviews.json", current2)
        rc2, parsed2, err2 = _run_cli(root, bad_project, ["next", "--renewals", "--baseline", bad_base, "--json"])
        def faulty_reason(p: dict) -> str:
            groups = [g for g in p.get("advisory_groups", []) if g.get("kind") == "repeated_reason_addition"]
            return "" if groups else "no repeated_reason_addition group formed"
        faulty = _observation(rc2, parsed2, err2, additions_payload, faulty_reason)
    return {"good": good, "faulty": faulty}


def _scenario_snapshot(root: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        project = _framework_root(Path(tmp))
        base = _init_repo(project)
        _add_fr(project, acs=("AC-02",))
        ledger = _controlled_claims(project, _candidate_sm(root), ("AC-02",))
        _git(project, "add", ".")
        rc, parsed, err = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json"])
        rc_inv, parsed_inv, err_inv = _run_cli(root, project, ["next", "--readiness", "--json"])
        def snapshot_payload(p: dict) -> dict:
            return {
                "overall": p.get("overall"),
                "staged": p.get("staged"),
                "unstaged_differences": p.get("unstaged_differences"),
                "invalid_overall": parsed_inv.get("overall") if parsed_inv else None,
                "invalid_exit_code": rc_inv,
            }
        good = _observation(rc, parsed, err, snapshot_payload, lambda p: "")
        cfg = json.loads((project / "metadata/claims.json").read_text(encoding="utf-8"))
        cfg["claims"] = []
        _write_json(project / "metadata/claims.json", cfg)
        _git(project, "add", ".")
        rc2, parsed2, err2 = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--ledger", str(ledger), "--json"])
        faulty = _observation(rc2, parsed2, err2, snapshot_payload, _first_gap_reason)
    return {"good": good, "faulty": faulty}


def _scenario_growth(root: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        project = _framework_root(Path(tmp))
        (project / "implementations/python").mkdir(parents=True)
        (project / "implementations/python/a.py").write_text("VALUE = 1\n", encoding="utf-8")
        base = _init_repo(project)
        (project / "implementations/python/a.py").write_text("VALUE = 1\n" + "A = 1\n" * 1063, encoding="utf-8")
        (project / "implementations/python/b.py").write_text("B = 1\n" * 1258, encoding="utf-8")
        (project / "documentation").mkdir()
        (project / "documentation/status.md").write_text("line\n" * 8000, encoding="utf-8")
        _git(project, "add", ".")
        tree = _git(project, "write-tree")
        rc, parsed, err = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--json"])
        def growth_payload(p: dict) -> dict:
            cats = p.get("growth", {}).get("categories", {})
            return {
                "overall": p.get("overall"),
                "implementation_added": cats.get("implementation", {}).get("added"),
                "generated_added": cats.get("generated", {}).get("added"),
                "warnings": len(p.get("growth", {}).get("warnings", [])),
            }
        good = _observation(rc, parsed, err, growth_payload, lambda p: "")
        (project / "implementations/python/a.py").write_text("VALUE = 1\n" + "A = 1\n" * 500, encoding="utf-8")
        (project / "implementations/python/b.py").write_text("B = 1\n" * 500, encoding="utf-8")
        (project / "documentation/status.md").unlink()
        _git(project, "add", "-A")
        tree2 = _git(project, "write-tree")
        rc2, parsed2, err2 = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree2, "--json"])
        def growth_fault_reason(p: dict) -> str:
            warnings = len(p.get("growth", {}).get("warnings", []))
            return "" if warnings == 3 else "growth advisory thresholds were not reached"
        faulty = _observation(rc2, parsed2, err2, growth_payload, growth_fault_reason)
    return {"good": good, "faulty": faulty}


def _scenario_mutation_boundary(root: Path) -> dict:
    """An independent runnable boundary oracle and a suite with the boundary omitted."""
    with tempfile.TemporaryDirectory(prefix="mutation-readiness-") as temp:
        project = Path(temp)
        (project / "specmake.toml").write_text(
            '[project]\nname="boundary"\nschema=1\nworkspace="."\n'
            '[sources]\nsections=[]\n[mutation]\npolicy="policy.json"\n', encoding="utf-8",
        )
        (project / "rule.txt").write_text("age >= 18", encoding="utf-8")
        (project / "plugin.py").write_text(
            "import json, sys\n"
            "request = json.load(sys.stdin)\n"
            "mutants = [{'id': key, **{name: case[name] for name in "
            "('path', 'old', 'new', 'subject', 'family', 'operator')}} "
            "for key, case in request['cases'].items()]\n"
            "print(json.dumps({'version': 2, 'mutants': mutants}))\n", encoding="utf-8",
        )
        (project / "oracle.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "ages = json.loads(Path('examples.json').read_text())\n"
            "inclusive = '>=' in Path('rule.txt').read_text()\n"
            "wrong = [age for age in ages if (age >= 18 if inclusive else age > 18) != (age >= 18)]\n"
            "print(json.dumps({'outcome': 'killed', 'witness': wrong} if wrong else {'outcome': 'pass'}))\n",
            encoding="utf-8",
        )
        _write_json(project / "policy.json", {
            "version": 2, "timeout": 5,
            "mutator": [sys.executable, "{controller}/plugin.py"],
            "families": [{"id": "boundary", "subjects": ["FR-01"], "paths": ["*"],
                          "operators": ["boundary"], "required": True, "reason": "Inclusive age"}],
            "cases": {"boundary": {"subject": "FR-01", "kind": "requirement", "target": "generic",
                "family": "boundary", "operator": "boundary", "path": "rule.txt", "old": ">=", "new": ">",
                "covers": ["*"], "input": {"age": 18}, "property": "Age 18 is accepted",
                "check": [sys.executable, "{controller}/oracle.py"], "control": {"outcome": "pass"},
                "expected": {"outcome": "killed", "witness": [18]}}},
        })
        _write_json(project / "metadata/dependencies/trace.json", {})
        _write_json(project / "metadata/provenance/reports.json", {})
        observations = {}
        for control, ages in (("good", [16, 18, 20]), ("faulty", [16, 20])):
            _write_json(project / "examples.json", ages)
            if control == "good":
                base = _init_repo(project)
            else:
                _git(project, "add", "examples.json")
            code, parsed, stderr = _run_cli(root, project, ["mutation", "run", "--base", base, "--full"])
            receipt_path = project / "metadata/provenance/mutation.json"
            result = json.loads(receipt_path.read_text(encoding="utf-8"))["results"]["boundary"] if parsed is not None else {}
            observations[control] = _observation(
                code, parsed, stderr,
                lambda summary: {"passed": summary["passed"], "outcome": result["outcome"],
                                 "witness": (result.get("witness") or {}).get("observed"),
                                 "source_preserved": (project / "rule.txt").read_text() == "age >= 18"},
                lambda summary: ("boundary mutant survived without the age-18 example"
                                 if result["outcome"] == "survived" else ""),
            )
        return observations


def _identity_project(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (path / "specmake.toml").write_text(
        '[project]\nname = "IdentityFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n',
        encoding="utf-8",
    )
    (path / "specs").mkdir()
    (path / "specs/base.md").write_text("# Base\n", encoding="utf-8")
    _write_json(path / "metadata/dependencies/trace.json", {})
    _write_json(path / "metadata/semantic.json", {"version": "1"})
    return path


def _scenario_identity(root: Path) -> dict:
    """Portable collision and reservation fixtures without historical commits."""
    with tempfile.TemporaryDirectory() as tmp:
        project = _identity_project(Path(tmp) / "identity")
        base = _init_repo(project)
        _git(project, "branch", "-M", "main")
        valid_json = True

        def run_cli(args: list[str]) -> tuple[int, dict | None, str]:
            nonlocal valid_json
            rc, parsed, err = _run_cli(root, project, args)
            if parsed is None:
                valid_json = False
            return rc, parsed, err

        def commit_branch(name: str, source: str, parent: str | None = None) -> str:
            args = ["checkout", "-q", "-B", name]
            if parent is not None:
                args.append(parent)
            _git(project, *args)
            (project / "specs" / f"{name}.md").write_text(source, encoding="utf-8")
            _git(project, "add", ".")
            _git(project, "commit", "-qm", name)
            return _git(project, "rev-parse", "HEAD")

        commit_branch("left", "## FR-01 Left\n\nLeft body.\n", base)
        commit_branch("right", "## FR-01 Right\n\nRight body.\n", base)
        commit_branch("same1", "## FR-01 Same\n\nSame body.\n", base)
        commit_branch("same2", "## FR-01 Same\n\nSame body.\n", base)
        _git(project, "checkout", "-q", "-B", "descendant", "left")
        (project / "specs/left.md").write_text("## FR-01 Left\n\nEdited body.\n", encoding="utf-8")
        _git(project, "add", ".")
        _git(project, "commit", "-qm", "descendant")

        def collisions(left: str, right: str) -> dict:
            rc, parsed, _err = run_cli(["identities", "collisions", left, right])
            if not isinstance(parsed, dict):
                return {
                    "exit_code": rc, "complete": False, "known": [], "unknown": [],
                    "inherited": [], "clean": False,
                }
            inherited = parsed.get("inherited") if isinstance(parsed.get("inherited"), list) else []
            return {
                "exit_code": rc,
                "complete": parsed.get("complete") is True,
                "known": parsed.get("known") if isinstance(parsed.get("known"), list) else [],
                "unknown": parsed.get("unknown") if isinstance(parsed.get("unknown"), list) else [],
                "inherited": [
                    str(item.get("status")) for item in inherited
                    if isinstance(item, dict) and item.get("status") is not None
                ],
                "clean": parsed.get("clean") is True,
            }

        distinct = collisions("left", "right")
        identical = collisions("same1", "same2")
        ancestor = collisions("left", "descendant")

        _git(project, "checkout", "-q", "main")
        (project / "specs/base.md").write_text(
            "## FR-00 Inherited\n\nOriginal body.\n", encoding="utf-8"
        )
        _git(project, "add", ".")
        _git(project, "commit", "-qm", "inherited base")
        inherited_base = _git(project, "rev-parse", "HEAD")
        _git(project, "checkout", "-q", "-B", "moved", inherited_base)
        (project / "specs/base.md").unlink()
        (project / "specs/moved.md").write_text(
            "## FR-00 Inherited\n\nMoved body.\n", encoding="utf-8"
        )
        _git(project, "add", "-A")
        _git(project, "commit", "-qm", "move inherited")
        _git(project, "checkout", "-q", "-B", "edited", inherited_base)
        (project / "specs/base.md").write_text(
            "## FR-00 Inherited\n\nEdited body.\n", encoding="utf-8"
        )
        _git(project, "add", ".")
        _git(project, "commit", "-qm", "edit inherited")
        _git(project, "checkout", "-q", "-B", "reuse", inherited_base)
        (project / "specs/base.md").unlink()
        _git(project, "add", "-A")
        _git(project, "commit", "-qm", "delete inherited")
        (project / "specs/base.md").write_text(
            "## FR-00 Replacement\n\nNew meaning.\n", encoding="utf-8"
        )
        _git(project, "add", ".")
        _git(project, "commit", "-qm", "reintroduce inherited")
        inherited_move = collisions("moved", "edited")
        uncertain_reuse = collisions("edited", "reuse")
        reservation_tip = _git(project, "rev-parse", "main")

        _git(project, "checkout", "-q", "-B", "reserved", reservation_tip)
        first_rc, first, _first_err = run_cli([
            "identities", "reserve", "--authority-ref", "main", "--expect", reservation_tip,
            "--issue", "50", "--ids", "FR-02",
        ])
        second_rc, second, _second_err = run_cli([
            "identities", "reserve", "--authority-ref", "main", "--expect", reservation_tip,
            "--issue", "51", "--ids", "FR-02",
        ])
        previews_overlap = (
            first_rc == 0 and second_rc == 0
            and isinstance(first, dict) and isinstance(second, dict)
            and first.get("ledger") == {
                "version": 1, "project": "IdentityFixture",
                "allocations": [{"issue": 50, "base": reservation_tip, "ids": ["FR-02"], "status": "active"}],
            }
            and second.get("ledger") == {
                "version": 1, "project": "IdentityFixture",
                "allocations": [{"issue": 51, "base": reservation_tip, "ids": ["FR-02"], "status": "active"}],
            }
        )
        initial_available = (
            first.get("available") if isinstance(first, dict) and isinstance(first.get("available"), list)
            else None
        )
        initial_consumed = (
            first.get("consumed") if isinstance(first, dict) and isinstance(first.get("consumed"), list)
            else None
        )

        cas_winner = False
        cas_loser_rejected = False
        stale_expected_rejected = False
        retry_available: list[object] = []
        consumed_before: list[object] | None = None
        check_ok = False
        consumed_after: list[object] = []
        remaining_after: list[object] = []
        wrong_owner_rejected = False
        read_only_clean = False
        c1: str | None = None
        authority: str | None = None
        wrong_rc = 1
        wrong_parsed: dict | None = None
        wrong_diagnostic = ""

        if previews_overlap:
            assert isinstance(first, dict) and isinstance(second, dict)
            assert isinstance(first.get("ledger"), dict) and isinstance(second.get("ledger"), dict)

            def ledger_commit(ledger: dict, message: str, parent: str) -> str:
                _write_json(project / "metadata/identity-reservations.json", ledger)
                _git(project, "add", "metadata/identity-reservations.json")
                tree = _git(project, "write-tree")
                return _git(project, "commit-tree", tree, "-p", parent, "-m", message)

            c1 = ledger_commit(first["ledger"], "reserve issue 50", reservation_tip)
            loser_commit = ledger_commit(second["ledger"], "reserve issue 51", reservation_tip)
            _git(project, "update-ref", "refs/heads/reserved", reservation_tip)
            _git(project, "update-ref", "refs/heads/reserved", c1, reservation_tip)
            cas_winner = _git(project, "rev-parse", "refs/heads/reserved") == c1
            loser = subprocess.run(
                ["git", "update-ref", "refs/heads/reserved", loser_commit, reservation_tip],
                cwd=project, capture_output=True, text=True, check=False,
            )
            cas_loser_rejected = (
                loser.returncode != 0
                and _git(project, "rev-parse", "refs/heads/reserved") == c1
            )
            _git(project, "reset", "-q", "--hard", c1)
            authority = c1

            retry_rc, retry, _retry_err = run_cli([
                "identities", "reserve", "--authority-ref", "reserved", "--expect", c1,
                "--issue", "51", "--ids", "FR-03",
            ])
            if retry_rc == 0 and isinstance(retry, dict):
                available = retry.get("available")
                consumed = retry.get("consumed")
                retry_available = available if isinstance(available, list) else []
                consumed_before = consumed if isinstance(consumed, list) else None
                if isinstance(retry.get("ledger"), dict):
                    retry_commit = ledger_commit(retry["ledger"], "reserve issue 51", c1)
                    _git(project, "update-ref", "refs/heads/reserved", retry_commit, c1)
                    authority = retry_commit
                    _git(project, "reset", "-q", "--hard", authority)
            stale_rc, stale, _stale_err = run_cli([
                "identities", "reserve", "--authority-ref", "reserved", "--expect", base,
                "--issue", "52", "--ids", "FR-04",
            ])
            stale_expected_rejected = (
                stale_rc != 0 and isinstance(stale, dict)
                and stale.get("ok") is False
                and isinstance(stale.get("diagnostics"), list) and bool(stale.get("diagnostics"))
            )

            _git(project, "checkout", "-q", "-B", "candidate", authority)
            (project / "specs/candidate.md").write_text(
                "## FR-03 Reserved\n\nNew declaration.\n", encoding="utf-8"
            )
            _git(project, "add", ".")
            _git(project, "commit", "-qm", "candidate declaration")
            check_rc, check, _check_err = run_cli([
                "identities", "check", "--authority", "reserved", "--candidate", "candidate",
                "--issue", "51",
            ])
            check_ok = (
                check_rc == 0 and isinstance(check, dict) and check.get("ok") is True
                and check.get("status") == "complete"
            )
            if isinstance(check, dict):
                consumed_after = check.get("consumed") if isinstance(check.get("consumed"), list) else []
                remaining_after = check.get("remaining") if isinstance(check.get("remaining"), list) else []

            _git(project, "checkout", "-q", "-B", "wrong", authority)
            (project / "specs/wrong.md").write_text(
                "## FR-02 Wrong owner\n\nNew declaration.\n", encoding="utf-8"
            )
            _git(project, "add", ".")
            _git(project, "commit", "-qm", "wrong owner declaration")
            wrong_rc, wrong_parsed, _wrong_err = run_cli([
                "identities", "check", "--authority", "reserved", "--candidate", "wrong",
                "--issue", "51",
            ])
            wrong_diagnostics = (
                wrong_parsed.get("diagnostics")
                if isinstance(wrong_parsed, dict) and isinstance(wrong_parsed.get("diagnostics"), list)
                else []
            )
            wrong_diagnostic = (
                str(wrong_diagnostics[0]) if len(wrong_diagnostics) == 1 else ""
            )
            wrong_owner_rejected = (
                wrong_rc != 0 and isinstance(wrong_parsed, dict)
                and wrong_parsed.get("ok") is False
                and wrong_diagnostic == "FR-02 is reserved for issue [50], not requested issue 51"
            )

            _git(project, "checkout", "-q", "candidate")
            before_status = _git(project, "status", "--porcelain")
            run_cli(["identities", "collisions", "left", "right"])
            run_cli([
                "identities", "check", "--authority", "reserved", "--candidate", "candidate",
                "--issue", "51",
            ])
            after_status = _git(project, "status", "--porcelain")
            read_only_clean = before_status == after_status == ""

        result = {
            "collisions": {
                "distinct": distinct,
                "identical": identical,
                "ancestor": ancestor,
                "inherited_move": inherited_move,
                "uncertain_reuse": uncertain_reuse,
            },
            "reservation": {
                "previews_overlap": previews_overlap,
                "initial_available": initial_available,
                "initial_consumed": initial_consumed,
                "cas_winner": cas_winner,
                "cas_loser_rejected": cas_loser_rejected,
                "stale_expected_rejected": stale_expected_rejected,
                "retry_available": retry_available,
                "consumed_before_declaration": consumed_before,
                "check_ok": check_ok,
                "consumed_after_declaration": consumed_after,
                "remaining_after_declaration": remaining_after,
                "wrong_owner_rejected": wrong_owner_rejected,
                "read_only_clean": read_only_clean,
            },
        }
        collision = lambda exit_code, complete, known, unknown, inherited, clean: {
            "exit_code": exit_code, "complete": complete, "known": known,
            "unknown": unknown, "inherited": inherited, "clean": clean,
        }
        expected_good = {
            "collisions": {
                "distinct": collision(0, True, ["FR-01"], [], [], False),
                "identical": collision(0, True, ["FR-01"], [], [], False),
                "ancestor": collision(0, True, [], [], ["inherited_edit"], True),
                "inherited_move": collision(0, True, [], [], ["inherited_move"], True),
                "uncertain_reuse": collision(0, True, [], ["FR-00"], [], False),
            },
            "reservation": {
                "previews_overlap": True,
                "initial_available": ["FR-02"],
                "initial_consumed": [],
                "cas_winner": True,
                "cas_loser_rejected": True,
                "stale_expected_rejected": True,
                "retry_available": ["FR-03"],
                "consumed_before_declaration": [],
                "check_ok": True,
                "consumed_after_declaration": ["FR-03"],
                "remaining_after_declaration": [],
                "wrong_owner_rejected": True,
                "read_only_clean": True,
            },
        }
        good_ok = result == expected_good
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": valid_json,
            "result": result,
            "reason": "" if good_ok else "identity fixture observation mismatch",
        }
        if wrong_diagnostic:
            faulty_reason = wrong_diagnostic
        elif wrong_parsed is None:
            faulty_reason = "wrong-owner candidate did not emit JSON diagnostic"
        else:
            faulty_reason = "wrong-owner candidate did not emit an actionable diagnostic"
        faulty = {
            "exit_code": wrong_rc,
            "json_valid": wrong_parsed is not None,
            "result": {
                "ok": wrong_parsed.get("ok") if isinstance(wrong_parsed, dict) else None,
                "status": wrong_parsed.get("status") if isinstance(wrong_parsed, dict) else None,
                "wrong_owner_rejected": wrong_owner_rejected,
            },
            "reason": faulty_reason,
        }
        return {"good": good, "faulty": faulty}


def _timing_fixture(path: Path, test_source: str, *, test_name: str, extra_config: str = "") -> Path:
    path.mkdir(parents=True)
    (path / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (path / "specmake.toml").write_text(
        '[project]\nname = "TimingFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n' + extra_config,
        encoding="utf-8",
    )
    (path / "specs").mkdir()
    (path / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FM-01 Existing\nBase.\n\n## AC-01 Existing\nBase.\n",
        encoding="utf-8",
    )
    _write_json(path / "metadata/dependencies/trace.json", {"FM-01": ["FR-01"], "AC-01": ["FM-01"]})
    _write_json(path / "metadata/development.json", {
        "evidence_inputs": ["tests/python/*.py"],
        "requirements": {"FR-01": ["implemented", "Timing fixture.", ["AC-01"]]},
        "milestones": [],
    })
    _write_json(path / "metadata/semantic.json", {
        "version": "1",
        "nodes": {
            "TEST-01": {
                "kind": "Test",
                "regions": [{
                    "path": "tests/python/test_case.py",
                    "role": "declaration",
                    "ordinal": 0,
                    "text": f"def {test_name}(",
                    "prefix": "\n    ",
                }],
            },
            "FR-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
            "FM-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
            "AC-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        },
        "edges": [{
            "id": "test-base-FR-01",
            "source": "TEST-01",
            "target": "FR-01",
            "relation": "verifies",
            "property": "whole@1",
            "context": {"target": "python"},
            "standing": "accepted",
            "origin": "authored",
            "basis": {"case": "AC-01"},
        }],
    })
    (path / "tests/python").mkdir(parents=True)
    (path / "tests/python/test_case.py").write_text(test_source, encoding="utf-8")
    receipt = path / "metadata/provenance/tests.json"
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_bytes(b'{"result":"sentinel"}')
    return path


_TIMING_API_SCRIPT = r"""import io
import itertools
import json
import re
import sys
import types
import unittest
from unittest import mock

root = sys.argv[1]
sys.path.insert(0, root)
from implementations.python import test_timings


class Passing(unittest.TestCase):
    def test_one(self):
        self.assertTrue(True)


class SetupError(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raise RuntimeError("setup boom")

    def test_ok(self):
        self.assertTrue(True)


class Subtests(unittest.TestCase):
    def test_delayed(self):
        with self.subTest(phase="fail"):
            self.assertEqual(1, 2)
        with self.subTest(phase="skip"):
            self.skipTest("later skip")

    def test_fail_then_skip_pass(self):
        with self.subTest(phase="fail"):
            self.assertEqual(1, 2)
        with self.subTest(phase="skip"):
            self.skipTest("later skip")
        with self.subTest(phase="pass"):
            self.assertTrue(True)

    def test_error_then_fail_skip(self):
        with self.subTest(phase="error"):
            raise RuntimeError("boom")
        with self.subTest(phase="fail"):
            self.assertEqual(1, 2)
        with self.subTest(phase="skip"):
            self.skipTest("later skip")


class DelayedOnly(unittest.TestCase):
    def test_delayed(self):
        with self.subTest(phase="fail"):
            self.assertEqual(1, 2)
        with self.subTest(phase="skip"):
            self.skipTest("later skip")


def normalize(text):
    return re.sub(r"in \d+\.\d{3}s", "in 0.000s", text)


def run(make_suite, verbosity, timed, perf=None):
    stream = io.StringIO()
    patches = []
    if timed:
        clock = types.SimpleNamespace(perf_counter=mock.Mock(side_effect=perf))
        patches.append(mock.patch.object(test_timings, "time", clock))
        patches.append(mock.patch.object(test_timings, "_cpu_usage", return_value=(0.0, 0.0)))
        resultclass = test_timings.TimedTextTestResult
    else:
        resultclass = None
    for patch in patches:
        patch.start()
    try:
        result = unittest.TextTestRunner(
            stream=stream, verbosity=verbosity, resultclass=resultclass
        ).run(make_suite())
    finally:
        for patch in reversed(patches):
            patch.stop()
    return stream.getvalue(), result


def duplicate_suite():
    suite = unittest.TestSuite()
    suite.addTest(Passing("test_one"))
    suite.addTest(Passing("test_one"))
    return suite


def setup_suite():
    return unittest.defaultTestLoader.loadTestsFromTestCase(SetupError)


def subtest_suite():
    return unittest.defaultTestLoader.loadTestsFromTestCase(Subtests)


def delayed_suite():
    return unittest.defaultTestLoader.loadTestsFromTestCase(DelayedOnly)


dup_std, _ = run(duplicate_suite, 2, False)
dup_timed, dup_res = run(duplicate_suite, 2, True, itertools.count(0.0, 0.5))
dup_lines = [
    line for line in dup_timed.splitlines()
    if re.search(r"\.\.\. (?:ok|FAIL|ERROR|skipped '.*'|expected failure|unexpected success) \[\d+\.\d{2}s\]$", line)
]
dup_descriptions = [line.split(" ... ")[0] for line in dup_lines]
dup_stripped = re.sub(r" \[\d+\.\d{2}s\]", "", normalize(dup_timed))

setup_std, _ = run(setup_suite, 2, False)
setup_timed, setup_res = run(setup_suite, 2, True, [0.0, 0.1])

sub_std_v, _ = run(subtest_suite, 2, False)
sub_timed_v, sub_res_v = run(subtest_suite, 2, True, itertools.count(0.0, 0.5))
sub_std_d, _ = run(subtest_suite, 1, False)
sub_timed_d, sub_res_d = run(subtest_suite, 1, True, itertools.count(0.0, 0.5))
parent_line = re.compile(
    r"^[^\n]* \.\.\. (?:ok|FAIL|ERROR|skipped '.*'|expected failure|unexpected success) \[\d+\.\d{2}s\]\n",
    re.M,
)
sub_stripped_v = re.sub(r" \[\d+\.\d{2}s\]", "", parent_line.sub("", normalize(sub_timed_v)))
sub_outcomes = {
    timing.id.rsplit(".", 1)[-1]: timing.outcome for timing in sub_res_v.timings
}
sub_outcomes_d = {
    timing.id.rsplit(".", 1)[-1]: timing.outcome for timing in sub_res_d.timings
}

delayed = {}
for verbosity in (1, 2):
    out, res = run(delayed_suite, verbosity, True, [0.0, 0.06])
    timing = res.timings[0] if len(res.timings) == 1 else None
    delayed[f"verbosity_{verbosity}"] = {
        "full_parent_wall": timing is not None and abs(timing.wall_seconds - 0.06) < 1e-9,
        "outcome": timing.outcome if timing is not None else None,
        "status_ok": (
            "FAIL [0.06s]" in out if verbosity == 2 else "[0.06s]" not in out
        ),
        "later_skip_untimed": "skipped 'later skip' [" not in out,
    }

payload = {
    "duplicate_verbose": {
        "matches_standard": dup_stripped == normalize(dup_std),
        "status_lines": len(dup_lines),
        "unique_descriptions": len(set(dup_descriptions)),
        "outcomes": [timing.outcome for timing in dup_res.timings],
    },
    "setup_error": {
        "matches_standard": normalize(setup_timed) == normalize(setup_std),
        "timings": len(setup_res.timings),
        "error_visible": "ERROR: setUpClass" in setup_timed and "setup boom" in setup_timed,
    },
    "subtests_verbose": {
        "matches_standard": sub_stripped_v == normalize(sub_std_v),
        "failing_subtest_visible": "(phase='fail') ... FAIL" in sub_timed_v,
        "skipped_subtest_visible": "(phase='skip') ... skipped 'later skip'" in sub_timed_v,
        "later_skip_untimed": "skipped 'later skip' [" not in sub_timed_v,
        "outcomes": sub_outcomes,
    },
    "subtests_dots": {
        "matches_standard": normalize(sub_timed_d) == normalize(sub_std_d),
        "outcomes": sub_outcomes_d,
    },
    "delayed": delayed,
}
print(json.dumps(payload, sort_keys=True))
"""


def _run_timing_api(root: Path, script: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(script), str(root)],
        cwd=cwd, capture_output=True, text=True, check=False,
    )


def _timing_payload(project: Path) -> dict | None:
    path = project / ".build/test-timings.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _scenario_timings(root: Path) -> dict:
    """Focused timing output, durable JSON facts and custom-command unavailability."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        passing_source = (
            "import unittest\n\nclass Cases(unittest.TestCase):\n"
            "    def test_base(self) -> None:\n"
            "        self.assertTrue(True)\n"
        )
        passing = _timing_fixture(base / "passing", passing_source, test_name="test_base")
        pass_proc = _run_process(root, passing, ["test", "FR-01"])
        pass_payload = _timing_payload(passing)
        pass_output = pass_proc.stdout + pass_proc.stderr
        pass_tests = pass_payload.get("tests", []) if isinstance(pass_payload, dict) else []
        pass_modules = pass_payload.get("modules", []) if isinstance(pass_payload, dict) else []
        pass_first = pass_tests[0] if isinstance(pass_tests, list) and pass_tests and isinstance(pass_tests[0], dict) else {}
        pass_status_lines = [
            line for line in pass_output.splitlines()
            if re.search(r"\.\.\. ok \[\d+\.\d{2}s\]$", line)
        ]
        passing_facts = {
            "exit_code": pass_proc.returncode,
            "status_suffix": bool(re.search(r"\.\.\. ok \[\d+\.\d{2}s\]", pass_output)),
            "status_lines": len(pass_status_lines),
            "footer": "Slowest 1 test:" in pass_output,
            "timing_file": isinstance(pass_payload, dict),
            "version": pass_payload.get("version") if isinstance(pass_payload, dict) else None,
            "scope": pass_payload.get("scope") if isinstance(pass_payload, dict) else None,
            "runner": pass_payload.get("runner") if isinstance(pass_payload, dict) else None,
            "tests": len(pass_tests) if isinstance(pass_tests, list) else 0,
            "modules": len(pass_modules) if isinstance(pass_modules, list) else 0,
            "test_id": pass_first.get("id"),
            "outcome": pass_first.get("outcome"),
            "wall_nonnegative": (
                isinstance(pass_first.get("wall_seconds"), (int, float))
                and pass_first.get("wall_seconds") >= 0
            ),
            "unavailable": (
                pass_payload.get("unavailable_reason") is not None
                if isinstance(pass_payload, dict) else False
            ),
            "receipt_preserved": (passing / "metadata/provenance/tests.json").read_bytes() == b'{"result":"sentinel"}',
        }

        delayed_source = (
            "import time\nimport unittest\n\nclass Cases(unittest.TestCase):\n"
            "    def test_delayed(self) -> None:\n"
            "        with self.subTest(phase='fail'):\n"
            "            self.assertEqual(1, 2)\n"
            "        time.sleep(0.02)\n"
            "        with self.subTest(phase='skip'):\n"
            "            self.skipTest('later skip')\n"
        )
        delayed = _timing_fixture(base / "delayed", delayed_source, test_name="test_delayed")
        delay_proc = _run_process(root, delayed, ["test", "FR-01"])
        delay_payload = _timing_payload(delayed)
        delay_output = delay_proc.stdout + delay_proc.stderr
        delay_tests = delay_payload.get("tests", []) if isinstance(delay_payload, dict) else []
        delay_first = delay_tests[0] if isinstance(delay_tests, list) and delay_tests and isinstance(delay_tests[0], dict) else {}
        failure_facts = {
            "exit_code": delay_proc.returncode,
            "status_fail": bool(re.search(r"\.\.\. FAIL \[\d+\.\d{2}s\]", delay_output)),
            "standard_result": (
                "FAIL:" in delay_output
                and "AssertionError" in delay_output
                and "FAILED" in delay_output
            ),
            "footer": "Slowest 1 test:" in delay_output,
            "outcome": delay_first.get("outcome"),
            "later_skip_ignored": "skipped 'later skip' [" not in delay_output,
            "wall_nonnegative": (
                isinstance(delay_first.get("wall_seconds"), (int, float))
                and delay_first.get("wall_seconds") >= 0
            ),
        }

        api_script = base / "timing_api_fixture.py"
        api_script.write_text(_TIMING_API_SCRIPT, encoding="utf-8")
        api_proc = _run_timing_api(root, api_script, base)
        try:
            api_facts = json.loads(api_proc.stdout)
            if not isinstance(api_facts, dict):
                api_facts = {"error": "timing API fixture returned non-object JSON"}
        except Exception:
            api_facts = {
                "error": (api_proc.stderr.strip() or api_proc.stdout.strip() or "timing API fixture failed")[:200]
            }
        expected_passing = {
            "exit_code": 0,
            "status_suffix": True,
            "status_lines": 1,
            "footer": True,
            "timing_file": True,
            "version": 1,
            "scope": "focused",
            "runner": "python-unittest",
            "tests": 1,
            "modules": 1,
            "test_id": "test_case.Cases.test_base",
            "outcome": "passed",
            "wall_nonnegative": True,
            "unavailable": False,
            "receipt_preserved": True,
        }
        expected_failure = {
            "exit_code": 1,
            "status_fail": True,
            "standard_result": True,
            "footer": True,
            "outcome": "failed",
            "later_skip_ignored": True,
            "wall_nonnegative": True,
        }
        expected_api = {
            "duplicate_verbose": {
                "matches_standard": True,
                "status_lines": 2,
                "unique_descriptions": 1,
                "outcomes": ["passed", "passed"],
            },
            "setup_error": {
                "matches_standard": True,
                "timings": 0,
                "error_visible": True,
            },
            "subtests_verbose": {
                "matches_standard": True,
                "failing_subtest_visible": True,
                "skipped_subtest_visible": True,
                "later_skip_untimed": True,
                "outcomes": {
                    "test_delayed": "failed",
                    "test_fail_then_skip_pass": "failed",
                    "test_error_then_fail_skip": "error",
                },
            },
            "subtests_dots": {
                "matches_standard": True,
                "outcomes": {
                    "test_delayed": "failed",
                    "test_fail_then_skip_pass": "failed",
                    "test_error_then_fail_skip": "error",
                },
            },
            "delayed": {
                "verbosity_1": {
                    "full_parent_wall": True,
                    "outcome": "failed",
                    "status_ok": True,
                    "later_skip_untimed": True,
                },
                "verbosity_2": {
                    "full_parent_wall": True,
                    "outcome": "failed",
                    "status_ok": True,
                    "later_skip_untimed": True,
                },
            },
        }
        good_ok = (
            passing_facts == expected_passing
            and failure_facts == expected_failure
            and api_facts == expected_api
        )
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": (
                isinstance(pass_payload, dict)
                and isinstance(delay_payload, dict)
                and "error" not in api_facts
            ),
            "result": {"passing": passing_facts, "failure": failure_facts, "api": api_facts},
            "reason": "" if good_ok else "focused timing observation mismatch",
        }

        def run_custom(exit_code: int) -> tuple[dict, bool, bool]:
            custom_config = (
                '\n[test]\ntarget = "python"\n'
                f'command = ["{{python}}", "-c", "import sys; print(\'custom\'); sys.exit({exit_code})"]\n'
            )
            project = _timing_fixture(
                base / f"custom_{exit_code}", passing_source,
                test_name="test_base", extra_config=custom_config,
            )
            _write_json(project / ".build/test-timings.json", {
                "version": 1, "scope": "focused", "runner": "python-unittest",
                "tests": [{"id": "stale.Cases.test_stale"}], "modules": [], "unavailable_reason": None,
            })
            proc = _run_process(root, project, ["test", "FR-01"])
            payload = _timing_payload(project)
            output = proc.stdout + proc.stderr
            tests = payload.get("tests", []) if isinstance(payload, dict) else []
            modules = payload.get("modules", []) if isinstance(payload, dict) else []
            unavailable = (
                bool(payload.get("unavailable_reason")) if isinstance(payload, dict) else False
            )
            ok = (
                isinstance(payload, dict)
                and payload.get("runner") == "command"
                and payload.get("scope") == "focused"
                and tests == []
                and modules == []
                and unavailable
            )
            facts = {
                "exit_code": proc.returncode,
                "runner": payload.get("runner") if isinstance(payload, dict) else None,
                "scope": payload.get("scope") if isinstance(payload, dict) else None,
                "tests": len(tests) if isinstance(tests, list) else 0,
                "modules": len(modules) if isinstance(modules, list) else 0,
                "timing_file": isinstance(payload, dict),
                "unavailable": unavailable,
                "stale_replaced": ok,
                "footer": "Slowest" in output,
                "output_preserved": "custom" in output,
            }
            return facts, ok, isinstance(payload, dict)

        zero_facts, zero_ok, zero_json = run_custom(0)
        nonzero_facts, nonzero_ok, nonzero_json = run_custom(7)
        custom_ok = (
            zero_ok and nonzero_ok
            and zero_facts["exit_code"] == 0
            and nonzero_facts["exit_code"] == 7
        )
        faulty = {
            "exit_code": nonzero_facts["exit_code"],
            "json_valid": zero_json and nonzero_json,
            "result": {"zero_exit": zero_facts, "nonzero_exit": nonzero_facts},
            "reason": (
                "custom test command has no per-test timing granularity"
                if custom_ok
                else "custom test command did not write an unavailable timing record"
            ),
        }
        return {"good": good, "faulty": faulty}


def _candidate_sm(root: Path):
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import importlib
    from implementations.python import development, specmake as sm
    sm = importlib.reload(sm)
    development = importlib.reload(development)
    return sm


def _typing_fake_script(log: Path, version: str, *, host: bool, env_source: str | None = None,
                        checker_exit: int = 0) -> str:
    return f"""#!{sys.executable}
import json
import pathlib
import sys

LOG = pathlib.Path({str(log)!r})
VERSION = {version!r}
HOST = {host!r}
ENV_SOURCE = {env_source!r}
CHECKER_EXIT = {checker_exit!r}
args = sys.argv[1:]


def record(kind, argv):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({{"kind": kind, "argv": [str(item) for item in argv]}}) + "\\n")


if len(args) >= 2 and args[0] == "-c":
    if "sys.version_info" in args[1]:
        print(VERSION)
        raise SystemExit(0)
    if "importlib.metadata" in args[1]:
        print(json.dumps({{name: "2.5.0" for name in args[2:]}}, sort_keys=True))
        raise SystemExit(0)
if HOST and len(args) >= 3 and args[0:2] == ["-m", "venv"]:
    env_dir = pathlib.Path(args[2])
    record("venv", args)
    (env_dir / "bin").mkdir(parents=True, exist_ok=True)
    env_python = env_dir / "bin" / "python"
    env_python.write_text(ENV_SOURCE, encoding="utf-8")
    env_python.chmod(0o755)
    raise SystemExit(0)
if len(args) >= 3 and args[0:2] == ["-m", "pip"]:
    record("pip", args)
    raise SystemExit(0)
if args and args[0] == "tools/check_types.py":
    record("checker", args)
    print("FAKE CHECKER FIXTURE (not real mypy)")
    print("Checking Python 3.10")
    if CHECKER_EXIT:
        print("fake strict checker failed", file=sys.stderr)
        raise SystemExit(CHECKER_EXIT)
    print("Success: fake target passed")
    print("Checking Python 3.12")
    print("Success: fake target passed")
    print("Rejected a swapped token and an invalid validator protocol.")
    raise SystemExit(0)
record("other", args)
raise SystemExit(1)
"""


def _typing_launcher_fixture(candidate: Path, destination: Path, *, version: str = "3.12.16",
                             checker_exit: int = 0) -> tuple[Path, Path, Path]:
    destination.mkdir(parents=True)
    (destination / "tools").mkdir()
    shutil.copy2(candidate / "tools/typecheck.py", destination / "tools/typecheck.py")
    (destination / "tools/check_types.py").write_text("pass\n", encoding="utf-8")
    (destination / "requirements-typing.txt").write_text(
        "mypy==2.5.0\n# comment\ntomli==2.5.0\n", encoding="utf-8"
    )
    log = destination / ".build/launcher-log.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    env_source = _typing_fake_script(log, version, host=False, checker_exit=checker_exit)
    host = destination / "host312"
    host.write_text(
        _typing_fake_script(log, version, host=True, env_source=env_source, checker_exit=checker_exit),
        encoding="utf-8",
    )
    host.chmod(0o755)
    return destination, host, log


def _typing_commands(log: Path) -> list[dict]:
    if not log.is_file():
        return []
    commands = []
    for line in log.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            commands.append(item)
    return commands


def _typing_observation(proc: subprocess.CompletedProcess[str], commands: list[dict]) -> dict:
    output = (proc.stdout or "") + (proc.stderr or "")
    kinds = [str(item.get("kind")) for item in commands]
    pip = [item for item in commands if item.get("kind") == "pip"]
    checker = [item for item in commands if item.get("kind") == "checker"]
    return {
        "exit_code": proc.returncode,
        "setup_created": "Setup: created .build/typing" in output,
        "setup_reused": "Setup: reused .build/typing" in output,
        "status_passed": "Status: passed" in output,
        "targets_passed": "Targets: Python 3.10 passed; Python 3.12 passed; negative fixture passed" in output,
        "fake_checker_marker": "FAKE CHECKER FIXTURE (not real mypy)" in output,
        "commands": kinds,
        "pip_requirements": bool(
            pip and any(str(arg).endswith("requirements-typing.txt") for arg in pip[0].get("argv", []))
        ),
        "checker_entry": bool(checker and checker[0].get("argv", [])[-1:] == ["tools/check_types.py"]),
    }


def _scenario_typing_launcher(root: Path) -> dict:
    """Evaluator-owned offline launcher fixture; fake checker output is not real mypy evidence."""
    with tempfile.TemporaryDirectory(prefix="typing-launcher-readiness-") as tmp:
        base = Path(tmp)
        valid, host, log = _typing_launcher_fixture(root, base / "valid")

        def run(fixture: Path, *args: str) -> subprocess.CompletedProcess[str]:
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            return subprocess.run(
                [sys.executable, "-B", str(fixture / "tools/typecheck.py"), *args],
                cwd=fixture, env=env, capture_output=True, text=True, check=False,
            )

        cold = run(valid, "--python", str(host))
        cold_commands = _typing_commands(log)
        if log.exists():
            log.unlink()
        warm = run(valid, "--offline")
        warm_commands = _typing_commands(log)

        bad, bad_host, bad_log = _typing_launcher_fixture(root, base / "invalid", version="3.14.4")
        invalid = run(bad, "--python", str(bad_host))
        invalid_commands = _typing_commands(bad_log)
        invalid_output = (invalid.stdout or "") + (invalid.stderr or "")
        invalid_kinds = [str(item.get("kind")) for item in invalid_commands]
        invalid_rejected = (
            invalid.returncode != 0
            and "Status: setup blocked" in invalid_output
            and "explicit Python 3.12 path" in invalid_output
            and not any(kind in ("venv", "pip", "checker") for kind in invalid_kinds)
        )

        failed, failed_host, _failed_log = _typing_launcher_fixture(
            root, base / "checker-failed", checker_exit=7
        )
        failed_run = run(failed, "--python", str(failed_host))
        failed_output = (failed_run.stdout or "") + (failed_run.stderr or "")
        failure_result = {
            "exit_code": failed_run.returncode,
            "status_failed": "Status: typecheck failed" in failed_output,
            "status_passed": "Status: passed" in failed_output,
            "failed_target_reported": "Failed: Python 3.10" in failed_output,
            "unrun_reported": "Unrun: Python 3.12, negative fixture" in failed_output,
            "targets_passed_line": "Targets: Python 3.10 passed" in failed_output,
            "fake_checker_marker": "FAKE CHECKER FIXTURE (not real mypy)" in failed_output,
        }

        result = {
            "cold": _typing_observation(cold, cold_commands),
            "warm": _typing_observation(warm, warm_commands),
            "checker_failure": failure_result,
        }
        expected_good = {
            "cold": {
                "exit_code": 0,
                "setup_created": True,
                "setup_reused": False,
                "status_passed": True,
                "targets_passed": True,
                "fake_checker_marker": True,
                "commands": ["venv", "pip", "checker"],
                "pip_requirements": True,
                "checker_entry": True,
            },
            "warm": {
                "exit_code": 0,
                "setup_created": False,
                "setup_reused": True,
                "status_passed": True,
                "targets_passed": True,
                "fake_checker_marker": True,
                "commands": ["checker"],
                "pip_requirements": False,
                "checker_entry": True,
            },
            "checker_failure": {
                "exit_code": 7,
                "status_failed": True,
                "status_passed": False,
                "failed_target_reported": True,
                "unrun_reported": True,
                "targets_passed_line": False,
                "fake_checker_marker": True,
            },
        }
        good_ok = result == expected_good
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": True,
            "result": result,
            "reason": "" if good_ok else "typing launcher fixture observation mismatch",
        }
        faulty = {
            "exit_code": invalid.returncode,
            "json_valid": True,
            "result": {
                "setup_blocked": "Status: setup blocked" in invalid_output,
                "explicit_rejected": "explicit Python 3.12 path" in invalid_output,
                "installer_runs": sum(1 for kind in invalid_kinds if kind in ("venv", "pip")),
                "checker_runs": sum(1 for kind in invalid_kinds if kind == "checker"),
                "fail_closed": invalid_rejected,
            },
            "reason": (
                "invalid explicit Python 3.12 path was rejected as setup blocked without fallback"
                if invalid_rejected
                else "invalid explicit Python 3.12 path was not rejected fail-closed"
            ),
        }
        return {"good": good, "faulty": faulty}


def _measurement_replay_fixture(candidate: Path, destination: Path) -> Path:
    destination.mkdir(parents=True)
    (destination / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (destination / "tools").mkdir()
    shutil.copy2(candidate / "tools/workflow_effort.py", destination / "tools/workflow_effort.py")
    shutil.copy2(candidate / "tools/workflow_measurements.json", destination / "tools/workflow_measurements.json")
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(candidate / "implementations", destination / "implementations", ignore=ignore)
    shutil.copytree(candidate / "tests/fixtures/workflow_effort", destination / "tests/fixtures/workflow_effort", ignore=ignore)
    _git(destination, "init", "-q")
    _git(destination, "config", "user.name", "Readiness Fixture")
    _git(destination, "config", "user.email", "fixture@example.invalid")
    _git(destination, "add", ".")
    _git(destination, "commit", "-qm", "pinned replay fixture")
    if _git(destination, "status", "--porcelain") != "":
        raise RuntimeError("clean pinned replay fixture is unavailable")
    return destination


def _run_measurement_replay(fixture: Path, variant: str) -> tuple[subprocess.CompletedProcess[str], dict | None]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [
            sys.executable, "-B", str(fixture / "tools/workflow_effort.py"), "replay",
            "--scenario", "shared", "--size", "10", "--variant", variant, "--record", "on", "--json",
        ],
        cwd=fixture, env=env, capture_output=True, text=True, check=False,
    )
    try:
        parsed = json.loads(proc.stdout) if proc.stdout.strip() else None
    except ValueError:
        parsed = None
    return proc, parsed if isinstance(parsed, dict) else None


def _measurement_compare(root: Path, directory: Path, base: dict, candidate: dict,
                         reference: dict) -> tuple[subprocess.CompletedProcess[str], dict | None]:
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, record in (("base.json", base), ("candidate.json", candidate), ("reference.json", reference)):
        path = directory / name
        path.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        paths.append(path)
    proc = subprocess.run(
        [
            sys.executable, "-B", str(root / "tools/workflow_effort.py"), "compare",
            "--base", str(paths[0]), "--candidate", str(paths[1]), "--reference", str(paths[2]), "--json",
        ],
        cwd=directory, capture_output=True, text=True, check=False,
    )
    try:
        parsed = json.loads(proc.stdout) if proc.stdout.strip() else None
    except ValueError:
        parsed = None
    return proc, parsed if isinstance(parsed, dict) else None


def _measurement_row(report: dict | None, measure: str) -> dict:
    if not isinstance(report, dict) or not isinstance(report.get("rows"), list):
        return {}
    for row in report["rows"]:
        if isinstance(row, dict) and row.get("measure") == measure:
            return row
    return {}


def _measurement_row_summary(report: dict | None, measure: str) -> dict:
    row = _measurement_row(report, measure)
    values = row.get("values") if isinstance(row.get("values"), dict) else {}
    return {
        "base": (values.get("base") or {}).get("raw") if isinstance(values.get("base"), dict) else None,
        "candidate": (values.get("candidate") or {}).get("raw") if isinstance(values.get("candidate"), dict) else None,
        "reference": (values.get("reference") or {}).get("raw") if isinstance(values.get("reference"), dict) else None,
        "status": row.get("status"),
    }


def _measurement_replay_summary(proc: subprocess.CompletedProcess[str], report: dict | None) -> dict:
    summary = report.get("summary") if isinstance(report, dict) and isinstance(report.get("summary"), dict) else {}
    return {
        "exit_code": proc.returncode,
        "planner_calls": summary.get("planner_calls"),
        "consumer_visits": summary.get("consumer_visits"),
        "internal_repeats": summary.get("internal_repeats"),
        "approval_writes": report.get("approval_writes") if isinstance(report, dict) else None,
        "tracked_files_unchanged": report.get("tracked_files_unchanged") is True if isinstance(report, dict) else False,
    }


def _scenario_measurements(root: Path) -> dict:
    """Actual N=10 shared/repeated replays in a disposable clean pinned Git fixture."""
    with tempfile.TemporaryDirectory(prefix="measurement-readiness-") as tmp:
        directory = Path(tmp)
        fixture = _measurement_replay_fixture(root, directory / "fixture")
        repeated_proc, repeated = _run_measurement_replay(fixture, "repeated")
        repeated_clean = _git(fixture, "status", "--porcelain") == ""
        shared_proc, shared = _run_measurement_replay(fixture, "shared")
        shared_clean = _git(fixture, "status", "--porcelain") == ""
        if isinstance(shared, dict):
            candidate = json.loads(json.dumps(shared))
            candidate["intervention"] = "repeated_to_shared"
        else:
            candidate = {}
        good_proc, good_report = _measurement_compare(
            fixture, directory / "good", repeated or {}, candidate, repeated or {}
        )
        if isinstance(good_report, dict):
            errors = good_report.get("errors") if isinstance(good_report.get("errors"), list) else None
            compare_result = {
                "exit_code": good_proc.returncode,
                "intervention": good_report.get("intervention"),
                "approval_writes": good_report.get("approval_writes"),
                "planner_calls": _measurement_row_summary(good_report, "planner_calls"),
                "consumer_visits": _measurement_row_summary(good_report, "consumer_visits"),
                "internal_repeats": _measurement_row_summary(good_report, "internal_repeats"),
                "error_count": len(errors) if errors is not None else None,
            }
        else:
            compare_result = {
                "exit_code": good_proc.returncode,
                "intervention": None,
                "approval_writes": None,
                "planner_calls": {},
                "consumer_visits": {},
                "internal_repeats": {},
                "error_count": None,
            }
        result = {
            "repeated": _measurement_replay_summary(repeated_proc, repeated),
            "shared": _measurement_replay_summary(shared_proc, shared),
            "fixture_git_clean": repeated_clean and shared_clean,
            "compare": compare_result,
        }
        expected_good = {
            "repeated": {
                "exit_code": 0,
                "planner_calls": 10,
                "consumer_visits": 100,
                "internal_repeats": 9,
                "approval_writes": 0,
                "tracked_files_unchanged": True,
            },
            "shared": {
                "exit_code": 0,
                "planner_calls": 1,
                "consumer_visits": 10,
                "internal_repeats": 0,
                "approval_writes": 0,
                "tracked_files_unchanged": True,
            },
            "fixture_git_clean": True,
            "compare": {
                "exit_code": 0,
                "intervention": "repeated_to_shared",
                "approval_writes": 0,
                "planner_calls": {"base": 10, "candidate": 1, "reference": 10, "status": "improved"},
                "consumer_visits": {"base": 100, "candidate": 10, "reference": 100, "status": "improved"},
                "internal_repeats": {"base": 9, "candidate": 0, "reference": 9, "status": "improved"},
                "error_count": 0,
            },
        }
        good_ok = result == expected_good
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": isinstance(repeated, dict) and isinstance(shared, dict) and isinstance(good_report, dict),
            "result": result,
            "reason": "" if good_ok else "measurement comparison fixture observation mismatch",
        }

        tampered_summary = json.loads(json.dumps(candidate))
        tampered_summary["summary"]["planner_calls"] = 0
        summary_proc, summary_report = _measurement_compare(
            fixture, directory / "summary", repeated or {}, tampered_summary, repeated or {}
        )
        tampered_coverage = json.loads(json.dumps(candidate))
        tampered_coverage["coverage"]["internal_instrumentation"] = "unavailable"
        tampered_coverage["coverage"]["internal_reason"] = "tampered coverage"
        coverage_proc, coverage_report = _measurement_compare(
            fixture, directory / "coverage", repeated or {}, tampered_coverage, repeated or {}
        )
        summary_errors = (
            [str(item) for item in summary_report.get("errors", [])]
            if isinstance(summary_report, dict) and isinstance(summary_report.get("errors"), list)
            else []
        )
        coverage_errors = (
            [str(item) for item in coverage_report.get("errors", [])]
            if isinstance(coverage_report, dict) and isinstance(coverage_report.get("errors"), list)
            else []
        )
        summary_rejected = (
            summary_proc.returncode != 0
            and isinstance(summary_report, dict)
            and summary_report.get("ok") is False
            and summary_report.get("blocked") is True
            and _measurement_row(summary_report, "planner_calls").get("status") == "blocked"
            and any("persisted summary" in item and "planner_calls" in item for item in summary_errors)
        )
        coverage_rejected = (
            coverage_proc.returncode != 0
            and isinstance(coverage_report, dict)
            and coverage_report.get("ok") is False
            and coverage_report.get("blocked") is True
            and any("internal coverage unavailable" in item for item in coverage_errors)
        )
        rejected = summary_rejected and coverage_rejected
        faulty = {
            "exit_code": summary_proc.returncode,
            "json_valid": isinstance(summary_report, dict) and isinstance(coverage_report, dict),
            "result": {
                "summary": {
                    "exit_code": summary_proc.returncode,
                    "blocked": summary_rejected,
                    "planner_status": _measurement_row(summary_report, "planner_calls").get("status"),
                },
                "coverage": {
                    "exit_code": coverage_proc.returncode,
                    "blocked": coverage_rejected,
                },
                "rejected": rejected,
            },
            "reason": (
                "tampered persisted summary and unavailable coverage were rejected as blocked"
                if rejected
                else "tampered persisted summary or unavailable coverage was not rejected"
            ),
        }
        return {"good": good, "faulty": faulty}


def _feedback_event_path(project: Path) -> Path:
    return project / ".build/events.log"


def _feedback_receipt(project: Path) -> bytes:
    path = project / "metadata/provenance/tests.json"
    return path.read_bytes() if path.is_file() else b""


def _feedback_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _feedback_record(project: Path, name: str) -> dict | None:
    return _feedback_json(project / ".build" / name)


def _feedback_events(project: Path) -> list[str]:
    path = _feedback_event_path(project)
    if not path.is_file():
        return []
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line]


def _clear_feedback_events(project: Path) -> None:
    _feedback_event_path(project).unlink(missing_ok=True)


def _feedback_native_plan(fixture: Path) -> list[dict[str, object]]:
    """Discover the fixed fixture with stdlib unittest, independently of the candidate."""
    script = (
        "import json, sys, unittest\n"
        "suite = unittest.defaultTestLoader.discover(sys.argv[1])\n"
        "def walk(item):\n"
        "    if isinstance(item, unittest.TestCase):\n"
        "        yield item\n"
        "    elif isinstance(item, unittest.TestSuite):\n"
        "        for child in item:\n"
        "            yield from walk(child)\n"
        "    else:\n"
        "        for child in item:\n"
        "            yield from walk(child)\n"
        "groups = []\n"
        "current = None\n"
        "for test in walk(suite):\n"
        "    test_id = test.id()\n"
        "    module = test.__class__.__module__\n"
        "    class_name = test_id.rsplit('.', 1)[0]\n"
        "    key = (module, class_name)\n"
        "    if current != key:\n"
        "        groups.append({'module': module, 'class': class_name, 'tests': []})\n"
        "        current = key\n"
        "    groups[-1]['tests'].append(test_id)\n"
        "print(json.dumps(groups, sort_keys=True))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, str(fixture / "tests/python")],
        cwd=fixture, capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"feedback fixture native discovery failed: {proc.stderr.strip()}")
    plan = json.loads(proc.stdout)
    if not isinstance(plan, list):
        raise RuntimeError("feedback fixture native discovery returned an invalid plan")
    return plan


def _feedback_planned_tests(record: dict | None) -> list[str]:
    if not isinstance(record, dict):
        return []
    planned = record.get("planned_order")
    if not isinstance(planned, list):
        return []
    tests: list[str] = []
    for group in planned:
        if not isinstance(group, dict) or not isinstance(group.get("tests"), list):
            continue
        tests.extend(str(test) for test in group["tests"])
    return tests


def _feedback_executed_tests(events: list[str]) -> list[str]:
    # setUp logs every started test, including seeded skips that omit the body event.
    return [line.partition(":")[2] for line in events if line.startswith("test_setup:")]


def _feedback_event_summary(events: list[str]) -> dict:
    counts: dict[str, int] = {}
    class_tests: dict[str, list[str]] = {}
    module_setups: list[str] = []
    class_setups: list[str] = []
    for line in events:
        kind, _, name = line.partition(":")
        counts[f"{kind}:{name}"] = counts.get(f"{kind}:{name}", 0) + 1
        if kind == "module_setup":
            module_setups.append(name)
        elif kind == "class_setup":
            class_setups.append(name)
        elif kind == "test":
            class_tests.setdefault(name.rsplit(".", 1)[0], []).append(name)
    return {
        "counts": counts,
        "class_tests": class_tests,
        "module_setups": module_setups,
        "class_setups": class_setups,
    }


def _feedback_summary(output: str) -> dict:
    ran = re.search(r"Ran (\d+) tests?", output)
    failures = re.search(r"failures=(\d+)", output)
    errors = re.search(r"errors=(\d+)", output)
    return {
        "ran": int(ran.group(1)) if ran else None,
        "failures": int(failures.group(1)) if failures else 0,
        "errors": int(errors.group(1)) if errors else 0,
    }


def _feedback_receipt_value(raw: bytes) -> dict | None:
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _feedback_hints_ok(record: dict) -> bool:
    hints = record.get("hint_sources")
    if not isinstance(hints, dict) or set(hints) != {"prior_failures", "affected", "durations"}:
        return False
    for key in ("prior_failures", "affected", "durations"):
        item = hints.get(key)
        if not isinstance(item, dict) or set(item) != {"source", "status", "reason"}:
            return False
        if not isinstance(item.get("source"), str) or not item["source"]:
            return False
        if item.get("status") not in ("used", "unavailable", "ignored"):
            return False
        if not isinstance(item.get("reason"), str):
            return False
    return True


def _feedback_fields_ok(record: dict | None, modes: tuple[str, ...], revision: str) -> bool:
    if not isinstance(record, dict):
        return False
    if type(record.get("version")) is not int or record.get("version") != 1:
        return False
    if record.get("mode") not in modes:
        return False
    if record.get("revision") != revision:
        return False
    inventory = record.get("inventory")
    if not isinstance(inventory, list) or inventory != sorted(inventory):
        return False
    if not isinstance(record.get("interpreter"), str) or not record["interpreter"]:
        return False
    if not isinstance(record.get("configuration"), str) or not record["configuration"]:
        return False
    if not _feedback_hints_ok(record):
        return False
    fallback = record.get("fallback_reason")
    if fallback is not None and not isinstance(fallback, str):
        return False
    return True


def _feedback_complete_fields_ok(record: dict | None, revision: str) -> bool:
    if not _feedback_fields_ok(record, ("reference", "ordered"), revision):
        return False
    assert isinstance(record, dict)
    for key in ("failed", "errored"):
        value = record.get(key)
        if not isinstance(value, list) or value != sorted(value) or not all(isinstance(v, str) for v in value):
            return False
    return True


def _feedback_diagnostic_fields_ok(record: dict | None, mode: str, revision: str) -> bool:
    if not _feedback_fields_ok(record, (mode,), revision):
        return False
    assert isinstance(record, dict)
    executed = record.get("executed")
    unstarted = record.get("unstarted")
    if not isinstance(executed, list) or not all(isinstance(v, str) for v in executed):
        return False
    if not isinstance(unstarted, list) or unstarted != sorted(unstarted) or not all(isinstance(v, str) for v in unstarted):
        return False
    inventory = record.get("inventory")
    planned = record.get("planned_order")
    if not isinstance(planned, list) or not isinstance(inventory, list):
        return False
    flattened: list[str] = []
    for group in planned:
        if not isinstance(group, dict) or set(group) != {"module", "class", "tests"}:
            return False
        if not isinstance(group.get("module"), str) or not group["module"]:
            return False
        if not isinstance(group.get("class"), str) or not group["class"]:
            return False
        tests = group.get("tests")
        if not isinstance(tests, list) or not tests or not all(isinstance(v, str) for v in tests):
            return False
        flattened.extend(tests)
    if len(flattened) != len(inventory) or sorted(flattened) != sorted(inventory):
        return False
    first = record.get("first_failure_seconds")
    if first is not None and (not isinstance(first, (int, float)) or first < 0):
        return False
    return True


def _feedback_module_source(
    name: str,
    classes: list[tuple[str, list[str], bool]],
    *,
    module_error: bool = False,
    fail: set[str] | None = None,
    error: set[str] | None = None,
    skip: set[str] | None = None,
    mutate: str | None = None,
) -> str:
    fail = fail or set()
    error = error or set()
    skip = skip or set()
    lines = [
        "import os",
        "import pathlib",
        "import unittest",
        "",
        "def _log(kind, name):",
        "    path = pathlib.Path(os.environ.get('FEEDBACK_EVENT_LOG', '.build/events.log'))",
        "    path.parent.mkdir(parents=True, exist_ok=True)",
        "    with path.open('a', encoding='utf-8') as handle:",
        "        handle.write(f'{kind}:{name}\\n')",
        "",
    ]
    if module_error:
        lines += ["def setUpModule():", "    raise RuntimeError('module setup boom')", ""]
    else:
        lines += [
            "def setUpModule():",
            "    _log('module_setup', __name__)",
            "",
            "def tearDownModule():",
            "    _log('module_teardown', __name__)",
            "",
        ]
    for class_name, tests, class_error in classes:
        lines.append(f"class {class_name}(unittest.TestCase):")
        if class_error:
            lines += [
                "    @classmethod",
                "    def setUpClass(cls):",
                "        raise RuntimeError('class setup boom')",
            ]
        else:
            lines += [
                "    @classmethod",
                "    def setUpClass(cls):",
                "        _log('class_setup', f'{__name__}.{cls.__name__}')",
                "    @classmethod",
                "    def tearDownClass(cls):",
                "        _log('class_teardown', f'{__name__}.{cls.__name__}')",
                "    def setUp(self):",
                "        _log('test_setup', self.id())",
                "    def tearDown(self):",
                "        _log('test_teardown', self.id())",
            ]
        for test in tests:
            lines.append(f"    def {test}(self):")
            if test in error:
                lines += ["        _log('test', self.id())", "        raise RuntimeError('seeded error')"]
            elif test in fail:
                lines += ["        _log('test', self.id())", "        self.assertEqual(1, 2)"]
            elif test in skip:
                lines += ["        self.skipTest('seeded skip')"]
            elif test == mutate:
                lines += [
                    "        _log('test', self.id())",
                    "        pathlib.Path('metadata/evidence-sentinel.txt').write_text('mutated\\n', encoding='utf-8')",
                ]
            else:
                lines += ["        _log('test', self.id())", "        self.assertTrue(True)"]
        lines.append("")
    return "\n".join(lines)


def _feedback_fixture(root: Path, destination: Path, kind: str) -> Path:
    destination.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(root / "implementations", destination / "implementations", ignore=ignore)
    (destination / "tools").mkdir()
    shutil.copy2(root / "tools/record_checks.py", destination / "tools/record_checks.py")
    (destination / "ontology").mkdir()
    shutil.copy2(root / "ontology/semantic-index.json", destination / "ontology/semantic-index.json")
    (destination / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (destination / "specmake.toml").write_text(
        '[project]\nname = "FeedbackFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n',
        encoding="utf-8",
    )
    (destination / "specs").mkdir()
    (destination / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FR-02 Other\nOther.\n\n"
        "## FM-01 Existing\nBase.\n\n## FM-02 Other\nOther.\n\n"
        "## AC-01 Existing\nBase.\n\n## AC-02 Other\nOther.\n",
        encoding="utf-8",
    )
    _write_json(destination / "metadata/dependencies/trace.json", {
        "FM-01": ["FR-01"], "AC-01": ["FM-01"],
        "FR-02": ["FR-01"], "FM-02": ["FR-02"], "AC-02": ["FM-02"],
    })
    _write_json(destination / "metadata/development.json", {
        "evidence_inputs": [
            "tests/python/*.py", "metadata/*.json", "metadata/evidence-sentinel.txt", "specs/*.md",
        ],
        "requirements": {
            "FR-01": ["implemented", "Feedback fixture.", ["AC-01"]],
            "FR-02": ["implemented", "Other fixture scope.", ["AC-02"]],
        },
        "milestones": [],
    })
    _write_json(destination / "metadata/relevance.json", {
        "requirement": {"FR-01": None, "FR-02": None},
        "component": {"Runner": None},
        "process": {"Verify": None},
        "contexts": {
            "verify": {"requirement": "FR-01", "component": "Runner", "process": "Verify"},
            "other": {"requirement": "FR-02", "component": "Runner", "process": "Verify"},
        },
        "flows": [],
        "steps": [],
    })
    (destination / "scope.json").write_text(
        json.dumps({"scope": [{"requirement": "FR-01"}]}), encoding="utf-8"
    )
    (destination / "unlinked-scope.json").write_text(
        json.dumps({"scope": [{"requirement": "FR-02"}]}), encoding="utf-8"
    )
    (destination / "metadata/evidence-sentinel.txt").write_text("original\n", encoding="utf-8")
    (destination / "metadata/provenance").mkdir(parents=True)
    (destination / "metadata/provenance/tests.json").write_bytes(b'{"result":"sentinel"}')
    tests = destination / "tests/python"
    tests.mkdir(parents=True)
    has_beta = False
    if kind != "zero_tests":
        (tests / "test_alpha.py").write_text(_feedback_module_source("test_alpha", [
            ("AlphaOne", ["test_alpha_one", "test_alpha_two"] + (["test_alpha_skip"] if kind == "failing" else []), False),
            ("AlphaTwo", ["test_alpha_three"], False),
        ], skip={"test_alpha_skip"} if kind == "failing" else set()), encoding="utf-8")
    if kind in ("passing", "failing", "fixture_error"):
        has_beta = True
        (tests / "test_beta.py").write_text(_feedback_module_source("test_beta", [
            ("BetaAffected", ["test_beta_affected"], False),
            ("BetaRemaining", ["test_beta_remaining"], False),
        ]), encoding="utf-8")
    if kind in ("passing", "failing"):
        (tests / "test_delta_slow.py").write_text(_feedback_module_source("test_delta_slow", [
            ("SlowGroup", ["test_delta_slow"], False),
        ]), encoding="utf-8")
        (tests / "test_epsilon_fast.py").write_text(_feedback_module_source("test_epsilon_fast", [
            ("FastGroup", ["test_epsilon_fast"], False),
        ]), encoding="utf-8")
        if kind == "failing":
            (tests / "test_zeta_fail.py").write_text(_feedback_module_source("test_zeta_fail", [
                ("ZetaError", ["test_zeta_error"], False),
                ("ZetaFail", ["test_zeta_pass", "test_zeta_fail"], False),
            ], fail={"test_zeta_fail"}, error={"test_zeta_error"}), encoding="utf-8")
        else:
            (tests / "test_zeta_fail.py").write_text(_feedback_module_source("test_zeta_fail", [
                ("ZetaPass", ["test_zeta_pass"], False),
            ]), encoding="utf-8")
    if kind == "fixture_error":
        (tests / "test_broken.py").write_text(_feedback_module_source("test_broken", [
            ("BrokenModule", ["test_broken_module"], False),
        ], module_error=True), encoding="utf-8")
        (tests / "test_class_broken.py").write_text(_feedback_module_source("test_class_broken", [
            ("BrokenClass", ["test_broken_class"], True),
        ]), encoding="utf-8")
    if kind == "load_tests":
        (tests / "test_custom.py").write_text(
            "import unittest\n\nclass CustomCase(unittest.TestCase):\n"
            "    def test_custom(self):\n        self.assertTrue(True)\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return loader.loadTestsFromTestCase(CustomCase)\n",
            encoding="utf-8",
        )
    if kind == "custom_suite":
        (tests / "test_custom_suite.py").write_text(
            "import unittest\n\nclass CustomCase(unittest.TestCase):\n"
            "    def test_custom(self):\n        self.assertTrue(True)\n\n"
            "class CustomSuite(unittest.TestSuite):\n    pass\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return CustomSuite([CustomCase('test_custom')])\n",
            encoding="utf-8",
        )
    if kind == "duplicate_ids":
        (tests / "test_duplicate.py").write_text(
            "import unittest\n\nclass DuplicateCase(unittest.TestCase):\n"
            "    def test_one(self):\n        self.assertTrue(True)\n\n"
            "def load_tests(loader, tests, pattern):\n"
            "    return unittest.TestSuite([DuplicateCase('test_one'), DuplicateCase('test_one')])\n",
            encoding="utf-8",
        )
    if kind == "mutation":
        (tests / "test_mutate.py").write_text(_feedback_module_source("test_mutate", [
            ("MutateCase", ["test_mutate"], False),
        ], mutate="test_mutate"), encoding="utf-8")
    semantic_nodes: dict[str, object] = {
        "FR-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "FR-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
        "FM-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "FM-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
        "AC-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "AC-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
    }
    edges: list[dict[str, object]] = []
    if has_beta:
        semantic_nodes["TEST-01"] = {
            "kind": "Test",
            "regions": [{
                "path": "tests/python/test_beta.py", "role": "declaration", "ordinal": 0,
                "text": "def test_beta_affected(", "prefix": "\n    ",
            }],
        }
        edges.append({
            "id": "test-beta-FR-01", "source": "TEST-01", "target": "FR-01",
            "relation": "verifies", "property": "whole@1", "context": {"target": "python"},
            "standing": "accepted", "origin": "authored", "basis": {"case": "AC-01"},
        })
    _write_json(destination / "metadata/semantic.json", {
        "version": "1", "nodes": semantic_nodes, "edges": edges,
    })
    _git(destination, "init", "-q")
    _git(destination, "config", "user.name", "Feedback Fixture")
    _git(destination, "config", "user.email", "fixture@example.invalid")
    _git(destination, "add", ".")
    _git(destination, "commit", "-qm", "feedback fixture")
    return destination


def _run_recorder(fixture: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["FEEDBACK_EVENT_LOG"] = str(_feedback_event_path(fixture))
    return subprocess.run(
        [sys.executable, "-B", str(fixture / "tools/record_checks.py"), *args],
        cwd=fixture, env=env, capture_output=True, text=True, check=False,
    )


def _run_focused_feedback(fixture: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["FEEDBACK_EVENT_LOG"] = str(_feedback_event_path(fixture))
    return subprocess.run(
        [sys.executable, "-B", str(fixture / "implementations/python/specmake.py"),
         "--project", str(fixture), "test", "FR-01"],
        cwd=fixture, env=env, capture_output=True, text=True, check=False,
    )


def _write_feedback_timing(fixture: Path) -> None:
    _write_json(fixture / ".build/test-timings.json", {
        "version": 1,
        "scope": "focused",
        "runner": "python-unittest",
        "tests": [
            {
                "id": "test_delta_slow.SlowGroup.test_delta_slow",
                "module": "test_delta_slow",
                "outcome": "passed",
                "wall_seconds": 0.9,
                "self_cpu_seconds": 0.0,
                "child_cpu_seconds": 0.0,
            },
            {
                "id": "test_epsilon_fast.FastGroup.test_epsilon_fast",
                "module": "test_epsilon_fast",
                "outcome": "passed",
                "wall_seconds": 0.1,
                "self_cpu_seconds": 0.0,
                "child_cpu_seconds": 0.0,
            },
        ],
        "modules": [
            {
                "module": "test_delta_slow", "tests": 1, "wall_seconds": 0.9,
                "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
            },
            {
                "module": "test_epsilon_fast", "tests": 1, "wall_seconds": 0.1,
                "self_cpu_seconds": 0.0, "child_cpu_seconds": 0.0,
            },
        ],
        "unavailable_reason": None,
    })


def _scenario_feedback(root: Path) -> dict:
    """Complete ordered runs, fixture fidelity, fallback and diagnostic fail-fast controls."""
    with tempfile.TemporaryDirectory(prefix="feedback-readiness-") as tmp:
        base = Path(tmp)

        def head(project: Path) -> str:
            return _git(project, "rev-parse", "HEAD")

        def failure_ids(output: str) -> list[str]:
            found = []
            for line in output.splitlines():
                match = re.match(r"^(?:FAIL|ERROR): .*\(([^)]+)\)", line)
                if match:
                    found.append(match.group(1))
            return sorted(found)

        def inventory(record: dict | None) -> list:
            if not isinstance(record, dict):
                return []
            value = record.get("inventory")
            return value if isinstance(value, list) else []

        expected_unlinked_modules = [
            "test_zeta_fail", "test_epsilon_fast", "test_delta_slow", "test_alpha", "test_beta",
        ]

        passing = _feedback_fixture(root, base / "passing", "passing")
        expected_passing_plan = _feedback_native_plan(passing)
        pass_ref = _run_recorder(passing, [])
        pass_ref_receipt = _feedback_receipt(passing)
        pass_ref_record = _feedback_record(passing, "test-feedback.json")
        pass_ref_events = _feedback_events(passing)
        _clear_feedback_events(passing)
        pass_ord = _run_recorder(passing, ["--ordered"])
        pass_ord_receipt = _feedback_receipt(passing)
        pass_ord_record = _feedback_record(passing, "test-feedback.json")
        pass_ord_events = _feedback_events(passing)
        pass_rev = head(passing)
        pass_ref_value = _feedback_receipt_value(pass_ref_receipt)
        pass_ord_value = _feedback_receipt_value(pass_ord_receipt)
        pass_ref_summary = _feedback_event_summary(pass_ref_events)
        pass_ord_summary = _feedback_event_summary(pass_ord_events)
        _clear_feedback_events(passing)
        plan_receipt = _feedback_receipt(passing)
        plan_history = (passing / ".build/test-feedback.json").read_bytes()
        plan_proc = _run_recorder(passing, ["--ordered", "--plan"])
        plan_diag = _feedback_record(passing, "test-feedback-diagnostic.json")
        plan_inventory = inventory(plan_diag)
        plan_facts = {
            "exit_code": plan_proc.returncode,
            "no_events": not _feedback_events(passing),
            "receipt_unchanged": _feedback_receipt(passing) == plan_receipt,
            "history_unchanged": (passing / ".build/test-feedback.json").read_bytes() == plan_history,
            "fields": _feedback_diagnostic_fields_ok(plan_diag, "plan", pass_rev),
            "executed_empty": isinstance(plan_diag, dict) and plan_diag.get("executed") == [],
            "unstarted_inventory": isinstance(plan_diag, dict) and plan_diag.get("unstarted") == plan_inventory,
            "plan_matches_execution": (
                _feedback_planned_tests(plan_diag) == _feedback_executed_tests(pass_ord_events)
            ),
            "planned_order_exact": (
                isinstance(plan_diag, dict) and plan_diag.get("planned_order") == expected_passing_plan
            ),
        }
        passing_facts = {
            "reference_exit_code": pass_ref.returncode,
            "ordered_exit_code": pass_ord.returncode,
            "receipt_equal": pass_ref_receipt == pass_ord_receipt,
            "receipt_result": pass_ord_value.get("result") if isinstance(pass_ord_value, dict) else None,
            "sorted_passing": (
                isinstance(pass_ord_value, dict)
                and isinstance(pass_ord_value.get("passed"), list)
                and pass_ord_value["passed"] == sorted(pass_ord_value["passed"])
            ),
            "inventory_equal": inventory(pass_ref_record) == inventory(pass_ord_record),
            "fixture_counts_equal": pass_ref_summary["counts"] == pass_ord_summary["counts"],
            "native_order_preserved": pass_ref_summary["class_tests"] == pass_ord_summary["class_tests"],
            "diagnostic_fields": (
                _feedback_complete_fields_ok(pass_ref_record, pass_rev)
                and _feedback_complete_fields_ok(pass_ord_record, pass_rev)
            ),
            "plan": plan_facts,
        }

        failing = _feedback_fixture(root, base / "failing", "failing")
        fail_native = _feedback_native_plan(failing)
        fail_native_by_class = {str(group["class"]): group for group in fail_native}
        expected_failing_order = (
            ("test_zeta_fail", "test_zeta_fail.ZetaError"),
            ("test_zeta_fail", "test_zeta_fail.ZetaFail"),
            ("test_beta", "test_beta.BetaAffected"),
            ("test_beta", "test_beta.BetaRemaining"),
            ("test_epsilon_fast", "test_epsilon_fast.FastGroup"),
            ("test_delta_slow", "test_delta_slow.SlowGroup"),
            ("test_alpha", "test_alpha.AlphaOne"),
            ("test_alpha", "test_alpha.AlphaTwo"),
        )
        if set(fail_native_by_class) != {class_name for _, class_name in expected_failing_order}:
            raise RuntimeError("feedback fixture discovery classes changed")
        expected_failing_plan: list[dict[str, object]] = []
        for module, class_name in expected_failing_order:
            group = fail_native_by_class[class_name]
            tests = group.get("tests")
            if group.get("module") != module or not isinstance(tests, list):
                raise RuntimeError("feedback fixture discovery shape changed")
            expected_failing_plan.append({
                "module": module, "class": class_name, "tests": list(tests),
            })
        fail_ref = _run_recorder(failing, [])
        fail_ref_receipt = _feedback_receipt(failing)
        fail_ref_record = _feedback_record(failing, "test-feedback.json")
        fail_ref_events = _feedback_events(failing)
        fail_rev = head(failing)
        fail_ref_summary = _feedback_event_summary(fail_ref_events)
        history_before_focus = (failing / ".build/test-feedback.json").read_bytes()
        _run_focused_feedback(failing)
        history_after_focus = (failing / ".build/test-feedback.json").read_bytes()
        _write_feedback_timing(failing)
        _clear_feedback_events(failing)
        fail_ord = _run_recorder(failing, ["--ordered", "--change", "scope.json"])
        fail_ord_receipt = _feedback_receipt(failing)
        fail_ord_record = _feedback_record(failing, "test-feedback.json")
        fail_ord_events = _feedback_events(failing)
        fail_ord_summary = _feedback_event_summary(fail_ord_events)
        fail_ref_value = _feedback_receipt_value(fail_ref_receipt)
        fail_ord_value = _feedback_receipt_value(fail_ord_receipt)
        ref_failed = fail_ref_record.get("failed", []) if isinstance(fail_ref_record, dict) else []
        ref_errored = fail_ref_record.get("errored", []) if isinstance(fail_ref_record, dict) else []
        ord_failed = fail_ord_record.get("failed", []) if isinstance(fail_ord_record, dict) else []
        ord_errored = fail_ord_record.get("errored", []) if isinstance(fail_ord_record, dict) else []
        zeta_fail = "test_zeta_fail.ZetaFail.test_zeta_fail"
        zeta_error = "test_zeta_fail.ZetaError.test_zeta_error"
        ref_zeta_index = (
            fail_ref_summary["module_setups"].index("test_zeta_fail")
            if "test_zeta_fail" in fail_ref_summary["module_setups"] else -1
        )
        ord_zeta_index = (
            fail_ord_summary["module_setups"].index("test_zeta_fail")
            if "test_zeta_fail" in fail_ord_summary["module_setups"] else -1
        )
        class_setups = fail_ord_summary["class_setups"]
        beta_affected = "test_beta.BetaAffected"
        zeta_classes = [name for name in class_setups if name.startswith("test_zeta_fail.")]
        others = [name for name in class_setups if name not in zeta_classes and name != beta_affected]
        affected_before_remaining = (
            beta_affected in class_setups
            and all(class_setups.index(zeta) < class_setups.index(beta_affected) for zeta in zeta_classes)
            and all(class_setups.index(beta_affected) < class_setups.index(other) for other in others)
        )
        duration_order = (
            "test_epsilon_fast.FastGroup" in class_setups
            and "test_delta_slow.SlowGroup" in class_setups
            and class_setups.index("test_epsilon_fast.FastGroup")
            < class_setups.index("test_delta_slow.SlowGroup")
        )
        hints_ord = fail_ord_record.get("hint_sources", {}) if isinstance(fail_ord_record, dict) else {}
        hints_used = (
            isinstance(hints_ord, dict)
            and hints_ord.get("prior_failures", {}).get("status") == "used"
            and hints_ord.get("affected", {}).get("status") == "used"
            and hints_ord.get("durations", {}).get("status") == "used"
        )
        _clear_feedback_events(failing)
        fail_plan_receipt = _feedback_receipt(failing)
        fail_plan_history = (failing / ".build/test-feedback.json").read_bytes()
        fail_plan_proc = _run_recorder(failing, ["--ordered", "--plan", "--change", "scope.json"])
        fail_plan_diag = _feedback_record(failing, "test-feedback-diagnostic.json")
        fail_plan_inventory = inventory(fail_plan_diag)
        fail_plan_facts = {
            "exit_code": fail_plan_proc.returncode,
            "no_events": not _feedback_events(failing),
            "receipt_unchanged": _feedback_receipt(failing) == fail_plan_receipt,
            "history_unchanged": (failing / ".build/test-feedback.json").read_bytes() == fail_plan_history,
            "fields": _feedback_diagnostic_fields_ok(fail_plan_diag, "plan", fail_rev),
            "executed_empty": isinstance(fail_plan_diag, dict) and fail_plan_diag.get("executed") == [],
            "unstarted_inventory": (
                isinstance(fail_plan_diag, dict) and fail_plan_diag.get("unstarted") == fail_plan_inventory
            ),
            "plan_matches_execution": (
                _feedback_planned_tests(fail_plan_diag) == _feedback_executed_tests(fail_ord_events)
            ),
            "planned_order_exact": (
                isinstance(fail_plan_diag, dict)
                and fail_plan_diag.get("planned_order") == expected_failing_plan
            ),
        }
        failure_facts = {
            "reference_exit_code": fail_ref.returncode,
            "ordered_exit_code": fail_ord.returncode,
            "receipt_equal": fail_ref_receipt == fail_ord_receipt,
            "inventory_equal": inventory(fail_ref_record) == inventory(fail_ord_record),
            "outcomes_equal": (
                failure_ids(fail_ref.stdout + fail_ref.stderr)
                == failure_ids(fail_ord.stdout + fail_ord.stderr)
            ),
            "passed_equal": (
                isinstance(fail_ref_value, dict) and isinstance(fail_ord_value, dict)
                and fail_ref_value.get("passed") == fail_ord_value.get("passed")
            ),
            "sorted_passing": (
                isinstance(fail_ord_value, dict)
                and isinstance(fail_ord_value.get("passed"), list)
                and fail_ord_value["passed"] == sorted(fail_ord_value["passed"])
            ),
            "fixture_counts_equal": fail_ref_summary["counts"] == fail_ord_summary["counts"],
            "native_order_preserved": fail_ref_summary["class_tests"] == fail_ord_summary["class_tests"],
            "failing_group_earlier": (
                ord_zeta_index >= 0 and (ref_zeta_index < 0 or ord_zeta_index < ref_zeta_index)
            ),
            "prior_failure_first": (
                bool(fail_ord_summary["module_setups"])
                and fail_ord_summary["module_setups"][0] == "test_zeta_fail"
            ),
            "affected_before_remaining": affected_before_remaining,
            "duration_tiebreak": duration_order,
            "prior_failure_recorded": zeta_fail in ref_failed and zeta_error in ref_errored,
            "prior_failure_reused": zeta_fail in ord_failed and zeta_error in ord_errored,
            "hints_used": hints_used,
            "diagnostic_fields": (
                _feedback_complete_fields_ok(fail_ref_record, fail_rev)
                and _feedback_complete_fields_ok(fail_ord_record, fail_rev)
            ),
            "plan": fail_plan_facts,
        }
        history_facts = {
            "feedback_survives_focused": (
                bool(history_before_focus) and history_before_focus == history_after_focus
            ),
        }

        _clear_feedback_events(failing)
        unlinked = _run_recorder(failing, ["--ordered", "--change", "unlinked-scope.json"])
        unlinked_record = _feedback_record(failing, "test-feedback.json")
        unlinked_hints = unlinked_record.get("hint_sources", {}) if isinstance(unlinked_record, dict) else {}
        unlinked_events = _feedback_events(failing)
        unlinked_summary = _feedback_event_summary(unlinked_events)
        unlinked_value = _feedback_receipt_value(_feedback_receipt(failing))
        unlinked_facts = {
            "exit_code": unlinked.returncode,
            "inventory_equal": inventory(unlinked_record) == inventory(fail_ref_record),
            "receipt_equal": _feedback_receipt(failing) == fail_ref_receipt,
            "passed_equal": (
                isinstance(fail_ref_value, dict) and isinstance(unlinked_value, dict)
                and fail_ref_value.get("passed") == unlinked_value.get("passed")
            ),
            "module_order_exact": unlinked_summary["module_setups"] == expected_unlinked_modules,
            "native_order_preserved": unlinked_summary["class_tests"] == fail_ref_summary["class_tests"],
            "selection_ignored": (
                isinstance(unlinked_hints, dict)
                and unlinked_hints.get("affected", {}).get("status") == "ignored"
                and bool(unlinked_hints.get("affected", {}).get("reason"))
            ),
            "prior_and_duration_used": (
                isinstance(unlinked_hints, dict)
                and unlinked_hints.get("prior_failures", {}).get("status") == "used"
                and unlinked_hints.get("durations", {}).get("status") == "used"
            ),
        }

        _clear_feedback_events(failing)
        (failing / ".build/test-timings.json").write_text("{not-json", encoding="utf-8")
        malformed = _run_recorder(failing, ["--ordered"])
        malformed_record = _feedback_record(failing, "test-feedback.json")
        malformed_hints = malformed_record.get("hint_sources", {}) if isinstance(malformed_record, dict) else {}
        malformed_facts = {
            "exit_code": malformed.returncode,
            "inventory_equal": inventory(malformed_record) == inventory(fail_ref_record),
            "receipt_equal": _feedback_receipt(failing) == fail_ref_receipt,
            "durations_ignored": (
                isinstance(malformed_hints, dict)
                and malformed_hints.get("durations", {}).get("status") == "ignored"
                and bool(malformed_hints.get("durations", {}).get("reason"))
            ),
        }
        hints_facts = {"malformed_timing": malformed_facts, "unlinked_selection": unlinked_facts}

        _write_feedback_timing(failing)
        before_ff_receipt = _feedback_receipt(failing)
        before_ff_history = (failing / ".build/test-feedback.json").read_bytes()
        _clear_feedback_events(failing)
        ff = _run_recorder(failing, ["--ordered", "--failfast", "--change", "scope.json"])
        ff_diag = _feedback_record(failing, "test-feedback-diagnostic.json")
        ff_executed = ff_diag.get("executed", []) if isinstance(ff_diag, dict) else []
        ff_unstarted = ff_diag.get("unstarted", []) if isinstance(ff_diag, dict) else []
        ff_inventory = inventory(ff_diag)
        ff_events = _feedback_events(failing)
        seeded_failures = {zeta_error, zeta_fail}
        expected_failfast_first = next(
            test for group in expected_failing_plan for test in group["tests"]
            if test in seeded_failures
        )
        expected_unstarted = sorted(
            test for test in ff_inventory if test != expected_failfast_first
        )
        ff_partition = (
            isinstance(ff_executed, list) and isinstance(ff_unstarted, list)
            and sorted(ff_executed + ff_unstarted) == sorted(ff_inventory)
            and len(ff_executed) == len(set(ff_executed))
            and len(ff_unstarted) == len(set(ff_unstarted))
            and set(ff_executed).isdisjoint(set(ff_unstarted))
        )
        ff_first = ff_diag.get("first_failure_seconds") if isinstance(ff_diag, dict) else None
        failfast_facts = {
            "exit_code": ff.returncode,
            "receipt_unchanged": _feedback_receipt(failing) == before_ff_receipt,
            "feedback_history_unchanged": (
                (failing / ".build/test-feedback.json").read_bytes() == before_ff_history
            ),
            "diagnostic_fields": _feedback_diagnostic_fields_ok(ff_diag, "failfast", fail_rev),
            "first_failure_recorded": isinstance(ff_first, (int, float)) and ff_first >= 0,
            "unstarted_nonempty": bool(ff_unstarted),
            "executed_subset": bool(ff_executed) and ff_partition and len(ff_executed) < len(ff_inventory),
            "executed_exact": ff_executed == [expected_failfast_first],
            "unstarted_exact": ff_unstarted == expected_unstarted,
            "no_later_test_events": [
                line for line in ff_events if line.startswith("test:")
            ] == [f"test:{expected_failfast_first}"],
            "plan_matches_execution": (
                bool(ff_executed)
                and _feedback_planned_tests(ff_diag)[:len(ff_executed)] == ff_executed
            ),
            "planned_order_exact": (
                isinstance(ff_diag, dict) and ff_diag.get("planned_order") == expected_failing_plan
            ),
        }

        def fallback_facts(kind: str) -> dict:
            fixture = _feedback_fixture(root, base / kind, kind)
            ref = _run_recorder(fixture, [])
            ref_receipt = _feedback_receipt(fixture)
            ref_record = _feedback_record(fixture, "test-feedback.json")
            ref_events = _feedback_events(fixture)
            _clear_feedback_events(fixture)
            ordered = _run_recorder(fixture, ["--ordered"])
            ord_receipt = _feedback_receipt(fixture)
            ord_record = _feedback_record(fixture, "test-feedback.json")
            ord_events = _feedback_events(fixture)
            fallback = ord_record.get("fallback_reason") if isinstance(ord_record, dict) else None
            return {
                "receipt_equal": ref_receipt == ord_receipt,
                "inventory_equal": inventory(ref_record) == inventory(ord_record),
                "events_equal": ref_events == ord_events,
                "summary_equal": (
                    _feedback_summary(ref.stdout + ref.stderr)
                    == _feedback_summary(ordered.stdout + ordered.stderr)
                ),
                "fallback_reported": isinstance(fallback, str) and bool(fallback.strip()),
            }

        fallback = {
            kind: fallback_facts(kind)
            for kind in ("load_tests", "custom_suite", "duplicate_ids", "zero_tests", "fixture_error")
        }
        plan_fb = _feedback_fixture(root, base / "plan_fallback" / "load_tests", "load_tests")
        expected_load_tests_plan = _feedback_native_plan(plan_fb)
        plan_fb_receipt = _feedback_receipt(plan_fb)
        plan_fb_history_exists = (plan_fb / ".build/test-feedback.json").exists()
        _clear_feedback_events(plan_fb)
        plan_fb_proc = _run_recorder(plan_fb, ["--ordered", "--plan"])
        plan_fb_diag = _feedback_record(plan_fb, "test-feedback-diagnostic.json")
        plan_fallback_facts = {
            "exit_code": plan_fb_proc.returncode,
            "no_events": not _feedback_events(plan_fb),
            "receipt_unchanged": _feedback_receipt(plan_fb) == plan_fb_receipt,
            "history_unchanged": (
                (plan_fb / ".build/test-feedback.json").exists() == plan_fb_history_exists
            ),
            "fields": _feedback_diagnostic_fields_ok(plan_fb_diag, "plan", head(plan_fb)),
            "fallback_reported": (
                isinstance(plan_fb_diag, dict)
                and isinstance(plan_fb_diag.get("fallback_reason"), str)
                and bool(plan_fb_diag["fallback_reason"].strip())
            ),
            "executed_empty": isinstance(plan_fb_diag, dict) and plan_fb_diag.get("executed") == [],
            "planned_order_exact": (
                isinstance(plan_fb_diag, dict)
                and plan_fb_diag.get("planned_order") == expected_load_tests_plan
            ),
        }

        mutation = _feedback_fixture(root, base / "mutation", "mutation")
        before_mutation = _feedback_receipt(mutation)
        mutation_proc = _run_recorder(mutation, ["--ordered"])
        after_mutation = _feedback_receipt(mutation)
        output = mutation_proc.stdout + mutation_proc.stderr
        discarded = after_mutation == before_mutation and "discard" in output.lower()
        faulty = {
            "exit_code": mutation_proc.returncode,
            "json_valid": _feedback_receipt_value(after_mutation) is not None,
            "result": {
                "receipt_unchanged": after_mutation == before_mutation,
                "discarded": discarded,
            },
            "reason": (
                "input mutation during prioritized run discarded receipt"
                if discarded
                else "input mutation during prioritized run did not discard receipt"
            ),
        }

        expected_passing = {
            "reference_exit_code": 0,
            "ordered_exit_code": 0,
            "receipt_equal": True,
            "receipt_result": "passed",
            "sorted_passing": True,
            "inventory_equal": True,
            "fixture_counts_equal": True,
            "native_order_preserved": True,
            "diagnostic_fields": True,
            "plan": {
                "exit_code": 0,
                "no_events": True,
                "receipt_unchanged": True,
                "history_unchanged": True,
                "fields": True,
                "executed_empty": True,
                "unstarted_inventory": True,
                "plan_matches_execution": True,
                "planned_order_exact": True,
            },
        }
        expected_failure = {
            "reference_exit_code": 1,
            "ordered_exit_code": 1,
            "receipt_equal": True,
            "inventory_equal": True,
            "outcomes_equal": True,
            "passed_equal": True,
            "sorted_passing": True,
            "fixture_counts_equal": True,
            "native_order_preserved": True,
            "failing_group_earlier": True,
            "prior_failure_first": True,
            "affected_before_remaining": True,
            "duration_tiebreak": True,
            "prior_failure_recorded": True,
            "prior_failure_reused": True,
            "hints_used": True,
            "diagnostic_fields": True,
            "plan": {
                "exit_code": 0,
                "no_events": True,
                "receipt_unchanged": True,
                "history_unchanged": True,
                "fields": True,
                "executed_empty": True,
                "unstarted_inventory": True,
                "plan_matches_execution": True,
                "planned_order_exact": True,
            },
        }
        expected_hints = {
            "malformed_timing": {
                "exit_code": 1,
                "inventory_equal": True,
                "receipt_equal": True,
                "durations_ignored": True,
            },
            "unlinked_selection": {
                "exit_code": 1,
                "inventory_equal": True,
                "receipt_equal": True,
                "passed_equal": True,
                "module_order_exact": True,
                "native_order_preserved": True,
                "selection_ignored": True,
                "prior_and_duration_used": True,
            },
        }
        expected_failfast = {
            "exit_code": 1,
            "receipt_unchanged": True,
            "feedback_history_unchanged": True,
            "diagnostic_fields": True,
            "first_failure_recorded": True,
            "unstarted_nonempty": True,
            "executed_subset": True,
            "executed_exact": True,
            "unstarted_exact": True,
            "no_later_test_events": True,
            "plan_matches_execution": True,
            "planned_order_exact": True,
        }
        fallback_common = {
            "receipt_equal": True,
            "inventory_equal": True,
            "events_equal": True,
            "summary_equal": True,
            "fallback_reported": True,
        }
        expected_fallback = {
            "load_tests": dict(fallback_common),
            "custom_suite": dict(fallback_common),
            "duplicate_ids": dict(fallback_common),
            "zero_tests": dict(fallback_common),
            "fixture_error": {**fallback_common, "fallback_reported": False},
        }
        expected_plan_fallback = {
            "exit_code": 0,
            "no_events": True,
            "receipt_unchanged": True,
            "history_unchanged": True,
            "fields": True,
            "fallback_reported": True,
            "executed_empty": True,
            "planned_order_exact": True,
        }
        expected_result = {
            "passing": expected_passing,
            "failure": expected_failure,
            "history": {"feedback_survives_focused": True},
            "hints": expected_hints,
            "failfast": expected_failfast,
            "fallback": expected_fallback,
            "plan_fallback": expected_plan_fallback,
        }
        result = {
            "passing": passing_facts,
            "failure": failure_facts,
            "history": history_facts,
            "hints": hints_facts,
            "failfast": failfast_facts,
            "fallback": fallback,
            "plan_fallback": plan_fallback_facts,
        }
        good_ok = result == expected_result
        json_valid = all(
            _feedback_receipt_value(value) is not None
            for value in (pass_ref_receipt, pass_ord_receipt, fail_ref_receipt, fail_ord_receipt)
        ) and all(
            isinstance(record, dict)
            for record in (
                pass_ref_record, pass_ord_record, fail_ref_record, fail_ord_record,
                plan_diag, fail_plan_diag, plan_fb_diag, ff_diag,
            )
        )
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": json_valid,
            "result": result,
            "reason": "" if good_ok else "early feedback observation mismatch",
        }
        return {"good": good, "faulty": faulty}


_REMOTE_CI_PASSING_SOURCE = '''import os
import subprocess
import unittest
from pathlib import Path

SECRETS = (
    "SPECMAKE_STATUS_TOKEN",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "YOTTASRC_API_KEY",
    "SPECMAKE_CI_SIGNING_KEY",
)


class Cases(unittest.TestCase):
    def test_base(self) -> None:
        env = {key.upper() for key in os.environ}
        for key in SECRETS:
            self.assertNotIn(key, env)
        self.assertFalse(Path("dirty.txt").exists())
        self.assertFalse(Path("note_key").exists())
        status = subprocess.check_output(["git", "status", "--porcelain"], text=True)
        self.assertEqual(status.strip(), "")
'''

_REMOTE_CI_FAILING_SOURCE = '''import unittest

class Cases(unittest.TestCase):
    def test_base(self) -> None:
        self.assertEqual(1, 2)
'''

_REMOTE_CI_SKIPPED_SOURCE = '''import unittest

class Cases(unittest.TestCase):
    @unittest.skip("required skipped test")
    def test_base(self) -> None:
        self.assertTrue(True)
'''

_REMOTE_CI_DRIFT_SOURCE = '''import unittest
from pathlib import Path

class Cases(unittest.TestCase):
    def test_base(self) -> None:
        target = Path("specs/base.md")
        target.write_text(target.read_text(encoding="utf-8") + "\\n", encoding="utf-8")
'''

_REMOTE_CI_TIMEOUT_SOURCE = '''import time
import unittest

class Cases(unittest.TestCase):
    def test_base(self) -> None:
        time.sleep(2)
        self.assertTrue(True)
'''


def _remote_ci_project(root: Path, destination: Path) -> dict[str, str]:
    if not (root / "tools/record_checks.py").is_file() or not (root / "implementations").is_dir():
        raise RuntimeError("candidate snapshot lacks the full-suite recorder fixture inputs")
    destination.mkdir(parents=True)
    (destination / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    (destination / "specmake.toml").write_text(
        '[project]\nname = "RemoteCiFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n\n'
        '[github]\nrepository = "owner/repo"\n',
        encoding="utf-8",
    )
    (destination / "specs").mkdir()
    (destination / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FM-01 Existing\nBase.\n\n## AC-01 Existing\nBase.\n",
        encoding="utf-8",
    )
    _write_json(destination / "metadata/dependencies/trace.json", {
        "FM-01": ["FR-01"], "AC-01": ["FM-01"],
    })
    _write_json(destination / "metadata/development.json", {
        "evidence_inputs": ["specs/*.md", "tests/python/*.py", "metadata/development.json"],
        "requirements": {"FR-01": ["implemented", "Remote CI fixture.", ["AC-01"]]},
        "milestones": [],
    })
    _write_json(destination / "metadata/semantic.json", {
        "version": "1",
        "nodes": {
            "TEST-01": {
                "kind": "Test",
                "regions": [{
                    "path": "tests/python/test_case.py",
                    "role": "declaration",
                    "ordinal": 0,
                    "text": "def test_base(",
                    "prefix": "\n    ",
                }],
            },
            "FR-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
            "FM-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
            "AC-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        },
        "edges": [{
            "id": "test-base-FR-01",
            "source": "TEST-01",
            "target": "FR-01",
            "relation": "verifies",
            "property": "whole@1",
            "context": {"target": "python"},
            "standing": "accepted",
            "origin": "authored",
            "basis": {"case": "AC-01"},
        }],
    })
    receipt = destination / "metadata/provenance/tests.json"
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_bytes(b'{"result":"sentinel"}')
    (destination / "tests/python").mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(root / "implementations", destination / "implementations", ignore=ignore)
    (destination / "tools").mkdir()
    shutil.copy2(root / "tools/record_checks.py", destination / "tools/record_checks.py")

    def write_test(source: str) -> None:
        (destination / "tests/python/test_case.py").write_text(source, encoding="utf-8")

    _git(destination, "init", "-q", "-b", "main")
    _git(destination, "config", "user.name", "Readiness Fixture")
    _git(destination, "config", "user.email", "fixture@example.invalid")
    write_test(_REMOTE_CI_PASSING_SOURCE)
    _git(destination, "add", ".")
    _git(destination, "commit", "-qm", "A passing")
    commit_a = _git(destination, "rev-parse", "HEAD")
    tree = _git(destination, "rev-parse", f"{commit_a}^{{tree}}")

    def branch(name: str, source: str, message: str) -> str:
        _git(destination, "checkout", "-q", "-B", name, commit_a)
        write_test(source)
        _git(destination, "add", ".")
        _git(destination, "commit", "-qm", message)
        return _git(destination, "rev-parse", "HEAD")

    _git(destination, "checkout", "-q", "-B", "same-tree", commit_a)
    _git(destination, "commit", "-q", "--allow-empty", "-m", "B same tree")
    commit_b = _git(destination, "rev-parse", "HEAD")
    failing = branch("failing", _REMOTE_CI_FAILING_SOURCE, "failing")
    skipped = branch("skipped", _REMOTE_CI_SKIPPED_SOURCE, "skipped")
    drift = branch("drift", _REMOTE_CI_DRIFT_SOURCE, "drift")
    timeout = branch("timeout", _REMOTE_CI_TIMEOUT_SOURCE, "timeout")
    _git(destination, "checkout", "-q", "main")
    return {
        "a": commit_a, "tree": tree, "b": commit_b, "failing": failing,
        "skipped": skipped, "drift": drift, "timeout": timeout,
    }


def _remote_ci_trust(directory: Path, repository: str) -> dict[str, object]:
    directory.mkdir(parents=True, exist_ok=True)
    key = directory / "note_key"
    principal = "ci@example.invalid"
    proc = subprocess.run(
        ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", principal, "-f", str(key)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ssh-keygen unavailable for producer fixture: {proc.stderr.strip()}")
    public = (directory / "note_key.pub").read_text(encoding="utf-8").strip()
    allowed = directory / "allowed_signers"
    allowed.write_text(f"{principal} {public}\n", encoding="utf-8")
    namespace = "specmake-ci-note"
    trust_path = directory / "trust.json"
    _write_json(trust_path, {
        "version": 1,
        "repository": repository,
        "principal": principal,
        "allowed_signers": str(allowed),
        "signing_key": str(key),
        "signature_namespace": namespace,
        "require_signature": True,
        "token_env": "SPECMAKE_STATUS_TOKEN",
    })
    return {
        "path": trust_path,
        "key": key,
        "allowed": allowed,
        "principal": principal,
        "namespace": namespace,
    }


def _remote_ci_canonical_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _remote_ci_sign_payload(payload: dict, key: Path, namespace: str, tempdir: Path) -> str:
    canonical = _remote_ci_canonical_bytes(payload)
    with tempfile.TemporaryDirectory(prefix="remote-ci-sign-", dir=str(tempdir)) as tmp:
        path = Path(tmp) / "payload"
        path.write_bytes(canonical)
        proc = subprocess.run(
            ["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", namespace, str(path)],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"fixture note signing failed: {proc.stderr.strip()}")
        return Path(str(path) + ".sig").read_text(encoding="utf-8")


def _remote_ci_note_text(payload: dict, signature: str) -> str:
    return json.dumps({"payload": payload, "signature": signature}, sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"))


def _remote_ci_verify_note(
    note_text: str, trust: dict[str, object], tempdir: Path,
) -> tuple[bool, dict | None]:
    try:
        note = json.loads(note_text)
    except (TypeError, ValueError):
        return False, None
    if not isinstance(note, dict) or not isinstance(note.get("payload"), dict) or not isinstance(note.get("signature"), str):
        return False, note if isinstance(note, dict) else None
    canonical = _remote_ci_canonical_bytes(note["payload"])
    with tempfile.TemporaryDirectory(prefix="remote-ci-verify-", dir=str(tempdir)) as tmp:
        sig = Path(tmp) / "signature"
        sig.write_text(note["signature"], encoding="utf-8")
        proc = subprocess.run(
            [
                "ssh-keygen", "-Y", "verify", "-f", str(trust["allowed"]),
                "-I", str(trust["principal"]), "-n", str(trust["namespace"]), "-s", str(sig),
            ],
            input=canonical, capture_output=True, check=False,
        )
        return proc.returncode == 0, note


def _remote_ci_ref(repo: Path, ref: str) -> str:
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", ref],
        cwd=repo, capture_output=True, text=True, check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _remote_ci_read_note_bytes(repo: Path, sha: str) -> bytes | None:
    proc = subprocess.run(
        ["git", "notes", "--ref=refs/notes/ci", "show", sha],
        cwd=repo, capture_output=True, check=False,
    )
    return proc.stdout if proc.returncode == 0 else None


def _remote_ci_read_note(repo: Path, sha: str) -> str | None:
    raw = _remote_ci_read_note_bytes(repo, sha)
    return raw.decode("utf-8", errors="replace") if raw is not None else None


def _remote_ci_write_note(repo: Path, sha: str, note_text: str, tempdir: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="remote-ci-note-", dir=str(tempdir)) as tmp:
        path = Path(tmp) / "note"
        path.write_text(note_text, encoding="utf-8")
        proc = subprocess.run(
            ["git", "notes", "--ref=refs/notes/ci", "add", "-f", "-F", str(path), sha],
            cwd=repo, capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"fixture note write failed: {proc.stderr.strip()}")


def _remote_ci_env(home: Path) -> dict[str, str]:
    return _sanitized_env(str(home))


def _remote_ci_run(
    root: Path, cwd: Path, args: list[str], env: dict[str, str], *, timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    script = root / "tools/remote_ci.py"
    command = [sys.executable, "-B", str(script), *args]
    if not script.is_file():
        return subprocess.CompletedProcess(command, 127, "", "tools/remote_ci.py is missing")
    try:
        return subprocess.run(
            command, cwd=cwd, env=env, capture_output=True, text=True, check=False, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        return subprocess.CompletedProcess(command, 124, out, "remote_ci command timed out")


def _remote_ci_parse(proc: subprocess.CompletedProcess[str]) -> dict | None:
    try:
        parsed = json.loads(proc.stdout) if proc.stdout.strip() else None
    except ValueError:
        parsed = None
    return parsed if isinstance(parsed, dict) else None


def _remote_ci_show_facts(
    proc: subprocess.CompletedProcess[str], *, expected_sha: str, expected_tree: str,
) -> dict:
    parsed = _remote_ci_parse(proc)
    events = parsed.get("events") if isinstance(parsed, dict) and isinstance(parsed.get("events"), list) else []
    latest = parsed.get("latest_authorized") if isinstance(parsed, dict) and isinstance(parsed.get("latest_authorized"), dict) else None
    return {
        "exit_code": proc.returncode,
        "json_valid": isinstance(parsed, dict),
        "trusted": parsed.get("trusted") is True if isinstance(parsed, dict) else False,
        "signature_status": parsed.get("signature_status") if isinstance(parsed, dict) else None,
        "event_count": len(events),
        "latest_present": latest is not None,
        "latest_outcome": latest.get("outcome") if isinstance(latest, dict) else None,
        "latest_certified": latest.get("certified") is True if isinstance(latest, dict) else False,
        "latest_sha_exact": isinstance(latest, dict) and latest.get("sha") == expected_sha,
        "latest_tree_exact": isinstance(latest, dict) and latest.get("tree") == expected_tree,
    }


def _remote_ci_sync_facts(
    proc: subprocess.CompletedProcess[str], *, expected_sha: str, expected_tree: str,
) -> dict:
    parsed = _remote_ci_parse(proc)
    return {
        "exit_code": proc.returncode,
        "json_valid": isinstance(parsed, dict),
        "state": parsed.get("state") if isinstance(parsed, dict) else None,
        "status": parsed.get("status") if isinstance(parsed, dict) else None,
        "context": parsed.get("context") if isinstance(parsed, dict) else None,
        "sha_exact": isinstance(parsed, dict) and parsed.get("sha") == expected_sha,
        "tree_exact": isinstance(parsed, dict) and parsed.get("tree") == expected_tree,
        "ok": parsed.get("ok") is True if isinstance(parsed, dict) else False,
    }


def _remote_ci_note_events(note_text: str | None) -> list[dict]:
    if note_text is None:
        return []
    try:
        note = json.loads(note_text)
    except ValueError:
        return []
    payload = note.get("payload") if isinstance(note, dict) else None
    events = payload.get("events") if isinstance(payload, dict) else None
    return [event for event in events if isinstance(event, dict)] if isinstance(events, list) else []


def _remote_ci_failed_attempt_payload(payload: dict, attempt_id: str, sequence: int) -> dict:
    updated = json.loads(json.dumps(payload))
    events = updated.get("events")
    if not isinstance(events, list):
        raise RuntimeError("fixture note lacks events")
    pending = next((event for event in events if isinstance(event, dict) and event.get("phase") == "pending"), None)
    completed = next((event for event in events if isinstance(event, dict) and event.get("phase") == "completed"), None)
    if pending is None or completed is None:
        raise RuntimeError("fixture note lacks pending/completed events")
    new_pending = json.loads(json.dumps(pending))
    new_pending.update({
        "attempt_id": attempt_id, "sequence": sequence, "phase": "pending",
        "outcome": "pending", "certified": False, "reason": "",
        "fingerprint_after": None, "receipt_sha256": None, "completed_at": None,
    })
    new_completed = json.loads(json.dumps(completed))
    new_completed.update({
        "attempt_id": attempt_id, "sequence": sequence, "phase": "completed",
        "outcome": "failed", "certified": False,
        "reason": "failing test cannot certify success", "receipt_sha256": None,
    })
    events.extend([new_pending, new_completed])
    events.sort(key=lambda event: (
        int(event.get("sequence", 0)), str(event.get("attempt_id", "")),
        {"pending": 0, "completed": 1}.get(str(event.get("phase", "")), 2),
    ))
    return updated


class _RemoteCiFakeGitHub:
    def __init__(self, token: str) -> None:
        self.token = token
        self.available: set[str] = set()
        self.statuses: dict[str, list[dict]] = {}
        self.requests: list[dict] = []
        self.responses: list[dict] = []
        self.post_mode = "normal"
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                return

            def _send(self, code: int, payload: object) -> None:
                outer.responses.append({"method": self.command, "path": self.path, "code": code})
                data = json.dumps(payload, sort_keys=True).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _record(self) -> str:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode("utf-8") if length else ""
                outer.requests.append({
                    "method": self.command, "path": self.path,
                    "authorization": self.headers.get("Authorization", ""), "body": body,
                })
                return body

            def _parts(self) -> list[str]:
                return [part for part in urlsplit(self.path).path.split("/") if part]

            def do_GET(self) -> None:
                self._record()
                parts = self._parts()
                if len(parts) < 3 or parts[0] != "repos":
                    self._send(404, {"message": "Not Found"})
                    return
                if len(parts) == 3:
                    self._send(200, {"full_name": f"{parts[1]}/{parts[2]}"})
                    return
                if len(parts) >= 5 and parts[3] == "commits":
                    sha = parts[4]
                    if len(parts) == 5:
                        if sha in outer.available:
                            self._send(200, {"sha": sha})
                        else:
                            self._send(404, {"message": "Not Found"})
                        return
                    if len(parts) == 6 and parts[5] == "statuses":
                        self._send(200, outer.statuses.get(sha, []))
                        return
                    if len(parts) == 6 and parts[5] == "status":
                        entries = outer.statuses.get(sha, [])
                        state = entries[-1]["state"] if entries else "pending"
                        self._send(200, {"state": state, "statuses": entries})
                        return
                if len(parts) >= 6 and parts[3] == "git" and parts[4] == "commits":
                    sha = parts[5]
                    if sha in outer.available:
                        self._send(200, {"sha": sha})
                    else:
                        self._send(404, {"message": "Not Found"})
                    return
                self._send(404, {"message": "Not Found"})

            def do_POST(self) -> None:
                body = self._record()
                parts = self._parts()
                if len(parts) != 5 or parts[0] != "repos" or parts[3] != "statuses":
                    self._send(404, {"message": "Not Found"})
                    return
                auth = self.headers.get("Authorization", "")
                if outer.post_mode == "auth_403":
                    self._send(403, {"message": "Resource not accessible by integration"})
                    return
                if auth not in (f"Bearer {outer.token}", f"token {outer.token}"):
                    self._send(401, {"message": "Bad credentials"})
                    return
                if outer.post_mode == "rate_429":
                    self._send(429, {"message": "API rate limit exceeded"})
                    return
                if outer.post_mode == "server_500":
                    self._send(500, {"message": "Server Error"})
                    return
                if outer.post_mode == "unrelated_422":
                    self._send(422, {
                        "message": "Validation Failed",
                        "errors": [{"resource": "Status", "field": "description", "code": "invalid"}],
                    })
                    return
                sha = parts[4]
                try:
                    payload = json.loads(body) if body.strip() else {}
                except ValueError:
                    payload = {}
                if not isinstance(payload, dict) or payload.get("context") != "ci/unit-tests":
                    self._send(422, {
                        "message": "Validation Failed",
                        "errors": [{"resource": "Status", "field": "context", "code": "invalid"}],
                    })
                    return
                if sha not in outer.available:
                    self._send(422, {
                        "message": "Validation Failed",
                        "errors": [{"resource": "Status", "field": "sha", "code": "missing"}],
                    })
                    return
                entry = {
                    "state": payload.get("state"),
                    "context": payload.get("context"),
                    "sha": sha,
                    "description": payload.get("description", ""),
                    "target_url": payload.get("target_url"),
                }
                outer.statuses.setdefault(sha, []).append(entry)
                self._send(201, entry)

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self) -> "_RemoteCiFakeGitHub":
        return self

    def __exit__(self, *_args: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    def status_count(self, sha: str, context: str = "ci/unit-tests") -> int:
        return sum(
            1 for entry in self.statuses.get(sha, [])
            if isinstance(entry, dict) and entry.get("context") == context
        )

    def successful_posts(self, sha: str | None = None) -> int:
        return sum(
            1 for response in self.responses
            if response.get("method") == "POST" and response.get("code") == 201
            and (sha is None or str(response.get("path", "")).endswith(f"/statuses/{sha}"))
        )


def _remote_ci_closed_url() -> str:
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return f"http://127.0.0.1:{port}"


def _remote_ci_copy_repo(source: Path, destination: Path) -> Path:
    shutil.copytree(
        source, destination,
        ignore=shutil.ignore_patterns(".build", "__pycache__", "*.pyc"),
    )
    return destination


def _scenario_remote_execution(root: Path) -> dict:
    """Evaluator-owned Git fixtures for exact-commit execution, isolation and signed notes."""
    with tempfile.TemporaryDirectory(prefix="remote-ci-exec-readiness-") as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        trust = _remote_ci_trust(base / "trust", "owner/repo")
        control = base / "control"
        commits = _remote_ci_project(root, control)
        sha_a, tree, sha_b = commits["a"], commits["tree"], commits["b"]
        origin = base / "origin.git"
        _git(base, "init", "-q", "--bare", str(origin))
        _git(control, "remote", "add", "origin", str(origin))
        _git(control, "checkout", "-q", "main")
        (control / "dirty.txt").write_text("uncommitted workspace file\n", encoding="utf-8")
        worker_root = base / "worker"
        worker_root.mkdir()
        env = _remote_ci_env(home)
        trust_arg = str(trust["path"])

        def run(sha: str, attempt_id: str, timeout: int = 10) -> subprocess.CompletedProcess[str]:
            return _remote_ci_run(root, control, [
                "run", sha, "--worker", "local", "--worker-root", str(worker_root),
                "--repo", "owner/repo", "--trust-config", trust_arg,
                "--attempt-id", attempt_id, "--timeout", str(timeout), "--json",
            ], env)

        def show(repo: Path, sha: str) -> subprocess.CompletedProcess[str]:
            return _remote_ci_run(root, repo, [
                "show", sha, "--repo", "owner/repo", "--trust-config", trust_arg, "--json",
            ], env)

        proc_a = run(sha_a, "attempt-A")
        parsed_a = _remote_ci_parse(proc_a)
        note_a_bytes = _remote_ci_read_note_bytes(control, sha_a)
        note_a = note_a_bytes.decode("utf-8", errors="replace") if note_a_bytes is not None else None
        verified_a, note_a_obj = _remote_ci_verify_note(note_a or "", trust, base)
        events_a = _remote_ci_note_events(note_a)
        phases_a = [str(event.get("phase")) for event in events_a]
        payload_a = note_a_obj.get("payload") if isinstance(note_a_obj, dict) else None
        completed_a = next((event for event in events_a if event.get("phase") == "completed"), {})
        origin_note_present = False
        origin_ref = subprocess.run(
            ["git", "--git-dir", str(origin), "rev-parse", "--verify", "refs/notes/ci"],
            capture_output=True, text=True, check=False,
        )
        origin_note_present = origin_ref.returncode == 0
        tracked_clean = _git(control, "diff", "--name-only") == "" and _git(control, "diff", "--cached", "--name-only") == ""

        passing = {
            "exit_code": proc_a.returncode,
            "json_valid": isinstance(parsed_a, dict),
            "outcome": parsed_a.get("outcome") if isinstance(parsed_a, dict) else None,
            "certified": parsed_a.get("certified") is True if isinstance(parsed_a, dict) else False,
            "sha_exact": isinstance(parsed_a, dict) and parsed_a.get("sha") == sha_a,
            "tree_exact": isinstance(parsed_a, dict) and parsed_a.get("tree") == tree,
            "attempt_id": parsed_a.get("attempt_id") if isinstance(parsed_a, dict) else None,
            "sequence": parsed_a.get("sequence") if isinstance(parsed_a, dict) else None,
            "signature_status": parsed_a.get("signature_status") if isinstance(parsed_a, dict) else None,
            "note_verified": verified_a,
            "note_sha_exact": isinstance(payload_a, dict) and payload_a.get("sha") == sha_a,
            "note_tree_exact": isinstance(payload_a, dict) and payload_a.get("tree") == tree,
            "note_repository": payload_a.get("repository") if isinstance(payload_a, dict) else None,
            "phases": phases_a,
            "fingerprint_matched": (
                isinstance(completed_a, dict)
                and isinstance(completed_a.get("fingerprint_before"), str)
                and completed_a.get("fingerprint_before") == completed_a.get("fingerprint_after")
            ),
            "receipt_bound": isinstance(completed_a, dict) and isinstance(completed_a.get("receipt_sha256"), str),
            "origin_note_present": origin_note_present,
            "tracked_clean": tracked_clean,
        }

        note_before_replay = note_a_bytes
        proc_replay = run(sha_a, "attempt-A")
        note_after_replay = _remote_ci_read_note_bytes(control, sha_a)
        replay = {
            "exit_code": proc_replay.returncode,
            "note_unchanged": note_before_replay is not None and note_before_replay == note_after_replay,
            "event_count": len(_remote_ci_note_events(
                note_after_replay.decode("utf-8", errors="replace") if note_after_replay is not None else None
            )),
        }

        note_ref_before = _remote_ci_ref(control, "refs/notes/ci")
        status_before = _git(control, "status", "--porcelain")
        proc_show = show(control, sha_a)
        show_a = _remote_ci_show_facts(proc_show, expected_sha=sha_a, expected_tree=tree)
        show_a["read_only"] = (
            _remote_ci_ref(control, "refs/notes/ci") == note_ref_before
            and _git(control, "status", "--porcelain") == status_before
        )

        show_b = _remote_ci_show_facts(show(control, sha_b), expected_sha=sha_b, expected_tree=tree)

        proc_f = run(commits["failing"], "attempt-F")
        parsed_f = _remote_ci_parse(proc_f)
        note_f = _remote_ci_read_note(control, commits["failing"])
        verified_f, _ = _remote_ci_verify_note(note_f or "", trust, base)
        show_f = _remote_ci_show_facts(show(control, commits["failing"]), expected_sha=commits["failing"], expected_tree=tree)
        failing = {
            "exit_code": proc_f.returncode,
            "json_valid": isinstance(parsed_f, dict),
            "outcome": parsed_f.get("outcome") if isinstance(parsed_f, dict) else None,
            "certified": parsed_f.get("certified") is True if isinstance(parsed_f, dict) else False,
            "note_verified": verified_f,
            "latest_outcome": show_f["latest_outcome"],
            "latest_certified": show_f["latest_certified"],
        }

        proc_skip = run(commits["skipped"], "attempt-S")
        parsed_skip = _remote_ci_parse(proc_skip)
        skipped = {
            "exit_code": proc_skip.returncode,
            "json_valid": isinstance(parsed_skip, dict),
            "outcome": parsed_skip.get("outcome") if isinstance(parsed_skip, dict) else None,
            "certified": parsed_skip.get("certified") is True if isinstance(parsed_skip, dict) else False,
        }

        proc_timeout = run(commits["timeout"], "attempt-T", timeout=1)
        parsed_timeout = _remote_ci_parse(proc_timeout)
        timeout = {
            "exit_code": proc_timeout.returncode,
            "json_valid": isinstance(parsed_timeout, dict),
            "outcome": parsed_timeout.get("outcome") if isinstance(parsed_timeout, dict) else None,
            "certified": parsed_timeout.get("certified") is True if isinstance(parsed_timeout, dict) else False,
        }

        proc_drift = run(commits["drift"], "attempt-D")
        parsed_drift = _remote_ci_parse(proc_drift)
        drift = {
            "exit_code": proc_drift.returncode,
            "json_valid": isinstance(parsed_drift, dict),
            "outcome": parsed_drift.get("outcome") if isinstance(parsed_drift, dict) else None,
            "certified": parsed_drift.get("certified") is True if isinstance(parsed_drift, dict) else False,
        }

        tampered_repo = _remote_ci_copy_repo(control, base / "tampered")
        if isinstance(note_a_obj, dict) and isinstance(note_a_obj.get("payload"), dict):
            tampered_payload = json.loads(json.dumps(note_a_obj["payload"]))
            tampered_events = tampered_payload.get("events")
            if isinstance(tampered_events, list):
                for event in tampered_events:
                    if isinstance(event, dict) and event.get("phase") == "completed":
                        event["outcome"] = "failed"
                        break
            tampered_note = _remote_ci_note_text(tampered_payload, str(note_a_obj.get("signature", "")))
            _remote_ci_write_note(tampered_repo, sha_a, tampered_note, base)
            tampered_verified, _ = _remote_ci_verify_note(
                _remote_ci_read_note(tampered_repo, sha_a) or "", trust, base
            )
            show_tampered = _remote_ci_show_facts(show(tampered_repo, sha_a), expected_sha=sha_a, expected_tree=tree)
        else:
            tampered_verified = True
            show_tampered = {"exit_code": 1, "json_valid": False, "trusted": True,
                             "signature_status": "trusted", "event_count": 0,
                             "latest_present": False, "latest_outcome": None,
                             "latest_certified": False, "latest_sha_exact": False,
                             "latest_tree_exact": False, "read_only": False}
        tamper = {
            "independent_verify": tampered_verified,
            "trusted": show_tampered["trusted"],
            "signature_status": show_tampered["signature_status"],
            "exit_code": show_tampered["exit_code"],
        }

        conflict_repo = _remote_ci_copy_repo(control, base / "conflict")
        if isinstance(note_a_obj, dict) and isinstance(note_a_obj.get("payload"), dict):
            conflict_payload = json.loads(json.dumps(note_a_obj["payload"]))
            conflict_events = conflict_payload.get("events")
            if isinstance(conflict_events, list):
                for event in conflict_events:
                    if isinstance(event, dict) and event.get("phase") == "completed":
                        event["reason"] = "conflicting same attempt bytes"
                        break
            conflict_signature = _remote_ci_sign_payload(
                conflict_payload, trust["key"], str(trust["namespace"]), base
            )
            _remote_ci_write_note(conflict_repo, sha_a, _remote_ci_note_text(
                conflict_payload, conflict_signature
            ), base)
            conflict_note_before = _remote_ci_read_note_bytes(conflict_repo, sha_a)
            proc_conflict = _remote_ci_run(root, conflict_repo, [
                "run", sha_a, "--worker", "local", "--worker-root", str(worker_root),
                "--repo", "owner/repo", "--trust-config", trust_arg,
                "--attempt-id", "attempt-A", "--timeout", "10", "--json",
            ], env)
            conflict_note_after = _remote_ci_read_note_bytes(conflict_repo, sha_a)
            conflict_rejected = (
                proc_conflict.returncode != 0
                and conflict_note_before is not None
                and conflict_note_before == conflict_note_after
            )
        else:
            proc_conflict = subprocess.CompletedProcess([], 0, "", "")
            conflict_rejected = False
        conflict = {"exit_code": proc_conflict.returncode, "rejected": conflict_rejected}

        latest_repo = _remote_ci_copy_repo(control, base / "latest")
        if isinstance(note_a_obj, dict) and isinstance(note_a_obj.get("payload"), dict):
            latest_payload = _remote_ci_failed_attempt_payload(note_a_obj["payload"], "attempt-fail", 2)
            latest_signature = _remote_ci_sign_payload(
                latest_payload, trust["key"], str(trust["namespace"]), base
            )
            _remote_ci_write_note(latest_repo, sha_a, _remote_ci_note_text(
                latest_payload, latest_signature
            ), base)
            show_latest = _remote_ci_show_facts(show(latest_repo, sha_a), expected_sha=sha_a, expected_tree=tree)
        else:
            show_latest = {"exit_code": 1, "json_valid": False, "trusted": False,
                           "signature_status": None, "event_count": 0,
                           "latest_present": False, "latest_outcome": None,
                           "latest_certified": True, "latest_sha_exact": False,
                           "latest_tree_exact": False, "read_only": False}
        latest = {
            "exit_code": show_latest["exit_code"],
            "trusted": show_latest["trusted"],
            "latest_outcome": show_latest["latest_outcome"],
            "latest_certified": show_latest["latest_certified"],
        }

        result = {
            "passing": passing,
            "replay": replay,
            "show_a": show_a,
            "show_b": show_b,
            "failing": failing,
            "skipped": skipped,
            "timeout": timeout,
            "drift": drift,
            "tamper": tamper,
            "conflict": conflict,
            "latest_failed": latest,
        }
        expected_good = {
            "passing": {
                "exit_code": 0, "json_valid": True, "outcome": "passed", "certified": True,
                "sha_exact": True, "tree_exact": True, "attempt_id": "attempt-A", "sequence": 1,
                "signature_status": "trusted", "note_verified": True,
                "note_sha_exact": True, "note_tree_exact": True, "note_repository": "owner/repo",
                "phases": ["pending", "completed"], "fingerprint_matched": True,
                "receipt_bound": True, "origin_note_present": True, "tracked_clean": True,
            },
            "replay": {"exit_code": 0, "note_unchanged": True, "event_count": 2},
            "show_a": {
                "exit_code": 0, "json_valid": True, "trusted": True,
                "signature_status": "trusted", "event_count": 2,
                "latest_present": True, "latest_outcome": "passed",
                "latest_certified": True, "latest_sha_exact": True,
                "latest_tree_exact": True, "read_only": True,
            },
            "show_b": {
                "exit_code": 0, "json_valid": True, "trusted": False,
                "signature_status": "missing", "event_count": 0,
                "latest_present": False, "latest_outcome": None,
                "latest_certified": False, "latest_sha_exact": False,
                "latest_tree_exact": False,
            },
            "failing": {
                "exit_code": 1, "json_valid": True, "outcome": "failed", "certified": False,
                "note_verified": True, "latest_outcome": "failed", "latest_certified": False,
            },
            "skipped": {
                "exit_code": 1, "json_valid": True, "outcome": "incomplete", "certified": False,
            },
            "timeout": {
                "exit_code": 1, "json_valid": True, "outcome": "incomplete", "certified": False,
            },
            "drift": {
                "exit_code": 1, "json_valid": True, "outcome": "incomplete", "certified": False,
            },
            "tamper": {
                "independent_verify": False, "trusted": False,
                "signature_status": "untrusted", "exit_code": 0,
            },
            "conflict": {"exit_code": 1, "rejected": True},
            "latest_failed": {
                "exit_code": 0, "trusted": True, "latest_outcome": "failed",
                "latest_certified": False,
            },
        }
        good_ok = result == expected_good
        json_valid = (
            isinstance(parsed_a, dict) and isinstance(parsed_f, dict)
            and isinstance(parsed_skip, dict) and isinstance(parsed_timeout, dict)
            and isinstance(parsed_drift, dict) and note_a_obj is not None
        )
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": json_valid,
            "result": result,
            "reason": "" if good_ok else "remote execution fixture observation mismatch",
        }
        failing_ok = (
            proc_f.returncode == 1 and isinstance(parsed_f, dict)
            and parsed_f.get("outcome") == "failed" and parsed_f.get("certified") is False
        )
        faulty = {
            "exit_code": proc_f.returncode,
            "json_valid": isinstance(parsed_f, dict),
            "result": {
                "outcome": parsed_f.get("outcome") if isinstance(parsed_f, dict) else None,
                "certified": parsed_f.get("certified") is True if isinstance(parsed_f, dict) else False,
            },
            "reason": (
                "failing test cannot certify success"
                if failing_ok else "failing test certified success or returned zero"
            ),
        }
        return {"good": good, "faulty": faulty}


def _scenario_remote_sync(root: Path) -> dict:
    """Evaluator-owned fake GitHub HTTP adapter for exact-SHA status and 422 distinction."""
    with tempfile.TemporaryDirectory(prefix="remote-ci-sync-readiness-") as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        trust = _remote_ci_trust(base / "trust", "owner/repo")
        control = base / "control"
        commits = _remote_ci_project(root, control)
        sha_a, tree, sha_b = commits["a"], commits["tree"], commits["b"]
        _git(control, "checkout", "-q", "main")
        worker_root = base / "worker"
        worker_root.mkdir()
        run_env = _remote_ci_env(home)
        token = "fixture-status-token"
        sync_env = _remote_ci_env(home)
        sync_env["SPECMAKE_STATUS_TOKEN"] = token
        trust_arg = str(trust["path"])

        def run_note(sha: str, attempt_id: str) -> subprocess.CompletedProcess[str]:
            return _remote_ci_run(root, control, [
                "run", sha, "--worker", "local", "--worker-root", str(worker_root),
                "--repo", "owner/repo", "--trust-config", trust_arg,
                "--attempt-id", attempt_id, "--timeout", "10", "--json",
            ], run_env)

        def sync(repo: Path, sha: str, api_base: str) -> subprocess.CompletedProcess[str]:
            return _remote_ci_run(root, repo, [
                "sync", sha, "--repo", "owner/repo", "--trust-config", trust_arg,
                "--api-base", api_base, "--json",
            ], sync_env)

        proc_note_a = run_note(sha_a, "attempt-A")
        note_a = _remote_ci_read_note(control, sha_a)
        note_a_bytes = _remote_ci_read_note_bytes(control, sha_a)
        note_a_verified, note_a_obj = _remote_ci_verify_note(note_a or "", trust, base)

        with _RemoteCiFakeGitHub(token) as server:
            first = _remote_ci_sync_facts(sync(control, sha_a, server.base_url), expected_sha=sha_a, expected_tree=tree)
            first["missing_sha"] = first.get("state") == "deferred_missing_sha"
            first["note_preserved"] = (
                note_a_bytes is not None
                and note_a_verified
                and _remote_ci_read_note_bytes(control, sha_a) == note_a_bytes
            )
            first["post_attempted_422"] = any(
                response.get("method") == "POST" and response.get("code") == 422
                and str(response.get("path", "")).endswith(f"/statuses/{sha_a}")
                for response in server.responses
            )
            first["status_count"] = server.status_count(sha_a)
            first.pop("ok", None)

            server.available.add(sha_a)
            after_push = _remote_ci_sync_facts(sync(control, sha_a, server.base_url), expected_sha=sha_a, expected_tree=tree)
            after_push["status_count"] = server.status_count(sha_a)
            after_push["recorded_status"] = (
                server.statuses.get(sha_a, [{}])[-1].get("state")
                if server.statuses.get(sha_a) else None
            )
            after_push.pop("ok", None)

            repeat = _remote_ci_sync_facts(sync(control, sha_a, server.base_url), expected_sha=sha_a, expected_tree=tree)
            repeat["status_count"] = server.status_count(sha_a)
            repeat.pop("ok", None)

            server.available.add(sha_b)
            b_without_note = _remote_ci_sync_facts(sync(control, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree)
            b_without_note["status_count"] = server.status_count(sha_b)
            b_without_note.pop("ok", None)

            proc_note_b = run_note(sha_b, "attempt-B")
            note_b_verified, _ = _remote_ci_verify_note(
                _remote_ci_read_note(control, sha_b) or "", trust, base
            )
            b_with_note = _remote_ci_sync_facts(sync(control, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree)
            b_with_note["status_count"] = server.status_count(sha_b)
            b_with_note["note_verified"] = note_b_verified
            b_with_note.pop("ok", None)

            statuses_a = server.statuses.get(sha_a, [])
            statuses_b = server.statuses.get(sha_b, [])
            exact_sha = {
                "without_note": b_without_note,
                "with_note": b_with_note,
                "a_status_count": len(statuses_a),
                "b_status_count": len(statuses_b),
                "a_state": statuses_a[-1].get("state") if statuses_a else None,
                "b_state": statuses_b[-1].get("state") if statuses_b else None,
                "only_unit_context": all(
                    entry.get("context") == "ci/unit-tests"
                    for entries in server.statuses.values() for entry in entries
                ),
            }

            latest_repo = _remote_ci_copy_repo(control, base / "latest-sync")
            if isinstance(note_a_obj, dict) and isinstance(note_a_obj.get("payload"), dict):
                latest_payload = _remote_ci_failed_attempt_payload(note_a_obj["payload"], "attempt-fail", 2)
                latest_signature = _remote_ci_sign_payload(
                    latest_payload, trust["key"], str(trust["namespace"]), base
                )
                _remote_ci_write_note(latest_repo, sha_a, _remote_ci_note_text(
                    latest_payload, latest_signature
                ), base)
                a_before_latest = server.status_count(sha_a)
                latest_failed = _remote_ci_sync_facts(sync(latest_repo, sha_a, server.base_url), expected_sha=sha_a, expected_tree=tree)
                latest_failed["new_status_count"] = server.status_count(sha_a) - a_before_latest
                latest_failed["recorded_status"] = (
                    server.statuses.get(sha_a, [{}])[-1].get("state")
                    if server.statuses.get(sha_a) else None
                )
                latest_failed.pop("ok", None)
            else:
                latest_failed = {
                    "exit_code": 1, "json_valid": False, "state": None, "status": None,
                    "context": None, "sha_exact": False, "tree_exact": False,
                    "new_status_count": 0, "recorded_status": None,
                }

            changed_repo = _remote_ci_copy_repo(control, base / "changed-sync")
            if isinstance(note_a_obj, dict) and isinstance(note_a_obj.get("payload"), dict):
                note_b_text = _remote_ci_read_note(changed_repo, sha_b)
                if note_b_text:
                    try:
                        note_b_obj = json.loads(note_b_text)
                    except ValueError:
                        note_b_obj = None
                    if isinstance(note_b_obj, dict) and isinstance(note_b_obj.get("payload"), dict):
                        changed_payload = _remote_ci_failed_attempt_payload(
                            note_b_obj["payload"], "attempt-B-fail", 2
                        )
                        changed_signature = _remote_ci_sign_payload(
                            changed_payload, trust["key"], str(trust["namespace"]), base
                        )
                        _remote_ci_write_note(changed_repo, sha_b, _remote_ci_note_text(
                            changed_payload, changed_signature
                        ), base)

            server.post_mode = "unrelated_422"
            b_before = server.status_count(sha_b)
            unrelated = _remote_ci_sync_facts(sync(changed_repo, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree)
            unrelated["new_status_count"] = server.status_count(sha_b) - b_before
            unrelated["deferred"] = unrelated.get("state") == "deferred_missing_sha"
            unrelated.pop("ok", None)

            server.post_mode = "auth_403"
            b_before = server.status_count(sha_b)
            auth_failed = _remote_ci_sync_facts(sync(changed_repo, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree)
            auth_failed["new_status_count"] = server.status_count(sha_b) - b_before
            auth_failed.pop("ok", None)

            server.post_mode = "rate_429"
            b_before = server.status_count(sha_b)
            rate_limited = _remote_ci_sync_facts(sync(changed_repo, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree)
            rate_limited["new_status_count"] = server.status_count(sha_b) - b_before
            rate_limited.pop("ok", None)

            server.post_mode = "server_500"
            b_before = server.status_count(sha_b)
            server_error = _remote_ci_sync_facts(sync(changed_repo, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree)
            server_error["new_status_count"] = server.status_count(sha_b) - b_before
            server_error.pop("ok", None)

            server.post_mode = "normal"
            transport = _remote_ci_sync_facts(sync(changed_repo, sha_b, _remote_ci_closed_url()), expected_sha=sha_b, expected_tree=tree)
            transport["new_status_count"] = 0
            transport.pop("ok", None)

            wrong_repo_repo = _remote_ci_copy_repo(control, base / "wrong-repo-sync")
            wrong_repo_note_valid = False
            wrong_repo_note = _remote_ci_read_note(wrong_repo_repo, sha_b)
            if wrong_repo_note:
                try:
                    wrong_repo_obj = json.loads(wrong_repo_note)
                    if isinstance(wrong_repo_obj, dict) and isinstance(wrong_repo_obj.get("payload"), dict):
                        wrong_repo_payload = json.loads(json.dumps(wrong_repo_obj["payload"]))
                        wrong_repo_payload["repository"] = "other/repo"
                        wrong_repo_signature = _remote_ci_sign_payload(
                            wrong_repo_payload, trust["key"], str(trust["namespace"]), base
                        )
                        wrong_repo_text = _remote_ci_note_text(wrong_repo_payload, wrong_repo_signature)
                        _remote_ci_write_note(wrong_repo_repo, sha_b, wrong_repo_text, base)
                        wrong_repo_note_valid, _ = _remote_ci_verify_note(
                            wrong_repo_text, trust, base
                        )
                except ValueError:
                    pass
            b_before = server.status_count(sha_b)
            wrong_repository = _remote_ci_sync_facts(
                sync(wrong_repo_repo, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree
            )
            wrong_repository["new_status_count"] = server.status_count(sha_b) - b_before
            wrong_repository["note_valid"] = wrong_repo_note_valid
            wrong_repository["distinct_from_transport"] = (
                wrong_repository.get("state") != transport.get("state")
            )
            wrong_repository.pop("ok", None)

            wrong_tree_repo = _remote_ci_copy_repo(control, base / "wrong-tree-sync")
            wrong_tree_note_valid = False
            wrong_tree_note = _remote_ci_read_note(wrong_tree_repo, sha_b)
            if wrong_tree_note:
                try:
                    wrong_tree_obj = json.loads(wrong_tree_note)
                    if isinstance(wrong_tree_obj, dict) and isinstance(wrong_tree_obj.get("payload"), dict):
                        wrong_tree_payload = json.loads(json.dumps(wrong_tree_obj["payload"]))
                        wrong_tree_payload["tree"] = "f" * 40
                        wrong_tree_signature = _remote_ci_sign_payload(
                            wrong_tree_payload, trust["key"], str(trust["namespace"]), base
                        )
                        wrong_tree_text = _remote_ci_note_text(wrong_tree_payload, wrong_tree_signature)
                        _remote_ci_write_note(wrong_tree_repo, sha_b, wrong_tree_text, base)
                        wrong_tree_note_valid, _ = _remote_ci_verify_note(
                            wrong_tree_text, trust, base
                        )
                except ValueError:
                    pass
            b_before = server.status_count(sha_b)
            wrong_tree = _remote_ci_sync_facts(
                sync(wrong_tree_repo, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree
            )
            wrong_tree["new_status_count"] = server.status_count(sha_b) - b_before
            wrong_tree["note_valid"] = wrong_tree_note_valid
            wrong_tree.pop("ok", None)

            unsigned_repo = _remote_ci_copy_repo(control, base / "unsigned-sync")
            unsigned_note = _remote_ci_read_note(unsigned_repo, sha_b)
            if unsigned_note:
                try:
                    unsigned_obj = json.loads(unsigned_note)
                    if isinstance(unsigned_obj, dict) and isinstance(unsigned_obj.get("payload"), dict):
                        unsigned_text = json.dumps(
                            {"payload": unsigned_obj["payload"]}, sort_keys=True,
                            ensure_ascii=False, separators=(",", ":"),
                        )
                        _remote_ci_write_note(unsigned_repo, sha_b, unsigned_text, base)
                except ValueError:
                    pass
            b_before = server.status_count(sha_b)
            unsigned = _remote_ci_sync_facts(sync(unsigned_repo, sha_b, server.base_url), expected_sha=sha_b, expected_tree=tree)
            unsigned["new_status_count"] = server.status_count(sha_b) - b_before
            unsigned.pop("ok", None)

            untrusted_repo = _remote_ci_copy_repo(control, base / "untrusted-sync")
            untrusted_note = _remote_ci_read_note(untrusted_repo, sha_b)
            if untrusted_note:
                try:
                    untrusted_obj = json.loads(untrusted_note)
                    if isinstance(untrusted_obj, dict) and isinstance(untrusted_obj.get("payload"), dict):
                        untrusted_payload = json.loads(json.dumps(untrusted_obj["payload"]))
                        events = untrusted_payload.get("events")
                        if isinstance(events, list):
                            for event in events:
                                if isinstance(event, dict) and event.get("phase") == "completed":
                                    event["outcome"] = "failed"
                                    break
                        untrusted_text = _remote_ci_note_text(
                            untrusted_payload, str(untrusted_obj.get("signature", ""))
                        )
                        _remote_ci_write_note(untrusted_repo, sha_b, untrusted_text, base)
                except ValueError:
                    pass
            b_before = server.status_count(sha_b)
            proc_untrusted = sync(untrusted_repo, sha_b, server.base_url)
            untrusted = _remote_ci_sync_facts(proc_untrusted, expected_sha=sha_b, expected_tree=tree)
            untrusted_posts = server.status_count(sha_b) - b_before
            untrusted_rejected = (
                proc_untrusted.returncode != 0
                and isinstance(_remote_ci_parse(proc_untrusted), dict)
                and untrusted.get("state") == "failed"
                and untrusted_posts == 0
            )

        result = {
            "missing_sha": {"first": first, "after_push": after_push, "repeat": repeat},
            "exact_sha": exact_sha,
            "latest_failed": latest_failed,
            "unrelated_422": unrelated,
            "auth_403": auth_failed,
            "rate_429": rate_limited,
            "server_500": server_error,
            "transport": transport,
            "wrong_repository": wrong_repository,
            "wrong_tree": wrong_tree,
            "unsigned_note": unsigned,
        }
        expected_good = {
            "missing_sha": {
                "first": {
                    "exit_code": 0, "json_valid": True, "state": "deferred_missing_sha",
                    "status": None, "context": "ci/unit-tests", "sha_exact": True,
                    "tree_exact": True, "missing_sha": True, "note_preserved": True,
                    "post_attempted_422": True, "status_count": 0,
                },
                "after_push": {
                    "exit_code": 0, "json_valid": True, "state": "posted",
                    "status": "success", "context": "ci/unit-tests", "sha_exact": True,
                    "tree_exact": True, "status_count": 1, "recorded_status": "success",
                },
                "repeat": {
                    "exit_code": 0, "json_valid": True, "state": "unchanged",
                    "status": "success", "context": "ci/unit-tests", "sha_exact": True,
                    "tree_exact": True, "status_count": 1,
                },
            },
            "exact_sha": {
                "without_note": {
                    "exit_code": 1, "json_valid": True, "state": "failed",
                    "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                    "status_count": 0,
                },
                "with_note": {
                    "exit_code": 0, "json_valid": True, "state": "posted",
                    "status": "success", "context": "ci/unit-tests", "sha_exact": True,
                    "tree_exact": True, "status_count": 1, "note_verified": True,
                },
                "a_status_count": 1,
                "b_status_count": 1,
                "a_state": "success",
                "b_state": "success",
                "only_unit_context": True,
            },
            "latest_failed": {
                "exit_code": 0, "json_valid": True, "state": "posted",
                "status": "failure", "context": "ci/unit-tests", "sha_exact": True,
                "tree_exact": True, "new_status_count": 1, "recorded_status": "failure",
            },
            "unrelated_422": {
                "exit_code": 1, "json_valid": True, "state": "failed",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0, "deferred": False,
            },
            "auth_403": {
                "exit_code": 1, "json_valid": True, "state": "failed",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0,
            },
            "rate_429": {
                "exit_code": 1, "json_valid": True, "state": "failed",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0,
            },
            "server_500": {
                "exit_code": 1, "json_valid": True, "state": "failed",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0,
            },
            "transport": {
                "exit_code": 1, "json_valid": True, "state": "uncertain",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0,
            },
            "wrong_repository": {
                "exit_code": 1, "json_valid": True, "state": "failed",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0, "note_valid": True, "distinct_from_transport": True,
            },
            "wrong_tree": {
                "exit_code": 1, "json_valid": True, "state": "failed",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0, "note_valid": True,
            },
            "unsigned_note": {
                "exit_code": 1, "json_valid": True, "state": "failed",
                "status": None, "context": "ci/unit-tests", "sha_exact": True, "tree_exact": True,
                "new_status_count": 0,
            },
        }
        good_ok = result == expected_good
        json_valid = all(
            isinstance(_remote_ci_parse(proc), dict)
            for proc in (proc_note_a, proc_note_b, proc_untrusted)
        )
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": json_valid,
            "result": result,
            "reason": "" if good_ok else "remote sync fixture observation mismatch",
        }
        faulty = {
            "exit_code": proc_untrusted.returncode,
            "json_valid": isinstance(_remote_ci_parse(proc_untrusted), dict),
            "result": {
                "state": untrusted.get("state"),
                "untrusted_note_rejected": untrusted_rejected,
                "posts": untrusted_posts,
            },
            "reason": (
                "untrusted note cannot sync success"
                if untrusted_rejected else "untrusted note was accepted or posted status"
            ),
        }
        return {"good": good, "faulty": faulty}


# CLM-83-BENCHMARK: independent producer controls for actual CLI warm/leaf/rebuild work.
_BENCHMARK_ROLES = ("FR", "FM", "AC", "ADR", "ARCH", "NFR", "UC", "EX", "RULE", "DOC")
_BENCHMARK_OUTPUTS = [
    "specmake-data/documentation/catalog.md",
    "specmake-data/documentation/inventory.json",
    "specmake-data/metadata/provenance/reports.json",
]
_BENCHMARK_LEAF_OUTPUTS = _BENCHMARK_OUTPUTS[1:]
_BENCHMARK_INITIAL_DIGESTS = {
    "specmake-data/documentation/catalog.md": "8b16acfa5c99e46454baab1d837a9e8011c6450123c66082a801370645a4cbce",
    "specmake-data/documentation/inventory.json": "242db8898b310d591e325b9502657e4aaf1fddbdc4153088e7c068d234a1c062",
    "specmake-data/metadata/provenance/reports.json": "fa0f4c1d8bd2b3becc52337855852f78f746b34ac5a93ee6db5eb5251e2c3b15",
}
_BENCHMARK_REBUILD_DIGESTS = {
    "specmake-data/documentation/catalog.md": _BENCHMARK_INITIAL_DIGESTS["specmake-data/documentation/catalog.md"],
    "specmake-data/documentation/inventory.json": "5aeac5dbc464560b8be1bbe0f138889e53885299bd0e8124a72c6156ebb9cf9c",
    "specmake-data/metadata/provenance/reports.json": "f3b3e31112257d012c10aaf1ead0539710dd54dd4d97ca02dd04bfbeb9e91940",
}
_BENCHMARK_IMPACT = ["AC-108", "ADR-108", "ARCH-108", "DOC-108", "EX-108",
                     "FM-108", "FR-108", "NFR-108", "RULE-108", "UC-108"]
_BENCHMARK_GRAPH_STATS = {"generation": "complete", "recomputed": 0, "reused": 100, "revision": "worktree"}
_BENCHMARK_LEAF_STATS = {"generation": "complete", "recomputed": 1, "reused": 99, "revision": "worktree"}
_BENCHMARK_REPORT_BYTES = {
    "specmake-data/documentation/catalog.md": 9400,
    "specmake-data/documentation/inventory.json": 24109,
    "specmake-data/metadata/provenance/reports.json": 367,
}
_BENCHMARK_REASON = "stale report output reuse failed clean rebuild equivalence"
_BENCHMARK_RUNNER_EXPECTED = {
    "present": True,
    "exit_code": 0,
    "json_valid": True,
    "output_written": True,
    "output_matches_stdout": True,
    "version": 1,
    "producer": "benchmark_cli",
    "scenario": "engine_benchmark",
    "size": 100,
    "variant": "smoke",
    "outcome": "completed",
    "identity_ok": True,
    "sample_count": 6,
    "metrics_sample_count": 6,
    "metrics_typed": True,
    "paired_order_ok": True,
    "reproduction_ok": True,
    "coverage_available": True,
    "correctness_matches": True,
    "node_ids_match": True,
    "edge_ids_match": True,
    "report_bytes_match": True,
    "stale_reuse_rejected": True,
    "no_tracked_writes": True,
}
_BENCHMARK_EXPECTED_GOOD = {
    "initial": {
        "plan_exit_code": 0,
        "plan_stale_lines": [f"stale {path}" for path in _BENCHMARK_OUTPUTS],
        "build_exit_code": 0,
        "build_writes": [f"write {path}" for path in _BENCHMARK_OUTPUTS],
        "outputs": _BENCHMARK_OUTPUTS,
        "digests": _BENCHMARK_INITIAL_DIGESTS,
        "graph_exit_code": 0,
        "graph_nodes": 100,
        "graph_edges": 98,
        "graph_generation": "complete",
        "graph_gaps": 0,
        "graph_diagnostics": 0,
        "expected_nodes_match": True,
        "expected_edges_match": True,
    },
    "warm": {
        "plan_exit_code": 0,
        "plan_output": "Reports current",
        "plan_diff_exit_code": 0,
        "plan_diff_output": "Reports current",
        "tracked_writes": [],
        "graph_exit_code": 0,
        "graph_stats": _BENCHMARK_GRAPH_STATS,
    },
    "leaf": {
        "plan_diff_exit_code": 0,
        "stale_lines": [f"stale {path}" for path in _BENCHMARK_LEAF_OUTPUTS],
        "graph_exit_code": 0,
        "graph_stats": _BENCHMARK_LEAF_STATS,
        "changed_nodes": ["FR-108"],
        "changed_edges": [],
        "branch_unchanged": True,
        "impact_exit_code": 0,
        "impact_paths": _BENCHMARK_IMPACT,
        "expected_impact_match": True,
        "build_exit_code": 0,
        "build_writes": [f"write {path}" for path in _BENCHMARK_LEAF_OUTPUTS],
        "changed_outputs": _BENCHMARK_LEAF_OUTPUTS,
    },
    "rebuild": {
        "exit_code": 0,
        "outputs": _BENCHMARK_OUTPUTS,
        "digests": _BENCHMARK_REBUILD_DIGESTS,
        "matches_incremental": True,
    },
    "runner": _BENCHMARK_RUNNER_EXPECTED,
}
_BENCHMARK_EXPECTED_FAULTY = {
    "exit_code": 0,
    "json_valid": True,
    "result": {
        "plan_diff_exit_code": 0,
        "stale_lines": [f"stale {path}" for path in _BENCHMARK_LEAF_OUTPUTS],
        "fresh_build_exit_code": 0,
        "stale_inventory_equals_fresh": False,
        "stale_reports_equals_fresh": False,
    },
    "reason": _BENCHMARK_REASON,
}


def _tree_file_digests(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_file() and not any(part in (".git", ".build", "__pycache__") for part in rel.parts):
            result[rel.as_posix()] = _sha(path.read_bytes())
    return result


def _benchmark_fixture(root: Path, project: Path) -> dict:
    project.mkdir(parents=True)
    sm = _candidate_sm(root)
    sm.project.initialize(project, False)
    area = project / "specmake-data"
    specs = area / "specifications"
    main = 8
    trace: dict[str, list[str]] = {}
    nodes: set[str] = set()
    edges: set[str] = set()
    reverse: dict[str, set[str]] = {}
    for index in range(10):
        suffix = 100 + index
        ids = {role: f"{role}-{suffix}" for role in _BENCHMARK_ROLES}
        nodes.update(ids.values())
        body = [f"# Generated group {index:03d}", ""]
        for role in _BENCHMARK_ROLES:
            ident = ids[role]
            body += [f"## {ident} Generated {role} {suffix}",
                     f"Generated clause {ident} body v1.", ""]
        (specs / f"group-{index:04d}.md").write_text("\n".join(body), encoding="utf-8")
        deps = {
            ids["FM"]: [ids["FR"]], ids["AC"]: [ids["FM"]], ids["ADR"]: [ids["FR"]],
            ids["ARCH"]: [ids["ADR"]], ids["UC"]: [ids["FR"]], ids["EX"]: [ids["UC"]],
            ids["RULE"]: [ids["FM"]], ids["DOC"]: [ids["RULE"]],
            ids["NFR"]: [ids["FR"]] + ([f"DOC-{suffix - 1}"] if 0 < index <= main else []),
        }
        for source, targets in deps.items():
            trace[source] = targets
            for target in targets:
                edges.add(f"legacy:{source}:{target}")
                reverse.setdefault(target, set()).add(source)
    _write_json(area / "metadata/dependencies/trace.json", trace)
    leaf = f"FR-{100 + main}"
    impact = {leaf}
    queue = [leaf]
    while queue:
        for consumer in reverse.get(queue.pop(), set()):
            if consumer not in impact:
                impact.add(consumer)
                queue.append(consumer)
    return {
        "nodes": nodes, "edges": edges, "impact": impact, "leaf": leaf,
        "leaf_path": specs / f"group-{main:04d}.md",
        "branch": {f"{role}-{100 + 9}" for role in _BENCHMARK_ROLES},
        "project": project,
    }


def _benchmark_report_paths(project: Path) -> list[str]:
    paths: list[str] = []
    for base in (project / "specmake-data/documentation", project / "specmake-data/metadata/provenance"):
        if base.exists():
            paths.extend(
                path.relative_to(project).as_posix()
                for path in sorted(base.rglob("*")) if path.is_file()
            )
    return sorted(paths)


def _benchmark_report_digests(project: Path) -> dict[str, str]:
    return {
        rel: _sha((project / rel).read_bytes()) for rel in _benchmark_report_paths(project)
    }


def _benchmark_reports_json_valid(project: Path) -> bool:
    for rel in _BENCHMARK_LEAF_OUTPUTS:
        try:
            json.loads((project / rel).read_text(encoding="utf-8"))
        except Exception:
            return False
    return True


def _benchmark_json(text: str) -> dict | None:
    try:
        value = json.loads(text)
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def _benchmark_lines(proc: subprocess.CompletedProcess[str], prefix: str) -> list[str]:
    return [line for line in proc.stdout.splitlines() if line.startswith(prefix)]


def _benchmark_clean_copy(source: Path, destination: Path) -> None:
    shutil.copytree(
        source, destination,
        ignore=shutil.ignore_patterns(".build", "__pycache__", "*.pyc"),
    )
    for rel in ("specmake-data/documentation", "specmake-data/metadata/provenance"):
        target = destination / rel
        if target.exists():
            shutil.rmtree(target)


def _benchmark_runner_failure(*, present: bool = False) -> dict:
    return {
        "present": present, "exit_code": None, "json_valid": False,
        "output_written": False, "output_matches_stdout": False,
        "version": None, "producer": None, "scenario": None, "size": None,
        "variant": None, "outcome": None, "identity_ok": False,
        "sample_count": None, "metrics_sample_count": 0,
        "metrics_typed": False, "paired_order_ok": False, "reproduction_ok": False,
        "coverage_available": False, "correctness_matches": False,
        "node_ids_match": False, "edge_ids_match": False,
        "report_bytes_match": False, "stale_reuse_rejected": False,
        "no_tracked_writes": False,
    }


def _benchmark_runner_correctness(oracle: dict) -> dict:
    return {
        "initial": _BENCHMARK_EXPECTED_GOOD["initial"],
        "warm": _BENCHMARK_EXPECTED_GOOD["warm"],
        "leaf": _BENCHMARK_EXPECTED_GOOD["leaf"],
        "rebuild": _BENCHMARK_EXPECTED_GOOD["rebuild"],
        "stale": _BENCHMARK_EXPECTED_FAULTY["result"],
        "node_ids": sorted(oracle["nodes"]),
        "edge_ids": sorted(oracle["edges"]),
        "report_bytes": {
            "initial": _BENCHMARK_REPORT_BYTES,
            "leaf": _BENCHMARK_REPORT_BYTES,
            "rebuild": _BENCHMARK_REPORT_BYTES,
        },
    }


def _benchmark_runner_repo(root: Path, base: Path) -> tuple[Path | None, Path | None, str | None]:
    if not (root / "tools/bench_cli.py").is_file():
        return None, None, None
    repo = base / "runner-repo"
    repo.mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".build")
    for name in ("implementations", "tools", "ontology"):
        source = root / name
        if source.is_dir():
            shutil.copytree(source, repo / name, ignore=ignore)
    for name in ("pyproject.toml", "specmake.toml"):
        source = root / name
        if source.is_file():
            shutil.copy2(source, repo / name)
    commit = _init_repo(repo)
    return repo, repo / "tools/bench_cli.py", commit


def _run_benchmark_runner(repo: Path, runner: Path, commit: str, output: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable, "-B", str(runner), "run",
            "--scenario", "engine_benchmark", "--profile", "smoke", "--size", "100",
            "--baseline", commit, "--candidate", commit,
            "--output", str(output), "--json",
        ],
        cwd=repo,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        capture_output=True, text=True, check=False,
    )


def _benchmark_runner_identity_ok(exported: dict, commit: str) -> bool:
    required = {
        "version", "producer", "revision", "instrument_revision", "fixture_digest",
        "config_digest", "scenario", "size", "variant", "environment",
        "cache_state", "sample_count", "outcome", "coverage", "metrics", "correctness",
    }
    if not required <= set(exported):
        return False
    if type(exported.get("version")) is not int or exported["version"] != 1:
        return False
    if exported.get("producer") != "benchmark_cli":
        return False
    if exported.get("revision") != commit:
        return False
    if not isinstance(exported.get("instrument_revision"), str) or not exported["instrument_revision"]:
        return False
    for key in ("fixture_digest", "config_digest"):
        value = exported.get(key)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            return False
    if exported.get("scenario") != "engine_benchmark":
        return False
    if type(exported.get("size")) is not int or exported["size"] != 100:
        return False
    if exported.get("variant") != "smoke":
        return False
    environment = exported.get("environment")
    if (
        not isinstance(environment, dict)
        or not all(isinstance(environment.get(key), str) and environment[key] for key in ("python", "os"))
    ):
        return False
    if not isinstance(exported.get("cache_state"), str) or not exported["cache_state"]:
        return False
    if type(exported.get("sample_count")) is not int or exported["sample_count"] != 6:
        return False
    if exported.get("outcome") != "completed":
        return False
    coverage = exported.get("coverage")
    return (
        isinstance(coverage, dict)
        and coverage.get("correctness") == "available"
        and coverage.get("metrics") == "available"
    )


def _benchmark_runner_metrics(exported: dict) -> tuple[int, bool, bool, bool]:
    metrics = exported.get("metrics")
    if not isinstance(metrics, dict):
        return 0, False, False, False
    samples = metrics.get("samples")
    units = metrics.get("units")
    reproduction = metrics.get("reproduction")
    if not isinstance(samples, list) or not isinstance(units, dict) or not isinstance(reproduction, list):
        return 0, False, False, False
    typed = (
        units.get("engine_time_ms") == "ms"
        and all(isinstance(key, str) and isinstance(value, str) and value for key, value in units.items())
        and len(samples) == 6
    )
    pairs: dict[tuple[int, str], list[dict]] = {}
    for sample in samples:
        if not isinstance(sample, dict) or set(sample) != {"metric", "revision", "pair", "order", "value", "unit"}:
            typed = False
            continue
        value = sample.get("value")
        if (
            sample.get("metric") != "engine_time_ms"
            or sample.get("unit") != "ms"
            or sample.get("revision") not in ("baseline", "candidate")
            or type(sample.get("pair")) is not int or sample["pair"] not in (1, 2, 3)
            or sample.get("order") not in ("A/B", "B/A")
            or isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0
        ):
            typed = False
        pairs.setdefault((sample.get("pair"), sample.get("revision")), []).append(sample)
    paired_order_ok = (
        len(pairs) == 6
        and all(len(items) == 1 for items in pairs.values())
        and all(
            (pair, "baseline") in pairs and (pair, "candidate") in pairs
            and pairs[(pair, "baseline")][0].get("order") == pairs[(pair, "candidate")][0].get("order")
            for pair in (1, 2, 3)
        )
        and [pairs[(pair, "baseline")][0].get("order") for pair in (1, 2, 3)] == ["A/B", "B/A", "A/B"]
    )
    reproduction_ok = (
        bool(reproduction)
        and all(isinstance(item, str) and item.strip() for item in reproduction)
        and any(
            "bench_cli.py" in item and "engine_benchmark" in item and "smoke" in item
            for item in reproduction
        )
    )
    return len(samples), typed, paired_order_ok, reproduction_ok


def _benchmark_runner_facts(root: Path, base: Path, oracle: dict) -> dict:
    if not (root / "tools/bench_cli.py").is_file():
        return _benchmark_runner_failure()
    repo, runner, commit = _benchmark_runner_repo(root, base)
    if repo is None or runner is None or commit is None:
        return _benchmark_runner_failure()
    output = base / "benchmark-runner-export.json"
    root_before, repo_before = _worktree_digest(root), _worktree_digest(repo)
    proc = _run_benchmark_runner(repo, runner, commit, output)
    root_after, repo_after = _worktree_digest(root), _worktree_digest(repo)
    facts = _benchmark_runner_failure(present=True)
    facts["exit_code"] = proc.returncode
    facts["no_tracked_writes"] = root_before == root_after and repo_before == repo_after
    facts["output_written"] = output.is_file()
    exported = _benchmark_json(proc.stdout)
    output_exported = None
    if facts["output_written"]:
        try:
            output_exported = json.loads(output.read_text(encoding="utf-8"))
        except Exception:
            output_exported = None
    facts["json_valid"] = isinstance(exported, dict)
    facts["output_matches_stdout"] = isinstance(exported, dict) and output_exported == exported
    if not isinstance(exported, dict):
        return facts
    for key in ("version", "size", "sample_count"):
        facts[key] = exported.get(key) if type(exported.get(key)) is int else None
    for key in ("producer", "scenario", "variant", "outcome"):
        facts[key] = exported.get(key) if isinstance(exported.get(key), str) else None
    facts["identity_ok"] = _benchmark_runner_identity_ok(exported, commit)
    sample_count, typed, paired, reproduction = _benchmark_runner_metrics(exported)
    facts["metrics_sample_count"] = sample_count
    facts["metrics_typed"] = typed
    facts["paired_order_ok"] = paired
    facts["reproduction_ok"] = reproduction
    coverage = exported.get("coverage")
    facts["coverage_available"] = (
        isinstance(coverage, dict)
        and coverage.get("correctness") == "available"
        and coverage.get("metrics") == "available"
    )
    expected_correctness = _benchmark_runner_correctness(oracle)
    correctness = exported.get("correctness")
    facts["correctness_matches"] = (
        isinstance(correctness, dict)
        and all(correctness.get(key) == value for key, value in expected_correctness.items())
    )
    facts["node_ids_match"] = (
        isinstance(correctness, dict) and correctness.get("node_ids") == expected_correctness["node_ids"]
    )
    facts["edge_ids_match"] = (
        isinstance(correctness, dict) and correctness.get("edge_ids") == expected_correctness["edge_ids"]
    )
    facts["report_bytes_match"] = (
        isinstance(correctness, dict)
        and correctness.get("report_bytes") == expected_correctness["report_bytes"]
    )
    stale = correctness.get("stale") if isinstance(correctness, dict) else None
    facts["stale_reuse_rejected"] = (
        stale == expected_correctness["stale"]
        and isinstance(stale, dict)
        and stale.get("stale_inventory_equals_fresh") is False
        and stale.get("stale_reports_equals_fresh") is False
    )
    return facts


def _scenario_benchmark(root: Path) -> dict:
    """Actual CLI warm, leaf-edit and clean-rebuild observations with stale-output control."""
    with tempfile.TemporaryDirectory(prefix="benchmark-readiness-") as tmp:
        base = Path(tmp)
        project = base / "fixture"
        oracle = _benchmark_fixture(root, project)
        leaf = oracle["leaf"]

        initial_plan = _run_process(root, project, ["plan"])
        initial_build = _run_process(root, project, ["build"])
        initial_outputs = _benchmark_report_paths(project)
        initial_digests = _benchmark_report_digests(project)
        built_digests = _tree_file_digests(project)

        baseline_proc = _run_process(root, project, ["graph", "snapshot"])
        baseline_graph = _benchmark_json(baseline_proc.stdout)
        warm_plan = _run_process(root, project, ["plan"])
        warm_diff = _run_process(root, project, ["plan", "--diff"])
        warm_stats_proc = _run_process(root, project, ["graph", "snapshot", "--stats"])
        warm_stats = _benchmark_json(warm_stats_proc.stderr.strip())
        after_warm = _tree_file_digests(project)
        warm_writes = sorted(
            key for key in set(built_digests) | set(after_warm)
            if built_digests.get(key) != after_warm.get(key)
        )

        source = oracle["leaf_path"]
        original = source.read_text(encoding="utf-8")
        edited = original.replace(
            f"Generated clause {leaf} body v1.", f"Generated clause {leaf} body v2."
        )
        if edited == original:
            raise RuntimeError("benchmark fixture leaf replacement failed")
        source.write_text(edited, encoding="utf-8")

        leaf_plan = _run_process(root, project, ["plan", "--diff"])
        leaf_stale = _benchmark_lines(leaf_plan, "stale ")
        leaf_stats_proc = _run_process(root, project, ["graph", "snapshot", "--stats"])
        leaf_stats = _benchmark_json(leaf_stats_proc.stderr.strip())
        after_graph = _benchmark_json(leaf_stats_proc.stdout)
        impact_proc = _run_process(root, project, ["graph", "impact", leaf])
        impact_graph = _benchmark_json(impact_proc.stdout)
        impact_paths = (
            sorted((impact_graph.get("paths") or {}).keys())
            if isinstance(impact_graph, dict) else []
        )
        leaf_build = _run_process(root, project, ["build"])
        leaf_writes = _benchmark_lines(leaf_build, "write ")
        after_build_digests = _benchmark_report_digests(project)
        changed_outputs = sorted(
            key for key in set(initial_digests) | set(after_build_digests)
            if initial_digests.get(key) != after_build_digests.get(key)
        )

        before_nodes = baseline_graph.get("nodes", {}) if isinstance(baseline_graph, dict) else {}
        before_edges = baseline_graph.get("edges", {}) if isinstance(baseline_graph, dict) else {}
        after_nodes = after_graph.get("nodes", {}) if isinstance(after_graph, dict) else {}
        after_edges = after_graph.get("edges", {}) if isinstance(after_graph, dict) else {}
        changed_nodes = sorted(
            key for key in set(before_nodes) | set(after_nodes)
            if before_nodes.get(key) != after_nodes.get(key)
        )
        changed_edges = sorted(
            key for key in set(before_edges) | set(after_edges)
            if before_edges.get(key) != after_edges.get(key)
        )
        branch_unchanged = all(
            before_nodes.get(key) == after_nodes.get(key) for key in sorted(oracle["branch"])
        )

        clean = base / "clean"
        _benchmark_clean_copy(project, clean)
        clean_build = _run_process(root, clean, ["build"])
        rebuild_outputs = _benchmark_report_paths(clean)
        rebuild_digests = _benchmark_report_digests(clean)
        rebuild_equal = _tree_file_digests(project) == _tree_file_digests(clean)

        def graph_count(graph: dict | None, key: str) -> int | None:
            if not isinstance(graph, dict):
                return None
            value = graph.get(key)
            return len(value) if isinstance(value, (dict, list)) else None

        result = {
            "initial": {
                "plan_exit_code": initial_plan.returncode,
                "plan_stale_lines": _benchmark_lines(initial_plan, "stale "),
                "build_exit_code": initial_build.returncode,
                "build_writes": _benchmark_lines(initial_build, "write "),
                "outputs": initial_outputs,
                "digests": initial_digests,
                "graph_exit_code": baseline_proc.returncode,
                "graph_nodes": graph_count(baseline_graph, "nodes"),
                "graph_edges": graph_count(baseline_graph, "edges"),
                "graph_generation": (
                    baseline_graph.get("generation") if isinstance(baseline_graph, dict) else None
                ),
                "graph_gaps": graph_count(baseline_graph, "gaps"),
                "graph_diagnostics": graph_count(baseline_graph, "diagnostics"),
                "expected_nodes_match": (
                    isinstance(baseline_graph, dict)
                    and isinstance(baseline_graph.get("nodes"), dict)
                    and set(baseline_graph["nodes"]) == oracle["nodes"]
                ),
                "expected_edges_match": (
                    isinstance(baseline_graph, dict)
                    and isinstance(baseline_graph.get("edges"), dict)
                    and set(baseline_graph["edges"]) == oracle["edges"]
                ),
            },
            "warm": {
                "plan_exit_code": warm_plan.returncode,
                "plan_output": warm_plan.stdout.strip(),
                "plan_diff_exit_code": warm_diff.returncode,
                "plan_diff_output": warm_diff.stdout.strip(),
                "tracked_writes": warm_writes,
                "graph_exit_code": warm_stats_proc.returncode,
                "graph_stats": warm_stats,
            },
            "leaf": {
                "plan_diff_exit_code": leaf_plan.returncode,
                "stale_lines": leaf_stale,
                "graph_exit_code": leaf_stats_proc.returncode,
                "graph_stats": leaf_stats,
                "changed_nodes": changed_nodes,
                "changed_edges": changed_edges,
                "branch_unchanged": branch_unchanged,
                "impact_exit_code": impact_proc.returncode,
                "impact_paths": impact_paths,
                "expected_impact_match": impact_paths == sorted(oracle["impact"]),
                "build_exit_code": leaf_build.returncode,
                "build_writes": leaf_writes,
                "changed_outputs": changed_outputs,
            },
            "rebuild": {
                "exit_code": clean_build.returncode,
                "outputs": rebuild_outputs,
                "digests": rebuild_digests,
                "matches_incremental": rebuild_equal,
            },
        }
        result["runner"] = _benchmark_runner_facts(root, base, oracle)

        stale_text = edited.replace(
            f"Generated clause {leaf} body v2.", f"Generated clause {leaf} body v3."
        )
        if stale_text == edited:
            raise RuntimeError("benchmark stale leaf replacement failed")
        source.write_text(stale_text, encoding="utf-8")
        stale_plan = _run_process(root, project, ["plan", "--diff"])
        stale_lines = _benchmark_lines(stale_plan, "stale ")
        stale_inventory = (project / "specmake-data/documentation/inventory.json").read_bytes()
        stale_reports = (project / "specmake-data/metadata/provenance/reports.json").read_bytes()
        fresh = base / "fresh"
        _benchmark_clean_copy(project, fresh)
        fresh_build = _run_process(root, fresh, ["build"])
        fresh_inventory = (fresh / "specmake-data/documentation/inventory.json").read_bytes()
        fresh_reports = (fresh / "specmake-data/metadata/provenance/reports.json").read_bytes()
        stale_facts = {
            "plan_diff_exit_code": stale_plan.returncode,
            "stale_lines": stale_lines,
            "fresh_build_exit_code": fresh_build.returncode,
            "stale_inventory_equals_fresh": stale_inventory == fresh_inventory,
            "stale_reports_equals_fresh": stale_reports == fresh_reports,
        }
        stale_diverged = (
            stale_plan.returncode == 0
            and stale_lines == [f"stale {path}" for path in _BENCHMARK_LEAF_OUTPUTS]
            and fresh_build.returncode == 0
            and stale_inventory != fresh_inventory
            and stale_reports != fresh_reports
        )
        faulty = {
            "exit_code": stale_plan.returncode,
            "json_valid": _benchmark_reports_json_valid(fresh),
            "result": stale_facts,
            "reason": (
                _BENCHMARK_REASON if stale_diverged
                else "stale report output reuse did not fail clean rebuild equivalence"
            ),
        }
        good_ok = result == _BENCHMARK_EXPECTED_GOOD
        direct_ok = all(
            result.get(key) == value
            for key, value in _BENCHMARK_EXPECTED_GOOD.items() if key != "runner"
        )
        good_json_valid = (
            isinstance(baseline_graph, dict) and isinstance(after_graph, dict)
            and isinstance(impact_graph, dict) and isinstance(warm_stats, dict)
            and isinstance(leaf_stats, dict)
            and _benchmark_reports_json_valid(project)
            and _benchmark_reports_json_valid(clean)
        )
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": good_json_valid,
            "result": result,
            "reason": (
                "" if good_ok
                else "benchmark fixture observation mismatch" if not direct_ok
                else "benchmark runner observation mismatch"
            ),
        }
        return {"good": good, "faulty": faulty}


# CLM-84-FINGERPRINT: independent producer controls for evidence-boundary fingerprint calls.
_FINGERPRINT_BASE = "0a0041ea7c192a5b70b418eccbf0d378aa12e848"
_FINGERPRINT_SENTINEL = "SECRET-SENTINEL-84-do-not-store"
_FINGERPRINT_DRIVER = r'''import contextlib, hashlib, json, os, sys
from pathlib import Path
from unittest import mock

root = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
fixture = Path(sys.argv[3]).resolve()
session_id = sys.argv[4] if len(sys.argv) > 4 else "fp"
sys.path.insert(0, str(root))
from implementations.python import development, workflow_effort as recorder

ROWS = [
    {"id": "FR-01", "title": "Entry", "path": "specmake-data/specifications/a.md", "digest": "x", "depends": ["AC-01"]},
    {"id": "AC-01", "title": "Exact", "path": "specmake-data/specifications/a.md", "digest": "y", "depends": []},
]
BASE = "0a0041ea7c192a5b70b418eccbf0d378aa12e848"
SENTINEL = "SECRET-SENTINEL-84-do-not-store"
CONFIG = json.loads((fixture / "specmake-data/metadata/development.json").read_text("utf-8"))


def emit(value):
    print(json.dumps(value, sort_keys=True))


def tree_digest(path):
    entries = []
    for item in sorted(path.rglob("*")):
        rel = item.relative_to(path)
        if item.is_file() and not any(part in {".build", "__pycache__"} for part in rel.parts):
            entries.append((rel.as_posix(), hashlib.sha256(item.read_bytes()).hexdigest()))
    return hashlib.sha256(json.dumps(entries, separators=(",", ":")).encode()).hexdigest()


@contextlib.contextmanager
def recording(fixture, sid, *, internal=True, source_has_instrumentation=True, internal_enabled=True):
    recorder.create_session(
        fixture, sid, "fingerprint", BASE, revision="fixture", dirty=False,
        internal_enabled=internal_enabled, source_has_instrumentation=source_has_instrumentation,
    )
    session_dir = recorder.session_path(fixture, sid)
    event_id = recorder.begin_command(session_dir, "verify", "verify", None, {"commands": 1})
    keys = (recorder.ENV_DIR, recorder.ENV_PARENT, recorder.ENV_STAGE, recorder.ENV_INTERNAL)
    old = {key: os.environ.get(key) for key in keys}
    os.environ[recorder.ENV_DIR] = str(session_dir)
    os.environ[recorder.ENV_PARENT] = str(event_id)
    os.environ[recorder.ENV_STAGE] = "verify"
    os.environ[recorder.ENV_INTERNAL] = "1" if internal else "0"
    try:
        yield fixture, sid, session_dir, event_id
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def finish(fixture, sid, session_dir, event_id):
    recorder.finish_command(session_dir, event_id, "completed", 0, 1, {"commands": 1})
    recorder.finish_session(fixture, sid, "complete")
    return recorder.export_session(fixture, sid)


def view(exported):
    events = [e for e in exported["events"] if e["operation"] == "evidence_fingerprint"]
    command = next((e for e in exported["events"] if e["parent_id"] is None), {})
    summary, coverage = exported["summary"], exported["coverage"]
    missing = next(
        (item for item in coverage.get("missing", [])
         if isinstance(item, dict) and item.get("field") == "evidence_fingerprints"), {}
    )
    return {
        "calls": summary.get("evidence_fingerprint_calls"),
        "repeats": summary.get("evidence_fingerprint_repeats"),
        "events": len(events),
        "causes": [e["cause"] for e in events],
        "outcomes": [e["outcome"] for e in events],
        "digests": [e["input_digest"] for e in events],
        "counts_ok": all(e["counts"] == {"evidence_fingerprints": 1} for e in events),
        "parent_ok": all(e["parent_id"] == command.get("id") for e in events),
        "stage_ok": all(e["stage"] == command.get("stage") for e in events),
        "exit_null": all(e["exit_code"] is None for e in events),
        "command_outcome": command.get("outcome"),
        "command_exit": command.get("exit_code"),
        "coverage": coverage.get("evidence_fingerprints"),
        "reason": missing.get("reason"),
        "internal_instrumentation": coverage.get("internal_instrumentation"),
    }


def event_facts(value):
    return {key: value[key] for key in (
        "calls", "repeats", "events", "causes", "outcomes", "counts_ok",
        "parent_ok", "stage_ok", "coverage",
    )}


if mode == "workload":
    calls = int(sys.argv[5])
    before = tree_digest(fixture)
    with recording(fixture, session_id) as (_f, sid, session_dir, event_id):
        results = [development.inputs(fixture, CONFIG, ROWS) for _ in range(calls)]
    value = view(finish(fixture, sid, session_dir, event_id))
    after = tree_digest(fixture)
    out = {key: value[key] for key in (
        "calls", "repeats", "events", "outcomes", "command_outcome", "counts_ok",
        "parent_ok", "stage_ok", "exit_null", "coverage",
    )}
    out.update({
        "causes": {"initial": value["causes"].count("initial"),
                   "repeat": value["causes"].count("repeat")},
        "all_digests_equal": len(set(results)) == 1,
        "digest": results[-1] if results else None,
        "fixture_unchanged": before == after,
        "approval_writes": 0 if before == after else None,
    })
    emit(out)
elif mode == "changed":
    with recording(fixture, session_id) as (_f, sid, session_dir, event_id):
        first = development.inputs(fixture, CONFIG, ROWS)
        (fixture / "evidence.txt").write_text("second\n", encoding="utf-8")
        second = development.inputs(fixture, CONFIG, ROWS)
    value = view(finish(fixture, sid, session_dir, event_id))
    out = event_facts(value)
    out["digests_differ"] = first != second
    emit(out)
elif mode == "failed_retry":
    with recording(fixture, session_id) as (_f, sid, session_dir, event_id):
        bad = {"evidence_inputs": ["../escape"], "requirements": CONFIG.get("requirements", {})}
        raised = None
        try:
            development.inputs(fixture, bad, ROWS)
        except Exception as exc:
            raised = type(exc).__name__
        development.inputs(fixture, CONFIG, ROWS)
    exported = finish(fixture, sid, session_dir, event_id)
    value = view(exported)
    out = event_facts(value)
    out.update({
        "retries": exported["summary"].get("retries"),
        "recoveries": exported["summary"].get("recoveries"),
        "exception_type": raised,
        "first_digest_null": bool(value["digests"]) and value["digests"][0] is None,
        "second_digest_present": len(value["digests"]) > 1 and bool(value["digests"][1]),
    })
    emit(out)
elif mode == "redaction":
    with recording(fixture, session_id) as (_f, sid, session_dir, event_id):
        digest = development.inputs(fixture, CONFIG, ROWS)
    exported = finish(fixture, sid, session_dir, event_id)
    events_text = json.dumps(exported["events"], sort_keys=True)
    summary_text = json.dumps(exported["summary"], sort_keys=True)
    store_hits = [
        item.name for item in (fixture / ".build/workflow-effort").rglob("*")
        if item.is_file() and item.name != "lock" and SENTINEL.encode() in item.read_bytes()
    ]
    keys = {"id", "parent_id", "stage", "operation", "input_digest", "cause", "outcome",
            "duration_ms", "exit_code", "counts"}
    emit({
        "calls": exported["summary"].get("evidence_fingerprint_calls"),
        "digest_present": isinstance(digest, str) and len(digest) == 64,
        "sentinel_in_events": SENTINEL in events_text,
        "sentinel_in_summary": SENTINEL in summary_text,
        "sentinel_in_store": bool(store_hits),
        "fixture_path_in_events_or_summary": str(fixture) in events_text + summary_text,
        "event_keys_exact": all(set(e) == keys for e in exported["events"]),
    })
elif mode == "disabled":
    with recording(fixture, session_id, internal=False, internal_enabled=False) as (_f, sid, session_dir, event_id):
        digest = development.inputs(fixture, CONFIG, ROWS)
    value = view(finish(fixture, sid, session_dir, event_id))
    emit({
        "calls": value["calls"], "repeats": value["repeats"], "events": value["events"],
        "coverage": value["coverage"], "reason": value["reason"],
        "workload_digest_present": isinstance(digest, str) and len(digest) == 64,
    })
elif mode == "uninstrumented":
    with recording(fixture, session_id, source_has_instrumentation=False) as (_f, sid, session_dir, event_id):
        pass
    value = view(finish(fixture, sid, session_dir, event_id))
    emit({
        "calls": value["calls"], "repeats": value["repeats"], "events": value["events"],
        "coverage": value["coverage"], "reason": value["reason"],
    })
elif mode == "opaque":
    from tools import workflow_effort as tool
    recorder.create_session(fixture, session_id, "fingerprint", BASE, revision="fixture", dirty=False)
    code, _out, _err, _event_id = tool.run_command(
        fixture, session_id, "review", [sys.executable, "-c", "print('opaque ok')"],
        capture=True, cwd=fixture,
    )
    recorder.finish_session(fixture, session_id, "complete")
    exported = recorder.export_session(fixture, session_id)
    value = view(exported)
    emit({
        "calls": value["calls"], "repeats": value["repeats"], "events": value["events"],
        "coverage": value["coverage"], "reason": value["reason"],
        "command_operation": exported["events"][0]["operation"], "command_exit": code,
    })
elif mode == "write_failure":
    baseline = development.inputs(fixture, CONFIG, ROWS)
    with recording(fixture, session_id) as (_f, sid, session_dir, event_id):
        with mock.patch.object(recorder, "_append_event_unlocked", side_effect=OSError("disk full")):
            digest = development.inputs(fixture, CONFIG, ROWS)
    exported = finish(fixture, sid, session_dir, event_id)
    value = view(exported)
    emit({
        "calls": value["calls"], "repeats": value["repeats"], "events": value["events"],
        "coverage": value["coverage"], "reason": value["reason"],
        "internal_instrumentation": value["internal_instrumentation"],
        "write_failure": exported["coverage"].get("write_failure"),
        "workload_digest_preserved": digest == baseline,
    })
elif mode == "truncation":
    recorder.create_session(fixture, session_id, "fingerprint", BASE, revision="fixture", dirty=False)
    session_dir = recorder.session_path(fixture, session_id)
    with mock.patch.object(recorder, "MAX_LOG_BYTES", 500):
        for _ in range(30):
            try:
                event_id = recorder.begin_command(
                    session_dir, "review", "status", "a" * 64, {"commands": 1}
                )
            except ValueError:
                break
            try:
                recorder.finish_command(
                    session_dir, event_id, "completed", 0, 1, {"commands": 1}
                )
            except ValueError:
                break
    recorder.finish_session(fixture, session_id, "complete")
    exported = recorder.export_session(fixture, session_id)
    value = view(exported)
    emit({
        "calls": value["calls"], "repeats": value["repeats"], "events": value["events"],
        "coverage": value["coverage"], "reason": value["reason"],
        "truncated": exported["coverage"].get("truncated"), "outcome": exported.get("outcome"),
    })
else:
    raise SystemExit(f"unknown driver mode {mode}")
'''


def _fingerprint_workload(calls: int, repeats: int, events: int, causes: dict, outcomes: list) -> dict:
    return {
        "calls": calls, "repeats": repeats, "events": events, "causes": causes,
        "outcomes": outcomes, "command_outcome": "completed", "counts_ok": True,
        "parent_ok": True, "stage_ok": True, "exit_null": True,
        "coverage": "available", "fixture_unchanged": True, "approval_writes": 0,
    }


_FINGERPRINT_EXPECTED_GOOD = {
    "repeated": {**_fingerprint_workload(10, 9, 10, {"initial": 1, "repeat": 9}, ["completed"] * 10),
                 "all_digests_equal": True},
    "single": _fingerprint_workload(1, 0, 1, {"initial": 1, "repeat": 0}, ["completed"]),
    "normalized_result_equal": True,
    "consumer_outcomes_equal": True,
    "real_commands": {
        "next": {
            "exit_code": 1, "command_outcome": "pending", "command_exit": 1, "calls": 2,
            "repeats": 1, "events": 2, "causes": ["initial", "repeat"],
            "stage_inherited": True, "counts_ok": True, "coverage": "available",
            "missing_reason": None,
        },
        "plan": {
            "exit_code": 0, "command_outcome": "completed", "command_exit": 0, "calls": 1,
            "repeats": 0, "events": 1, "causes": ["initial"],
            "stage_inherited": True, "counts_ok": True, "coverage": "available",
            "missing_reason": None,
        },
        "check": {
            "exit_code": 0, "command_outcome": "completed", "command_exit": 0, "calls": 2,
            "repeats": 1, "events": 2, "causes": ["initial", "repeat"],
            "stage_inherited": True, "counts_ok": True, "coverage": "available",
            "missing_reason": None,
        },
    },
    "changed_input": {
        "calls": 2, "repeats": 0, "events": 2, "causes": ["initial", "changed_input"],
        "outcomes": ["completed", "completed"], "digests_differ": True, "counts_ok": True,
        "parent_ok": True, "stage_ok": True, "coverage": "available",
    },
    "failed_retry": {
        "calls": 2, "repeats": 0, "retries": 1, "recoveries": 0, "events": 2,
        "causes": ["initial", "retry"], "outcomes": ["failed", "completed"],
        "exception_type": "ValueError", "first_digest_null": True,
        "second_digest_present": True, "counts_ok": True, "parent_ok": True,
        "stage_ok": True, "coverage": "available",
    },
    "redaction": {
        "calls": 1, "digest_present": True, "sentinel_in_events": False,
        "sentinel_in_summary": False, "sentinel_in_store": False,
        "fixture_path_in_events_or_summary": False, "event_keys_exact": True,
    },
}
_FINGERPRINT_FAULTY_REASON = (
    "disabled, uninstrumented, opaque, write-failure and truncated sessions reported null "
    "evidence counts with unavailable or truncated coverage"
)
_FINGERPRINT_EXPECTED_FAULTY = {
    "disabled": {
        "calls": None, "repeats": None, "events": 0, "coverage": "unavailable",
        "reason": "internal instrumentation disabled", "workload_digest_present": True,
    },
    "uninstrumented": {
        "calls": None, "repeats": None, "events": 0, "coverage": "unavailable",
        "reason": "workload revision is uninstrumented",
    },
    "opaque": {
        "calls": None, "repeats": None, "events": 0, "coverage": "unavailable",
        "reason": "opaque command may hide evidence fingerprint work",
        "command_operation": "opaque", "command_exit": 0,
    },
    "write_failure": {
        "calls": None, "repeats": None, "events": 0, "coverage": "unavailable",
        "reason": "recorder write failed", "internal_instrumentation": "unavailable",
        "write_failure": True, "workload_digest_preserved": True,
    },
    "truncation": {
        "calls": None, "repeats": None, "events": 0, "coverage": "truncated",
        "reason": "event log reached 1 MiB limit", "truncated": True, "outcome": "incomplete",
    },
}


def _write_fingerprint_fixture(directory: Path, *, sentinel: bool = False) -> tuple[Path, str]:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "specmake.toml").write_text(
        '[project]\nname = "FingerprintFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specmake-data/specifications/*.md"]\n',
        encoding="utf-8",
    )
    area = directory / "specmake-data"
    (area / "specifications").mkdir(parents=True, exist_ok=True)
    (area / "metadata").mkdir(parents=True, exist_ok=True)
    (area / ".gitignore").write_text(".build/\n", encoding="utf-8")
    (area / "specifications/a.md").write_text(
        "## FR-01 Entry\nA\n## AC-01 Exact\nB\n", encoding="utf-8"
    )
    evidence_name = f"{_FINGERPRINT_SENTINEL}.txt" if sentinel else "evidence.txt"
    content = f"{_FINGERPRINT_SENTINEL}\n" if sentinel else "first\n"
    (directory / evidence_name).write_text(content, encoding="utf-8")
    _write_json(area / "metadata/development.json", {
        "evidence_inputs": [evidence_name],
        "requirements": {"FR-01": ["verified", "Entry", ["AC-01"]]},
    })
    return directory, evidence_name


def _fingerprint_driver(root: Path, base: Path, mode: str, fixture: Path, *args: str) -> dict:
    script = base / "fingerprint_driver.py"
    if not script.exists():
        script.write_text(_FINGERPRINT_DRIVER, encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-B", str(script), str(root), mode, str(fixture), "fp", *args],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"fingerprint driver {mode} failed: {proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


def _run_fingerprint_command(root: Path, fixture: Path, stage: str, args: list[str], session: str) -> dict:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    tool = str(root / "tools/workflow_effort.py")

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", tool, *command],
            cwd=fixture, env=env, capture_output=True, text=True, check=False,
        )

    def checked(*command: str) -> subprocess.CompletedProcess[str]:
        proc = run(*command)
        if proc.returncode != 0:
            raise RuntimeError(f"workflow_effort {' '.join(command[:2])} failed: {proc.stderr}")
        return proc

    checked("start", "--session", session, "--scenario", "fingerprint", "--base", _FINGERPRINT_BASE)
    run_proc = run("run", "--session", session, "--stage", stage, "--", *args)
    checked("finish", "--session", session, "--outcome", "complete")
    exported = json.loads(checked("export", "--session", session).stdout)
    events = [e for e in exported["events"] if e["operation"] == "evidence_fingerprint"]
    command = next((e for e in exported["events"] if e["parent_id"] is None), {})
    summary, coverage = exported["summary"], exported["coverage"]
    missing = next(
        (item for item in coverage.get("missing", [])
         if isinstance(item, dict) and item.get("field") == "evidence_fingerprints"), {}
    )
    return {
        "exit_code": run_proc.returncode,
        "command_outcome": command.get("outcome"),
        "command_exit": command.get("exit_code"),
        "calls": summary.get("evidence_fingerprint_calls"),
        "repeats": summary.get("evidence_fingerprint_repeats"),
        "events": len(events),
        "causes": [e["cause"] for e in events],
        "stage_inherited": all(
            e["stage"] == command.get("stage") and e["parent_id"] == command.get("id")
            for e in events
        ),
        "counts_ok": all(e["counts"] == {"evidence_fingerprints": 1} for e in events),
        "coverage": coverage.get("evidence_fingerprints"),
        "missing_reason": missing.get("reason"),
    }


def _redaction_fingerprint_fixture(base: Path) -> Path:
    fixture = base / _FINGERPRINT_SENTINEL
    fixture.mkdir(parents=True)
    _write_fingerprint_fixture(fixture, sentinel=True)
    return fixture


def _scenario_fingerprint(root: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="fingerprint-readiness-") as tmp:
        base = Path(tmp)
        def fresh(name: str) -> Path:
            return _write_fingerprint_fixture(base / name)[0]

        repeated = _fingerprint_driver(root, base, "workload", fresh("repeated"), "10")
        single = _fingerprint_driver(root, base, "workload", fresh("single"), "1")
        equal_result = repeated.pop("digest") == single.pop("digest")
        single.pop("all_digests_equal", None)
        equal_outcome = repeated["command_outcome"] == single["command_outcome"] == "completed"
        changed = _fingerprint_driver(root, base, "changed", fresh("changed"))
        retry = _fingerprint_driver(root, base, "failed_retry", fresh("retry"))

        real = {}
        cli = str(root / "implementations/python/specmake.py")
        for name, stage, args in (
            ("next", "guidance", [sys.executable, "-B", cli, "--project", "{fixture}", "next", "FR-01", "--json"]),
            ("plan", "design", [sys.executable, "-B", cli, "--project", "{fixture}", "plan"]),
            ("check", "verify", [sys.executable, "-B", cli, "--project", "{fixture}", "check"]),
        ):
            fixture = base / f"example-{name}"
            shutil.copytree(
                root / "examples/evidence-guidance", fixture,
                ignore=shutil.ignore_patterns(".build", "__pycache__", "*.pyc", "reports.json"),
            )
            if name == "check":
                setup = subprocess.run(
                    [sys.executable, "-B", cli, "--project", str(fixture), "build"],
                    cwd=fixture, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                    capture_output=True, text=True, check=False,
                )
                if setup.returncode != 0:
                    raise RuntimeError(f"fingerprint check fixture setup failed: {setup.stderr}")
            concrete = [str(fixture) if item == "{fixture}" else item for item in args]
            real[name] = _run_fingerprint_command(root, fixture, stage, concrete, name)

        redaction = _fingerprint_driver(
            root, base, "redaction", _redaction_fingerprint_fixture(base)
        )
        result = {
            "repeated": repeated, "single": single,
            "normalized_result_equal": equal_result,
            "consumer_outcomes_equal": equal_outcome,
            "real_commands": real, "changed_input": changed,
            "failed_retry": retry, "redaction": redaction,
        }
        good_ok = result == _FINGERPRINT_EXPECTED_GOOD
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": True,
            "result": result,
            "reason": "" if good_ok else "evidence fingerprint fixture observation mismatch",
        }
        controls = {
            name: _fingerprint_driver(root, base, name, fresh(f"control-{name}"))
            for name in ("disabled", "uninstrumented", "opaque", "write_failure", "truncation")
        }
        faulty_ok = controls == _FINGERPRINT_EXPECTED_FAULTY
        faulty = {
            "exit_code": 0 if faulty_ok else 1,
            "json_valid": True,
            "result": controls,
            "reason": (
                _FINGERPRINT_FAULTY_REASON if faulty_ok
                else "negative coverage control did not report null evidence counts with explicit reason"
            ),
        }
        return {"good": good, "faulty": faulty}


# CLM-85-MAPPING: independent producer controls for target-neutral type selection.
_TYPE_KIND_PARENTS = {"Artifact": "Entity", "Entity": None}
_TYPE_TOP_KEYS = {
    "schema", "status", "use", "profile", "context", "roles", "symbols",
    "obligations", "excluded", "candidate_set_digest", "gaps", "provenance",
}
_TYPE_ROLE_KEYS = {
    "role", "binding", "source", "symbol", "shape", "relation", "preserves",
    "residuals", "origin", "binding_basis", "source_basis",
}
_TYPE_WITNESS_KEYS = {
    "role", "binding", "source", "origin", "version", "scale", "standing", "reason",
}
_TYPE_CANDIDATE_KEYS = {"binding", "source", "origin", "version", "scale", "standing"}
_TYPE_GAP_KEYS = {"code", "use", "role", "source", "candidates", "premises"}
_TYPE_PROVENANCE_KEYS = {"revisions", "catalog"}
_TYPE_MAPPING_REASON = "type mapping selector observation mismatch"
_TYPE_MAPPING_FAULTY_REASON = (
    "ambiguous amount reported with both candidate mappings and no selection"
)
_TYPE_MAPPING_FAULTY_FALLBACK = (
    "ambiguous amount was accepted or missing both candidate witnesses"
)


def _type_checksum(token: str, text: str) -> str:
    return _sha((token + "\n" + text).encode("utf-8"))


def _type_module(owner: str, concepts: dict[str, str], imports: dict[str, str] | None = None) -> dict:
    return {
        "version": "1", "owner": owner, "origin": owner.lower() + ".json",
        "imports": dict(imports or {}),
        "concepts": {name: {"type": "Artifact", "meaning": meaning} for name, meaning in concepts.items()},
    }


def _type_base_modules() -> dict:
    return {
        "ledger": _type_module(
            "Accounting",
            {"Amount": "monetary amount", "Currency": "currency unit", "TaxCode": "tax classification",
             "CustomerId": "customer identity", "SupplierId": "supplier identity",
             "Label": "descriptive label", "Fee": "fee amount"},
            {"units": "1"},
        ),
        "units": _type_module("Standards", {"Unit": "measurement unit"}),
    }


def _type_billing_modules() -> dict:
    return {
        "billing": _type_module(
            "Billing",
            {"Amount": "billed amount", "Currency": "billed currency",
             "Label": "billing label", "Fee": "billing fee"},
            {"units": "1"},
        ),
        "units": _type_module("Standards", {"Unit": "measurement unit"}),
    }


def _type_both_modules() -> dict:
    modules = _type_base_modules()
    modules["billing"] = _type_billing_modules()["billing"]
    return modules


def _type_concepts(ontologies: dict) -> dict:
    concepts = {}
    for ns, module in ontologies.items():
        for local, item in module["concepts"].items():
            concepts[f"{ns}@{module['version']}/{local}"] = dict(
                item, namespace=ns, version=module["version"], local=local,
                origin=module["origin"], owner=module["owner"],
            )
    return concepts


def _type_revisions(ontologies: dict) -> dict:
    revisions: dict[str, str] = {}

    def visit(ns: str) -> str:
        if ns not in revisions:
            deps = {dep: visit(dep) for dep in sorted(ontologies[ns]["imports"])}
            revisions[ns] = _type_checksum("ontology@1", _canonical([ns, ontologies[ns], deps]))
        return revisions[ns]

    for namespace in sorted(ontologies):
        visit(namespace)
    return revisions


def _type_import_pins(ontologies: dict, refs: list[str]) -> list:
    seen: set[str] = set()
    pending = [ref.split("@", 1)[0] for ref in refs]
    while pending:
        ns = pending.pop()
        if ns in seen:
            continue
        seen.add(ns)
        pending.extend(dep for dep in ontologies[ns]["imports"] if dep not in seen)
    return [
        [ns, ontologies[ns]["version"], sorted(ontologies[ns]["imports"].items())]
        for ns in sorted(seen)
    ]


def _type_registry_kinds(concepts: dict, refs: list[str]) -> list:
    kinds: set[str] = set()
    for ref in refs:
        kind = concepts[ref]["type"]
        while kind is not None and kind not in kinds:
            kinds.add(kind)
            kind = _TYPE_KIND_PARENTS.get(kind)
    return [[kind, _TYPE_KIND_PARENTS.get(kind)] for kind in sorted(kinds)]


def _type_binding_refs(row: dict) -> list[str]:
    refs = {row["source"]}
    for key in ("unit", "item"):
        if key in row["shape"]:
            refs.add(row["shape"][key])
    return sorted(refs)


def _type_source_basis(concepts: dict, ontologies: dict, source: str) -> str:
    return _type_checksum(
        "type-source@1",
        _canonical([
            "type-source@1", source, concepts[source],
            _type_import_pins(ontologies, [source]), _type_registry_kinds(concepts, [source]),
        ]),
    )


def _type_binding_basis(concepts: dict, ontologies: dict, key: str, row: dict) -> str:
    refs = _type_binding_refs(row)
    semantic = {
        field: row[field]
        for field in ("source", "profile", "origin", "when", "symbol", "shape",
                      "relation", "preserves", "residual")
    }
    return _type_checksum(
        "type-mapping@1",
        _canonical([
            "type-mapping@1", key, semantic, row["source"],
            [[ref, concepts[ref]] for ref in refs],
            _type_import_pins(ontologies, refs), _type_registry_kinds(concepts, refs),
        ]),
    )


def _type_candidates_digest(use_name: str, use: dict, bindings: dict) -> str:
    roles = []
    for role in sorted(use["roles"]):
        source = use["roles"][role]["source"]
        rows = []
        for key, row in bindings.items():
            if row.get("source") != source or row.get("profile") != use["profile"]:
                continue
            shape = row.get("shape")
            rows.append({
                "binding": key, "source": row["source"], "origin": row["origin"],
                "version": key.split("@", 1)[1] if "@" in key else "",
                "scale": shape.get("scale") if isinstance(shape, dict) and shape.get("kind") == "indexed" else None,
                "standing": row["standing"], "when": row["when"],
            })
        rows.sort(key=lambda item: _canonical(item))
        roles.append([role, rows])
    return _type_checksum("type-candidates@1", _canonical(["type-candidates@1", use_name, roles]))


def _type_shape_valid(shape: object) -> bool:
    if not isinstance(shape, dict):
        return False
    kind = shape.get("kind")
    if kind == "nominal":
        return shape == {"kind": "nominal", "carrier": "int"}
    if kind == "finite":
        members = shape.get("members")
        return (
            set(shape) == {"kind", "members"} and isinstance(members, list) and bool(members)
            and all(isinstance(item, str) and bool(item) for item in members)
            and len(set(members)) == len(members)
        )
    if kind == "indexed":
        scale = shape.get("scale")
        return (
            set(shape) == {"kind", "unit", "scale"} and isinstance(shape.get("unit"), str)
            and type(scale) is int and 0 <= scale <= 9
        )
    if kind == "presence":
        return (
            set(shape) == {"kind", "item", "supports_unknown"}
            and isinstance(shape.get("item"), str) and type(shape.get("supports_unknown")) is bool
        )
    if kind == "sequence":
        minimum, maximum = shape.get("min"), shape.get("max")
        return (
            set(shape) == {"kind", "item", "min", "max"} and isinstance(shape.get("item"), str)
            and type(minimum) is int and minimum >= 0
            and (maximum is None or (type(maximum) is int and maximum >= minimum))
        )
    return False


def _type_relation_valid(relation: object) -> bool:
    if not isinstance(relation, dict):
        return False
    kind = relation.get("kind")
    if kind == "exact":
        return set(relation) == {"kind"}
    if kind == "partial":
        return (
            set(relation) == {"kind", "predicate", "member", "failure"}
            and all(isinstance(relation.get(key), str) and bool(relation.get(key))
                    for key in ("predicate", "member", "failure"))
        )
    if kind == "lossy":
        lost = relation.get("lost")
        return (
            set(relation) == {"kind", "policy", "lost"}
            and isinstance(relation.get("policy"), str) and bool(relation["policy"])
            and isinstance(lost, list) and bool(lost)
            and all(isinstance(item, str) and bool(item) for item in lost)
            and len(set(lost)) == len(lost)
        )
    return False


def _type_witness_valid(value: object, *, require_role: bool) -> bool:
    if not isinstance(value, dict):
        return False
    keys = _TYPE_WITNESS_KEYS if require_role else _TYPE_CANDIDATE_KEYS
    if set(value) != keys:
        return False
    if not all(isinstance(value.get(key), str) and bool(value.get(key))
               for key in ("binding", "source", "origin", "version", "standing")):
        return False
    if value.get("scale") is not None and type(value.get("scale")) is not int:
        return False
    return not require_role or (
        isinstance(value.get("role"), str) and bool(value["role"])
        and isinstance(value.get("reason"), str) and bool(value["reason"])
    )


def _type_interface_valid(parsed: object) -> bool:
    if not isinstance(parsed, dict) or set(parsed) != _TYPE_TOP_KEYS:
        return False
    if type(parsed.get("schema")) is not int or parsed["schema"] != 1:
        return False
    if parsed.get("status") not in ("complete", "gaps"):
        return False
    if not all(isinstance(parsed.get(key), str) and bool(parsed.get(key)) for key in ("use", "profile")):
        return False
    context = parsed.get("context")
    if not isinstance(context, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in context.items()):
        return False
    roles, symbols = parsed.get("roles"), parsed.get("symbols")
    obligations, excluded, gaps = parsed.get("obligations"), parsed.get("excluded"), parsed.get("gaps")
    provenance = parsed.get("provenance")
    if not (isinstance(roles, list) and isinstance(symbols, dict) and isinstance(obligations, list)
            and isinstance(excluded, list) and isinstance(gaps, list)):
        return False
    if not isinstance(provenance, dict) or set(provenance) != _TYPE_PROVENANCE_KEYS:
        return False
    revisions = provenance.get("revisions")
    if not isinstance(revisions, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in revisions.items()):
        return False
    if not isinstance(provenance.get("catalog"), str) or not provenance["catalog"]:
        return False
    if not isinstance(parsed.get("candidate_set_digest"), str) or not parsed["candidate_set_digest"]:
        return False
    if not all(_type_witness_valid(item, require_role=True) for item in excluded):
        return False
    if excluded != sorted(excluded, key=_canonical):
        return False
    if parsed["status"] == "complete":
        if gaps or not roles:
            return False
        role_names: list[str] = []
        residuals: set[str] = set()
        reverse: dict[str, str] = {}
        for role in roles:
            if not isinstance(role, dict) or set(role) != _TYPE_ROLE_KEYS:
                return False
            if not all(isinstance(role.get(key), str) and bool(role.get(key)) for key in (
                "role", "binding", "source", "symbol", "origin", "binding_basis", "source_basis",
            )):
                return False
            if not _type_shape_valid(role.get("shape")) or not _type_relation_valid(role.get("relation")):
                return False
            if not isinstance(role.get("preserves"), list) or role["preserves"] != sorted(set(role["preserves"])):
                return False
            if not isinstance(role.get("residuals"), list) or role["residuals"] != sorted(set(role["residuals"])):
                return False
            role_names.append(role["role"])
            residuals.update(role["residuals"])
            if role["symbol"] in reverse:
                return False
            reverse[role["symbol"]] = role["role"]
        return role_names == sorted(role_names) and symbols == reverse and obligations == sorted(residuals)
    if roles or symbols or obligations or not gaps:
        return False
    for gap in gaps:
        if not isinstance(gap, dict) or set(gap) != _TYPE_GAP_KEYS:
            return False
        if not isinstance(gap.get("code"), str) or not gap["code"]:
            return False
        if not isinstance(gap.get("use"), str) or not gap["use"]:
            return False
        if gap.get("role") is not None and not isinstance(gap["role"], str):
            return False
        if gap.get("source") is not None and not isinstance(gap["source"], str):
            return False
        candidates, premises = gap.get("candidates"), gap.get("premises")
        if not isinstance(candidates, list) or not all(
            _type_witness_valid(candidate, require_role=False) for candidate in candidates
        ):
            return False
        if candidates != sorted(candidates, key=_canonical):
            return False
        if not isinstance(premises, list) or not all(isinstance(item, str) and bool(item) for item in premises):
            return False
        if premises != sorted(set(premises)):
            return False
    return True


def _type_tree_digest(path: Path) -> str:
    entries = [
        [item.relative_to(path).as_posix(), _sha(item.read_bytes())]
        for item in sorted(path.rglob("*")) if item.is_file()
    ]
    return _sha(_canonical(entries).encode("utf-8"))


def _type_facts(parsed: object, rc: int, modules: dict, catalog: dict) -> dict:
    valid = _type_interface_valid(parsed)
    if not valid or not isinstance(parsed, dict):
        return {"exit_code": rc, "interface_valid": False}
    concepts = _type_concepts(modules)
    provenance = parsed["provenance"]
    result = {
        "exit_code": rc,
        "status": parsed["status"],
        "use": parsed["use"],
        "profile": parsed["profile"],
        "context": parsed["context"],
        "provenance_match": (
            provenance.get("revisions") == _type_revisions(modules)
            and provenance.get("catalog") == _type_checksum("type-catalog@1", _canonical(catalog))
        ),
        "candidate_set_digest_match": (
            parsed["candidate_set_digest"]
            == _type_candidates_digest(parsed["use"], catalog["uses"][parsed["use"]], catalog["bindings"])
        ),
        "interface_valid": valid,
    }
    if parsed["status"] == "complete":
        bases_ok = True
        for role in parsed["roles"]:
            row = catalog["bindings"].get(role["binding"])
            if not isinstance(row, dict):
                bases_ok = False
                continue
            if role["binding_basis"] != _type_binding_basis(concepts, modules, role["binding"], row):
                bases_ok = False
            if role["source_basis"] != _type_source_basis(concepts, modules, row["source"]):
                bases_ok = False
        result.update({
            "roles": [
                {key: role[key] for key in (
                    "role", "binding", "source", "symbol", "shape", "relation",
                    "preserves", "residuals", "origin",
                )}
                for role in parsed["roles"]
            ],
            "symbols": parsed["symbols"],
            "obligations": parsed["obligations"],
            "excluded": parsed["excluded"],
            "gaps_empty": parsed["gaps"] == [],
            "bases_match": bases_ok,
        })
    else:
        result.update({
            "codes": sorted({gap["code"] for gap in parsed["gaps"]}),
            "roles_empty": parsed["roles"] == [],
            "symbols_empty": parsed["symbols"] == {},
            "obligations_empty": parsed["obligations"] == [],
            "gaps_nonempty": bool(parsed["gaps"]),
        })
    return result


def _type_ambiguity_candidates(parsed: object) -> list:
    if not isinstance(parsed, dict):
        return []
    found = {}
    for gap in parsed.get("gaps", []):
        if isinstance(gap, dict) and gap.get("code") == "ambiguous_mapping":
            for candidate in gap.get("candidates", []):
                if isinstance(candidate, dict):
                    found[_canonical(candidate)] = candidate
    return [found[key] for key in sorted(found)]


def _type_expected_role(name: str, binding: str, source: str, symbol: str, shape: dict,
                        relation: dict, preserves: list[str], residuals: list[str], origin: str) -> dict:
    return {
        "role": name, "binding": binding, "source": source, "symbol": symbol,
        "shape": shape, "relation": relation, "preserves": preserves,
        "residuals": residuals, "origin": origin,
    }


def _type_mapping_expected_result() -> dict:
    exact = {"kind": "exact"}
    currency = _type_expected_role(
        "currency", "currency@1", "ledger@1/Currency", "Currency",
        {"kind": "finite", "members": ["EUR", "USD"]}, exact, ["member-identity"], [], "policy-2026",
    )
    total = _type_expected_role(
        "total", "money@1", "ledger@1/Amount", "Amount",
        {"kind": "indexed", "unit": "ledger@1/Currency", "scale": 2}, exact,
        ["minor-units", "unit"], ["balance"], "policy-2026",
    )
    total_v2 = _type_expected_role(
        "total", "money@2", "ledger@1/Amount", "Amount",
        {"kind": "indexed", "unit": "ledger@1/Currency", "scale": 3}, exact,
        ["minor-units", "unit"], ["balance"], "policy-2027",
    )
    partial_total = _type_expected_role(
        "total", "money@1", "ledger@1/Amount", "Amount",
        {"kind": "indexed", "unit": "ledger@1/Currency", "scale": 2},
        {"kind": "partial", "predicate": "unitEquals", "member": "EUR", "failure": "WrongCurrency"},
        ["minor-units", "unit"], ["partial-domain"], "policy-2026",
    )
    billing_currency = _type_expected_role(
        "currency", "currency_b@1", "billing@1/Currency", "Currency",
        {"kind": "finite", "members": ["EUR", "USD"]}, exact, ["member-identity"], [], "billing-2026",
    )
    billing_total = _type_expected_role(
        "total", "charge@1", "billing@1/Amount", "Amount",
        {"kind": "indexed", "unit": "billing@1/Currency", "scale": 2}, exact,
        ["minor-units", "unit"], ["balance"], "billing-2026",
    )
    witness_draft = {
        "role": "total", "binding": "money@0", "source": "ledger@1/Amount",
        "origin": "draft-2025", "version": "0", "scale": 2,
        "standing": "proposed", "reason": "unaccepted_standing",
    }
    witness_money2 = {
        "role": "total", "binding": "money@2", "source": "ledger@1/Amount",
        "origin": "policy-2027", "version": "2", "scale": 3,
        "standing": "accepted", "reason": "not_pinned",
    }
    witness_money1 = {
        "role": "total", "binding": "money@1", "source": "ledger@1/Amount",
        "origin": "policy-2026", "version": "1", "scale": 2,
        "standing": "accepted", "reason": "not_pinned",
    }
    symbols = {"Amount": "total", "Currency": "currency"}

    def complete(roles: list, obligations: list, excluded: list, context: dict) -> dict:
        return {
            "exit_code": 0, "status": "complete", "use": "invoice",
            "profile": "python-mypy@1", "context": context, "roles": roles,
            "symbols": symbols, "obligations": obligations, "excluded": excluded,
            "gaps_empty": True, "bases_match": True, "provenance_match": True,
            "candidate_set_digest_match": True, "interface_valid": True,
        }

    def gap(codes: list, context: dict) -> dict:
        return {
            "exit_code": 1, "status": "gaps", "use": "invoice",
            "profile": "python-mypy@1", "context": context, "codes": codes,
            "roles_empty": True, "symbols_empty": True, "obligations_empty": True,
            "gaps_nonempty": True, "provenance_match": True,
            "candidate_set_digest_match": True, "interface_valid": True,
        }

    result = {
        "current": complete([currency, total], ["balance"], [witness_draft], {"mode": "post"}),
        "pinned_first": complete([currency, total], ["balance"], [witness_draft, witness_money2], {"mode": "post"}),
        "pinned_second": complete([currency, total_v2], ["balance"], [witness_draft, witness_money1], {"mode": "post"}),
        "partial_supported": complete([currency, partial_total], ["partial-domain"], [], {"mode": "post"}),
        "renamed_domain": complete([billing_currency, billing_total], ["balance"], [], {"mode": "post"}),
    }
    gap_cases = {
        "ambiguity": (["ambiguous_mapping"], {"mode": "post"}),
        "unknown_context": (["unknown_context"], {}),
        "mismatched_context": (["context_mismatch"], {"mode": "draft"}),
        "stale_basis": (["stale_basis"], {"mode": "post"}),
        "altered_meaning": (["stale_basis"], {"mode": "post"}),
        "unaccepted_standing": (["unaccepted_mapping"], {"mode": "post"}),
        "version_mismatch": (["version_mismatch"], {"mode": "post"}),
        "absent_pin": (["unmet_pin"], {"mode": "post"}),
        "missing_unit": (["unresolved_reference"], {"mode": "post"}),
        "missing_mapping": (["missing_mapping"], {"mode": "post"}),
        "cyclic_shape": (["cyclic_shape"], {"mode": "post"}),
        "symbol_collision": (["symbol_collision"], {"mode": "post"}),
        "lossy_conversion": (["lossy_conversion"], {"mode": "post"}),
        "unsupported_conversion": (["unsupported_conversion"], {"mode": "post"}),
        "cross_namespace": (["cross_namespace_conversion"], {"mode": "post"}),
    }
    for name, (codes, context) in gap_cases.items():
        result[name] = gap(codes, context)
    result.update({
        "ambiguity_candidates": [
            {"binding": "money@1", "source": "ledger@1/Amount", "origin": "policy-2026",
             "version": "1", "scale": 2, "standing": "accepted"},
            {"binding": "money@2", "source": "ledger@1/Amount", "origin": "policy-2027",
             "version": "2", "scale": 3, "standing": "accepted"},
        ],
        "reversed": {"current_equal": True, "ambiguity_equal": True},
        "unrelated_label_removal": {
            "selected_equal": True, "provenance_catalog_changed": True, "ambiguity_equal": True,
        },
        "malformed": {
            name: {"exit_code": 2, "json_absent": True, "stderr_nonempty": True}
            for name in ("scale", "bool_scale", "field", "duplicate")
        },
        "candidate_set_digest": {"present": True, "success_vs_absence_differ": True},
        "no_writes": True,
    })
    return result


_TYPE_MAPPING_EXPECTED_RESULT = _type_mapping_expected_result()
_TYPE_MAPPING_EXPECTED_FAULTY = {
    "exit_code": 1,
    "json_valid": True,
    "result": {"status": "gaps", "no_selection": True, "candidate_count": 2, "ambiguous_rejected": True},
    "reason": _TYPE_MAPPING_FAULTY_REASON,
}


def _scenario_type_mapping(root: Path) -> dict:
    """Read-only target-neutral mapping selector controls over disposable fixtures."""
    with tempfile.TemporaryDirectory(prefix="type-mapping-readiness-") as tmp:
        project = Path(tmp) / "fixture"
        project.mkdir()
        base_modules = _type_base_modules()
        billing_modules = _type_billing_modules()
        both_modules = _type_both_modules()
        altered_modules = _type_base_modules()
        altered_modules["ledger"]["concepts"]["Amount"]["meaning"] = "tax amount"
        for name, modules in (
            ("ontology.json", base_modules), ("ontology_billing.json", billing_modules),
            ("ontology_both.json", both_modules), ("ontology_altered.json", altered_modules),
        ):
            _write_json(project / name, {"ontologies": modules, "mappings": {}})

        def amount_row(
            source="ledger@1/Amount", unit="ledger@1/Currency", scale=2,
            origin="policy-2026", symbol="Amount", relation=None,
            preserves=None, residual=None, standing="accepted", when=None,
        ):
            return {
                "source": source, "profile": "python-mypy@1", "origin": origin,
                "when": {"mode": "post"} if when is None else when, "standing": standing,
                "symbol": symbol,
                "shape": {"kind": "indexed", "unit": unit, "scale": scale},
                "relation": {"kind": "exact"} if relation is None else relation,
                "preserves": ["unit", "minor-units"] if preserves is None else preserves,
                "residual": ["balance"] if residual is None else residual,
            }

        def currency_row(source="ledger@1/Currency", origin="policy-2026", when=None, standing="accepted"):
            return {
                "source": source, "profile": "python-mypy@1", "origin": origin,
                "when": {"mode": "post"} if when is None else when, "standing": standing,
                "symbol": "Currency", "shape": {"kind": "finite", "members": ["EUR", "USD"]},
                "relation": {"kind": "exact"}, "preserves": ["member-identity"], "residual": [],
            }

        def label_row(source="ledger@1/Label", origin="policy-2026"):
            return {
                "source": source, "profile": "python-mypy@1", "origin": origin,
                "when": {"mode": "post"}, "standing": "accepted", "symbol": "Label",
                "shape": {"kind": "nominal", "carrier": "int"}, "relation": {"kind": "exact"},
                "preserves": ["identity"], "residual": [],
            }

        def fee_row(source="ledger@1/Fee", symbol="Amount"):
            return {
                "source": source, "profile": "python-mypy@1", "origin": "policy-2026",
                "when": {"mode": "post"}, "standing": "accepted", "symbol": symbol,
                "shape": {"kind": "nominal", "carrier": "int"}, "relation": {"kind": "exact"},
                "preserves": ["identity"], "residual": [],
            }

        def base_bindings():
            return {
                "money@1": amount_row(),
                "money@0": amount_row(origin="draft-2025", symbol="AmountDraft", standing="proposed", residual=[]),
                "currency@1": currency_row(),
                "label@1": label_row(),
            }

        def roles(total_pin="money@1", total_source="ledger@1/Amount",
                  currency_source="ledger@1/Currency", include_currency=True, extra=None):
            result = {"total": {"source": total_source}}
            if total_pin is not None:
                result["total"]["pin"] = total_pin
            if include_currency:
                result["currency"] = {"source": currency_source}
            if extra:
                result.update(extra)
            return result

        def make_catalog(ontology_name, modules, bindings, use_roles, context=None,
                         use="invoice", fill_bases=True):
            catalog = {
                "schema": 1, "ontology": ontology_name,
                "uses": {use: {
                    "profile": "python-mypy@1",
                    "context": {"mode": "post"} if context is None else context,
                    "roles": use_roles,
                }},
                "bindings": bindings,
            }
            if fill_bases:
                concepts = _type_concepts(modules)
                for key, row in bindings.items():
                    if row.get("standing") == "accepted" and "basis" not in row:
                        row["basis"] = _type_binding_basis(concepts, modules, key, row)
            return catalog

        base = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"))
        ambiguous_bindings = base_bindings()
        ambiguous_bindings["money@2"] = amount_row(scale=3, origin="policy-2027")
        ambiguous = make_catalog("ontology.json", base_modules, copy.deepcopy(ambiguous_bindings), roles(None))
        pin1 = make_catalog("ontology.json", base_modules, copy.deepcopy(ambiguous_bindings), roles("money@1"))
        pin2 = make_catalog("ontology.json", base_modules, copy.deepcopy(ambiguous_bindings), roles("money@2"))
        unknown_context = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"), context={})
        mismatch_context = make_catalog(
            "ontology.json", base_modules, base_bindings(), roles("money@1"), context={"mode": "draft"},
        )
        stale_bindings = base_bindings()
        stale_bindings["money@1"]["basis"] = "0" * 64
        stale_basis = make_catalog("ontology.json", base_modules, stale_bindings, roles("money@1"))
        unaccepted = make_catalog(
            "ontology.json", base_modules,
            {"money@1": amount_row(standing="proposed"), "currency@1": currency_row()}, roles("money@1"),
        )
        unaccepted["bindings"]["money@1"]["basis"] = _type_binding_basis(
            _type_concepts(base_modules), base_modules, "money@1", unaccepted["bindings"]["money@1"],
        )
        version_mismatch = make_catalog(
            "ontology.json", base_modules, base_bindings(),
            roles("money@1", total_source="ledger@2/Amount"),
        )
        absent_pin = make_catalog(
            "ontology.json", base_modules, copy.deepcopy(ambiguous_bindings), roles("money@9"),
        )
        missing_unit = make_catalog(
            "ontology.json", base_modules, base_bindings(),
            roles("money@1", include_currency=False),
        )
        missing_mapping = make_catalog(
            "ontology.json", base_modules, base_bindings(),
            roles(None, total_source="ledger@1/Fee"),
        )
        cycle_bindings = {
            "money@1": amount_row(),
            "currency@1": {
                "source": "ledger@1/Currency", "profile": "python-mypy@1",
                "origin": "policy-2026", "when": {"mode": "post"}, "standing": "accepted",
                "symbol": "Currency",
                "shape": {"kind": "presence", "item": "ledger@1/Amount", "supports_unknown": True},
                "relation": {"kind": "exact"},
                "preserves": ["payload", "presence-tag", "unknown"], "residual": [],
            },
        }
        cyclic_shape = make_catalog("ontology.json", base_modules, cycle_bindings, roles("money@1"))
        symbol_collision = make_catalog(
            "ontology.json", base_modules,
            {"money@1": amount_row(), "fee@1": fee_row(), "currency@1": currency_row()},
            roles("money@1", extra={"fee": {"source": "ledger@1/Fee", "pin": "fee@1"}}),
        )
        lossy = make_catalog(
            "ontology.json", base_modules,
            {"money@1": amount_row(
                relation={"kind": "lossy", "policy": "rounding-policy", "lost": ["balance"]},
                residual=["balance"],
             ), "currency@1": currency_row()},
            roles("money@1"),
        )
        unsupported_partial = make_catalog(
            "ontology.json", base_modules,
            {"money@1": amount_row(
                relation={"kind": "partial", "predicate": "scaleEquals", "member": "2", "failure": "WrongCurrency"},
                residual=[],
             ), "currency@1": currency_row()},
            roles("money@1"),
        )
        partial_supported = make_catalog(
            "ontology.json", base_modules,
            {"money@1": amount_row(
                relation={"kind": "partial", "predicate": "unitEquals", "member": "EUR", "failure": "WrongCurrency"},
                residual=["partial-domain"],
             ), "currency@1": currency_row()},
            roles("money@1"),
        )
        renamed = make_catalog(
            "ontology_billing.json", billing_modules,
            {
                "charge@1": amount_row(
                    source="billing@1/Amount", unit="billing@1/Currency", origin="billing-2026",
                ),
                "currency_b@1": currency_row(source="billing@1/Currency", origin="billing-2026"),
            },
            roles("charge@1", total_source="billing@1/Amount", currency_source="billing@1/Currency"),
        )
        cross_namespace = make_catalog(
            "ontology_both.json", both_modules,
            {
                "charge@1": amount_row(
                    source="billing@1/Amount", unit="ledger@1/Currency", origin="billing-2026",
                ),
                "currency@1": currency_row(),
            },
            roles("charge@1", total_source="billing@1/Amount", currency_source="ledger@1/Currency"),
        )
        altered = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"))
        altered["ontology"] = "ontology_altered.json"
        reversed_current = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"), fill_bases=False)
        reversed_current["bindings"] = dict(reversed(list(base["bindings"].items())))
        reversed_current["uses"]["invoice"]["roles"] = dict(reversed(list(base["uses"]["invoice"]["roles"].items())))
        reversed_current["uses"]["invoice"]["context"] = {"mode": "post"}
        reversed_ambiguous = make_catalog(
            "ontology.json", base_modules, copy.deepcopy(ambiguous_bindings), roles(None), fill_bases=False,
        )
        reversed_ambiguous["bindings"] = dict(reversed(list(ambiguous["bindings"].items())))
        reversed_ambiguous["uses"]["invoice"]["roles"] = dict(reversed(list(ambiguous["uses"]["invoice"]["roles"].items())))
        unrelated_removed = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"))
        del unrelated_removed["bindings"]["label@1"]
        unrelated_removed_ambiguous = make_catalog(
            "ontology.json", base_modules, copy.deepcopy(ambiguous_bindings), roles(None),
        )
        del unrelated_removed_ambiguous["bindings"]["label@1"]
        malformed_scale = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"))
        malformed_scale["bindings"]["money@1"]["shape"]["scale"] = 10
        malformed_bool_scale = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"))
        malformed_bool_scale["bindings"]["money@1"]["shape"]["scale"] = True
        malformed_field = make_catalog("ontology.json", base_modules, base_bindings(), roles("money@1"))
        malformed_field["unexpected"] = 1

        catalogs = {
            "base.json": (base, base_modules),
            "ambiguous.json": (ambiguous, base_modules),
            "pin1.json": (pin1, base_modules),
            "pin2.json": (pin2, base_modules),
            "unknown_context.json": (unknown_context, base_modules),
            "mismatch_context.json": (mismatch_context, base_modules),
            "stale_basis.json": (stale_basis, base_modules),
            "unaccepted.json": (unaccepted, base_modules),
            "version_mismatch.json": (version_mismatch, base_modules),
            "absent_pin.json": (absent_pin, base_modules),
            "missing_unit.json": (missing_unit, base_modules),
            "missing_mapping.json": (missing_mapping, base_modules),
            "cycle.json": (cyclic_shape, base_modules),
            "collision.json": (symbol_collision, base_modules),
            "lossy.json": (lossy, base_modules),
            "unsupported_partial.json": (unsupported_partial, base_modules),
            "partial_supported.json": (partial_supported, base_modules),
            "renamed.json": (renamed, billing_modules),
            "cross_namespace.json": (cross_namespace, both_modules),
            "altered.json": (altered, altered_modules),
            "reversed_current.json": (reversed_current, base_modules),
            "reversed_ambiguous.json": (reversed_ambiguous, base_modules),
            "unrelated_removed.json": (unrelated_removed, base_modules),
            "unrelated_removed_ambiguous.json": (unrelated_removed_ambiguous, base_modules),
        }
        for name, (catalog, _modules) in catalogs.items():
            _write_json(project / name, catalog)
        malformed = {
            "malformed_scale.json": malformed_scale,
            "malformed_bool_scale.json": malformed_bool_scale,
            "malformed_field.json": malformed_field,
        }
        for name, catalog in malformed.items():
            _write_json(project / name, catalog)
        raw_base = json.dumps(base)
        (project / "malformed_duplicate.json").write_text(
            '{"schema": 1, "schema": 1, ' + raw_base[1:], encoding="utf-8",
        )
        malformed_catalogs = (*malformed, "malformed_duplicate.json")

        before = _type_tree_digest(project)
        outputs: dict[str, tuple[int, dict | None, str]] = {}
        for name in (*catalogs, *malformed_catalogs):
            outputs[name] = _run_cli(root, project, ["types", name, "--use", "invoice"])
        after = _type_tree_digest(project)

        def facts(name: str) -> dict:
            catalog, modules = catalogs[name]
            rc, parsed, _stderr = outputs[name]
            return _type_facts(parsed, rc, modules, catalog)

        current = facts("base.json")
        ambiguity = facts("ambiguous.json")
        ambiguity_candidates = _type_ambiguity_candidates(outputs["ambiguous.json"][1])
        reversed_current_facts = facts("reversed_current.json")
        reversed_ambiguous_facts = facts("reversed_ambiguous.json")
        reversed_ambiguity_candidates = _type_ambiguity_candidates(outputs["reversed_ambiguous.json"][1])
        unrelated_facts = facts("unrelated_removed.json")
        unrelated_ambiguous_facts = facts("unrelated_removed_ambiguous.json")
        unrelated_ambiguity_candidates = _type_ambiguity_candidates(
            outputs["unrelated_removed_ambiguous.json"][1]
        )
        selected_keys = ("use", "profile", "context", "roles", "symbols", "obligations", "excluded")
        current_parsed = outputs["base.json"][1]
        removed_parsed = outputs["unrelated_removed.json"][1]
        provenance_changed = (
            isinstance(current_parsed, dict) and isinstance(removed_parsed, dict)
            and current_parsed.get("provenance", {}).get("catalog")
            != removed_parsed.get("provenance", {}).get("catalog")
        )
        current_digest = current_parsed.get("candidate_set_digest") if isinstance(current_parsed, dict) else None
        absence_parsed = outputs["missing_mapping.json"][1]
        absence_digest = absence_parsed.get("candidate_set_digest") if isinstance(absence_parsed, dict) else None
        result = {
            "current": current,
            "ambiguity": ambiguity,
            "ambiguity_candidates": ambiguity_candidates,
            "pinned_first": facts("pin1.json"),
            "pinned_second": facts("pin2.json"),
            "unknown_context": facts("unknown_context.json"),
            "mismatched_context": facts("mismatch_context.json"),
            "stale_basis": facts("stale_basis.json"),
            "altered_meaning": facts("altered.json"),
            "unaccepted_standing": facts("unaccepted.json"),
            "version_mismatch": facts("version_mismatch.json"),
            "absent_pin": facts("absent_pin.json"),
            "missing_unit": facts("missing_unit.json"),
            "missing_mapping": facts("missing_mapping.json"),
            "cyclic_shape": facts("cycle.json"),
            "symbol_collision": facts("collision.json"),
            "lossy_conversion": facts("lossy.json"),
            "unsupported_conversion": facts("unsupported_partial.json"),
            "partial_supported": facts("partial_supported.json"),
            "renamed_domain": facts("renamed.json"),
            "cross_namespace": facts("cross_namespace.json"),
            "reversed": {
                "current_equal": current == reversed_current_facts,
                "ambiguity_equal": (
                    ambiguity == reversed_ambiguous_facts
                    and ambiguity_candidates == reversed_ambiguity_candidates
                ),
            },
            "unrelated_label_removal": {
                "selected_equal": all(current.get(key) == unrelated_facts.get(key) for key in selected_keys),
                "provenance_catalog_changed": provenance_changed,
                "ambiguity_equal": (
                    ambiguity == unrelated_ambiguous_facts
                    and ambiguity_candidates == unrelated_ambiguity_candidates
                ),
            },
            "malformed": {
                name.replace("malformed_", "").replace(".json", ""): {
                    "exit_code": outputs[name][0],
                    "json_absent": outputs[name][1] is None,
                    "stderr_nonempty": bool(outputs[name][2]),
                }
                for name in malformed_catalogs
            },
            "candidate_set_digest": {
                "present": (
                    isinstance(current_digest, str) and bool(current_digest)
                    and isinstance(absence_digest, str) and bool(absence_digest)
                ),
                "success_vs_absence_differ": (
                    isinstance(current_digest, str) and isinstance(absence_digest, str)
                    and current_digest != absence_digest
                ),
            },
            "no_writes": before == after,
        }
        good_ok = result == _TYPE_MAPPING_EXPECTED_RESULT
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": (
                all(outputs[name][1] is not None for name in catalogs)
                and all(outputs[name][1] is None for name in malformed_catalogs)
            ),
            "result": result,
            "reason": "" if good_ok else _TYPE_MAPPING_REASON,
        }
        ambiguity_rc, ambiguity_parsed, _stderr = outputs["ambiguous.json"]
        ambiguity_rejected = (
            ambiguity_rc == 1 and isinstance(ambiguity_parsed, dict)
            and ambiguity_parsed.get("status") == "gaps"
            and ambiguity_parsed.get("roles") == []
            and any(gap.get("code") == "ambiguous_mapping" for gap in ambiguity_parsed.get("gaps", []))
            and len(_type_ambiguity_candidates(ambiguity_parsed)) == 2
        )
        faulty = {
            "exit_code": ambiguity_rc,
            "json_valid": isinstance(ambiguity_parsed, dict),
            "result": {
                "status": ambiguity_parsed.get("status") if isinstance(ambiguity_parsed, dict) else None,
                "no_selection": isinstance(ambiguity_parsed, dict) and ambiguity_parsed.get("roles") == [],
                "candidate_count": len(_type_ambiguity_candidates(ambiguity_parsed)),
                "ambiguous_rejected": ambiguity_rejected,
            },
            "reason": (
                _TYPE_MAPPING_FAULTY_REASON if ambiguity_rejected
                else _TYPE_MAPPING_FAULTY_FALLBACK
            ),
        }
        return {"good": good, "faulty": faulty}


# CLM-86-PARALLEL: independent producer controls for bounded parallel Python verification.
_PARALLEL_PASSING_SPECS = {
    "test_alpha": [("AlphaOne", ("test_one", "test_two")), ("AlphaTwo", ("test_three",))],
    "test_beta": [("BetaOne", ("test_one",)), ("BetaTwo", ("test_two",))],
    "test_gamma": [("GammaOne", ("test_one",)), ("GammaTwo", ("test_two",))],
}
_PARALLEL_FAILING_SPECS = {
    "test_alpha": [("AlphaOne", ("test_one", "test_two")), ("AlphaTwo", ("test_three",))],
    "test_broken": [("BrokenModule", ("test_broken_module",))],
    "test_class_broken": [("BrokenClass", ("test_broken_class",))],
    "test_outcomes": [(
        "Outcomes",
        ("test_error", "test_expected", "test_fail", "test_pass", "test_skip", "test_unexpected"),
    )],
}
_PARALLEL_FOCUSED_SPECS = {
    "test_alpha": [("AlphaOne", ("test_alpha_one",)), ("AlphaTwo", ("test_alpha_two",))],
    "test_beta": [("BetaOne", ("test_beta_fail",)), ("BetaTwo", ("test_beta_other",))],
    "test_gamma": [("GammaOne", ("test_gamma_pass",))],
}
_PARALLEL_FOCUSED_SELECTED_SPECS = {
    "test_alpha": [("AlphaOne", ("test_alpha_one",)), ("AlphaTwo", ("test_alpha_two",))],
    "test_beta": [("BetaOne", ("test_beta_fail",))],
}
_PARALLEL_FOCUSED_LINKS = (
    ("TEST-01", "test_alpha.AlphaOne.test_alpha_one", "test_alpha.py", "def test_alpha_one("),
    ("TEST-02", "test_alpha.AlphaTwo.test_alpha_two", "test_alpha.py", "def test_alpha_two("),
    ("TEST-03", "test_beta.BetaOne.test_beta_fail", "test_beta.py", "def test_beta_fail("),
)
_PARALLEL_FOCUSED_SELECTED = [
    "test_alpha.AlphaOne.test_alpha_one",
    "test_alpha.AlphaTwo.test_alpha_two",
    "test_beta.BetaOne.test_beta_fail",
]
_PARALLEL_FOCUSED_OUTCOMES = {
    "test_alpha.AlphaOne.test_alpha_one": "passed",
    "test_alpha.AlphaTwo.test_alpha_two": "passed",
    "test_beta.BetaOne.test_beta_fail": "failed",
}
_PARALLEL_FOCUSED_REFERENCE_PASSED = [
    "test_alpha.AlphaOne.test_alpha_one",
    "test_alpha.AlphaTwo.test_alpha_two",
    "test_beta.BetaTwo.test_beta_other",
    "test_gamma.GammaOne.test_gamma_pass",
]
_PARALLEL_FAILING_PASSED = [
    "test_alpha.AlphaOne.test_one",
    "test_alpha.AlphaOne.test_two",
    "test_alpha.AlphaTwo.test_three",
    "test_outcomes.Outcomes.test_pass",
]
_PARALLEL_CUSTOM_SPECS = {
    "test_alpha": [("AlphaOne", ("test_alpha_one",))],
}
_PARALLEL_FALLBACK_SPECS = {
    "load_tests": [
        "test_alpha.AlphaOne.test_alpha_one",
        "test_custom.CustomCase.test_custom",
    ],
    "custom_suite": [
        "test_alpha.AlphaOne.test_alpha_one",
        "test_custom_suite.CustomCase.test_custom",
    ],
    "duplicate_ids": [
        "test_alpha.AlphaOne.test_alpha_one",
        "test_duplicate.DuplicateCase.test_one",
        "test_duplicate.DuplicateCase.test_one",
    ],
}
_PARALLEL_CRASH_SPECS = {
    "test_ok": [("Ok", ("test_ok",))],
    "test_crash": [("Crash", ("test_crash",))],
}
_PARALLEL_MUTATION_SPECS = {
    "test_ok": [("Ok", ("test_ok",))],
    "test_mutate": [("Mutate", ("test_mutate",))],
}
_PARALLEL_GOOD_REASON = "parallel verification observation mismatch"
_PARALLEL_FAULTY_REASON = (
    "worker exit without result kept prior receipt unchanged and was refused as complete"
)


def _parallel_spec_inventory(specs: dict) -> list[str]:
    inventory: list[str] = []
    for module in sorted(specs):
        for class_name, tests in sorted(specs[module], key=lambda item: item[0]):
            for test in sorted(tests):
                inventory.append(f"{module}.{class_name}.{test}")
    return inventory


def _parallel_expected_counts(specs: dict) -> dict[str, int]:
    counts: dict[str, int] = {}

    def add(key: str) -> None:
        counts[key] = counts.get(key, 0) + 1

    for module in sorted(specs):
        add(f"module_setup:{module}")
        add(f"module_teardown:{module}")
        for class_name, tests in sorted(specs[module], key=lambda item: item[0]):
            full_class = f"{module}.{class_name}"
            add(f"class_setup:{full_class}")
            add(f"class_teardown:{full_class}")
            for test in sorted(tests):
                test_id = f"{full_class}.{test}"
                add(f"test_start:{test_id}")
                add(f"test_end:{test_id}")
    return counts


def _parallel_expected_result() -> dict:
    passing_inventory = _parallel_spec_inventory(_PARALLEL_PASSING_SPECS)
    failing_inventory = _parallel_spec_inventory(_PARALLEL_FAILING_SPECS)
    focused_inventory = _parallel_spec_inventory(_PARALLEL_FOCUSED_SPECS)
    return {
        "passing": {
            "exit_codes": {"default": 0, "jobs1": 0, "jobs2": 0, "jobs4": 0},
            "native_inventory": passing_inventory,
            "native_discovery_matches": True,
            "receipt_equal_default_jobs1": True,
            "receipt_equal_jobs1_jobs2": True,
            "receipt_equal_jobs1_jobs4": True,
            "receipt_fresh_write_jobs1": True,
            "receipt_fresh_write_jobs2": True,
            "receipt_fresh_write_jobs4": True,
            "live_pid_observation_available": True,
            "receipt_result": "passed",
            "receipt_keys_exact": True,
            "sorted_passed": True,
            "passed_exact": True,
            "reference_order_native": True,
            "jobs1_order_native": True,
            "fixture_counts_exact": {
                "reference": True, "jobs1": True, "jobs2": True, "jobs4": True,
            },
            "jobs2_per_module_order_native": True,
            "jobs4_per_module_order_native": True,
            "jobs2_overlap": True,
            "jobs2_within_cap": True,
            "jobs4_overlap": True,
            "jobs4_within_cap": True,
            "jobs4_bounded_by_units": True,
            "jobs1_serial_only": True,
            "feedback_history_equal_default_jobs1": True,
            "feedback_history_preserved_jobs2": True,
            "feedback_history_preserved_jobs4": True,
            "jobs2_timing_valid": True,
            "jobs4_timing_valid": True,
            "jobs2_parallel_feedback_valid": True,
            "jobs4_parallel_feedback_valid": True,
            "protocol_noise_emitted": True,
            "protocol_noise_isolated": True,
        },
        "failing": {
            "exit_codes": {"reference": 1, "jobs2": 1},
            "native_inventory": failing_inventory,
            "native_discovery_matches": True,
            "passed_exact": True,
            "receipt_equal": True,
            "fresh_receipt_written": True,
            "receipt_result": "incomplete",
            "receipt_keys_exact": True,
            "sorted_passed": True,
            "feedback_history_preserved": True,
            "fixture_counts_equal": True,
            "module_test_orders_equal": True,
            "jobs2_parallel_feedback_valid": True,
        },
        "focused": {
            "reference_exit": 1,
            "reference_passed_exact": True,
            "reference_receipt_incomplete": True,
            "native_inventory": focused_inventory,
            "native_discovery_matches": True,
            "preview_exit": 0,
            "preview_no_events": True,
            "preview_receipt_unchanged": True,
            "preview_history_unchanged": True,
            "preview_timing_unchanged": True,
            "jobs1_exit": 1,
            "jobs2_exit": 1,
            "selected_ids": list(_PARALLEL_FOCUSED_SELECTED),
            "selected_exact_jobs1": True,
            "selected_exact_jobs2": True,
            "jobs1_order_native": True,
            "timing_scope_focused_jobs1": True,
            "timing_scope_focused_jobs2": True,
            "timing_ids_exact_jobs1": True,
            "timing_ids_exact_jobs2": True,
            "timing_outcomes_exact_jobs1": True,
            "timing_outcomes_exact_jobs2": True,
            "fixture_counts_exact_jobs1": True,
            "fixture_counts_exact_jobs2": True,
            "fixture_counts_equal": True,
            "per_module_order_native": True,
            "jobs2_overlap": True,
            "jobs2_within_cap": True,
            "live_pid_observation_available": True,
            "receipt_unchanged": True,
            "history_unchanged": True,
        },
        "custom": {
            "preview_exit": 0,
            "preview_no_invocations": True,
            "preview_no_events": True,
            "preview_receipt_unchanged": True,
            "preview_history_unchanged": True,
            "preview_timing_unchanged": True,
            "run_exit": 0,
            "invocations": 1,
            "no_events": True,
            "timing_runner_command": True,
            "timing_empty_tests": True,
            "timing_unavailable_reason": True,
            "receipt_unchanged": True,
            "history_unchanged": True,
            "reason_reported": True,
        },
        "fallback": {
            kind: {
                "exit_codes": {"reference": 0, "jobs2": 0},
                "native_inventory": list(expected_ids),
                "native_discovery_matches": True,
                "passed_exact": True,
                "receipt_equal": True,
                "fresh_receipt_written": True,
                "receipt_keys_exact": True,
                "sorted_passed": True,
                "events_equal_reference": True,
                "native_order_equal": True,
                "fallback_reported": True,
                "serial_only": True,
                "live_pid_observation_available": True,
                "history_unchanged": True,
                "jobs2_parallel_feedback_valid": True,
            }
            for kind, expected_ids in _PARALLEL_FALLBACK_SPECS.items()
        },
        "ordered": {
            "jobs1_exit": 0,
            "jobs1_receipt_equal": True,
            "jobs1_fresh_receipt_written": True,
            "jobs1_feedback_mode": "ordered",
            "jobs1_fallback_null": True,
            "jobs1_order_native": True,
            "jobs1_counts_exact": True,
            "plan_exit": 0,
            "plan_no_events": True,
            "plan_receipt_unchanged": True,
            "plan_history_unchanged": True,
            "plan_diagnostic_valid": True,
            "failfast_exit": 0,
            "failfast_receipt_unchanged": True,
            "failfast_history_unchanged": True,
            "failfast_diagnostic_valid": True,
            "failfast_events_native": True,
            "parallel_rejected": True,
            "parallel_rejected_no_events": True,
            "parallel_rejected_receipt_unchanged": True,
            "parallel_rejected_history_unchanged": True,
        },
        "invalid": {
            "recorder_rejected": True,
            "recorder_no_events": True,
            "recorder_receipt_unchanged": True,
            "recorder_history_unchanged": True,
            "focused_rejected": True,
            "focused_no_events": True,
            "focused_receipt_unchanged": True,
            "focused_history_unchanged": True,
        },
        "mutation": {
            "nonzero_result": True,
            "receipt_unchanged": True,
            "complete_passing": False,
            "history_unchanged": True,
            "overlap_started": True,
            "no_leaked_worker": True,
            "live_pid_observation_available": True,
        },
    }


_PARALLEL_EXPECTED_GOOD = _parallel_expected_result()
_PARALLEL_EXPECTED_FAULTY = {
    "exit_code": 1,
    "json_valid": True,
    "result": {
        "zero_exit": {
            "nonzero_result": True,
            "receipt_unchanged": True,
            "complete_passing": False,
            "overlap_started": True,
            "no_leaked_worker": True,
            "live_pid_observation_available": True,
        },
        "seven_exit": {
            "nonzero_result": True,
            "receipt_unchanged": True,
            "complete_passing": False,
            "overlap_started": True,
            "no_leaked_worker": True,
            "live_pid_observation_available": True,
        },
        "receipt_skip_control": {
            "skipped_receipt_write_rejected": True,
        },
        "dead_setup_overlap_control": {
            "stale_setup_not_overlap": True,
            "live_pid_observation_available": True,
        },
        "serial_worker_control": {
            "serial_not_overlap": True,
            "live_pid_observation_available": True,
        },
        "over_budget_control": {
            "over_budget_detected": True,
            "no_leaked_worker": True,
            "live_pid_observation_available": True,
        },
        "timeout_group_reap_control": {
            "timed_out": True,
            "group_cleanup_complete": True,
            "live_pid_observation_available": True,
        },
        "liveness_unavailable_control": {
            "explicitly_unavailable": True,
            "overlap_rejected": True,
            "no_leak_rejected": True,
        },
    },
    "reason": _PARALLEL_FAULTY_REASON,
}


def _parallel_event_path(project: Path) -> Path:
    return project / ".build/parallel-events.jsonl"


def _parallel_receipt(project: Path) -> bytes:
    path = project / "metadata/provenance/tests.json"
    return path.read_bytes() if path.is_file() else b""


def _parallel_receipt_value(project: Path) -> dict | None:
    return _feedback_receipt_value(_parallel_receipt(project))


def _parallel_history(project: Path) -> bytes:
    path = project / ".build/test-feedback.json"
    return path.read_bytes() if path.is_file() else b""


def _parallel_timing_bytes(project: Path) -> bytes:
    path = project / ".build/test-timings.json"
    return path.read_bytes() if path.is_file() else b""


def _parallel_timing(project: Path) -> dict | None:
    return _feedback_json(project / ".build/test-timings.json")


def _parallel_feedback(project: Path) -> dict | None:
    return _feedback_json(project / ".build/test-parallel-feedback.json")


def _parallel_read_events(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    events: list[dict] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def _parallel_clear_events(project: Path) -> None:
    _parallel_event_path(project).unlink(missing_ok=True)
    (project / ".build/parallel-controller.json").unlink(missing_ok=True)
    shutil.rmtree(project / ".build/parallel-gate", ignore_errors=True)


def _parallel_event_facts(events: list[dict]) -> dict:
    counts: dict[str, int] = {}
    test_starts: list[str] = []
    pids: set[int] = set()
    for event in events:
        phase = event.get("phase")
        name = event.get("name")
        pid = event.get("pid")
        if isinstance(pid, int) and not isinstance(pid, bool):
            pids.add(pid)
        if isinstance(phase, str) and isinstance(name, str):
            key = f"{phase}:{name}"
            counts[key] = counts.get(key, 0) + 1
        if phase == "test_start" and isinstance(name, str):
            test_starts.append(name)
    per_module: dict[str, list[str]] = {}
    for test_id in test_starts:
        per_module.setdefault(test_id.split(".", 1)[0], []).append(test_id)
    return {
        "counts": counts,
        "test_starts": test_starts,
        "per_module": per_module,
        "pids": pids,
    }


def _parallel_event_pairs(events: list[dict]) -> list[tuple[object, object]]:
    return [(event.get("phase"), event.get("name")) for event in events]


def _parallel_pid_alive(pid: int) -> bool | None:
    """Portable process liveness probe; None means liveness is unavailable."""
    if type(pid) is not int or pid <= 0:
        return False
    if os.name == "posix":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return None
        return True
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.OpenProcess(0x1000 | 0x00100000, False, pid)
            if not handle:
                error = ctypes.get_last_error()
                if error == 5:
                    return True
                return False if error == 87 else None
            try:
                code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return None
                return code.value == 259
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return None
    return None


def _parallel_pid_running(pid: int) -> bool | None:
    alive = _parallel_pid_alive(pid)
    if alive is not True:
        return alive
    if os.name == "posix":
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        except OSError:
            return True
        close = stat.rfind(")")
        if close != -1:
            fields = stat[close + 2:].split()
            if fields and fields[0] == "Z":
                return False
    return True


def _parallel_live_pids(
    pids: set[int], *, running_only: bool = False,
) -> tuple[list[int], bool]:
    available = _parallel_pid_alive(os.getpid()) is True
    probe = _parallel_pid_running if running_only else _parallel_pid_alive
    live: list[int] = []
    for pid in sorted(pids):
        state = probe(pid)
        if state is None:
            available = False
        elif state:
            live.append(pid)
    return live, available


def _parallel_wait_pids(pids: set[int], timeout: float) -> tuple[list[int], bool]:
    deadline = time.monotonic() + timeout
    available = True
    while True:
        live, ok = _parallel_live_pids(pids)
        available = available and ok
        if not live or time.monotonic() >= deadline:
            return live, available
        time.sleep(0.02)


def _parallel_terminate_group(proc: subprocess.Popen[str], *, hard: bool = False) -> None:
    if os.name == "posix":
        sig = signal.SIGKILL if hard else signal.SIGTERM
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            try:
                if hard:
                    proc.kill()
                else:
                    proc.terminate()
            except OSError:
                pass
    elif os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True, text=True, check=False,
            )
        except OSError:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            if hard:
                proc.kill()
            else:
                proc.terminate()
        except OSError:
            pass


def _parallel_controller(project: Path) -> dict | None:
    return _feedback_json(project / ".build/parallel-controller.json")


def _parallel_controller_available(controller: dict | None) -> bool:
    return isinstance(controller, dict) and controller.get("liveness_available") is True


def _parallel_controller_overlap(controller: dict | None) -> bool:
    return (
        _parallel_controller_available(controller)
        and bool(controller.get("barrier_overlap_observed"))
        and isinstance(controller.get("max_pending_live"), int)
        and controller["max_pending_live"] >= 2
        and isinstance(controller.get("max_live_workers"), int)
        and controller["max_live_workers"] >= 2
    )


def _parallel_controller_max_live(controller: dict | None) -> int:
    if isinstance(controller, dict) and isinstance(controller.get("max_live_workers"), int):
        return int(controller["max_live_workers"])
    return -1


def _parallel_controller_no_leak(controller: dict | None) -> bool:
    return (
        _parallel_controller_available(controller)
        and controller.get("live_after_exit_count") == 0
        and controller.get("cleanup_complete") is True
    )


def _parallel_seed_receipt(project: Path, label: str) -> bytes:
    payload = json.dumps({"result": f"stale-{label}"}, sort_keys=True).encode("utf-8")
    path = project / "metadata/provenance/tests.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return payload


def _parallel_fresh_receipt(project: Path, reference: bytes, seeded: bytes) -> bool:
    current = _parallel_receipt(project)
    return current != seeded and current == reference


def _parallel_control_script(directory: Path, name: str, source: str) -> Path:
    path = directory / ".build" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


_PARALLEL_CONTROL_HEADER = """import json
import os
import pathlib
import subprocess
import sys
import time

_ROOT = pathlib.Path(__file__).resolve().parents[1]
_EVENTS = _ROOT / ".build" / "parallel-events.jsonl"
_GATE = _ROOT / ".build" / "parallel-gate"

def log(phase, name, module, pid):
    _EVENTS.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"phase": phase, "name": name, "module": module, "pid": pid}, sort_keys=True) + "\\n"
    fd = os.open(str(_EVENTS), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, payload.encode("utf-8"))
    finally:
        os.close(fd)
"""

_PARALLEL_DEAD_SETUP_SCRIPT = _PARALLEL_CONTROL_HEADER + """
if len(sys.argv) > 1 and sys.argv[1] == "child":
    log("module_setup", "fake_dead", "fake_dead", os.getpid())
    sys.exit(0)

child = subprocess.Popen([sys.executable, "-B", __file__, "child"])
child.wait()
log("module_setup", "fake_live", "fake_live", os.getpid())
release = _GATE / "fake_live.release"
deadline = time.monotonic() + 3.0
while not release.exists() and time.monotonic() < deadline:
    time.sleep(0.01)
log("module_teardown", "fake_live", "fake_live", os.getpid())
"""

_PARALLEL_OVER_BUDGET_SCRIPT = _PARALLEL_CONTROL_HEADER + """
if len(sys.argv) > 1:
    idx = sys.argv[1]
    log("module_setup", f"fake_{idx}", f"fake_{idx}", os.getpid())
    release = _GATE / f"fake_{idx}.release"
    deadline = time.monotonic() + 5.0
    while not release.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    log("module_teardown", f"fake_{idx}", f"fake_{idx}", os.getpid())
    sys.exit(0)

children = [subprocess.Popen([sys.executable, "-B", __file__, str(i)]) for i in range(3)]
for child in children:
    child.wait()
"""

_PARALLEL_HANG_SCRIPT = _PARALLEL_CONTROL_HEADER + """
if len(sys.argv) > 1 and sys.argv[1] == "child":
    log("module_setup", "hang_child", "hang_child", os.getpid())
    time.sleep(30)
    sys.exit(0)

child = subprocess.Popen([sys.executable, "-B", __file__, "child"])
child.wait()
"""

_PARALLEL_ONE_MODULE_SCRIPT = _PARALLEL_CONTROL_HEADER + """
log("module_setup", "fake_one", "fake_one", os.getpid())
time.sleep(0.1)
log("module_teardown", "fake_one", "fake_one", os.getpid())
"""


def _parallel_per_module(specs: dict) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for module in sorted(specs):
        result[module] = [test_id for test_id in _parallel_spec_inventory(specs) if test_id.startswith(module + ".")]
    return result


def _parallel_reason_reported(output: str, records: list[dict | None] | tuple = ()) -> bool:
    for record in records:
        if isinstance(record, dict):
            for key in ("fallback_reason", "unavailable_reason", "reason"):
                value = record.get(key)
                if isinstance(value, str) and value.strip():
                    return True
    for line in output.lower().splitlines():
        if any(key in line for key in ("parallel", "worker", "--jobs", "serial")) and any(
            reason in line
            for reason in (
                "unavailable", "fallback", "serial", "unsupported", "cannot",
                "not support", "single", "once",
            )
        ):
            return True
    return False


def _parallel_timing_facts(
    project: Path,
    expected_ids: list[str],
    *,
    scope: str,
    expected_outcomes: dict[str, str] | None = None,
) -> dict[str, bool]:
    record = _parallel_timing(project)
    if not isinstance(record, dict):
        return {
            "scope_focused": False, "ids_exact": False, "outcomes_exact": False,
            "runner_unittest": False, "unavailable_absent": False,
        }
    tests = record.get("tests")
    ids: list[str] = []
    outcomes: dict[str, str] = {}
    if isinstance(tests, list):
        for item in tests:
            if not isinstance(item, dict):
                continue
            test_id = item.get("id")
            outcome = item.get("outcome")
            if isinstance(test_id, str) and isinstance(outcome, str):
                ids.append(test_id)
                outcomes[test_id] = outcome
    return {
        "scope_focused": record.get("scope") == scope,
        "ids_exact": ids == sorted(expected_ids),
        "outcomes_exact": expected_outcomes is not None and outcomes == expected_outcomes,
        "runner_unittest": record.get("runner") == "python-unittest",
        "unavailable_absent": record.get("unavailable_reason") is None,
    }


def _parallel_feedback_valid(project: Path) -> bool:
    record = _parallel_feedback(project)
    return (
        isinstance(record, dict)
        and type(record.get("version")) is int
        and bool(record)
    )


def _parallel_receipt_facts(
    project: Path, expected_passed: list[str]
) -> dict:
    raw = _parallel_receipt(project)
    value = _feedback_receipt_value(raw)
    passed = value.get("passed") if isinstance(value, dict) else None
    return {
        "raw": raw,
        "value": value,
        "keys_exact": isinstance(value, dict) and set(value) == {"inputs", "result", "passed"},
        "result": value.get("result") if isinstance(value, dict) else None,
        "sorted_passed": isinstance(passed, list) and passed == sorted(passed),
        "passed_exact": passed == sorted(expected_passed),
    }


def _parallel_diagnostic_valid(
    project: Path,
    mode: str,
    expected_order: list[str],
    expected_executed: list[str],
    expected_unstarted: list[str],
) -> bool:
    record = _feedback_record(project, "test-feedback-diagnostic.json")
    if not isinstance(record, dict):
        return False
    revision = _git(project, "rev-parse", "HEAD")
    if not _feedback_diagnostic_fields_ok(record, mode, revision):
        return False
    planned = _feedback_planned_tests(record)
    return (
        planned == expected_order
        and record.get("executed") == expected_executed
        and record.get("unstarted") == expected_unstarted
        and record.get("first_failure_seconds") is None
        and record.get("fallback_reason") is None
    )


def _parallel_module_source(
    module: str,
    classes: list[tuple[str, tuple[str, ...]]],
    *,
    fail: set[str] | None = None,
    error: set[str] | None = None,
    skip: set[str] | None = None,
    expected_failure: set[str] | None = None,
    unexpected_success: set[str] | None = None,
    module_error: bool = False,
    class_error: set[str] | None = None,
    noisy: bool = False,
    crash: tuple[str, int] | None = None,
    mutate: str | None = None,
    extra: str = "",
) -> str:
    fail = fail or set()
    error = error or set()
    skip = skip or set()
    expected_failure = expected_failure or set()
    unexpected_success = unexpected_success or set()
    class_error = class_error or set()
    lines = [
        "import json",
        "import os",
        "import pathlib",
        "import sys",
        "import time",
        "import unittest",
        "",
        "_ROOT = pathlib.Path(__file__).resolve().parents[2]",
        "_EVENTS = _ROOT / '.build' / 'parallel-events.jsonl'",
        "_GATE = _ROOT / '.build' / 'parallel-gate'",
        "",
        "def _log(phase, name):",
        "    _EVENTS.parent.mkdir(parents=True, exist_ok=True)",
        "    payload = json.dumps({'phase': phase, 'name': name, 'module': __name__, 'pid': os.getpid()}, sort_keys=True) + '\\n'",
        "    fd = os.open(str(_EVENTS), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)",
        "    try:",
        "        os.write(fd, payload.encode('utf-8'))",
        "    finally:",
        "        os.close(fd)",
        "",
        "def _gate():",
        "    release = _GATE / (__name__ + '.release')",
        "    deadline = time.monotonic() + 15.0",
        "    while not release.exists() and time.monotonic() < deadline:",
        "        time.sleep(0.01)",
        "    if not release.exists():",
        "        _log('gate_timeout', __name__)",
        "",
    ]
    if module_error:
        lines += [
            "def setUpModule():",
            "    _log('module_setup', __name__)",
            "    raise RuntimeError('module setup boom')",
            "",
        ]
    else:
        lines += [
            "def setUpModule():",
            "    _log('module_setup', __name__)",
            "    _gate()",
        ]
        if noisy:
            lines += [
                "    print('{\"result\": \"passed\", \"passed\": [\"foreign.module.Foreign.test_fake\"]}', flush=True)",
                "    print('{\"error\": \"fake protocol\"}', file=sys.stderr, flush=True)",
            ]
        lines += [
            "",
            "def tearDownModule():",
            "    _log('module_teardown', __name__)",
            "",
        ]
    for class_name, tests in classes:
        lines.append(f"class {class_name}(unittest.TestCase):")
        if class_name in class_error:
            lines += [
                "    @classmethod",
                "    def setUpClass(cls):",
                "        _log('class_setup', f'{__name__}.{cls.__name__}')",
                "        raise RuntimeError('class setup boom')",
            ]
        else:
            lines += [
                "    @classmethod",
                "    def setUpClass(cls):",
                "        _log('class_setup', f'{__name__}.{cls.__name__}')",
                "    @classmethod",
                "    def tearDownClass(cls):",
                "        _log('class_teardown', f'{__name__}.{cls.__name__}')",
                "    def setUp(self):",
                "        _log('test_start', self.id())",
                "    def tearDown(self):",
                "        _log('test_end', self.id())",
            ]
        for test in tests:
            if test in expected_failure or test in unexpected_success:
                lines.append("    @unittest.expectedFailure")
            lines.append(f"    def {test}(self):")
            if crash is not None and test == crash[0]:
                lines += [f"        os._exit({crash[1]})"]
            elif test in expected_failure:
                lines += ["        self.assertEqual(1, 2)"]
            elif test in error:
                lines += ["        raise RuntimeError('seeded error')"]
            elif test in fail:
                lines += ["        self.assertEqual(1, 2)"]
            elif test in skip:
                lines += ["        self.skipTest('seeded skip')"]
            elif test == mutate:
                lines += [
                    "        pathlib.Path('metadata/evidence-sentinel.txt').write_text('mutated\\n', encoding='utf-8')",
                    "        self.assertTrue(True)",
                ]
            else:
                lines += ["        self.assertTrue(True)"]
        lines.append("")
    if extra:
        lines.append(extra)
    return "\n".join(lines)


def _parallel_fixture(root: Path, destination: Path, kind: str) -> Path:
    destination.mkdir(parents=True)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(root / "implementations", destination / "implementations", ignore=ignore)
    (destination / "tools").mkdir()
    shutil.copy2(root / "tools/record_checks.py", destination / "tools/record_checks.py")
    (destination / "ontology").mkdir()
    shutil.copy2(root / "ontology/semantic-index.json", destination / "ontology/semantic-index.json")
    (destination / ".gitignore").write_text(".build/\n__pycache__/\n", encoding="utf-8")
    config = (
        '[project]\nname = "ParallelFixture"\nschema = 1\nworkspace = "."\n\n'
        '[sources]\nsections = ["specs/*.md"]\n'
    )
    if kind == "custom":
        config += '\n[test]\ncommand = ["{python}", "tools/custom_test.py"]\n'
    (destination / "specmake.toml").write_text(config, encoding="utf-8")
    (destination / "specs").mkdir()
    (destination / "specs/base.md").write_text(
        "# Base\n\n## FR-01 Existing\nBase.\n\n## FR-02 Other\nOther.\n\n"
        "## FM-01 Existing\nBase.\n\n## FM-02 Other\nOther.\n\n"
        "## AC-01 Existing\nBase.\n\n## AC-02 Other\nOther.\n",
        encoding="utf-8",
    )
    _write_json(destination / "metadata/dependencies/trace.json", {
        "FM-01": ["FR-01"], "AC-01": ["FM-01"],
        "FR-02": ["FR-01"], "FM-02": ["FR-02"], "AC-02": ["FM-02"],
    })
    _write_json(destination / "metadata/development.json", {
        "evidence_inputs": [
            "tests/python/*.py", "metadata/*.json", "metadata/evidence-sentinel.txt", "specs/*.md",
        ],
        "requirements": {
            "FR-01": ["implemented", "Parallel fixture.", ["AC-01"]],
            "FR-02": ["implemented", "Other fixture scope.", ["AC-02"]],
        },
        "milestones": [],
    })
    _write_json(destination / "metadata/relevance.json", {
        "requirement": {"FR-01": None, "FR-02": None},
        "component": {"Runner": None},
        "process": {"Verify": None},
        "contexts": {
            "verify": {"requirement": "FR-01", "component": "Runner", "process": "Verify"},
            "other": {"requirement": "FR-02", "component": "Runner", "process": "Verify"},
        },
        "flows": [],
        "steps": [],
    })
    (destination / "metadata/evidence-sentinel.txt").write_text("original\n", encoding="utf-8")
    (destination / "metadata/provenance").mkdir(parents=True)
    (destination / "metadata/provenance/tests.json").write_bytes(b'{"result":"sentinel"}')
    tests = destination / "tests/python"
    tests.mkdir(parents=True)
    semantic_nodes: dict[str, object] = {
        "FR-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "FR-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
        "FM-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "FM-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
        "AC-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
        "AC-02": {"properties": {"relevancy": [{"requirement": "FR-02"}]}},
    }
    edges: list[dict[str, object]] = []

    def add_links(links: tuple) -> None:
        for node_id, test_id, filename, text in links:
            semantic_nodes[node_id] = {
                "kind": "Test",
                "regions": [{
                    "path": f"tests/python/{filename}", "role": "declaration", "ordinal": 0,
                    "text": text, "prefix": "\n    ",
                }],
            }
            edges.append({
                "id": f"{node_id}-FR-01", "source": node_id, "target": "FR-01",
                "relation": "verifies", "property": "whole@1", "context": {"target": "python"},
                "standing": "accepted", "origin": "authored", "basis": {"case": "AC-01"},
            })

    if kind == "passing":
        for module, classes in _PARALLEL_PASSING_SPECS.items():
            (tests / f"{module}.py").write_text(
                _parallel_module_source(module, classes, noisy=module == "test_gamma"),
                encoding="utf-8",
            )
    elif kind == "failing":
        (tests / "test_alpha.py").write_text(
            _parallel_module_source("test_alpha", _PARALLEL_FAILING_SPECS["test_alpha"]),
            encoding="utf-8",
        )
        (tests / "test_broken.py").write_text(
            _parallel_module_source(
                "test_broken", _PARALLEL_FAILING_SPECS["test_broken"], module_error=True,
            ),
            encoding="utf-8",
        )
        (tests / "test_class_broken.py").write_text(
            _parallel_module_source(
                "test_class_broken", _PARALLEL_FAILING_SPECS["test_class_broken"],
                class_error={"BrokenClass"},
            ),
            encoding="utf-8",
        )
        (tests / "test_outcomes.py").write_text(
            _parallel_module_source(
                "test_outcomes", _PARALLEL_FAILING_SPECS["test_outcomes"],
                fail={"test_fail"}, error={"test_error"}, skip={"test_skip"},
                expected_failure={"test_expected"}, unexpected_success={"test_unexpected"},
            ),
            encoding="utf-8",
        )
    elif kind == "focused":
        (tests / "test_alpha.py").write_text(
            _parallel_module_source("test_alpha", _PARALLEL_FOCUSED_SPECS["test_alpha"]),
            encoding="utf-8",
        )
        (tests / "test_beta.py").write_text(
            _parallel_module_source(
                "test_beta", _PARALLEL_FOCUSED_SPECS["test_beta"], fail={"test_beta_fail"},
            ),
            encoding="utf-8",
        )
        (tests / "test_gamma.py").write_text(
            _parallel_module_source("test_gamma", _PARALLEL_FOCUSED_SPECS["test_gamma"]),
            encoding="utf-8",
        )
        add_links(_PARALLEL_FOCUSED_LINKS)
    elif kind == "custom":
        (tests / "test_alpha.py").write_text(
            _parallel_module_source("test_alpha", _PARALLEL_CUSTOM_SPECS["test_alpha"]),
            encoding="utf-8",
        )
        (destination / "tools/custom_test.py").write_text(
            "import pathlib\n"
            "path = pathlib.Path('.build/custom-invocations.log')\n"
            "path.parent.mkdir(parents=True, exist_ok=True)\n"
            "with path.open('a', encoding='utf-8') as handle:\n"
            "    handle.write('run\\n')\n",
            encoding="utf-8",
        )
        add_links(((
            "TEST-01", "test_alpha.AlphaOne.test_alpha_one", "test_alpha.py", "def test_alpha_one(",
        ),))
    elif kind == "load_tests":
        (tests / "test_alpha.py").write_text(
            _parallel_module_source("test_alpha", [("AlphaOne", ("test_alpha_one",))]),
            encoding="utf-8",
        )
        (tests / "test_custom.py").write_text(
            _parallel_module_source(
                "test_custom", [("CustomCase", ("test_custom",))],
                extra="\ndef load_tests(loader, tests, pattern):\n"
                      "    return loader.loadTestsFromTestCase(CustomCase)\n",
            ),
            encoding="utf-8",
        )
    elif kind == "custom_suite":
        (tests / "test_alpha.py").write_text(
            _parallel_module_source("test_alpha", [("AlphaOne", ("test_alpha_one",))]),
            encoding="utf-8",
        )
        (tests / "test_custom_suite.py").write_text(
            _parallel_module_source(
                "test_custom_suite", [("CustomCase", ("test_custom",))],
                extra="\nclass CustomSuite(unittest.TestSuite):\n    pass\n\n"
                      "def load_tests(loader, tests, pattern):\n"
                      "    return CustomSuite([CustomCase('test_custom')])\n",
            ),
            encoding="utf-8",
        )
    elif kind == "duplicate_ids":
        (tests / "test_alpha.py").write_text(
            _parallel_module_source("test_alpha", [("AlphaOne", ("test_alpha_one",))]),
            encoding="utf-8",
        )
        (tests / "test_duplicate.py").write_text(
            _parallel_module_source(
                "test_duplicate", [("DuplicateCase", ("test_one",))],
                extra="\ndef load_tests(loader, tests, pattern):\n"
                      "    return unittest.TestSuite([DuplicateCase('test_one'), DuplicateCase('test_one')])\n",
            ),
            encoding="utf-8",
        )
    elif kind in ("crash_zero", "crash_seven"):
        code = 0 if kind == "crash_zero" else 7
        (tests / "test_ok.py").write_text(
            _parallel_module_source("test_ok", _PARALLEL_CRASH_SPECS["test_ok"]),
            encoding="utf-8",
        )
        (tests / "test_crash.py").write_text(
            _parallel_module_source(
                "test_crash", _PARALLEL_CRASH_SPECS["test_crash"], crash=("test_crash", code),
            ),
            encoding="utf-8",
        )
    elif kind == "mutation":
        (tests / "test_ok.py").write_text(
            _parallel_module_source("test_ok", _PARALLEL_MUTATION_SPECS["test_ok"]),
            encoding="utf-8",
        )
        (tests / "test_mutate.py").write_text(
            _parallel_module_source(
                "test_mutate", _PARALLEL_MUTATION_SPECS["test_mutate"], mutate="test_mutate",
            ),
            encoding="utf-8",
        )
    else:
        raise RuntimeError(f"unknown parallel fixture kind {kind}")
    _write_json(destination / "metadata/semantic.json", {
        "version": "1", "nodes": semantic_nodes, "edges": edges,
    })
    _git(destination, "init", "-q")
    _git(destination, "config", "user.name", "Parallel Fixture")
    _git(destination, "config", "user.email", "fixture@example.invalid")
    _git(destination, "add", ".")
    _git(destination, "commit", "-qm", "parallel fixture")
    return destination


def _parallel_run_command(
    fixture: Path,
    command: list[str],
    *,
    target: int,
    total_modules: int,
    timeout: float = 10.0,
    process_timeout: float = 30.0,
    observe_window: float = 0.2,
) -> subprocess.CompletedProcess[str]:
    _parallel_clear_events(fixture)
    gate = fixture / ".build/parallel-gate"
    gate.mkdir(parents=True, exist_ok=True)
    events_path = _parallel_event_path(fixture)
    stop = threading.Event()
    stats: dict[str, object] = {
        "liveness_available": _parallel_pid_alive(os.getpid()) is True,
        "max_live_workers": 0,
        "max_pending_live": 0,
        "barrier_overlap_observed": False,
        "forced_release": False,
        "tracked_pid_count": 0,
        "invalid_pid_events": 0,
    }

    def controller() -> None:
        processed = 0
        known_pids: set[int] = set()
        pending: dict[int, str] = {}
        started = 0
        wait_since: float | None = None
        observe_since: float | None = None
        forced = False
        max_live = 0
        max_pending_live = 0
        overlap = False

        def release_pending() -> None:
            for module in set(pending.values()):
                try:
                    (gate / f"{module}.release").write_text("release\n", encoding="utf-8")
                except OSError:
                    pass
            pending.clear()

        while not stop.is_set():
            events = _parallel_read_events(events_path)
            for event in events[processed:]:
                phase = event.get("phase")
                module = event.get("module")
                pid = event.get("pid")
                if type(pid) is not int or pid <= 0:
                    stats["invalid_pid_events"] = int(stats["invalid_pid_events"]) + 1
                    continue
                if phase == "module_setup" and isinstance(module, str):
                    known_pids.add(pid)
                    pending[pid] = module
                    started += 1
                elif phase == "module_teardown":
                    pending.pop(pid, None)
            processed = len(events)
            stats["tracked_pid_count"] = len(known_pids)
            live_known, ok_known = _parallel_live_pids(known_pids, running_only=True)
            live_set = set(live_known)
            if not ok_known:
                stats["liveness_available"] = False
            live_count = len(live_known)
            if live_count > max_live:
                max_live = live_count
            for pid in list(pending):
                if pid not in live_set:
                    pending.pop(pid, None)
            pending_count = len(pending)
            if pending_count > max_pending_live:
                max_pending_live = pending_count
            if pending_count >= 2 and live_count >= 2:
                overlap = True
            stats["max_live_workers"] = max_live
            stats["max_pending_live"] = max_pending_live
            stats["barrier_overlap_observed"] = overlap

            if pending_count:
                reached = (
                    forced
                    or pending_count >= target
                    or (total_modules is not None and started >= total_modules)
                )
                if reached:
                    if observe_since is None:
                        observe_since = time.monotonic()
                    if forced or time.monotonic() - observe_since >= observe_window:
                        release_pending()
                        observe_since = None
                        wait_since = None
                else:
                    observe_since = None
                    if wait_since is None:
                        wait_since = time.monotonic()
                    if time.monotonic() - wait_since >= timeout:
                        forced = True
                        stats["forced_release"] = True
                        release_pending()
                        wait_since = None
            else:
                observe_since = None
                if not pending:
                    wait_since = None
            stop.wait(0.01)

    thread = threading.Thread(target=controller, daemon=True)
    thread.start()
    popen_kwargs: dict[str, object] = {}
    if os.name == "posix":
        popen_kwargs["start_new_session"] = True
    elif os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(
        command,
        cwd=fixture,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **popen_kwargs,
    )
    timed_out = False
    stdout = ""
    stderr = ""
    try:
        try:
            stdout, stderr = proc.communicate(timeout=process_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _parallel_terminate_group(proc)
            try:
                stdout, stderr = proc.communicate(timeout=2.0)
            except subprocess.TimeoutExpired:
                _parallel_terminate_group(proc, hard=True)
                stdout, stderr = proc.communicate()
    finally:
        stop.set()
        thread.join(timeout=2.0)
    stats["process_timed_out"] = timed_out
    tracked_pids = {
        pid for pid in _parallel_event_facts(_parallel_read_events(events_path))["pids"]
        if type(pid) is int and pid > 0
    }
    live_after, ok_after = _parallel_wait_pids(tracked_pids, 0.5)
    if not ok_after:
        stats["liveness_available"] = False
    stats["live_after_exit_count"] = len(live_after)
    cleanup_needed = timed_out or bool(live_after)
    if cleanup_needed:
        _parallel_terminate_group(proc, hard=True)
        live_after_cleanup, ok_cleanup = _parallel_wait_pids(tracked_pids, 1.0)
        if not ok_cleanup:
            stats["liveness_available"] = False
        stats["cleanup_complete"] = not live_after_cleanup and bool(stats["liveness_available"])
    else:
        stats["cleanup_complete"] = bool(stats["liveness_available"])
    _write_json(fixture / ".build/parallel-controller.json", stats)
    return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr)


def _parallel_run_recorder(
    fixture: Path,
    args: list[str],
    *,
    target: int,
    total_modules: int,
    timeout: float = 10.0,
    process_timeout: float = 30.0,
    observe_window: float = 0.2,
) -> subprocess.CompletedProcess[str]:
    return _parallel_run_command(
        fixture,
        [sys.executable, "-B", str(fixture / "tools/record_checks.py"), *args],
        target=target,
        total_modules=total_modules,
        timeout=timeout,
        process_timeout=process_timeout,
        observe_window=observe_window,
    )


def _parallel_run_focused(
    fixture: Path,
    args: list[str],
    *,
    target: int,
    total_modules: int,
    timeout: float = 10.0,
    process_timeout: float = 30.0,
    observe_window: float = 0.2,
) -> subprocess.CompletedProcess[str]:
    return _parallel_run_command(
        fixture,
        [
            sys.executable, "-B", str(fixture / "implementations/python/specmake.py"),
            "--project", str(fixture), "test", *args,
        ],
        target=target,
        total_modules=total_modules,
        timeout=timeout,
        process_timeout=process_timeout,
        observe_window=observe_window,
    )


def _scenario_parallel(root: Path) -> dict:
    """Bounded module-level parallel verification controls for CLM-86-PARALLEL."""
    with tempfile.TemporaryDirectory(prefix="parallel-readiness-") as tmp:
        base = Path(tmp)
        passing_inventory = _parallel_spec_inventory(_PARALLEL_PASSING_SPECS)
        passing_counts = _parallel_expected_counts(_PARALLEL_PASSING_SPECS)
        failing_inventory = _parallel_spec_inventory(_PARALLEL_FAILING_SPECS)
        focused_inventory = _parallel_spec_inventory(_PARALLEL_FOCUSED_SPECS)
        focused_counts = _parallel_expected_counts(_PARALLEL_FOCUSED_SELECTED_SPECS)
        passing_expected_per_module = _parallel_per_module(_PARALLEL_PASSING_SPECS)
        focused_expected_per_module = _parallel_per_module(_PARALLEL_FOCUSED_SELECTED_SPECS)

        # Passing fixture: reference, --jobs 1, --jobs 2 and --jobs 4.
        passing = _parallel_fixture(root, base / "passing", "passing")
        passing_native = [
            test_id for group in _feedback_native_plan(passing) for test_id in group["tests"]
        ]
        ref_proc = _parallel_run_recorder(
            passing, [], target=1, total_modules=3, timeout=10.0,
        )
        ref_events = _parallel_read_events(_parallel_event_path(passing))
        ref_facts = _parallel_event_facts(ref_events)
        ref_receipt = _parallel_receipt(passing)
        ref_history = _parallel_history(passing)
        ref_controller = _parallel_controller(passing)

        j1_seed = _parallel_seed_receipt(passing, "jobs1")
        j1_proc = _parallel_run_recorder(
            passing, ["--jobs", "1"], target=1, total_modules=3, timeout=10.0,
        )
        j1_events = _parallel_read_events(_parallel_event_path(passing))
        j1_facts = _parallel_event_facts(j1_events)
        j1_receipt = _parallel_receipt(passing)
        j1_fresh = _parallel_fresh_receipt(passing, ref_receipt, j1_seed)
        j1_history = _parallel_history(passing)
        j1_receipt_facts = _parallel_receipt_facts(passing, passing_inventory)
        j1_controller = _parallel_controller(passing)

        j2_seed = _parallel_seed_receipt(passing, "jobs2")
        j2_proc = _parallel_run_recorder(
            passing, ["--jobs", "2"], target=2, total_modules=3, timeout=10.0,
        )
        j2_events = _parallel_read_events(_parallel_event_path(passing))
        j2_facts = _parallel_event_facts(j2_events)
        j2_receipt = _parallel_receipt(passing)
        j2_fresh = _parallel_fresh_receipt(passing, ref_receipt, j2_seed)
        j2_history = _parallel_history(passing)
        j2_receipt_facts = _parallel_receipt_facts(passing, passing_inventory)
        j2_controller = _parallel_controller(passing)
        j2_timing = _parallel_timing_facts(
            passing,
            passing_inventory,
            scope="full",
            expected_outcomes={test_id: "passed" for test_id in passing_inventory},
        )

        j4_seed = _parallel_seed_receipt(passing, "jobs4")
        j4_proc = _parallel_run_recorder(
            passing, ["--jobs", "4"], target=3, total_modules=3, timeout=10.0,
        )
        j4_events = _parallel_read_events(_parallel_event_path(passing))
        j4_facts = _parallel_event_facts(j4_events)
        j4_receipt = _parallel_receipt(passing)
        j4_fresh = _parallel_fresh_receipt(passing, ref_receipt, j4_seed)
        j4_history = _parallel_history(passing)
        j4_controller = _parallel_controller(passing)
        j4_timing = _parallel_timing_facts(
            passing,
            passing_inventory,
            scope="full",
            expected_outcomes={test_id: "passed" for test_id in passing_inventory},
        )
        noise = "foreign.module.Foreign.test_fake"
        noise_emitted = noise in (ref_proc.stdout + ref_proc.stderr)
        noise_isolated = (
            noise_emitted
            and j2_proc.returncode == 0
            and j2_receipt_facts["passed_exact"]
            and noise not in (j2_receipt_facts["value"] or {}).get("passed", [])
        )
        passing_live_available = all(
            _parallel_controller_available(controller)
            for controller in (ref_controller, j1_controller, j2_controller, j4_controller)
        )
        passing_result = {
            "exit_codes": {
                "default": ref_proc.returncode,
                "jobs1": j1_proc.returncode,
                "jobs2": j2_proc.returncode,
                "jobs4": j4_proc.returncode,
            },
            "native_inventory": passing_native,
            "native_discovery_matches": passing_native == passing_inventory,
            "receipt_equal_default_jobs1": j1_receipt == ref_receipt,
            "receipt_equal_jobs1_jobs2": j2_receipt == j1_receipt,
            "receipt_equal_jobs1_jobs4": j4_receipt == j1_receipt,
            "receipt_fresh_write_jobs1": j1_fresh,
            "receipt_fresh_write_jobs2": j2_fresh,
            "receipt_fresh_write_jobs4": j4_fresh,
            "live_pid_observation_available": passing_live_available,
            "receipt_result": j2_receipt_facts["result"],
            "receipt_keys_exact": j2_receipt_facts["keys_exact"],
            "sorted_passed": j2_receipt_facts["sorted_passed"],
            "passed_exact": j2_receipt_facts["passed_exact"],
            "reference_order_native": ref_facts["test_starts"] == passing_inventory,
            "jobs1_order_native": j1_facts["test_starts"] == passing_inventory,
            "fixture_counts_exact": {
                "reference": ref_facts["counts"] == passing_counts,
                "jobs1": j1_facts["counts"] == passing_counts,
                "jobs2": j2_facts["counts"] == passing_counts,
                "jobs4": j4_facts["counts"] == passing_counts,
            },
            "jobs2_per_module_order_native": (
                j2_facts["per_module"] == passing_expected_per_module
            ),
            "jobs4_per_module_order_native": (
                j4_facts["per_module"] == passing_expected_per_module
            ),
            "jobs2_overlap": _parallel_controller_overlap(j2_controller),
            "jobs2_within_cap": (
                _parallel_controller_available(j2_controller)
                and _parallel_controller_max_live(j2_controller) <= 2
            ),
            "jobs4_overlap": _parallel_controller_overlap(j4_controller),
            "jobs4_within_cap": (
                _parallel_controller_available(j4_controller)
                and _parallel_controller_max_live(j4_controller) <= 4
            ),
            "jobs4_bounded_by_units": (
                _parallel_controller_available(j4_controller)
                and _parallel_controller_max_live(j4_controller)
                <= len(_PARALLEL_PASSING_SPECS)
            ),
            "jobs1_serial_only": (
                _parallel_controller_available(j1_controller)
                and _parallel_controller_max_live(j1_controller) == 1
            ),
            "feedback_history_equal_default_jobs1": j1_history == ref_history,
            "feedback_history_preserved_jobs2": j2_history == j1_history,
            "feedback_history_preserved_jobs4": j4_history == j1_history,
            "jobs2_timing_valid": all(j2_timing.values()),
            "jobs4_timing_valid": all(j4_timing.values()),
            "jobs2_parallel_feedback_valid": _parallel_feedback_valid(passing),
            "jobs4_parallel_feedback_valid": _parallel_feedback_valid(passing),
            "protocol_noise_emitted": noise_emitted,
            "protocol_noise_isolated": noise_isolated,
        }

        # Failing fixture: outcome, fixture-error and completeness semantics.
        failing = _parallel_fixture(root, base / "failing", "failing")
        failing_native = [
            test_id for group in _feedback_native_plan(failing) for test_id in group["tests"]
        ]
        fail_ref_proc = _parallel_run_recorder(
            failing, [], target=1, total_modules=4, timeout=10.0,
        )
        fail_ref_events = _parallel_read_events(_parallel_event_path(failing))
        fail_ref_facts = _parallel_event_facts(fail_ref_events)
        fail_ref_receipt = _parallel_receipt(failing)
        fail_ref_history = _parallel_history(failing)
        fail_par_seed = _parallel_seed_receipt(failing, "failing-jobs2")
        fail_par_proc = _parallel_run_recorder(
            failing, ["--jobs", "2"], target=1, total_modules=4, timeout=10.0,
        )
        fail_par_events = _parallel_read_events(_parallel_event_path(failing))
        fail_par_facts = _parallel_event_facts(fail_par_events)
        fail_par_receipt = _parallel_receipt(failing)
        fail_par_fresh = _parallel_fresh_receipt(failing, fail_ref_receipt, fail_par_seed)
        fail_par_history = _parallel_history(failing)
        fail_receipt_facts = _parallel_receipt_facts(failing, _PARALLEL_FAILING_PASSED)
        failing_result = {
            "exit_codes": {"reference": fail_ref_proc.returncode, "jobs2": fail_par_proc.returncode},
            "native_inventory": failing_native,
            "native_discovery_matches": failing_native == failing_inventory,
            "passed_exact": fail_receipt_facts["passed_exact"],
            "receipt_equal": fail_par_receipt == fail_ref_receipt,
            "fresh_receipt_written": fail_par_fresh,
            "receipt_result": fail_receipt_facts["result"],
            "receipt_keys_exact": fail_receipt_facts["keys_exact"],
            "sorted_passed": fail_receipt_facts["sorted_passed"],
            "feedback_history_preserved": fail_par_history == fail_ref_history,
            "fixture_counts_equal": fail_par_facts["counts"] == fail_ref_facts["counts"],
            "module_test_orders_equal": fail_par_facts["per_module"] == fail_ref_facts["per_module"],
            "jobs2_parallel_feedback_valid": _parallel_feedback_valid(failing),
        }

        # Focused fixture: linked selection, preview, failure exit and no receipt renewal.
        focused = _parallel_fixture(root, base / "focused", "focused")
        focused_native = [
            test_id for group in _feedback_native_plan(focused) for test_id in group["tests"]
        ]
        focused_ref_proc = _parallel_run_recorder(
            focused, [], target=1, total_modules=3, timeout=10.0,
        )
        focused_ref_controller = _parallel_controller(focused)
        focused_receipt = _parallel_receipt(focused)
        focused_history = _parallel_history(focused)
        focused_timing_before = _parallel_timing_bytes(focused)
        focused_ref_facts = _parallel_receipt_facts(focused, _PARALLEL_FOCUSED_REFERENCE_PASSED)
        preview_proc = _parallel_run_focused(
            focused, ["FR-01", "--list", "--jobs", "2"],
            target=1, total_modules=3, timeout=10.0,
        )
        preview_controller = _parallel_controller(focused)
        preview_events = _parallel_read_events(_parallel_event_path(focused))
        preview_result = {
            "exit": preview_proc.returncode,
            "no_events": not preview_events,
            "receipt_unchanged": _parallel_receipt(focused) == focused_receipt,
            "history_unchanged": _parallel_history(focused) == focused_history,
            "timing_unchanged": _parallel_timing_bytes(focused) == focused_timing_before,
        }
        fj1_proc = _parallel_run_focused(
            focused, ["FR-01", "--jobs", "1"],
            target=1, total_modules=2, timeout=10.0,
        )
        fj1_controller = _parallel_controller(focused)
        fj1_events = _parallel_read_events(_parallel_event_path(focused))
        fj1_facts = _parallel_event_facts(fj1_events)
        fj1_timing = _parallel_timing_facts(
            focused, _PARALLEL_FOCUSED_SELECTED,
            scope="focused", expected_outcomes=_PARALLEL_FOCUSED_OUTCOMES,
        )
        fj1_timing_record = _parallel_timing(focused)
        fj1_receipt_unchanged = _parallel_receipt(focused) == focused_receipt
        fj1_history_unchanged = _parallel_history(focused) == focused_history

        fj2_proc = _parallel_run_focused(
            focused, ["FR-01", "--jobs", "2"],
            target=2, total_modules=2, timeout=10.0,
        )
        fj2_controller = _parallel_controller(focused)
        fj2_events = _parallel_read_events(_parallel_event_path(focused))
        fj2_facts = _parallel_event_facts(fj2_events)
        fj2_timing = _parallel_timing_facts(
            focused, _PARALLEL_FOCUSED_SELECTED,
            scope="focused", expected_outcomes=_PARALLEL_FOCUSED_OUTCOMES,
        )
        fj2_receipt_unchanged = _parallel_receipt(focused) == focused_receipt
        fj2_history_unchanged = _parallel_history(focused) == focused_history
        selected = _PARALLEL_FOCUSED_SELECTED
        focused_result = {
            "reference_exit": focused_ref_proc.returncode,
            "reference_passed_exact": focused_ref_facts["passed_exact"],
            "reference_receipt_incomplete": focused_ref_facts["result"] == "incomplete",
            "native_inventory": focused_native,
            "native_discovery_matches": focused_native == focused_inventory,
            "preview_exit": preview_result["exit"],
            "preview_no_events": preview_result["no_events"],
            "preview_receipt_unchanged": preview_result["receipt_unchanged"],
            "preview_history_unchanged": preview_result["history_unchanged"],
            "preview_timing_unchanged": preview_result["timing_unchanged"],
            "jobs1_exit": fj1_proc.returncode,
            "jobs2_exit": fj2_proc.returncode,
            "selected_ids": selected,
            "selected_exact_jobs1": sorted(fj1_facts["test_starts"]) == sorted(selected),
            "selected_exact_jobs2": sorted(fj2_facts["test_starts"]) == sorted(selected),
            "jobs1_order_native": fj1_facts["test_starts"] == selected,
            "timing_scope_focused_jobs1": (
                isinstance(fj1_timing_record, dict)
                and fj1_timing_record.get("scope") == "focused"
            ),
            "timing_scope_focused_jobs2": (
                isinstance(_parallel_timing(focused), dict)
                and (_parallel_timing(focused) or {}).get("scope") == "focused"
            ),
            "timing_ids_exact_jobs1": fj1_timing["ids_exact"],
            "timing_ids_exact_jobs2": fj2_timing["ids_exact"],
            "timing_outcomes_exact_jobs1": fj1_timing["outcomes_exact"],
            "timing_outcomes_exact_jobs2": fj2_timing["outcomes_exact"],
            "fixture_counts_exact_jobs1": fj1_facts["counts"] == focused_counts,
            "fixture_counts_exact_jobs2": fj2_facts["counts"] == focused_counts,
            "fixture_counts_equal": fj1_facts["counts"] == fj2_facts["counts"],
            "per_module_order_native": (
                fj1_facts["per_module"] == focused_expected_per_module
                and fj2_facts["per_module"] == focused_expected_per_module
            ),
            "jobs2_overlap": _parallel_controller_overlap(fj2_controller),
            "jobs2_within_cap": (
                _parallel_controller_available(fj2_controller)
                and _parallel_controller_max_live(fj2_controller) <= 2
            ),
            "live_pid_observation_available": all(
                _parallel_controller_available(controller)
                for controller in (
                    focused_ref_controller, preview_controller, fj1_controller, fj2_controller,
                )
            ),
            "receipt_unchanged": fj1_receipt_unchanged and fj2_receipt_unchanged,
            "history_unchanged": fj1_history_unchanged and fj2_history_unchanged,
        }

        # Custom command: unavailable parallelism reason, one invocation, no receipt/history writes.
        custom = _parallel_fixture(root, base / "custom", "custom")
        custom_receipt = _parallel_receipt(custom)
        custom_history_path = custom / ".build/test-feedback.json"
        custom_history_path.parent.mkdir(parents=True, exist_ok=True)
        custom_history_path.write_bytes(b'{"sentinel":true}\n')
        custom_history = custom_history_path.read_bytes()
        custom_timing_before = _parallel_timing_bytes(custom)
        invocations_path = custom / ".build/custom-invocations.log"
        custom_preview = _parallel_run_focused(
            custom, ["FR-01", "--list", "--jobs", "2"],
            target=1, total_modules=1, timeout=10.0,
        )
        custom_preview_events = _parallel_read_events(_parallel_event_path(custom))
        custom_preview_invocations = (
            invocations_path.read_text(encoding="utf-8").splitlines()
            if invocations_path.is_file() else []
        )
        custom_preview_receipt = _parallel_receipt(custom)
        custom_preview_history = _parallel_history(custom)
        custom_preview_timing_after = _parallel_timing_bytes(custom)
        custom_run = _parallel_run_focused(
            custom, ["FR-01", "--jobs", "2"],
            target=1, total_modules=1, timeout=10.0,
        )
        custom_run_events = _parallel_read_events(_parallel_event_path(custom))
        custom_invocations = (
            invocations_path.read_text(encoding="utf-8").splitlines()
            if invocations_path.is_file() else []
        )
        custom_timing = _parallel_timing(custom)
        custom_parallel_record = _parallel_feedback(custom)
        custom_result = {
            "preview_exit": custom_preview.returncode,
            "preview_no_invocations": not custom_preview_invocations,
            "preview_no_events": not custom_preview_events,
            "preview_receipt_unchanged": custom_preview_receipt == custom_receipt,
            "preview_history_unchanged": custom_preview_history == custom_history,
            "preview_timing_unchanged": custom_preview_timing_after == custom_timing_before,
            "run_exit": custom_run.returncode,
            "invocations": len(custom_invocations),
            "no_events": not custom_run_events,
            "timing_runner_command": (
                isinstance(custom_timing, dict) and custom_timing.get("runner") == "command"
            ),
            "timing_empty_tests": (
                isinstance(custom_timing, dict)
                and custom_timing.get("tests") == []
                and custom_timing.get("modules") == []
            ),
            "timing_unavailable_reason": (
                isinstance(custom_timing, dict)
                and isinstance(custom_timing.get("unavailable_reason"), str)
                and bool(custom_timing["unavailable_reason"].strip())
            ),
            "receipt_unchanged": _parallel_receipt(custom) == custom_receipt,
            "history_unchanged": _parallel_history(custom) == custom_history,
            "reason_reported": _parallel_reason_reported(
                custom_run.stdout + custom_run.stderr, [custom_parallel_record],
            ),
        }

        # Unsupported discovery structures: conservative serial reference fallback with reason.
        fallback_result: dict[str, dict] = {}
        for kind, expected_ids in _PARALLEL_FALLBACK_SPECS.items():
            fixture = _parallel_fixture(root, base / f"fallback-{kind}", kind)
            native_flat = [
                test_id for group in _feedback_native_plan(fixture) for test_id in group["tests"]
            ]
            fb_ref = _parallel_run_recorder(
                fixture, [], target=1, total_modules=2, timeout=10.0,
            )
            fb_ref_controller = _parallel_controller(fixture)
            fb_ref_receipt = _parallel_receipt(fixture)
            fb_ref_history = _parallel_history(fixture)
            fb_ref_events = _parallel_read_events(_parallel_event_path(fixture))
            fb_par_seed = _parallel_seed_receipt(fixture, f"fallback-{kind}-jobs2")
            fb_par = _parallel_run_recorder(
                fixture, ["--jobs", "2"], target=2, total_modules=2, timeout=1.5,
            )
            fb_par_controller = _parallel_controller(fixture)
            fb_par_events = _parallel_read_events(_parallel_event_path(fixture))
            fb_par_facts = _parallel_event_facts(fb_par_events)
            fb_par_receipt = _parallel_receipt(fixture)
            fb_par_fresh = _parallel_fresh_receipt(fixture, fb_ref_receipt, fb_par_seed)
            fb_par_history = _parallel_history(fixture)
            fb_receipt_facts = _parallel_receipt_facts(fixture, expected_ids)
            fb_parallel_record = _parallel_feedback(fixture)
            fallback_result[kind] = {
                "exit_codes": {"reference": fb_ref.returncode, "jobs2": fb_par.returncode},
                "native_inventory": native_flat,
                "native_discovery_matches": native_flat == expected_ids,
                "passed_exact": fb_receipt_facts["passed_exact"],
                "receipt_equal": fb_par_receipt == fb_ref_receipt,
                "fresh_receipt_written": fb_par_fresh,
                "receipt_keys_exact": fb_receipt_facts["keys_exact"],
                "sorted_passed": fb_receipt_facts["sorted_passed"],
                "events_equal_reference": (
                    _parallel_event_pairs(fb_par_events) == _parallel_event_pairs(fb_ref_events)
                ),
                "native_order_equal": fb_par_facts["test_starts"] == expected_ids,
                "fallback_reported": _parallel_reason_reported(
                    fb_par.stdout + fb_par.stderr, [fb_parallel_record],
                ),
                "serial_only": (
                    _parallel_controller_available(fb_par_controller)
                    and _parallel_controller_max_live(fb_par_controller) == 1
                    and not _parallel_controller_overlap(fb_par_controller)
                ),
                "live_pid_observation_available": (
                    _parallel_controller_available(fb_ref_controller)
                    and _parallel_controller_available(fb_par_controller)
                ),
                "history_unchanged": fb_par_history == fb_ref_history,
                "jobs2_parallel_feedback_valid": _parallel_feedback_valid(fixture),
            }

        # Ordered serial behavior with --jobs 1 unchanged; parallel ordered/plan/fail-fast rejected.
        ordered_base_receipt = _parallel_receipt(passing)
        ordered_base_history = _parallel_history(passing)
        ordered_seed = _parallel_seed_receipt(passing, "ordered-jobs1")
        ordered_proc = _parallel_run_recorder(
            passing, ["--ordered", "--jobs", "1"], target=1, total_modules=3, timeout=10.0,
        )
        ordered_events = _parallel_read_events(_parallel_event_path(passing))
        ordered_facts = _parallel_event_facts(ordered_events)
        ordered_receipt = _parallel_receipt(passing)
        ordered_fresh = _parallel_fresh_receipt(passing, ordered_base_receipt, ordered_seed)
        ordered_history = _parallel_history(passing)
        ordered_record = _feedback_record(passing, "test-feedback.json")
        plan_proc = _parallel_run_recorder(
            passing, ["--ordered", "--jobs", "1", "--plan"],
            target=1, total_modules=3, timeout=10.0,
        )
        plan_events = _parallel_read_events(_parallel_event_path(passing))
        plan_receipt_ok = _parallel_receipt(passing) == ordered_receipt
        plan_history_ok = _parallel_history(passing) == ordered_history
        plan_diag_ok = _parallel_diagnostic_valid(
            passing, "plan", passing_inventory, [], sorted(passing_inventory),
        )
        failfast_proc = _parallel_run_recorder(
            passing, ["--ordered", "--jobs", "1", "--failfast"],
            target=1, total_modules=3, timeout=10.0,
        )
        failfast_events = _parallel_read_events(_parallel_event_path(passing))
        failfast_facts = _parallel_event_facts(failfast_events)
        failfast_receipt_ok = _parallel_receipt(passing) == ordered_receipt
        failfast_history_ok = _parallel_history(passing) == ordered_history
        failfast_diag_ok = _parallel_diagnostic_valid(
            passing, "failfast", passing_inventory, passing_inventory, [],
        )
        rejected_combinations = (
            ["--ordered", "--jobs", "2"],
            ["--ordered", "--plan", "--jobs", "2"],
            ["--ordered", "--failfast", "--jobs", "2"],
            ["--plan", "--jobs", "2"],
            ["--failfast", "--jobs", "2"],
        )
        rejected_results = []
        for args in rejected_combinations:
            proc = _parallel_run_recorder(
                passing, args, target=1, total_modules=3, timeout=10.0,
            )
            rejected_events = _parallel_read_events(_parallel_event_path(passing))
            rejected_results.append({
                "rejected": proc.returncode != 0,
                "no_events": not rejected_events,
                "receipt_unchanged": _parallel_receipt(passing) == ordered_receipt,
                "history_unchanged": _parallel_history(passing) == ordered_history,
            })
        ordered_result = {
            "jobs1_exit": ordered_proc.returncode,
            "jobs1_receipt_equal": ordered_receipt == ordered_base_receipt,
            "jobs1_fresh_receipt_written": ordered_fresh,
            "jobs1_feedback_mode": (
                ordered_record.get("mode") if isinstance(ordered_record, dict) else None
            ),
            "jobs1_fallback_null": (
                isinstance(ordered_record, dict) and ordered_record.get("fallback_reason") is None
            ),
            "jobs1_order_native": ordered_facts["test_starts"] == passing_inventory,
            "jobs1_counts_exact": ordered_facts["counts"] == passing_counts,
            "plan_exit": plan_proc.returncode,
            "plan_no_events": not plan_events,
            "plan_receipt_unchanged": plan_receipt_ok,
            "plan_history_unchanged": plan_history_ok,
            "plan_diagnostic_valid": plan_diag_ok,
            "failfast_exit": failfast_proc.returncode,
            "failfast_receipt_unchanged": failfast_receipt_ok,
            "failfast_history_unchanged": failfast_history_ok,
            "failfast_diagnostic_valid": failfast_diag_ok,
            "failfast_events_native": failfast_facts["test_starts"] == passing_inventory,
            "parallel_rejected": all(item["rejected"] for item in rejected_results),
            "parallel_rejected_no_events": all(item["no_events"] for item in rejected_results),
            "parallel_rejected_receipt_unchanged": all(
                item["receipt_unchanged"] for item in rejected_results
            ),
            "parallel_rejected_history_unchanged": all(
                item["history_unchanged"] for item in rejected_results
            ),
        }

        # Invalid budgets rejected before discovery/execution at both CLI entry points.
        invalid_recorder_results = []
        for value in ("0", "-1", "abc"):
            proc = _parallel_run_recorder(
                passing, [f"--jobs={value}"], target=1, total_modules=3, timeout=10.0,
            )
            invalid_events = _parallel_read_events(_parallel_event_path(passing))
            invalid_recorder_results.append({
                "rejected": proc.returncode != 0,
                "no_events": not invalid_events,
                "receipt_unchanged": _parallel_receipt(passing) == ordered_receipt,
                "history_unchanged": _parallel_history(passing) == ordered_history,
            })
        focused_invalid_receipt = _parallel_receipt(focused)
        focused_invalid_history = _parallel_history(focused)
        invalid_focused_results = []
        for value in ("0", "-1", "abc"):
            proc = _parallel_run_focused(
                focused, ["FR-01", f"--jobs={value}"],
                target=1, total_modules=2, timeout=10.0,
            )
            invalid_events = _parallel_read_events(_parallel_event_path(focused))
            invalid_focused_results.append({
                "rejected": proc.returncode != 0,
                "no_events": not invalid_events,
                "receipt_unchanged": _parallel_receipt(focused) == focused_invalid_receipt,
                "history_unchanged": _parallel_history(focused) == focused_invalid_history,
            })
        invalid_result = {
            "recorder_rejected": all(item["rejected"] for item in invalid_recorder_results),
            "recorder_no_events": all(item["no_events"] for item in invalid_recorder_results),
            "recorder_receipt_unchanged": all(
                item["receipt_unchanged"] for item in invalid_recorder_results
            ),
            "recorder_history_unchanged": all(
                item["history_unchanged"] for item in invalid_recorder_results
            ),
            "focused_rejected": all(item["rejected"] for item in invalid_focused_results),
            "focused_no_events": all(item["no_events"] for item in invalid_focused_results),
            "focused_receipt_unchanged": all(
                item["receipt_unchanged"] for item in invalid_focused_results
            ),
            "focused_history_unchanged": all(
                item["history_unchanged"] for item in invalid_focused_results
            ),
        }

        # Mutation during parallel verification must not publish a passing receipt.
        mutation = _parallel_fixture(root, base / "mutation", "mutation")
        mutation_before = _parallel_receipt(mutation)
        mutation_history_before = _parallel_history(mutation)
        mutation_proc = _parallel_run_recorder(
            mutation, ["--jobs", "2"], target=2, total_modules=2, timeout=10.0,
        )
        mutation_controller = _parallel_controller(mutation)
        mutation_after_value = _parallel_receipt_value(mutation)
        mutation_result = {
            "nonzero_result": mutation_proc.returncode != 0,
            "receipt_unchanged": _parallel_receipt(mutation) == mutation_before,
            "complete_passing": (
                isinstance(mutation_after_value, dict)
                and mutation_after_value.get("result") == "passed"
            ),
            "history_unchanged": _parallel_history(mutation) == mutation_history_before,
            "overlap_started": _parallel_controller_overlap(mutation_controller),
            "no_leaked_worker": _parallel_controller_no_leak(mutation_controller),
            "live_pid_observation_available": _parallel_controller_available(mutation_controller),
        }

        result = {
            "passing": passing_result,
            "failing": failing_result,
            "focused": focused_result,
            "custom": custom_result,
            "fallback": fallback_result,
            "ordered": ordered_result,
            "invalid": invalid_result,
            "mutation": mutation_result,
        }
        good_ok = result == _PARALLEL_EXPECTED_GOOD
        json_valid = (
            _parallel_receipt_value(passing) is not None
            and _parallel_receipt_value(failing) is not None
            and _parallel_receipt_value(focused) is not None
            and _parallel_receipt_value(custom) is not None
            and isinstance(_parallel_timing(passing), dict)
            and isinstance(_parallel_timing(focused), dict)
            and isinstance(_parallel_timing(custom), dict)
        )
        good = {
            "exit_code": 0 if good_ok else 1,
            "json_valid": json_valid,
            "result": result,
            "reason": "" if good_ok else _PARALLEL_GOOD_REASON,
        }

        # Faulty controls: worker exit without result, stale receipt skip, serial/dead setup,
        # over-budget scheduler, and bounded timeout/process-group reaping.
        crash_results: dict[str, dict] = {}
        crash_json_valid = True
        for label, kind in (("zero_exit", "crash_zero"), ("seven_exit", "crash_seven")):
            fixture = _parallel_fixture(root, base / kind, kind)
            before = _parallel_receipt(fixture)
            proc = _parallel_run_recorder(
                fixture, ["--jobs", "2"], target=2, total_modules=2, timeout=10.0,
            )
            controller = _parallel_controller(fixture)
            after_value = _parallel_receipt_value(fixture)
            crash_json_valid = crash_json_valid and after_value is not None
            crash_results[label] = {
                "nonzero_result": proc.returncode != 0,
                "receipt_unchanged": _parallel_receipt(fixture) == before,
                "complete_passing": (
                    isinstance(after_value, dict) and after_value.get("result") == "passed"
                ),
                "overlap_started": _parallel_controller_overlap(controller),
                "no_leaked_worker": _parallel_controller_no_leak(controller),
                "live_pid_observation_available": _parallel_controller_available(controller),
            }

        receipt_control = base / "control-receipt-skip"
        receipt_control.mkdir()
        receipt_seed = _parallel_seed_receipt(receipt_control, "receipt-skip")
        receipt_proc = _parallel_run_command(
            receipt_control,
            [sys.executable, "-B", "-c", "pass"],
            target=1, total_modules=0, timeout=0.2,
            process_timeout=5.0, observe_window=0.05,
        )
        receipt_after = _parallel_receipt(receipt_control)
        receipt_skip_control = {
            "skipped_receipt_write_rejected": (
                receipt_proc.returncode == 0
                and receipt_after == receipt_seed
                and not _parallel_fresh_receipt(receipt_control, ref_receipt, receipt_seed)
            ),
        }

        dead_dir = base / "control-dead-setup"
        dead_script = _parallel_control_script(
            dead_dir, "dead_setup.py", _PARALLEL_DEAD_SETUP_SCRIPT,
        )
        dead_proc = _parallel_run_command(
            dead_dir,
            [sys.executable, "-B", str(dead_script)],
            target=2, total_modules=2, timeout=0.4,
            process_timeout=5.0, observe_window=0.05,
        )
        dead_controller = _parallel_controller(dead_dir)
        dead_setup_control = {
            "stale_setup_not_overlap": (
                dead_proc.returncode == 0
                and _parallel_controller_available(dead_controller)
                and _parallel_controller_max_live(dead_controller) <= 1
                and not _parallel_controller_overlap(dead_controller)
            ),
            "live_pid_observation_available": _parallel_controller_available(dead_controller),
        }

        serial_dir = base / "control-serial"
        serial_fixture = _parallel_fixture(root, serial_dir / "fixture", "passing")
        serial_proc = _parallel_run_recorder(
            serial_fixture, [], target=2, total_modules=3, timeout=0.3,
            process_timeout=10.0, observe_window=0.05,
        )
        serial_controller = _parallel_controller(serial_fixture)
        serial_worker_control = {
            "serial_not_overlap": (
                serial_proc.returncode == 0
                and _parallel_controller_available(serial_controller)
                and _parallel_controller_max_live(serial_controller) == 1
                and not _parallel_controller_overlap(serial_controller)
            ),
            "live_pid_observation_available": _parallel_controller_available(serial_controller),
        }

        over_dir = base / "control-over-budget"
        over_script = _parallel_control_script(
            over_dir, "over_budget.py", _PARALLEL_OVER_BUDGET_SCRIPT,
        )
        over_proc = _parallel_run_command(
            over_dir,
            [sys.executable, "-B", str(over_script)],
            target=2, total_modules=3, timeout=2.0,
            process_timeout=10.0, observe_window=1.0,
        )
        over_controller = _parallel_controller(over_dir)
        over_budget_control = {
            "over_budget_detected": (
                over_proc.returncode == 0
                and _parallel_controller_available(over_controller)
                and _parallel_controller_max_live(over_controller) > 2
            ),
            "no_leaked_worker": _parallel_controller_no_leak(over_controller),
            "live_pid_observation_available": _parallel_controller_available(over_controller),
        }

        timeout_dir = base / "control-timeout"
        timeout_script = _parallel_control_script(
            timeout_dir, "hang.py", _PARALLEL_HANG_SCRIPT,
        )
        timeout_proc = _parallel_run_command(
            timeout_dir,
            [sys.executable, "-B", str(timeout_script)],
            target=1, total_modules=1, timeout=1.0,
            process_timeout=1.0, observe_window=0.05,
        )
        timeout_controller = _parallel_controller(timeout_dir)
        timeout_group_reap_control = {
            "timed_out": (
                isinstance(timeout_controller, dict)
                and timeout_controller.get("process_timed_out") is True
            ),
            "group_cleanup_complete": (
                isinstance(timeout_controller, dict)
                and timeout_controller.get("cleanup_complete") is True
            ),
            "live_pid_observation_available": _parallel_controller_available(timeout_controller),
        }

        liveness_dir = base / "control-liveness-unavailable"
        liveness_script = _parallel_control_script(
            liveness_dir, "one_module.py", _PARALLEL_ONE_MODULE_SCRIPT,
        )
        original_pid_alive = _parallel_pid_alive
        try:
            globals()["_parallel_pid_alive"] = lambda _pid: None
            _parallel_run_command(
                liveness_dir,
                [sys.executable, "-B", str(liveness_script)],
                target=1, total_modules=1, timeout=0.2,
                process_timeout=5.0, observe_window=0.05,
            )
            liveness_controller = _parallel_controller(liveness_dir)
        finally:
            globals()["_parallel_pid_alive"] = original_pid_alive
        liveness_unavailable_control = {
            "explicitly_unavailable": not _parallel_controller_available(liveness_controller),
            "overlap_rejected": not _parallel_controller_overlap(liveness_controller),
            "no_leak_rejected": not _parallel_controller_no_leak(liveness_controller),
        }

        faulty_results = {
            **crash_results,
            "receipt_skip_control": receipt_skip_control,
            "dead_setup_overlap_control": dead_setup_control,
            "serial_worker_control": serial_worker_control,
            "over_budget_control": over_budget_control,
            "timeout_group_reap_control": timeout_group_reap_control,
            "liveness_unavailable_control": liveness_unavailable_control,
        }
        faulty_json_valid = (
            crash_json_valid
            and all(
                isinstance(controller, dict)
                for controller in (
                    dead_controller, serial_controller, over_controller,
                    timeout_controller, liveness_controller,
                )
            )
        )
        faulty_ok = faulty_results == _PARALLEL_EXPECTED_FAULTY["result"]
        faulty = {
            "exit_code": 1 if faulty_ok else 0,
            "json_valid": faulty_json_valid,
            "result": faulty_results,
            "reason": (
                _PARALLEL_FAULTY_REASON
                if faulty_ok
                else "worker exit control did not keep prior receipt and refuse complete passing"
            ),
        }
        return {"good": good, "faulty": faulty}


SCENARIOS = {
    "CLM-58-BOUNDARY": _scenario_mutation_boundary,
    "CLM-73-COVERAGE": _scenario_coverage,
    "CLM-73-CONTROLS": _scenario_controls,
    "CLM-73-ADMISSION": _scenario_admission,
    "CLM-73-LEGACY": _scenario_legacy,
    "CLM-74-ADDITIONS": _scenario_additions,
    "CLM-75-SNAPSHOT": _scenario_snapshot,
    "CLM-75-GROWTH": _scenario_growth,
    "CLM-76-TIMINGS": _scenario_timings,
    "CLM-77-IDENTITY": _scenario_identity,
    "CLM-78-MEASUREMENT": _scenario_measurements,
    "CLM-79-TYPING": _scenario_typing_launcher,
    "CLM-80-FEEDBACK": _scenario_feedback,
    "CLM-81-EXEC": _scenario_remote_execution,
    "CLM-82-SYNC": _scenario_remote_sync,
    "CLM-83-BENCHMARK": _scenario_benchmark,
    "CLM-84-FINGERPRINT": _scenario_fingerprint,
    "CLM-85-MAPPING": _scenario_type_mapping,
    "CLM-86-PARALLEL": _scenario_parallel,
}

EXPECTED_CASE_DIGESTS = {
    "AC-58": "4d93bbb7d09a2f8fb83d9d66a56571afa29a8f896d16cde3de1ecfe84ac31f3e",
    "AC-73": "2789405c2762f6591af10005e4b9bdafc5c430e9c5ad26b3eb3b05e45536d2c3",
    "AC-74": "1ea8abbf7ff3deeceb03d31222cd2720f2a3185eafaf3291da252cda8b6509f2",
    "AC-75": "94f41834226bf13bb6159bdb90e1edf63aa127603ce8a0401fc187c4a5b4df85",
    "AC-76": "e95eacc8c560a24cc4163d09c25519e17a2d9be33ffefb2192f22e59593d856b",
    "AC-77": "700819db8fa2e5c564726b48755c9eab58c41f35fb4ae808077950db81aba80e",
    "AC-78": "5d224b72d9211513b0b363546dced59b36f6ac71371698c1bdeec21435251377",
    "AC-79": "bf737da242a9112c24da44225908ffa9e98a41ca87a7c14aa92c2d680a95cb56",
    "AC-80": "33f153e12973099efb4a7e3b7073b16316e9eb0247499bc60ee2a5138ddd6e8a",
    "AC-81": "8db25815be8cb7f6262393824c1aed6224cf8bf017cbaae6f79dcbacfbec871e",
    "AC-82": "c1e7984a853252d86673cb434e2f454b15a7c0a9d9ffd19addd43255ad4831c1",
    "AC-83": "215cbf692989e8b493afbb0f68e06092a75b70989f17184131c1c17d4652e75b",
    "AC-84": "ecc541aebe6d31423be2c9e8af542aaf3b3f6b2fa589962f7f070caeb960f81a",
    "AC-85": "056caaccec13c1b1fe193970ddc034480b005225a8ebba26204108322b7648a7",
    "AC-86": "b8724d1d04ea72a0c3a50614e443f5f94091bd09ea1dd8eb53c9541f69d31556",
}

# Independently frozen from evaluator-owned fixtures and reviewed acceptance revisions.
EXPECTED_OBSERVATIONS = {'CLM-73-ADMISSION': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'no behavioural claim covers FR-02/AC-02 for target python', 'result': {'gap_kinds': ['uncovered_acceptance'], 'overall': 'blocked', 'review_required': True}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'gap_kinds': [], 'overall': 'ready', 'review_required': True}}}, 'CLM-73-CONTROLS': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'faulty control passed instead of failing', 'result': {'gap_kinds': ['claim_gap'], 'overall': 'blocked'}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'gap_kinds': [], 'overall': 'ready'}}}, 'CLM-73-COVERAGE': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'no behavioural claim covers FR-02/AC-03 for target python', 'result': {'covered_acceptance': ['AC-02'], 'overall': 'blocked', 'uncovered_acceptance': ['AC-03']}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'covered_acceptance': ['AC-02', 'AC-03'], 'overall': 'ready', 'uncovered_acceptance': []}}}, 'CLM-73-LEGACY': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'no behavioural claim covers FR-02/AC-02 for target python', 'result': {'claims_required': True, 'overall': 'blocked', 'required_scope': ['FR-02/AC-02']}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'claims_required': False, 'overall': 'ready', 'required_scope': []}}}, 'CLM-74-ADDITIONS': {'faulty': {'exit_code': 0, 'json_valid': True, 'reason': 'no repeated_reason_addition group formed', 'result': {'affected_count': 0, 'count': 0, 'groups': 0, 'kind': 'repeated_reason_addition'}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'affected_count': 39, 'count': 39, 'groups': 1, 'kind': 'repeated_reason_addition'}}}, 'CLM-75-GROWTH': {'faulty': {'exit_code': 0, 'json_valid': True, 'reason': 'growth advisory thresholds were not reached', 'result': {'generated_added': 0, 'implementation_added': 1000, 'overall': 'ready', 'warnings': 0}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'generated_added': 8000, 'implementation_added': 2321, 'overall': 'ready', 'warnings': 3}}}, 'CLM-75-SNAPSHOT': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'no behavioural claim covers FR-02/AC-02 for target python', 'result': {'invalid_exit_code': 2, 'invalid_overall': 'invalid', 'overall': 'blocked', 'staged': True, 'unstaged_differences': False}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'invalid_exit_code': 2, 'invalid_overall': 'invalid', 'overall': 'ready', 'staged': True, 'unstaged_differences': False}}}}
EXPECTED_CLAIM_RESULTS = {'CLM-73-ADMISSION': {'gap_kinds': [], 'overall': 'ready', 'review_required': True}, 'CLM-73-CONTROLS': {'gap_kinds': [], 'overall': 'ready'}, 'CLM-73-COVERAGE': {'covered_acceptance': ['AC-02', 'AC-03'], 'overall': 'ready', 'uncovered_acceptance': []}, 'CLM-73-LEGACY': {'claims_required': False, 'overall': 'ready', 'required_scope': []}, 'CLM-74-ADDITIONS': {'affected_count': 39, 'count': 39, 'groups': 1, 'kind': 'repeated_reason_addition'}, 'CLM-75-GROWTH': {'generated_added': 8000, 'implementation_added': 2321, 'overall': 'ready', 'warnings': 3}, 'CLM-75-SNAPSHOT': {'invalid_exit_code': 2, 'invalid_overall': 'invalid', 'overall': 'ready', 'staged': True, 'unstaged_differences': False}}
EXPECTED_FAULTY_REASONS = {'CLM-73-ADMISSION': 'no behavioural claim covers FR-02/AC-02 for target python', 'CLM-73-CONTROLS': 'faulty control passed instead of failing', 'CLM-73-COVERAGE': 'no behavioural claim covers FR-02/AC-03 for target python', 'CLM-73-LEGACY': 'no behavioural claim covers FR-02/AC-02 for target python', 'CLM-74-ADDITIONS': 'no repeated_reason_addition group formed', 'CLM-75-GROWTH': 'growth advisory thresholds were not reached', 'CLM-75-SNAPSHOT': 'no behavioural claim covers FR-02/AC-02 for target python'}


EXPECTED_OBSERVATIONS['CLM-58-BOUNDARY'] = {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'boundary mutant survived without the age-18 example', 'result': {'outcome': 'survived', 'passed': False, 'source_preserved': True, 'witness': None}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'outcome': 'killed', 'passed': True, 'source_preserved': True, 'witness': [18]}}}
EXPECTED_CLAIM_RESULTS['CLM-58-BOUNDARY'] = EXPECTED_OBSERVATIONS['CLM-58-BOUNDARY']["good"]["result"]
EXPECTED_FAULTY_REASONS['CLM-58-BOUNDARY'] = 'boundary mutant survived without the age-18 example'

EXPECTED_OBSERVATIONS['CLM-76-TIMINGS'] = {
    'good': {
        'exit_code': 0,
        'json_valid': True,
        'reason': '',
        'result': {
            'passing': {
                'exit_code': 0,
                'status_suffix': True,
                'status_lines': 1,
                'footer': True,
                'timing_file': True,
                'version': 1,
                'scope': 'focused',
                'runner': 'python-unittest',
                'tests': 1,
                'modules': 1,
                'test_id': 'test_case.Cases.test_base',
                'outcome': 'passed',
                'wall_nonnegative': True,
                'unavailable': False,
                'receipt_preserved': True,
            },
            'failure': {
                'exit_code': 1,
                'status_fail': True,
                'standard_result': True,
                'footer': True,
                'outcome': 'failed',
                'later_skip_ignored': True,
                'wall_nonnegative': True,
            },
            'api': {
                'duplicate_verbose': {
                    'matches_standard': True,
                    'status_lines': 2,
                    'unique_descriptions': 1,
                    'outcomes': ['passed', 'passed'],
                },
                'setup_error': {
                    'matches_standard': True,
                    'timings': 0,
                    'error_visible': True,
                },
                'subtests_verbose': {
                    'matches_standard': True,
                    'failing_subtest_visible': True,
                    'skipped_subtest_visible': True,
                    'later_skip_untimed': True,
                    'outcomes': {
                        'test_delayed': 'failed',
                        'test_fail_then_skip_pass': 'failed',
                        'test_error_then_fail_skip': 'error',
                    },
                },
                'subtests_dots': {
                    'matches_standard': True,
                    'outcomes': {
                        'test_delayed': 'failed',
                        'test_fail_then_skip_pass': 'failed',
                        'test_error_then_fail_skip': 'error',
                    },
                },
                'delayed': {
                    'verbosity_1': {
                        'full_parent_wall': True,
                        'outcome': 'failed',
                        'status_ok': True,
                        'later_skip_untimed': True,
                    },
                    'verbosity_2': {
                        'full_parent_wall': True,
                        'outcome': 'failed',
                        'status_ok': True,
                        'later_skip_untimed': True,
                    },
                },
            },
        },
    },
    'faulty': {
        'exit_code': 7,
        'json_valid': True,
        'reason': 'custom test command has no per-test timing granularity',
        'result': {
            'zero_exit': {
                'exit_code': 0,
                'runner': 'command',
                'scope': 'focused',
                'tests': 0,
                'modules': 0,
                'timing_file': True,
                'unavailable': True,
                'stale_replaced': True,
                'footer': False,
                'output_preserved': True,
            },
            'nonzero_exit': {
                'exit_code': 7,
                'runner': 'command',
                'scope': 'focused',
                'tests': 0,
                'modules': 0,
                'timing_file': True,
                'unavailable': True,
                'stale_replaced': True,
                'footer': False,
                'output_preserved': True,
            },
        },
    },
}
EXPECTED_CLAIM_RESULTS['CLM-76-TIMINGS'] = EXPECTED_OBSERVATIONS['CLM-76-TIMINGS']['good']['result']
EXPECTED_FAULTY_REASONS['CLM-76-TIMINGS'] = 'custom test command has no per-test timing granularity'

EXPECTED_OBSERVATIONS['CLM-77-IDENTITY'] = {
    'good': {
        'exit_code': 0,
        'json_valid': True,
        'reason': '',
        'result': {
            'collisions': {
                'distinct': {
                    'exit_code': 0, 'complete': True, 'known': ['FR-01'],
                    'unknown': [], 'inherited': [], 'clean': False,
                },
                'identical': {
                    'exit_code': 0, 'complete': True, 'known': ['FR-01'],
                    'unknown': [], 'inherited': [], 'clean': False,
                },
                'ancestor': {
                    'exit_code': 0, 'complete': True, 'known': [],
                    'unknown': [], 'inherited': ['inherited_edit'], 'clean': True,
                },
                'inherited_move': {
                    'exit_code': 0, 'complete': True, 'known': [],
                    'unknown': [], 'inherited': ['inherited_move'], 'clean': True,
                },
                'uncertain_reuse': {
                    'exit_code': 0, 'complete': True, 'known': [],
                    'unknown': ['FR-00'], 'inherited': [], 'clean': False,
                },
            },
            'reservation': {
                'previews_overlap': True,
                'initial_available': ['FR-02'],
                'initial_consumed': [],
                'cas_winner': True,
                'cas_loser_rejected': True,
                'stale_expected_rejected': True,
                'retry_available': ['FR-03'],
                'consumed_before_declaration': [],
                'check_ok': True,
                'consumed_after_declaration': ['FR-03'],
                'remaining_after_declaration': [],
                'wrong_owner_rejected': True,
                'read_only_clean': True,
            },
        },
    },
    'faulty': {
        'exit_code': 1,
        'json_valid': True,
        'reason': 'FR-02 is reserved for issue [50], not requested issue 51',
        'result': {
            'ok': False,
            'status': 'invalid',
            'wrong_owner_rejected': True,
        },
    },
}
EXPECTED_CLAIM_RESULTS['CLM-77-IDENTITY'] = EXPECTED_OBSERVATIONS['CLM-77-IDENTITY']['good']['result']
EXPECTED_FAULTY_REASONS['CLM-77-IDENTITY'] = 'FR-02 is reserved for issue [50], not requested issue 51'

EXPECTED_OBSERVATIONS['CLM-78-MEASUREMENT'] = {
    'good': {
        'exit_code': 0,
        'json_valid': True,
        'reason': '',
        'result': {
            'repeated': {
                'exit_code': 0,
                'planner_calls': 10,
                'consumer_visits': 100,
                'internal_repeats': 9,
                'approval_writes': 0,
                'tracked_files_unchanged': True,
            },
            'shared': {
                'exit_code': 0,
                'planner_calls': 1,
                'consumer_visits': 10,
                'internal_repeats': 0,
                'approval_writes': 0,
                'tracked_files_unchanged': True,
            },
            'fixture_git_clean': True,
            'compare': {
                'exit_code': 0,
                'intervention': 'repeated_to_shared',
                'approval_writes': 0,
                'planner_calls': {'base': 10, 'candidate': 1, 'reference': 10, 'status': 'improved'},
                'consumer_visits': {'base': 100, 'candidate': 10, 'reference': 100, 'status': 'improved'},
                'internal_repeats': {'base': 9, 'candidate': 0, 'reference': 9, 'status': 'improved'},
                'error_count': 0,
            },
        },
    },
    'faulty': {
        'exit_code': 1,
        'json_valid': True,
        'reason': 'tampered persisted summary and unavailable coverage were rejected as blocked',
        'result': {
            'summary': {'exit_code': 1, 'blocked': True, 'planner_status': 'blocked'},
            'coverage': {'exit_code': 1, 'blocked': True},
            'rejected': True,
        },
    },
}
EXPECTED_CLAIM_RESULTS['CLM-78-MEASUREMENT'] = EXPECTED_OBSERVATIONS['CLM-78-MEASUREMENT']['good']['result']
EXPECTED_FAULTY_REASONS['CLM-78-MEASUREMENT'] = 'tampered persisted summary and unavailable coverage were rejected as blocked'

EXPECTED_OBSERVATIONS['CLM-79-TYPING'] = {
    'good': {
        'exit_code': 0,
        'json_valid': True,
        'reason': '',
        'result': {
            'cold': {
                'exit_code': 0,
                'setup_created': True,
                'setup_reused': False,
                'status_passed': True,
                'targets_passed': True,
                'fake_checker_marker': True,
                'commands': ['venv', 'pip', 'checker'],
                'pip_requirements': True,
                'checker_entry': True,
            },
            'warm': {
                'exit_code': 0,
                'setup_created': False,
                'setup_reused': True,
                'status_passed': True,
                'targets_passed': True,
                'fake_checker_marker': True,
                'commands': ['checker'],
                'pip_requirements': False,
                'checker_entry': True,
            },
            'checker_failure': {
                'exit_code': 7,
                'status_failed': True,
                'status_passed': False,
                'failed_target_reported': True,
                'unrun_reported': True,
                'targets_passed_line': False,
                'fake_checker_marker': True,
            },
        },
    },
    'faulty': {
        'exit_code': 2,
        'json_valid': True,
        'reason': 'invalid explicit Python 3.12 path was rejected as setup blocked without fallback',
        'result': {
            'setup_blocked': True,
            'explicit_rejected': True,
            'installer_runs': 0,
            'checker_runs': 0,
            'fail_closed': True,
        },
    },
}
EXPECTED_CLAIM_RESULTS['CLM-79-TYPING'] = EXPECTED_OBSERVATIONS['CLM-79-TYPING']['good']['result']
EXPECTED_FAULTY_REASONS['CLM-79-TYPING'] = 'invalid explicit Python 3.12 path was rejected as setup blocked without fallback'


EXPECTED_OBSERVATIONS['CLM-80-FEEDBACK'] = {'faulty': {'exit_code': 1,
            'json_valid': True,
            'reason': 'input mutation during prioritized run discarded receipt',
            'result': {'discarded': True, 'receipt_unchanged': True}},
 'good': {'exit_code': 0,
          'json_valid': True,
          'reason': '',
          'result': {'failfast': {'diagnostic_fields': True,
                                  'executed_exact': True,
                                  'executed_subset': True,
                                  'exit_code': 1,
                                  'feedback_history_unchanged': True,
                                  'first_failure_recorded': True,
                                  'no_later_test_events': True,
                                  'plan_matches_execution': True,
                                  'planned_order_exact': True,
                                  'receipt_unchanged': True,
                                  'unstarted_exact': True,
                                  'unstarted_nonempty': True},
                     'failure': {'affected_before_remaining': True,
                                 'diagnostic_fields': True,
                                 'duration_tiebreak': True,
                                 'failing_group_earlier': True,
                                 'fixture_counts_equal': True,
                                 'hints_used': True,
                                 'inventory_equal': True,
                                 'native_order_preserved': True,
                                 'ordered_exit_code': 1,
                                 'outcomes_equal': True,
                                 'passed_equal': True,
                                 'plan': {'executed_empty': True,
                                          'exit_code': 0,
                                          'fields': True,
                                          'history_unchanged': True,
                                          'no_events': True,
                                          'plan_matches_execution': True,
                                          'planned_order_exact': True,
                                          'receipt_unchanged': True,
                                          'unstarted_inventory': True},
                                 'prior_failure_first': True,
                                 'prior_failure_recorded': True,
                                 'prior_failure_reused': True,
                                 'receipt_equal': True,
                                 'reference_exit_code': 1,
                                 'sorted_passing': True},
                     'fallback': {'custom_suite': {'events_equal': True,
                                                   'fallback_reported': True,
                                                   'inventory_equal': True,
                                                   'receipt_equal': True,
                                                   'summary_equal': True},
                                  'duplicate_ids': {'events_equal': True,
                                                    'fallback_reported': True,
                                                    'inventory_equal': True,
                                                    'receipt_equal': True,
                                                    'summary_equal': True},
                                  'fixture_error': {'events_equal': True,
                                                    'fallback_reported': False,
                                                    'inventory_equal': True,
                                                    'receipt_equal': True,
                                                    'summary_equal': True},
                                  'load_tests': {'events_equal': True,
                                                 'fallback_reported': True,
                                                 'inventory_equal': True,
                                                 'receipt_equal': True,
                                                 'summary_equal': True},
                                  'zero_tests': {'events_equal': True,
                                                 'fallback_reported': True,
                                                 'inventory_equal': True,
                                                 'receipt_equal': True,
                                                 'summary_equal': True}},
                     'hints': {'malformed_timing': {'durations_ignored': True,
                                                    'exit_code': 1,
                                                    'inventory_equal': True,
                                                    'receipt_equal': True},
                               'unlinked_selection': {'exit_code': 1,
                                                      'inventory_equal': True,
                                                      'module_order_exact': True,
                                                      'native_order_preserved': True,
                                                      'passed_equal': True,
                                                      'prior_and_duration_used': True,
                                                      'receipt_equal': True,
                                                      'selection_ignored': True}},
                     'history': {'feedback_survives_focused': True},
                     'passing': {'diagnostic_fields': True,
                                 'fixture_counts_equal': True,
                                 'inventory_equal': True,
                                 'native_order_preserved': True,
                                 'ordered_exit_code': 0,
                                 'plan': {'executed_empty': True,
                                          'exit_code': 0,
                                          'fields': True,
                                          'history_unchanged': True,
                                          'no_events': True,
                                          'plan_matches_execution': True,
                                          'planned_order_exact': True,
                                          'receipt_unchanged': True,
                                          'unstarted_inventory': True},
                                 'receipt_equal': True,
                                 'receipt_result': 'passed',
                                 'reference_exit_code': 0,
                                 'sorted_passing': True},
                     'plan_fallback': {'executed_empty': True,
                                       'exit_code': 0,
                                       'fallback_reported': True,
                                       'fields': True,
                                       'history_unchanged': True,
                                       'no_events': True,
                                       'planned_order_exact': True,
                                       'receipt_unchanged': True}}}}
EXPECTED_CLAIM_RESULTS['CLM-80-FEEDBACK'] = EXPECTED_OBSERVATIONS['CLM-80-FEEDBACK']['good']['result']
EXPECTED_FAULTY_REASONS['CLM-80-FEEDBACK'] = 'input mutation during prioritized run discarded receipt'

EXPECTED_OBSERVATIONS['CLM-81-EXEC'] = {'faulty': {'exit_code': 1,
            'json_valid': True,
            'reason': 'failing test cannot certify success',
            'result': {'certified': False, 'outcome': 'failed'}},
 'good': {'exit_code': 0,
          'json_valid': True,
          'reason': '',
          'result': {'conflict': {'exit_code': 1, 'rejected': True},
                     'drift': {'certified': False,
                               'exit_code': 1,
                               'json_valid': True,
                               'outcome': 'incomplete'},
                     'failing': {'certified': False,
                                 'exit_code': 1,
                                 'json_valid': True,
                                 'latest_certified': False,
                                 'latest_outcome': 'failed',
                                 'note_verified': True,
                                 'outcome': 'failed'},
                     'latest_failed': {'exit_code': 0,
                                       'latest_certified': False,
                                       'latest_outcome': 'failed',
                                       'trusted': True},
                     'passing': {'attempt_id': 'attempt-A',
                                 'certified': True,
                                 'exit_code': 0,
                                 'fingerprint_matched': True,
                                 'json_valid': True,
                                 'note_repository': 'owner/repo',
                                 'note_sha_exact': True,
                                 'note_tree_exact': True,
                                 'note_verified': True,
                                 'origin_note_present': True,
                                 'outcome': 'passed',
                                 'phases': ['pending', 'completed'],
                                 'receipt_bound': True,
                                 'sequence': 1,
                                 'sha_exact': True,
                                 'signature_status': 'trusted',
                                 'tracked_clean': True,
                                 'tree_exact': True},
                     'replay': {'event_count': 2, 'exit_code': 0, 'note_unchanged': True},
                     'show_a': {'event_count': 2,
                                'exit_code': 0,
                                'json_valid': True,
                                'latest_certified': True,
                                'latest_outcome': 'passed',
                                'latest_present': True,
                                'latest_sha_exact': True,
                                'latest_tree_exact': True,
                                'read_only': True,
                                'signature_status': 'trusted',
                                'trusted': True},
                     'show_b': {'event_count': 0,
                                'exit_code': 0,
                                'json_valid': True,
                                'latest_certified': False,
                                'latest_outcome': None,
                                'latest_present': False,
                                'latest_sha_exact': False,
                                'latest_tree_exact': False,
                                'signature_status': 'missing',
                                'trusted': False},
                     'skipped': {'certified': False,
                                 'exit_code': 1,
                                 'json_valid': True,
                                 'outcome': 'incomplete'},
                     'tamper': {'exit_code': 0,
                                'independent_verify': False,
                                'signature_status': 'untrusted',
                                'trusted': False},
                     'timeout': {'certified': False,
                                 'exit_code': 1,
                                 'json_valid': True,
                                 'outcome': 'incomplete'}}}}
EXPECTED_CLAIM_RESULTS['CLM-81-EXEC'] = EXPECTED_OBSERVATIONS['CLM-81-EXEC']['good']['result']
EXPECTED_FAULTY_REASONS['CLM-81-EXEC'] = 'failing test cannot certify success'

EXPECTED_OBSERVATIONS['CLM-82-SYNC'] = {'faulty': {'exit_code': 1,
            'json_valid': True,
            'reason': 'untrusted note cannot sync success',
            'result': {'posts': 0,
                       'state': 'failed',
                       'untrusted_note_rejected': True}},
 'good': {'exit_code': 0,
          'json_valid': True,
          'reason': '',
          'result': {'auth_403': {'context': 'ci/unit-tests',
                                  'exit_code': 1,
                                  'json_valid': True,
                                  'new_status_count': 0,
                                  'sha_exact': True,
                                  'state': 'failed',
                                  'status': None,
                                  'tree_exact': True},
                     'exact_sha': {'a_state': 'success',
                                   'a_status_count': 1,
                                   'b_state': 'success',
                                   'b_status_count': 1,
                                   'only_unit_context': True,
                                   'with_note': {'context': 'ci/unit-tests',
                                                 'exit_code': 0,
                                                 'json_valid': True,
                                                 'note_verified': True,
                                                 'sha_exact': True,
                                                 'state': 'posted',
                                                 'status': 'success',
                                                 'status_count': 1,
                                                 'tree_exact': True},
                                   'without_note': {'context': 'ci/unit-tests',
                                                    'exit_code': 1,
                                                    'json_valid': True,
                                                    'sha_exact': True,
                                                    'state': 'failed',
                                                    'status': None,
                                                    'status_count': 0,
                                                    'tree_exact': True}},
                     'latest_failed': {'context': 'ci/unit-tests',
                                       'exit_code': 0,
                                       'json_valid': True,
                                       'new_status_count': 1,
                                       'recorded_status': 'failure',
                                       'sha_exact': True,
                                       'state': 'posted',
                                       'status': 'failure',
                                       'tree_exact': True},
                     'missing_sha': {'after_push': {'context': 'ci/unit-tests',
                                                    'exit_code': 0,
                                                    'json_valid': True,
                                                    'recorded_status': 'success',
                                                    'sha_exact': True,
                                                    'state': 'posted',
                                                    'status': 'success',
                                                    'status_count': 1,
                                                    'tree_exact': True},
                                     'first': {'context': 'ci/unit-tests',
                                               'exit_code': 0,
                                               'json_valid': True,
                                               'missing_sha': True,
                                               'note_preserved': True,
                                               'post_attempted_422': True,
                                               'sha_exact': True,
                                               'state': 'deferred_missing_sha',
                                               'status': None,
                                               'status_count': 0,
                                               'tree_exact': True},
                                     'repeat': {'context': 'ci/unit-tests',
                                                'exit_code': 0,
                                                'json_valid': True,
                                                'sha_exact': True,
                                                'state': 'unchanged',
                                                'status': 'success',
                                                'status_count': 1,
                                                'tree_exact': True}},
                     'rate_429': {'context': 'ci/unit-tests',
                                  'exit_code': 1,
                                  'json_valid': True,
                                  'new_status_count': 0,
                                  'sha_exact': True,
                                  'state': 'failed',
                                  'status': None,
                                  'tree_exact': True},
                     'server_500': {'context': 'ci/unit-tests',
                                    'exit_code': 1,
                                    'json_valid': True,
                                    'new_status_count': 0,
                                    'sha_exact': True,
                                    'state': 'failed',
                                    'status': None,
                                    'tree_exact': True},
                     'transport': {'context': 'ci/unit-tests',
                                   'exit_code': 1,
                                   'json_valid': True,
                                   'new_status_count': 0,
                                   'sha_exact': True,
                                   'state': 'uncertain',
                                   'status': None,
                                   'tree_exact': True},
                     'unrelated_422': {'context': 'ci/unit-tests',
                                       'deferred': False,
                                       'exit_code': 1,
                                       'json_valid': True,
                                       'new_status_count': 0,
                                       'sha_exact': True,
                                       'state': 'failed',
                                       'status': None,
                                       'tree_exact': True},
                     'unsigned_note': {'context': 'ci/unit-tests',
                                       'exit_code': 1,
                                       'json_valid': True,
                                       'new_status_count': 0,
                                       'sha_exact': True,
                                       'state': 'failed',
                                       'status': None,
                                       'tree_exact': True},
                     'wrong_repository': {'context': 'ci/unit-tests',
                                          'distinct_from_transport': True,
                                          'exit_code': 1,
                                          'json_valid': True,
                                          'new_status_count': 0,
                                          'note_valid': True,
                                          'sha_exact': True,
                                          'state': 'failed',
                                          'status': None,
                                          'tree_exact': True},
                     'wrong_tree': {'context': 'ci/unit-tests',
                                    'exit_code': 1,
                                    'json_valid': True,
                                    'new_status_count': 0,
                                    'note_valid': True,
                                    'sha_exact': True,
                                    'state': 'failed',
                                    'status': None,
                                    'tree_exact': True}}}}
EXPECTED_CLAIM_RESULTS['CLM-82-SYNC'] = EXPECTED_OBSERVATIONS['CLM-82-SYNC']['good']['result']
EXPECTED_FAULTY_REASONS['CLM-82-SYNC'] = 'untrusted note cannot sync success'


EXPECTED_OBSERVATIONS['CLM-83-BENCHMARK'] = {
    'good': {
        'exit_code': 0, 'json_valid': True, 'reason': '',
        'result': _BENCHMARK_EXPECTED_GOOD,
    },
    'faulty': _BENCHMARK_EXPECTED_FAULTY,
}
EXPECTED_CLAIM_RESULTS['CLM-83-BENCHMARK'] = _BENCHMARK_EXPECTED_GOOD
EXPECTED_FAULTY_REASONS['CLM-83-BENCHMARK'] = _BENCHMARK_REASON

EXPECTED_OBSERVATIONS['CLM-84-FINGERPRINT'] = {
    'good': {
        'exit_code': 0, 'json_valid': True, 'reason': '',
        'result': _FINGERPRINT_EXPECTED_GOOD,
    },
    'faulty': {
        'exit_code': 0, 'json_valid': True,
        'result': _FINGERPRINT_EXPECTED_FAULTY,
        'reason': _FINGERPRINT_FAULTY_REASON,
    },
}
EXPECTED_CLAIM_RESULTS['CLM-84-FINGERPRINT'] = _FINGERPRINT_EXPECTED_GOOD
EXPECTED_FAULTY_REASONS['CLM-84-FINGERPRINT'] = _FINGERPRINT_FAULTY_REASON

EXPECTED_OBSERVATIONS['CLM-85-MAPPING'] = {
    'good': {
        'exit_code': 0, 'json_valid': True, 'reason': '',
        'result': _TYPE_MAPPING_EXPECTED_RESULT,
    },
    'faulty': _TYPE_MAPPING_EXPECTED_FAULTY,
}
EXPECTED_CLAIM_RESULTS['CLM-85-MAPPING'] = _TYPE_MAPPING_EXPECTED_RESULT
EXPECTED_FAULTY_REASONS['CLM-85-MAPPING'] = _TYPE_MAPPING_FAULTY_REASON

EXPECTED_OBSERVATIONS['CLM-86-PARALLEL'] = {
    'good': {
        'exit_code': 0, 'json_valid': True, 'reason': '',
        'result': _PARALLEL_EXPECTED_GOOD,
    },
    'faulty': _PARALLEL_EXPECTED_FAULTY,
}
EXPECTED_CLAIM_RESULTS['CLM-86-PARALLEL'] = _PARALLEL_EXPECTED_GOOD
EXPECTED_FAULTY_REASONS['CLM-86-PARALLEL'] = _PARALLEL_FAULTY_REASON


def _internal_scenario(claim_id: str, project: Path) -> dict:
    if claim_id not in SCENARIOS:
        raise SystemExit(f"unknown required scenario {claim_id}; add a reviewed producer scenario")
    return SCENARIOS[claim_id](project)


def _sanitized_env(home: str) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", ""),
        "HOME": home,
        "TMPDIR": home,
        "LANG": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


@contextlib.contextmanager
def _clean_observation_root(snapshot: Path):
    ignored = (".git", ".build", "__pycache__")
    needs_copy = any((snapshot / name).exists() for name in ignored) or any(
        "__pycache__" in path.parts for path in snapshot.rglob("*")
    )
    if not needs_copy:
        yield snapshot
        return
    with tempfile.TemporaryDirectory(prefix="specmake-observe-snapshot-") as tmp:
        dest = Path(tmp) / "candidate"
        shutil.copytree(
            snapshot,
            dest,
            ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", "*.pyc"),
        )
        yield dest


def _is_foreign_observation(obs: dict, foreign_producers: set[str]) -> bool:
    producer = obs.get("producer")
    if isinstance(producer, str) and producer in foreign_producers:
        return True
    eval_path = obs.get("evaluator_path")
    if isinstance(eval_path, str) and eval_path != "tools/readiness_evidence.py":
        return True
    return False


def _owned_producer_and_claims(claims_cfg: dict) -> tuple[str, set[str], list[dict]]:
    producers = claims_cfg.get("producers") if isinstance(claims_cfg.get("producers"), dict) else {}
    owned_producers = {
        str(name)
        for name, cfg in producers.items()
        if isinstance(cfg, dict) and cfg.get("evaluator") == "tools/readiness_evidence.py"
    }
    if not producers:
        owned_producers = {"readiness-runner"}
    default_producer = sorted(owned_producers)[0] if owned_producers else "readiness-runner"
    foreign_producers = {str(name) for name in producers} - owned_producers
    raw_claims = claims_cfg.get("claims", [])
    owned_claims: list[dict] = []
    if isinstance(raw_claims, list):
        for claim in raw_claims:
            if not isinstance(claim, dict):
                continue
            obs_list = claim.get("observations")
            if (
                isinstance(obs_list, list)
                and obs_list
                and all(isinstance(obs, dict) for obs in obs_list)
                and all(_is_foreign_observation(obs, foreign_producers) for obs in obs_list)
            ):
                continue
            owned_claims.append(claim)
    return default_producer, owned_producers, owned_claims


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
            prefix=f".{path.name}.", suffix=".tmp",
        ) as handle:
            tmp_name = handle.name
            handle.write(text)
            handle.flush()
        os.replace(tmp_name, path)
        tmp_name = None
    finally:
        if tmp_name is not None:
            Path(tmp_name).unlink(missing_ok=True)


def _select_producer(project: Path, base: str, tree: str) -> str:
    """Select the trusted evaluator from the accepted base revision, never the candidate."""
    path = "tools/readiness_evidence.py"
    base_bytes = subprocess.check_output(["git", "show", f"{base}:{path}"], cwd=project)
    executing = Path(__file__).resolve().read_bytes()
    if base_bytes != executing:
        raise SystemExit("trusted producer does not match the accepted base revision")
    return _sha(base_bytes)


def _observe_snapshot(snapshot: Path, claims_cfg: dict, temp_home: str) -> dict:
    observations: dict[str, dict] = {}
    env = _sanitized_env(temp_home)
    script = Path(__file__).resolve()
    _default_producer, _owned_producers, owned_claims = _owned_producer_and_claims(claims_cfg)
    with _clean_observation_root(snapshot) as observation_root:
        for claim in owned_claims:
            cid = str(claim.get("id", ""))
            if cid not in SCENARIOS:
                raise SystemExit(f"unknown required scenario {cid}; add a reviewed producer scenario")
            command = [sys.executable, "-I", "-B", str(script), "--internal-scenario", cid,
                       "--project", str(observation_root)]
            proc = subprocess.run(
                command,
                cwd=observation_root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise SystemExit(f"{cid}: observation failed: {proc.stderr.strip()}")
            observations[cid] = json.loads(proc.stdout)
    return observations


def _validate_observations(claim_id: str, observation: dict) -> None:
    expected = EXPECTED_OBSERVATIONS.get(claim_id)
    if not isinstance(expected, dict):
        raise SystemExit(f"{claim_id}: no frozen observation expectation")
    if observation != expected:
        raise SystemExit(
            f"{claim_id}: observed {_canonical(observation)} != frozen expectation {_canonical(expected)}"
        )


def _binding_modules():
    base_root = Path(__file__).resolve().parents[1]
    if str(base_root) not in sys.path:
        sys.path.insert(0, str(base_root))
    from implementations.python import evidence_guidance as eg, python_facts
    return eg, python_facts


def _binding_digest_with(snapshot: Path, binding: dict, eg, ast_digest_fn) -> str | None:
    kind = str(binding.get("kind", "file"))
    if kind not in ("function", "constant"):
        return eg.binding_digest(snapshot, binding)
    try:
        path = eg.project.local(snapshot, str(binding.get("path", "")))
    except ValueError:
        return None
    if not path.is_file():
        return None
    raw = path.read_bytes()
    ident = str(binding.get("id", binding.get("selector", "")))
    try:
        tree = ast.parse(raw.decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return None
    node = eg._find_python_node(tree, ident, (kind,))
    if node is None:
        return None
    return ast_digest_fn(node)


def _canonical_ast_binding_digest(
    snapshot: Path, binding: dict, *, eg=None, python_facts=None
) -> str | None:
    if eg is None or python_facts is None:
        eg, python_facts = _binding_modules()
    return _binding_digest_with(
        snapshot,
        binding,
        eg,
        lambda node: _sha(_canonical(python_facts.canonical_ast(node)).encode("utf-8")),
    )


def _observation_binding_digests_with(snapshot: Path, spec: dict, eg, digest_fn) -> dict[str, str]:
    result: dict[str, str] = {}
    for binding in eg.observation_binding_specs(spec):
        digest = digest_fn(snapshot, binding)
        if digest is not None:
            result[eg.binding_key(binding)] = digest
    return result


def _build_evidence(
    snapshot: Path,
    observations: dict,
) -> tuple[str, dict[str, str]]:
    eg, python_facts = _binding_modules()

    claims_path = snapshot / "metadata/claims.json"
    claims_cfg = json.loads(claims_path.read_text(encoding="utf-8"))
    default_producer, owned_producers, owned_claims = _owned_producer_and_claims(claims_cfg)
    producers = claims_cfg.get("producers") if isinstance(claims_cfg.get("producers"), dict) else {}
    foreign_producers = {str(name) for name in producers} - owned_producers
    producer = producers.get(default_producer, {}) if isinstance(producers.get(default_producer), dict) else {}
    executing_sha = _sha(Path(__file__).resolve().read_bytes())
    records: list[dict] = []
    ledger_data: dict[str, str] = {}
    for claim in owned_claims:
        cid = str(claim.get("id", ""))
        if cid not in SCENARIOS:
            raise SystemExit(f"unknown required scenario {cid}; add a reviewed producer scenario")
        if cid not in observations:
            raise SystemExit(f"{cid}: missing observation")
        observation = observations[cid]
        _validate_observations(cid, observation)
        expected_good = EXPECTED_OBSERVATIONS[cid]["good"]
        expected_faulty = EXPECTED_OBSERVATIONS[cid]["faulty"]
        claim_expected = claim.get("expected_outcome")
        expected_outcome = {
            "exit_code": EXPECTED_OBSERVATIONS[cid]["good"]["exit_code"],
            "result": EXPECTED_CLAIM_RESULTS[cid],
        }
        if claim_expected != expected_outcome:
            raise SystemExit(f"{cid}: candidate expectation differs from reviewed producer expectation")
        control = claim.get("faulty_control", {})
        intended = EXPECTED_FAULTY_REASONS[cid]
        if not isinstance(control, dict) or control.get("intended_reason") != intended:
            raise SystemExit(f"{cid}: candidate faulty control differs from reviewed producer expectation")
        for obs in claim.get("observations", []):
            if (
                not isinstance(obs, dict)
                or obs.get("kind") not in ("control_comparison", "behavioural_comparison", "behavioural_control", "expected_control")
                or _is_foreign_observation(obs, foreign_producers)
            ):
                continue
            obs_id = str(obs.get("id"))
            obs_producer = str(obs.get("producer") or default_producer)
            config = obs.get("config", {})
            case_bindings = [b for b in eg.observation_binding_specs(obs) if b.get("role") == "case"]
            subject_bindings = [b for b in eg.observation_binding_specs(obs) if b.get("role") == "subject"]
            case_sha = ""
            if case_bindings:
                digest = eg.binding_digest(snapshot, case_bindings[0])
                if digest is None:
                    raise SystemExit(f"{cid}: missing case binding {case_bindings[0]}")
                case_sha = digest
            case_id = str(claim.get("case", ""))
            if case_id in EXPECTED_CASE_DIGESTS and case_sha != EXPECTED_CASE_DIGESTS[case_id]:
                raise SystemExit(
                    f"{cid}: reviewed acceptance clause {case_id} changed; update independent scenario review before renewal"
                )
            source_sha = ""
            if subject_bindings:
                digest = _canonical_ast_binding_digest(
                    snapshot, subject_bindings[0], eg=eg, python_facts=python_facts
                )
                if digest is None:
                    raise SystemExit(f"{cid}: missing subject binding {subject_bindings[0]}")
                source_sha = digest
            input_digests = _observation_binding_digests_with(
                snapshot,
                obs,
                eg,
                lambda root, b: _canonical_ast_binding_digest(root, b, eg=eg, python_facts=python_facts),
            )
            run_id = f"run-{obs_id}"
            record = {
                "observation_id": obs_id,
                "claim_id": cid,
                "kind": str(obs.get("kind")),
                "run_id": run_id,
                "producer": obs_producer,
                "target": str(claim.get("target", "python")),
                "evaluator_sha256": executing_sha,
                "case_sha256": case_sha,
                "source_sha256": source_sha,
                "input_digests": input_digests,
                "config_sha256": _sha(_canonical(config).encode()),
                "test_digests": {
                    path: _sha((snapshot / path).read_bytes())
                    for path in obs.get("test_paths", []) if isinstance(path, str) and (snapshot / path).is_file()
                },
                "exit_code": 0,
                "expectation_sha256": _sha(_canonical(expected_outcome).encode()),
                "control_sha256": _sha(_canonical(control).encode()),
                "good": {
                    "passed": True,
                    "exit_code": expected_good["exit_code"],
                    "stdout": "observed",
                    "stderr": "observed",
                    "result": expected_good["result"],
                },
                "faulty": {
                    "passed": False,
                    "exit_code": expected_faulty["exit_code"],
                    "reason": intended,
                    "stdout": "observed",
                    "stderr": "observed",
                    "result": expected_faulty["result"],
                },
            }
            records.append(record)
            ledger_data[f"{obs_producer}:{run_id}"] = _observation_core_digest(record)
    payload = json.dumps({"version": 1, "observations": records}, indent=2, sort_keys=True) + "\n"
    return payload, ledger_data


def _write_evidence(
    output: Path | None,
    ledger: Path | None,
    payload: str,
    ledger_data: dict[str, str],
) -> None:
    if ledger is not None:
        _atomic_write_text(ledger, json.dumps(ledger_data, indent=2, sort_keys=True) + "\n")
    if output is None:
        print(payload, end="")
    else:
        _atomic_write_text(output, payload)


def _validate_and_emit(
    snapshot: Path,
    observations: dict,
    output: Path | None,
    ledger: Path | None,
) -> int:
    payload, ledger_data = _build_evidence(snapshot, observations)
    _write_evidence(output, ledger, payload, ledger_data)
    return 0


def _materialized(project: Path, candidate_tree: str | None):
    base_root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(base_root))
    from implementations.python import readiness as trusted_readiness
    if candidate_tree:
        return trusted_readiness.materialize_tree(project, candidate_tree)
    import contextlib
    @contextlib.contextmanager
    def worktree():
        yield project, "worktree", "worktree"
    return worktree()


def validate_observation_payload(payload: object, snapshot: Path, tree_id: str) -> dict:
    """Bind split observations to the exact materialized tree, producer and scenario set."""
    if not isinstance(payload, dict):
        raise SystemExit("observations payload must be a JSON object")
    if type(payload.get("version")) is not int or payload.get("version") != 1:
        raise SystemExit("observations file requires integer version 1")
    if not isinstance(payload.get("candidate_tree"), str) or payload.get("candidate_tree") != tree_id:
        raise SystemExit("observations were produced for a different candidate tree")
    executing_sha = _sha(Path(__file__).resolve().read_bytes())
    producer_sha = payload.get("producer_sha256")
    if not isinstance(producer_sha, str) or producer_sha != executing_sha:
        raise SystemExit("observations were produced by a different producer revision")
    claims_cfg = json.loads((snapshot / "metadata/claims.json").read_text(encoding="utf-8"))
    claims = claims_cfg.get("claims", [])
    if not isinstance(claims, list):
        raise SystemExit("claims configuration lacks a claims list")
    _default_producer, _owned_producers, owned_claims = _owned_producer_and_claims(claims_cfg)
    expected_scenarios = sorted(str(c.get("id", "")) for c in owned_claims)
    scenarios = payload.get("scenarios")
    if (
        not isinstance(scenarios, list)
        or any(not isinstance(item, str) for item in scenarios)
        or scenarios != expected_scenarios
    ):
        raise SystemExit("observations scenario set does not match the required claim scenarios")
    observations = payload.get("observations")
    if not isinstance(observations, dict) or sorted(observations) != scenarios:
        raise SystemExit("observations do not cover the exact required scenario set")
    unknown = sorted(set(scenarios) - set(SCENARIOS))
    if unknown:
        raise SystemExit(f"unknown required scenario {unknown[0]}; add a reviewed producer scenario")
    return observations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--candidate-tree")
    parser.add_argument("--select-producer", metavar="BASE", help="check the producer pin from the trusted base")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--observe", action="store_true", help="execute candidate scenarios only on a trusted checkout or disposable worker")
    parser.add_argument("--validate", action="store_true", help="validate observations and emit records/ledger")
    parser.add_argument("--observations", type=Path, help="observations JSON for --validate")
    parser.add_argument("--internal-scenario")
    args = parser.parse_args()
    if args.internal_scenario:
        result = _internal_scenario(args.internal_scenario, args.project.resolve())
        print(json.dumps(result, sort_keys=True))
        return 0
    project = args.project.resolve()
    if args.select_producer:
        if not args.candidate_tree:
            raise SystemExit("--select-producer requires --candidate-tree")
        print(_select_producer(project, args.select_producer, args.candidate_tree))
        return 0
    if args.observe and args.validate:
        raise SystemExit("choose --observe or --validate")
    def observe_payload(snapshot: Path, tree_id: str) -> dict:
        claims_cfg = json.loads((snapshot / "metadata/claims.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="specmake-observe-") as home:
            observations = _observe_snapshot(snapshot, claims_cfg, home)
        _default_producer, _owned_producers, owned_claims = _owned_producer_and_claims(claims_cfg)
        scenarios = sorted(str(c.get("id", "")) for c in owned_claims)
        return {
            "version": 1,
            "candidate_tree": tree_id,
            "producer_sha256": _sha(Path(__file__).resolve().read_bytes()),
            "scenarios": scenarios,
            "observations": observations,
        }

    def tree_identity(snapshot: Path, resolved_tree: str) -> str:
        return resolved_tree if args.candidate_tree else _worktree_digest(snapshot)

    validate_payload = validate_observation_payload

    if args.observe:
        with _materialized(project, args.candidate_tree) as (snapshot, _commit, resolved_tree):
            payload = observe_payload(snapshot, tree_identity(snapshot, resolved_tree))
        text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        if args.output is None:
            print(text, end="")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        return 0
    if args.validate:
        if args.observations is None:
            raise SystemExit("--validate requires --observations PATH")
        try:
            payload = json.loads(args.observations.read_text(encoding="utf-8"))
        except Exception as exc:
            raise SystemExit(f"observations file is invalid: {exc}") from exc
        with _materialized(project, args.candidate_tree) as (snapshot, _commit, resolved_tree):
            observations = validate_payload(payload, snapshot, tree_identity(snapshot, resolved_tree))
            return _validate_and_emit(snapshot, observations, args.output, args.ledger)
    # Local convenience: observe in a subprocess with a sanitized environment,
    # then validate in this trusted process. CI uses --observe and --validate separately.
    with _materialized(project, args.candidate_tree) as (snapshot, _commit, resolved_tree):
        tree_id = tree_identity(snapshot, resolved_tree)
        payload = observe_payload(snapshot, tree_id)
        observations = validate_payload(payload, snapshot, tree_id)
        payload_text, ledger_data = _build_evidence(snapshot, observations)
        output_in_snapshot = (
            args.output is not None
            and not args.candidate_tree
            and args.output.resolve().is_relative_to(snapshot.resolve())
        )
        if output_in_snapshot:
            target = args.output.resolve()
            previous = target.read_bytes() if target.exists() else None
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(payload_text, encoding="utf-8")
                final_tree_id = tree_identity(snapshot, resolved_tree)
                final_payload = observe_payload(snapshot, final_tree_id)
                final_observations = validate_payload(final_payload, snapshot, final_tree_id)
                payload_text, ledger_data = _build_evidence(
                    snapshot, final_observations
                )
            except BaseException:
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(previous)
                raise
        _write_evidence(args.output, args.ledger, payload_text, ledger_data)
        return 0


if __name__ == "__main__":
    sys.exit(main())
