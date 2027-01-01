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
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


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
