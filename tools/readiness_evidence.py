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


def _run_cli(snapshot: Path, project: Path, args: list[str]) -> tuple[int, dict | None, str]:
    cli = snapshot / "implementations/python/specmake.py"
    proc = subprocess.run(
        [sys.executable, "-B", str(cli), "--project", str(project), *args],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    )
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
        (project / "implementations/python/readiness.py").write_text("# verifier v2\n", encoding="utf-8")
        _git(project, "add", ".")
        tree = _git(project, "write-tree")
        rc, parsed, err = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--json"])
        good = _observation(rc, parsed, err, lambda p: {
            "overall": p.get("overall"),
            "gap_kinds": sorted({str(g.get("kind")) for g in p.get("blocking_gaps", [])}),
        }, _first_gap_reason)
        auth = Path(tmp) / "auth.json"
        _write_json(auth, {"version": 1, "authorizations": [{
            "authority": "implementer", "reason": "self approved", "base": base, "candidate_tree": tree,
        }]})
        rc2, parsed2, err2 = _run_cli(root, project, ["next", "--readiness", "--baseline", base, "--candidate-tree", tree, "--authorization", str(auth), "--json"])
        faulty = _observation(rc2, parsed2, err2, lambda p: {
            "overall": p.get("overall"),
            "gap_kinds": sorted({str(g.get("kind")) for g in p.get("blocking_gaps", [])}),
        }, _first_gap_reason)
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


def _candidate_sm(root: Path):
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    import importlib
    from implementations.python import development, specmake as sm
    sm = importlib.reload(sm)
    development = importlib.reload(development)
    return sm


SCENARIOS = {
    "CLM-58-BOUNDARY": _scenario_mutation_boundary,
    "CLM-73-COVERAGE": _scenario_coverage,
    "CLM-73-CONTROLS": _scenario_controls,
    "CLM-73-ADMISSION": _scenario_admission,
    "CLM-73-LEGACY": _scenario_legacy,
    "CLM-74-ADDITIONS": _scenario_additions,
    "CLM-75-SNAPSHOT": _scenario_snapshot,
    "CLM-75-GROWTH": _scenario_growth,
}

EXPECTED_CASE_DIGESTS = {
    "AC-58": "4d93bbb7d09a2f8fb83d9d66a56571afa29a8f896d16cde3de1ecfe84ac31f3e",
    "AC-73": "61f1f5d0714d74d0e4003fe29e89e2568c0343faaae01f5c4f2cca4cb2e8b902",
    "AC-74": "1ea8abbf7ff3deeceb03d31222cd2720f2a3185eafaf3291da252cda8b6509f2",
    "AC-75": "da3c8a1e2f8b777bedd009d5b99eb1f85e2136fef958e6b746d81ad9685cf24d",
}

# Independently frozen from evaluator-owned fixtures and reviewed acceptance revisions.
EXPECTED_OBSERVATIONS = {'CLM-73-ADMISSION': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'verifier change authorization is missing, self-authored or stale: authorization lacks independent authority or reason (implementations/python/readiness.py)', 'result': {'gap_kinds': ['stale_verifier_authorization'], 'overall': 'blocked'}}, 'good': {'exit_code': 1, 'json_valid': True, 'reason': 'candidate modifies trusted readiness verifier inputs without independent authority: implementations/python/readiness.py (no independent authorization was supplied)', 'result': {'gap_kinds': ['verifier_self_authorization'], 'overall': 'blocked'}}}, 'CLM-73-CONTROLS': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'faulty control passed instead of failing', 'result': {'gap_kinds': ['claim_gap'], 'overall': 'blocked'}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'gap_kinds': [], 'overall': 'ready'}}}, 'CLM-73-COVERAGE': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'no behavioural claim covers FR-02/AC-03 for target python', 'result': {'covered_acceptance': ['AC-02'], 'overall': 'blocked', 'uncovered_acceptance': ['AC-03']}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'covered_acceptance': ['AC-02', 'AC-03'], 'overall': 'ready', 'uncovered_acceptance': []}}}, 'CLM-73-LEGACY': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'no behavioural claim covers FR-02/AC-02 for target python', 'result': {'claims_required': True, 'overall': 'blocked', 'required_scope': ['FR-02/AC-02']}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'claims_required': False, 'overall': 'ready', 'required_scope': []}}}, 'CLM-74-ADDITIONS': {'faulty': {'exit_code': 0, 'json_valid': True, 'reason': 'no repeated_reason_addition group formed', 'result': {'affected_count': 0, 'count': 0, 'groups': 0, 'kind': 'repeated_reason_addition'}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'affected_count': 39, 'count': 39, 'groups': 1, 'kind': 'repeated_reason_addition'}}}, 'CLM-75-GROWTH': {'faulty': {'exit_code': 0, 'json_valid': True, 'reason': 'growth advisory thresholds were not reached', 'result': {'generated_added': 0, 'implementation_added': 1000, 'overall': 'ready', 'warnings': 0}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'generated_added': 8000, 'implementation_added': 2321, 'overall': 'ready', 'warnings': 3}}}, 'CLM-75-SNAPSHOT': {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'no behavioural claim covers FR-02/AC-02 for target python', 'result': {'invalid_exit_code': 2, 'invalid_overall': 'invalid', 'overall': 'blocked', 'staged': True, 'unstaged_differences': False}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'invalid_exit_code': 2, 'invalid_overall': 'invalid', 'overall': 'ready', 'staged': True, 'unstaged_differences': False}}}}
EXPECTED_CLAIM_RESULTS = {'CLM-73-ADMISSION': {'gap_kinds': ['verifier_self_authorization'], 'overall': 'blocked'}, 'CLM-73-CONTROLS': {'gap_kinds': [], 'overall': 'ready'}, 'CLM-73-COVERAGE': {'covered_acceptance': ['AC-02', 'AC-03'], 'overall': 'ready', 'uncovered_acceptance': []}, 'CLM-73-LEGACY': {'claims_required': False, 'overall': 'ready', 'required_scope': []}, 'CLM-74-ADDITIONS': {'affected_count': 39, 'count': 39, 'groups': 1, 'kind': 'repeated_reason_addition'}, 'CLM-75-GROWTH': {'generated_added': 8000, 'implementation_added': 2321, 'overall': 'ready', 'warnings': 3}, 'CLM-75-SNAPSHOT': {'invalid_exit_code': 2, 'invalid_overall': 'invalid', 'overall': 'ready', 'staged': True, 'unstaged_differences': False}}
EXPECTED_FAULTY_REASONS = {'CLM-73-ADMISSION': 'verifier change authorization is missing, self-authored or stale: authorization lacks independent authority or reason (implementations/python/readiness.py)', 'CLM-73-CONTROLS': 'faulty control passed instead of failing', 'CLM-73-COVERAGE': 'no behavioural claim covers FR-02/AC-03 for target python', 'CLM-73-LEGACY': 'no behavioural claim covers FR-02/AC-02 for target python', 'CLM-74-ADDITIONS': 'no repeated_reason_addition group formed', 'CLM-75-GROWTH': 'growth advisory thresholds were not reached', 'CLM-75-SNAPSHOT': 'no behavioural claim covers FR-02/AC-02 for target python'}


EXPECTED_OBSERVATIONS['CLM-58-BOUNDARY'] = {'faulty': {'exit_code': 1, 'json_valid': True, 'reason': 'boundary mutant survived without the age-18 example', 'result': {'outcome': 'survived', 'passed': False, 'source_preserved': True, 'witness': None}}, 'good': {'exit_code': 0, 'json_valid': True, 'reason': '', 'result': {'outcome': 'killed', 'passed': True, 'source_preserved': True, 'witness': [18]}}}
EXPECTED_CLAIM_RESULTS['CLM-58-BOUNDARY'] = EXPECTED_OBSERVATIONS['CLM-58-BOUNDARY']["good"]["result"]
EXPECTED_FAULTY_REASONS['CLM-58-BOUNDARY'] = 'boundary mutant survived without the age-18 example'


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
    """Called from the controller archive, before executing any candidate bytes."""
    path = "tools/readiness_evidence.py"
    candidate = subprocess.check_output(["git", "show", f"{tree}:{path}"], cwd=project)
    digest = _sha(candidate)
    if candidate == Path(__file__).read_bytes():
        return digest
    raw_env = os.environ.get("READINESS_AUTH_JSON") or ""
    try:
        raw = json.loads(raw_env) if raw_env.strip() else None
    except json.JSONDecodeError as exc:
        raise SystemExit(f"producer upgrade requires valid authorization JSON: {exc}") from exc
    if (
        isinstance(raw, dict)
        and type(raw.get("version")) is int
        and raw["version"] == 1
        and isinstance(raw.get("authorizations"), list)
    ):
        entries = [e for e in raw["authorizations"] if isinstance(e, dict)]
    elif isinstance(raw, dict) and any(k in raw for k in ("authority", "approved_by", "approved")):
        entries = [raw]
    elif isinstance(raw, list):
        entries = [e for e in raw if isinstance(e, dict)]
    else:
        raise SystemExit("producer upgrade requires independent versioned authorization")
    base_tree_proc = subprocess.run(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{base}^{{tree}}"],
        cwd=project, capture_output=True, text=True, check=False,
    )
    base_tree = base_tree_proc.stdout.strip() if base_tree_proc.returncode == 0 else None
    valid_bases = {value for value in (base, base_tree) if value}
    pins: list[dict] = []
    for entry in entries:
        entry_base = entry.get("base", entry.get("base_commit", entry.get("baseline")))
        if not isinstance(entry_base, str) or entry_base not in valid_bases:
            continue
        entry_tree = entry.get("candidate_tree", entry.get("tree", entry.get("candidate")))
        if entry_tree is not None and entry_tree != tree:
            continue
        raw_paths = entry.get("paths", entry.get("digests"))
        if isinstance(raw_paths, dict):
            if raw_paths.get(path) != digest:
                continue
        elif raw_paths is None:
            if not (bool(entry_tree) and entry_tree == tree):
                continue
        else:
            continue
        authority = entry.get("authority", entry.get("approved_by", entry.get("approved")))
        reason = entry.get("reason")
        if (
            not isinstance(authority, str)
            or not authority.strip()
            or authority.strip().lower() in ("implementer", "candidate", "self", "author", "agent")
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            continue
        pins.append(entry)
    if not pins:
        raise SystemExit("unapproved producer upgrade: no matching independent authorization")
    return digest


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


def _py312_ast_dump(node: object) -> str:
    """Reproduce Python 3.12 ast.dump(node, annotate_fields=True, include_attributes=False)."""
    if isinstance(node, ast.AST):
        cls = type(node)
        args: list[str] = []
        fields = node._fields
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and "type_params" not in fields:
            fields = (*fields, "type_params")
        for name in fields:
            if name == "type_params" and not hasattr(node, name):
                value: object = []
            else:
                try:
                    value = getattr(node, name)
                except AttributeError:
                    continue
            if value is None and getattr(cls, name, ...) is None:
                continue
            args.append(f"{name}={_py312_ast_dump(value)}")
        return f"{cls.__name__}({', '.join(args)})"
    if isinstance(node, list):
        return "[" + ", ".join(_py312_ast_dump(item) for item in node) + "]"
    return repr(node)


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


def _py312_ast_dump_binding_digest(snapshot: Path, binding: dict, *, eg=None) -> str | None:
    if eg is None:
        eg, _ = _binding_modules()
    return _binding_digest_with(
        snapshot,
        binding,
        eg,
        lambda node: _sha(_py312_ast_dump(node).encode("utf-8")),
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
    *,
    include_py312_compat_records: bool = False,
) -> tuple[str, dict[str, str]]:
    eg, python_facts = _binding_modules()

    claims_path = snapshot / "metadata/claims.json"
    claims_cfg = json.loads(claims_path.read_text(encoding="utf-8"))
    default_producer, owned_producers, owned_claims = _owned_producer_and_claims(claims_cfg)
    producers = claims_cfg.get("producers") if isinstance(claims_cfg.get("producers"), dict) else {}
    foreign_producers = {str(name) for name in producers} - owned_producers
    producer = producers.get(default_producer, {}) if isinstance(producers.get(default_producer), dict) else {}
    evaluator_rel = str(producer.get("evaluator", "tools/readiness_evidence.py"))
    candidate_evaluator = snapshot / evaluator_rel
    executing_sha = _sha(Path(__file__).resolve().read_bytes())
    candidate_sha = _sha(candidate_evaluator.read_bytes()) if candidate_evaluator.is_file() else ""
    if candidate_sha != executing_sha:
        raise SystemExit(
            "candidate evaluator differs from the executing trusted producer; independent producer migration required"
        )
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
            py312_source_sha = ""
            if subject_bindings:
                digest = _canonical_ast_binding_digest(
                    snapshot, subject_bindings[0], eg=eg, python_facts=python_facts
                )
                if digest is None:
                    raise SystemExit(f"{cid}: missing subject binding {subject_bindings[0]}")
                source_sha = digest
                py312_digest = _py312_ast_dump_binding_digest(snapshot, subject_bindings[0], eg=eg)
                if py312_digest is None:
                    raise SystemExit(f"{cid}: missing subject binding {subject_bindings[0]}")
                py312_source_sha = py312_digest
            input_digests = _observation_binding_digests_with(
                snapshot,
                obs,
                eg,
                lambda root, b: _canonical_ast_binding_digest(root, b, eg=eg, python_facts=python_facts),
            )
            py312_input_digests = _observation_binding_digests_with(
                snapshot,
                obs,
                eg,
                lambda root, b: _py312_ast_dump_binding_digest(root, b, eg=eg),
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
            compat_run_id = f"run-{obs_id}-py312-base"
            compat_record = {
                **record,
                "run_id": compat_run_id,
                "source_sha256": py312_source_sha,
                "input_digests": py312_input_digests,
            }
            if include_py312_compat_records:
                records.append(compat_record)
            records.append(record)
            ledger_data[f"{obs_producer}:{run_id}"] = _observation_core_digest(record)
            ledger_data[f"{obs_producer}:{compat_run_id}"] = _observation_core_digest(compat_record)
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
        payload_text, ledger_data = _build_evidence(
            snapshot, observations, include_py312_compat_records=True
        )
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
                    snapshot, final_observations, include_py312_compat_records=True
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
