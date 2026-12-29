"""FM-55 through FM-58. Opt-in behavioural claim provenance, next actions and review renewal inspection."""
from __future__ import annotations

import ast
from contextlib import contextmanager
import heapq
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

if __package__:
    from . import contracts as t
    from . import development, outputs, project, records, revisions
    from .incremental import canonical
else:
    import contracts as t
    import development
    import outputs
    import project
    import records
    import revisions
    from incremental import canonical


SAFE_PUBLIC_ID = re.compile(r"^[A-Za-z0-9_.:-]+$")
AC_PATTERN = re.compile(r"\bAC-[0-9]+\b")
VALIDATOR_PATTERN = re.compile(r"\bvalidator:[A-Za-z0-9_.-]+\b")
TEST_FQ_PATTERN = re.compile(r"\btest_[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+){1,2}\b")

RUNNER_HARNESS = r"""
import json
import pathlib
import sys
import unittest

mode = sys.argv[1]
root = pathlib.Path(sys.argv[2]).resolve()
if str(root) not in sys.path:
    sys.path.insert(0, str(root))
test_files = json.loads(sys.argv[3])
probe_out = pathlib.Path(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[4] else None


def iter_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from iter_cases(item)
        else:
            yield item


class AccountingResult(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.started_ids = []
        self.current_status = {}
        self.subtests_by_id = {}
        self.completed = {}
        self.fixture_errors = []

    def startTest(self, test):
        super().startTest(test)
        tid = test.id()
        self.started_ids.append(tid)
        self.current_status[tid] = "passed"
        self.subtests_by_id.setdefault(tid, [])

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.current_status[test.id()] = "failed"

    def addError(self, test, err):
        super().addError(test, err)
        tid = test.id()
        if tid not in self.current_status:
            self.fixture_errors.append(f"{tid}: {err[0].__name__ if err and err[0] else 'Error'}")
        else:
            self.current_status[tid] = "error"

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.current_status[test.id()] = "skipped"

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        tid = test.id()
        if err is None:
            st_status = "passed"
        elif issubclass(err[0], test.failureException):
            st_status = "failed"
            if self.current_status.get(tid) == "passed":
                self.current_status[tid] = "failed"
        else:
            st_status = "error"
            self.current_status[tid] = "error"
        self.subtests_by_id.setdefault(tid, []).append({"id": subtest.id(), "status": st_status})

    def stopTest(self, test):
        super().stopTest(test)
        tid = test.id()
        self.completed[tid] = {
            "status": self.current_status.get(tid, "passed"),
            "completed": True,
            "subtests": list(self.subtests_by_id.get(tid, [])),
        }


loader = unittest.TestLoader()
master = unittest.TestSuite()
selected_ids = []
for rel in test_files:
    file_path = (root / rel).resolve()
    parent = str(file_path.parent)
    if parent not in sys.path:
        sys.path.insert(0, parent)
    suite = loader.discover(start_dir=parent, pattern=file_path.name, top_level_dir=parent)
    for case in iter_cases(suite):
        selected_ids.append(case.id())
    master.addTest(suite)

res = AccountingResult()
master.run(res)

passed = sum(1 for v in res.completed.values() if v["status"] == "passed")
failed = sum(1 for v in res.completed.values() if v["status"] == "failed")
errors = sum(1 for v in res.completed.values() if v["status"] == "error") + len(res.fixture_errors)
skipped = sum(1 for v in res.completed.values() if v["status"] == "skipped")
sub_fails = sum(
    1
    for v in res.completed.values()
    for st in v.get("subtests", [])
    if st.get("status") not in ("passed", "skipped")
)
branches = []
if probe_out is not None and probe_out.exists():
    raw_lines = [ln.strip() for ln in probe_out.read_text(encoding="utf-8").splitlines() if ln.strip()]
    branches = sorted({ln == "True" for ln in raw_lines})

payload = {
    "selected_ids": selected_ids,
    "started_ids": res.started_ids,
    "completed": res.completed,
    "fixture_errors": res.fixture_errors,
    "totals": {
        "selected": len(selected_ids),
        "started": len(res.started_ids),
        "completed": len(res.completed),
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "skipped": skipped,
        "subtest_failures": sub_fails,
    },
    "branches_observed": branches,
}
print(json.dumps(payload, sort_keys=True))
"""


def claims_config_path(area: t.Path) -> t.Path:
    return project.local(area, "metadata/claims.json")


def load_claims(root: t.Path, rows: t.Rows) -> t.Record | None:
    _, area = project.config(root)
    path = claims_config_path(area)
    if not path.exists():
        return None
    raw = records.load(path)
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
        raise ValueError("claims configuration requires integer version 1")
    if set(raw) - {"version", "producers", "claims"}:
        raise ValueError(f"unknown claims configuration fields {sorted(set(raw) - {'version', 'producers', 'claims'})}")
    producers = raw.get("producers", {})
    if not isinstance(producers, dict) or any(
        not isinstance(pid, str) or not pid.strip() or not isinstance(pspec, dict) or not isinstance(pspec.get("kind"), str)
        for pid, pspec in producers.items()
    ):
        raise ValueError("invalid producers map in claims configuration")
    raw_claims = raw.get("claims")
    if not isinstance(raw_claims, list):
        raise ValueError("claims configuration requires a claims list")
    row_ids = {str(r["id"]) for r in rows}
    known_targets: set[str] | None = None
    impl_path = project.local(area, "metadata/implementations.json")
    if impl_path.exists():
        impl_data = records.load(impl_path)
        if isinstance(impl_data, dict) and isinstance(impl_data.get("targets"), dict):
            known_targets = set(impl_data["targets"]) | {"*"}
    by_id: t.Records = {}
    quads: set[tuple[str, str, str, str]] = set()
    for item in raw_claims:
        if not isinstance(item, dict):
            raise ValueError("claim entry must be an object")
        cid = item.get("id")
        req = item.get("requirement")
        case = item.get("case")
        target = item.get("target", "python")
        title = item.get("title", cid)
        prereqs = item.get("prerequisites", [])
        obs_list = item.get("observations")
        if (
            not isinstance(cid, str)
            or not cid.strip()
            or not isinstance(req, str)
            or not req.startswith("FR-")
            or not isinstance(case, str)
            or not case.startswith("AC-")
            or not isinstance(target, str)
            or not target.strip()
            or not isinstance(title, str)
            or not title.strip()
            or not isinstance(prereqs, list)
            or any(not isinstance(p, str) or not p.strip() for p in prereqs)
            or not isinstance(obs_list, list)
            or not obs_list
        ):
            raise ValueError(f"invalid claim declaration for {cid!r}")
        if req not in row_ids:
            raise ValueError(f"unknown requirement {req} in claim {cid}")
        if case not in row_ids:
            raise ValueError(f"unknown acceptance case {case} in claim {cid}")
        if known_targets is not None and target not in known_targets:
            raise ValueError(f"unknown target {target} in claim {cid}")
        quad = (req, case, target, cid)
        if cid in by_id or quad in quads:
            raise ValueError(f"duplicate claim key {cid}")
        quads.add(quad)
        seen_obs: set[str] = set()
        for obs in obs_list:
            if not isinstance(obs, dict):
                raise ValueError(f"invalid observation in claim {cid}")
            oid = obs.get("id")
            kind = obs.get("kind")
            if not isinstance(oid, str) or not oid.strip() or not isinstance(kind, str) or not kind.strip():
                raise ValueError(f"invalid observation id or kind in claim {cid}")
            if oid in seen_obs:
                raise ValueError(f"duplicate observation id {oid} in claim {cid}")
            seen_obs.add(oid)
            prod = obs.get("producer")
            if prod is not None and (not isinstance(prod, str) or prod not in producers):
                raise ValueError(f"unknown producer {prod!r} in observation {oid}")
        by_id[cid] = dict(item, title=title, target=target, prerequisites=list(prereqs))

    dependents: dict[str, list[str]] = {cid: [] for cid in by_id}
    indegree: dict[str, int] = {cid: 0 for cid in by_id}
    for cid, cdata in by_id.items():
        seen_p: set[str] = set()
        for prereq in cdata["prerequisites"]:
            if prereq not in by_id:
                raise ValueError(f"unknown prerequisite claim {prereq} referenced by {cid}")
            if prereq not in seen_p:
                seen_p.add(prereq)
                dependents[prereq].append(cid)
                indegree[cid] += 1

    heap: list[tuple[str, str, str, str]] = [
        (by_id[cid]["requirement"], by_id[cid]["case"], cid, cid)
        for cid, deg in indegree.items()
        if deg == 0
    ]
    heapq.heapify(heap)
    order: list[str] = []
    while heap:
        _, _, _, current = heapq.heappop(heap)
        order.append(current)
        for nxt in dependents[current]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                heapq.heappush(heap, (by_id[nxt]["requirement"], by_id[nxt]["case"], nxt, nxt))
    if len(order) != len(by_id):
        cycling = sorted(cid for cid, deg in indegree.items() if deg > 0)
        raise ValueError(f"claim prerequisite cycle involving {', '.join(cycling)}")
    return {
        "version": 1,
        "producers": producers,
        "claims": [by_id[cid] for cid in order],
        "by_id": by_id,
        "order": order,
    }


def load_observations(
    root: t.Path, ledger_path: t.Path | None = None
) -> tuple[list[t.Record], t.Strings, bool]:
    _, area = project.config(root)
    prov_path = project.local(area, "metadata/provenance/claims.json")
    obs_list: list[t.Record] = []
    if prov_path.exists():
        raw = records.load(prov_path)
        if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("observations"), list):
            raise ValueError("invalid claims provenance store")
        for item in raw["observations"]:
            if not isinstance(item, dict):
                raise ValueError("invalid observation record in claims provenance")
            obs_list.append(item)
    if ledger_path is None:
        configured = os.environ.get("SPECMAKE_TRUSTED_LEDGER")
        if not configured:
            return obs_list, {}, False
        ledger_path = Path(configured)
        if not ledger_path.is_absolute():
            raise ValueError("SPECMAKE_TRUSTED_LEDGER must be an absolute path")
    effective_ledger = ledger_path
    if not effective_ledger.exists():
        return obs_list, {}, False
    raw_ledger = records.load(effective_ledger)
    if not isinstance(raw_ledger, dict) or any(
        not isinstance(k, str) or not isinstance(v, str) for k, v in raw_ledger.items()
    ):
        raise ValueError("invalid trusted producer ledger")
    return obs_list, dict(raw_ledger), True


def observation_core_digest(record: t.Record) -> str:
    excluded = {"authenticated", "trusted", "verified", "ledger_witness"}
    core = {k: v for k, v in record.items() if k not in excluded}
    return outputs.sha(canonical(core).encode("utf-8"))


def authenticate_producer(
    record: t.Record,
    producers: t.Records,
    root: t.Path,
    ledger: t.Strings,
    ledger_available: bool,
) -> tuple[str, str]:
    producer_id = record.get("producer")
    run_id = record.get("run_id")
    if not isinstance(producer_id, str) or producer_id not in producers:
        return "unauthenticated", f"unknown producer {producer_id!r}"
    if not isinstance(run_id, str) or not run_id.strip():
        return "unauthenticated", "missing observation run_id"
    pspec = producers[producer_id]
    eval_rel = pspec.get("evaluator")
    if isinstance(eval_rel, str) and eval_rel:
        eval_file = project.local(root, eval_rel)
        if not eval_file.is_file():
            return "unauthenticated", f"missing declared producer evaluator {eval_rel}"
        expected_eval = outputs.sha(eval_file.read_bytes())
        if record.get("evaluator_sha256") != expected_eval:
            return "stale", f"producer evaluator digest mismatch for {eval_rel}"
    if not ledger_available:
        return (
            "offline_unauthenticated",
            "offline digests checked; independent trusted producer ledger unavailable offline",
        )
    ledger_key = f"{producer_id}:{run_id}"
    expected_digest = observation_core_digest(record)
    if ledger.get(ledger_key) != expected_digest:
        return (
            "unauthenticated",
            f"unverified imported assertion: {ledger_key} lacks matching trusted producer ledger witness",
        )
    return "authenticated", f"ledger:{ledger_key}"


def static_test_inventory(root: t.Path, paths: t.Sequence[str]) -> dict[str, list[str]]:
    discovered: dict[str, list[str]] = {}
    files: list[Path] = []
    for rel in paths:
        target = project.local(root, rel)
        if target.is_dir():
            files.extend(sorted(p for p in target.rglob("test*.py") if p.is_file()))
        elif target.is_file() and target.suffix == ".py":
            files.append(target)
    seen_files: set[str] = set()
    for file_path in sorted(files):
        rel_posix = file_path.relative_to(root).as_posix()
        if rel_posix in seen_files:
            continue
        seen_files.add(rel_posix)
        tree = ast.parse(file_path.read_bytes().decode("utf-8"), filename=rel_posix)
        stem = file_path.stem
        ids: list[str] = []
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for member in node.body:
                    if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name.startswith("test"):
                        ids.append(f"{stem}.{node.name}.{member.name}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                ids.append(f"{stem}.{node.name}")
        discovered[rel_posix] = sorted(ids)
    return discovered


def _empty_run_summary() -> t.Record:
    return {
        "selected": 0,
        "started": 0,
        "completed": 0,
        "passed": 0,
        "failed": 0,
        "errors": 0,
        "skipped": 0,
        "subtest_failures": 0,
        "failing_tests": [],
        "failing_subtests": [],
    }


def verify_run_completion(
    run: t.Record, expected_inventory: t.Sequence[str]
) -> tuple[bool, list[str], t.Record]:
    problems: list[str] = []
    if not isinstance(run, dict):
        return False, ["missing execution run object"], _empty_run_summary()
    selected = run.get("selected_ids")
    started = run.get("started_ids")
    completed = run.get("completed")
    fixture_errors = run.get("fixture_errors")
    totals = run.get("totals")
    if (
        not isinstance(selected, list)
        or not isinstance(started, list)
        or not isinstance(completed, dict)
        or not isinstance(fixture_errors, list)
        or not isinstance(totals, dict)
    ):
        return False, ["incomplete execution accounting fields"], _empty_run_summary()
    if fixture_errors:
        problems.append(f"fixture failures recorded ({len(fixture_errors)})")
    if not selected or not started or not completed:
        problems.append("empty selected, started or completed test execution")
    expected_set = set(expected_inventory)
    omitted = sorted(expected_set - (set(selected) & set(completed.keys())))
    if omitted:
        problems.append(f"omitted expected tests from inventory or completion: {', '.join(omitted)}")
    unstarted = sorted(set(selected) - set(started))
    if unstarted:
        problems.append(f"selected tests never started: {', '.join(unstarted)}")
    uncompleted = sorted(set(selected) - set(completed.keys()))
    if uncompleted:
        problems.append(f"selected tests lacked completion records: {', '.join(uncompleted)}")

    failing_tests: list[str] = []
    failing_subtests: list[str] = []
    raw_passed = 0
    raw_failed = 0
    raw_errors = 0
    raw_skipped = 0
    for tid, entry in sorted(completed.items()):
        if not isinstance(entry, dict) or entry.get("completed") is not True:
            problems.append(f"{tid}: missing explicit completion marker")
            continue
        status = entry.get("status")
        if status not in ("passed", "failed", "error", "skipped"):
            problems.append(f"{tid}: missing or invalid completion status")
            continue
        if status == "passed":
            raw_passed += 1
        elif status == "failed":
            raw_failed += 1
        elif status == "error":
            raw_errors += 1
        elif status == "skipped":
            raw_skipped += 1
        subtests = entry.get("subtests", [])
        test_sub_failed = False
        if not isinstance(subtests, list):
            problems.append(f"{tid}: invalid subtests list")
        else:
            for st in subtests:
                if not isinstance(st, dict) or st.get("status") not in ("passed", "failed", "error", "skipped"):
                    problems.append(f"{tid}: invalid subtest status")
                elif st.get("status") in ("failed", "error"):
                    failing_subtests.append(str(st.get("id", tid)))
                    test_sub_failed = True
        if status in ("failed", "error") or test_sub_failed:
            failing_tests.append(tid)

    if (
        totals.get("selected") != len(selected)
        or totals.get("started") != len(started)
        or totals.get("completed") != len(completed)
        or totals.get("passed") != raw_passed
        or totals.get("failed") != raw_failed
        or totals.get("errors") not in (raw_errors, raw_errors + len(fixture_errors))
        or totals.get("skipped", raw_skipped) != raw_skipped
        or totals.get("subtest_failures", 0) != len(failing_subtests)
    ):
        problems.append("runner totals disagree with individual completion records")

    clean_all_passed = (
        not problems
        and not failing_tests
        and not failing_subtests
        and bool(expected_set)
        and raw_passed > 0
        and all(completed.get(t, {}).get("status") in ("passed", "skipped") for t in expected_set)
    )
    summary: t.Record = {
        "selected": len(selected),
        "started": len(started),
        "completed": len(completed),
        "passed": raw_passed,
        "failed": raw_failed,
        "errors": raw_errors + len(fixture_errors),
        "skipped": raw_skipped,
        "subtest_failures": len(failing_subtests),
        "failing_tests": sorted(set(failing_tests)),
        "failing_subtests": failing_subtests,
    }
    return clean_all_passed, problems, summary


def _verify_concrete_operation(subj_text: str, op_info: t.Record, expected_operator: str, mutant_sha: str) -> bool:
    if op_info.get("operator") != expected_operator:
        return False
    before = op_info.get("before")
    after = op_info.get("after")
    if not isinstance(before, str) or not before or not isinstance(after, str) or before == after:
        return False
    site = op_info.get("site", 0)
    if type(site) is not int or site < 0:
        return False
    matches = list(re.finditer(re.escape(before), subj_text))
    if site >= len(matches):
        return False
    m = matches[site]
    reconstructed = subj_text[: m.start()] + after + subj_text[m.end() :]
    return outputs.sha(reconstructed.encode("utf-8")) == mutant_sha


def verify_mutation_observation(
    spec: t.Record,
    records_for_obs: list[t.Record],
    root: t.Path,
    producers: t.Records,
    ledger: t.Strings,
    ledger_available: bool,
    expected_target: str = "python",
) -> t.Record:
    oid = str(spec["id"])
    if not records_for_obs:
        return {
            "id": oid,
            "status": "pending",
            "reason": f"missing {oid}: original and mutant runs, independent full replay",
            "references": [],
            "counts": {},
            "witnesses": [],
            "scope": "unobserved",
            "confirmation": "pending",
            "offline_verified": False,
        }

    test_paths = list(spec.get("test_paths", []))
    suite_dir = spec.get("suite_dir")
    require_full = bool(spec.get("require_full_replay", True))
    inv_by_file = static_test_inventory(root, test_paths)
    expected_test_ids = sorted(tid for ids in inv_by_file.values() for tid in ids)
    full_suite_ids = list(expected_test_ids)
    if require_full and isinstance(suite_dir, str) and suite_dir:
        suite_inv = static_test_inventory(root, [suite_dir])
        full_suite_ids = sorted(tid for ids in suite_inv.values() for tid in ids)

    declared_obls = spec.get("obligations", [])
    if not declared_obls and spec.get("subject") and spec.get("family") and spec.get("operator"):
        declared_obls = [
            {
                "id": "OBL-DEFAULT",
                "subject": spec["subject"],
                "family": spec["family"],
                "operator": spec["operator"],
            }
        ]

    evaluated: list[t.Record] = []
    for rec in records_for_obs:
        run_id = str(rec.get("run_id", oid))
        ref = f"observation:{oid}:{run_id}"
        if rec.get("target") != expected_target:
            evaluated.append({"status": "stale", "reason": f"wrong target {rec.get('target')!r}", "ref": ref, "counts": {}})
            continue
        required_digests = ["source_sha256", "test_digests"]
        if spec.get("case_path"):
            required_digests.append("case_sha256")
        if spec.get("evaluator_path"):
            required_digests.append("evaluator_sha256")
        if "config" in spec:
            required_digests.append("config_sha256")
        missing_digests = [field for field in required_digests if field not in rec or not rec.get(field)]
        if missing_digests:
            evaluated.append(
                {
                    "status": "unverifiable",
                    "reason": f"missing required digest fields: {', '.join(missing_digests)}",
                    "ref": ref,
                    "counts": {},
                }
            )
            continue

        subj_rel = str(spec["subject"])
        subj_file = project.local(root, subj_rel)
        if not subj_file.is_file():
            evaluated.append({"status": "stale", "reason": f"missing subject source: {subj_rel}", "ref": ref, "counts": {}})
            continue
        subj_bytes = subj_file.read_bytes()
        if outputs.sha(subj_bytes) != rec.get("source_sha256"):
            evaluated.append({"status": "stale", "reason": f"changed subject source: {subj_rel}", "ref": ref, "counts": {}})
            continue
        subj_text = subj_bytes.decode("utf-8")

        if spec.get("case_path"):
            cfile = project.local(root, str(spec["case_path"]))
            if not cfile.is_file() or outputs.sha(cfile.read_bytes()) != rec.get("case_sha256"):
                evaluated.append(
                    {"status": "stale", "reason": f"changed case expectation: {spec['case_path']}", "ref": ref, "counts": {}}
                )
                continue
        if spec.get("evaluator_path"):
            efile = project.local(root, str(spec["evaluator_path"]))
            if not efile.is_file() or outputs.sha(efile.read_bytes()) != rec.get("evaluator_sha256"):
                evaluated.append(
                    {"status": "stale", "reason": f"changed evaluator: {spec['evaluator_path']}", "ref": ref, "counts": {}}
                )
                continue
        if "config" in spec:
            cfg_sha = outputs.sha(canonical(spec["config"]).encode("utf-8"))
            if rec.get("config_sha256") != cfg_sha:
                evaluated.append({"status": "stale", "reason": "changed claim configuration digest", "ref": ref, "counts": {}})
                continue

        rec_test_digests = rec.get("test_digests")
        if not isinstance(rec_test_digests, dict):
            evaluated.append({"status": "unverifiable", "reason": "invalid test_digests map", "ref": ref, "counts": {}})
            continue
        stale_test: str | None = None
        for tp in test_paths:
            tfile = project.local(root, tp)
            if not tfile.is_file() or rec_test_digests.get(tp) != outputs.sha(tfile.read_bytes()):
                stale_test = tp
                break
        if stale_test is not None:
            evaluated.append({"status": "stale", "reason": f"changed test contents: {stale_test}", "ref": ref, "counts": {}})
            continue

        if require_full and set(full_suite_ids) - set(expected_test_ids):
            omitted_suite = sorted(set(full_suite_ids) - set(expected_test_ids))
            evaluated.append(
                {
                    "status": "unverifiable",
                    "reason": f"restrictive discovery omitted full-suite tests: {', '.join(omitted_suite)}",
                    "ref": ref,
                    "counts": {},
                }
            )
            continue

        raw_mutants = rec.get("mutants")
        if not isinstance(raw_mutants, list):
            evaluated.append({"status": "unverifiable", "reason": "missing mutants execution list", "ref": ref, "counts": {}})
            continue

        by_triple: dict[tuple[str, str, str], list[t.Record]] = {}
        for m in raw_mutants:
            if isinstance(m, dict):
                triple = (str(m.get("subject", "")), str(m.get("family", "")), str(m.get("operator", "")))
                by_triple.setdefault(triple, []).append(m)

        generated = 0
        ungenerated = 0
        invalid_mutants = 0
        executed = 0
        unexecuted = 0
        killed = 0
        confirmed_survivors = 0
        pending_confirmations = 0
        problems: list[str] = []
        signature_outcomes: list[tuple[str, str, tuple[str, ...]]] = []
        all_verified_witnesses: list[str] = []
        latest_exec_counts: t.Record = {}
        observed_scope = "focused"

        seen_obligations: set[str] = set()
        for idx, obl in enumerate(declared_obls):
            triple = (str(obl["subject"]), str(obl["family"]), str(obl["operator"]))
            obl_id = str(obl.get("id", f"OBL-{idx}"))
            candidates = by_triple.get(triple, [])
            matches = [c for c in candidates if c.get("obligation_id") == obl_id]
            chosen = matches[0] if len(matches) == 1 and obl_id not in seen_obligations else None
            seen_obligations.add(obl_id)
            if chosen is None or chosen.get("generation_status", "generated") == "ungenerated":
                ungenerated += 1
                problems.append(f"ungenerated obligation {obl_id} ({triple[0]}:{triple[1]}:{triple[2]})")
                continue
            gen_state = chosen.get("generation_status", "generated")
            if gen_state == "invalid":
                invalid_mutants += 1
                problems.append(f"invalid mutant for {obl_id}")
                continue
            generated += 1
            m_sha = chosen.get("mutant_sha256")
            op_info = chosen.get("operation")
            obl_subj_bytes = project.local(root, triple[0]).read_bytes() if project.local(root, triple[0]).is_file() else subj_bytes
            obl_subj_text = obl_subj_bytes.decode("utf-8")
            if (
                not isinstance(m_sha, str)
                or not m_sha
                or m_sha == outputs.sha(obl_subj_bytes)
                or not isinstance(op_info, dict)
                or op_info.get("site", 0) != obl.get("site", 0)
                or not _verify_concrete_operation(obl_subj_text, op_info, triple[2], m_sha)
            ):
                problems.append(f"invalid concrete mutation operation or digest for {obl_id}")
                continue
            attempts = chosen.get("attempts")
            if not isinstance(attempts, list) or not attempts:
                unexecuted += 1
                problems.append(f"generated mutant {obl_id} has no execution attempts")
                continue
            executed += 1
            attempt_ok = True
            final_witnesses: list[str] = []
            final_confirmed_survival = False
            final_pending_conf = False
            for a_idx, att in enumerate(attempts):
                if not isinstance(att, dict):
                    attempt_ok = False
                    problems.append(f"{obl_id}: malformed attempt {a_idx + 1}")
                    break
                att_paths = att.get("test_paths", test_paths)
                if not isinstance(att_paths, list) or not att_paths:
                    att_paths = test_paths
                att_inv = static_test_inventory(root, [str(p) for p in att_paths])
                att_expected = sorted(tid for ids in att_inv.values() for tid in ids)
                if a_idx == len(attempts) - 1 and require_full:
                    att_expected = list(full_suite_ids)
                claimed_disc = att.get("discovered_ids")
                if not isinstance(claimed_disc, list) or set(att_expected) - set(claimed_disc):
                    omitted_disc = sorted(set(att_expected) - set(claimed_disc or []))
                    attempt_ok = False
                    problems.append(f"{obl_id} attempt {a_idx + 1}: omitted tests from inventory ({', '.join(omitted_disc)})")
                    break
                base_ok, base_probs, base_summary = verify_run_completion(att.get("baseline_run", {}), att_expected)
                if not base_ok:
                    attempt_ok = False
                    problems.append(f"{obl_id} attempt {a_idx + 1} baseline invalid: {'; '.join(base_probs)}")
                    break
                mut_run = att.get("mutant_run", {})
                _, mut_probs, mut_summary = verify_run_completion(mut_run, att_expected)
                if mut_probs:
                    attempt_ok = False
                    problems.append(f"{obl_id} attempt {a_idx + 1} mutant run incomplete: {'; '.join(mut_probs)}")
                    break
                latest_exec_counts = {
                    "discovered": len(att_expected),
                    "selected": base_summary["selected"],
                    "started": base_summary["started"],
                    "completed": base_summary["completed"],
                    "skipped": base_summary["skipped"],
                    "passed": base_summary["passed"],
                    "subtest_failures": mut_summary["subtest_failures"],
                }
                observed_scope = str(att.get("scope", "full" if set(att_expected) >= set(full_suite_ids) else "focused"))
                base_comp = att["baseline_run"]["completed"]
                verified_w = sorted(
                    tid
                    for tid in mut_summary["failing_tests"]
                    if tid in att_expected and base_comp.get(tid, {}).get("status") == "passed"
                )
                if a_idx == len(attempts) - 1:
                    claimed_w = chosen.get("witnesses", [])
                    if isinstance(claimed_w, list) and claimed_w:
                        cleaned_claimed = [sanitize_public_id(str(w)) for w in claimed_w]
                        if any(cw not in verified_w for cw in cleaned_claimed):
                            attempt_ok = False
                            problems.append(f"{obl_id}: claimed witness did not fail on mutant after passing baseline")
                            break
                    if verified_w:
                        final_witnesses = verified_w
                    else:
                        if att.get("confirmation_unavailable") or chosen.get("status") == "confirmation_pending":
                            final_pending_conf = True
                        elif not require_full or set(att_expected) >= set(full_suite_ids):
                            final_confirmed_survival = True
                        else:
                            final_pending_conf = True

            if not attempt_ok:
                continue
            if final_witnesses:
                killed += 1
                for fw in final_witnesses:
                    if fw not in all_verified_witnesses:
                        all_verified_witnesses.append(fw)
                signature_outcomes.append((obl_id, "killed", tuple(final_witnesses)))
            elif final_pending_conf:
                pending_confirmations += 1
                problems.append(f"{obl_id}: confirmation replay pending")
                signature_outcomes.append((obl_id, "confirmation_pending", ()))
            elif final_confirmed_survival:
                confirmed_survivors += 1
                problems.append(f"{obl_id}: mutant survived full confirmation replay")
                signature_outcomes.append((obl_id, "confirmed_survived", ()))

        counts: t.Record = {
            "obligations": len(declared_obls),
            "generated": generated,
            "ungenerated": ungenerated,
            "invalid": invalid_mutants,
            "executed": executed,
            "unexecuted": unexecuted,
            "killed": killed,
            "confirmed_survivors": confirmed_survivors,
            "pending_confirmations": pending_confirmations,
            **latest_exec_counts,
        }
        confirmation_state = (
            "confirmation_pending"
            if pending_confirmations > 0 or ungenerated > 0 or unexecuted > 0
            else "confirmed"
        )
        auth_state, auth_note = authenticate_producer(rec, producers, root, ledger, ledger_available)
        if problems:
            evaluated.append(
                {
                    "status": "unverifiable",
                    "reason": "; ".join(problems),
                    "ref": ref,
                    "raw_ref": ref,
                    "counts": counts,
                    "witnesses": sorted(all_verified_witnesses),
                    "scope": observed_scope,
                    "confirmation": confirmation_state,
                    "signature": tuple(signature_outcomes),
                    "auth": auth_state,
                    "offline_verified": False,
                }
            )
            continue
        if auth_state == "stale":
            evaluated.append({"status": "stale", "reason": auth_note, "ref": ref, "counts": counts})
            continue
        if auth_state != "authenticated":
            evaluated.append(
                {
                    "status": "unverifiable",
                    "reason": auth_note,
                    "ref": ref,
                    "raw_ref": ref,
                    "counts": counts,
                    "witnesses": sorted(all_verified_witnesses),
                    "scope": observed_scope,
                    "confirmation": confirmation_state,
                    "signature": tuple(signature_outcomes),
                    "auth": auth_state,
                    "offline_verified": True,
                }
            )
            continue
        evaluated.append(
            {
                "status": "supported",
                "reason": "verified original and mutant runs with authenticated producer witness",
                "ref": f"{ref} ({auth_note})",
                "raw_ref": ref,
                "counts": counts,
                "witnesses": sorted(all_verified_witnesses),
                "scope": observed_scope,
                "confirmation": confirmation_state,
                "signature": tuple(signature_outcomes),
                "auth": auth_state,
                "offline_verified": True,
            }
        )

    comparable = [e for e in evaluated if "signature" in e and e.get("auth") == "authenticated"]
    distinct_sigs = {e["signature"] for e in comparable if e["signature"]}
    if len(distinct_sigs) > 1:
        refs = [str(e.get("raw_ref") or e["ref"]) for e in comparable]
        return {
            "id": oid,
            "status": "disputed",
            "reason": f"contradictory observations for {oid}: {', '.join(refs)}",
            "references": refs,
            "counts": comparable[0]["counts"],
            "witnesses": comparable[0].get("witnesses", []),
            "scope": comparable[0].get("scope", "full"),
            "confirmation": "disputed",
            "offline_verified": True,
        }

    supported = [e for e in evaluated if e["status"] == "supported"]
    if supported:
        best = supported[-1]
        return {
            "id": oid,
            "status": "supported",
            "reason": best["reason"],
            "references": [best["ref"]],
            "counts": best["counts"],
            "witnesses": best.get("witnesses", []),
            "scope": best.get("scope", "full"),
            "confirmation": best.get("confirmation", "confirmed"),
            "offline_verified": True,
        }
    latest = evaluated[-1]
    return {
        "id": oid,
        "status": latest["status"],
        "reason": latest["reason"],
        "references": [latest["ref"]],
        "counts": latest.get("counts", {}),
        "witnesses": latest.get("witnesses", []),
        "scope": latest.get("scope", "unobserved"),
        "confirmation": latest.get("confirmation", "pending"),
        "offline_verified": bool(latest.get("offline_verified", False)),
    }


def verify_aux_observation(
    spec: t.Record,
    records_for_obs: list[t.Record],
    root: t.Path,
    producers: t.Records,
    ledger: t.Strings,
    ledger_available: bool,
    expected_target: str = "python",
) -> t.Record:
    oid = str(spec["id"])
    kind = str(spec["kind"])
    if not records_for_obs:
        return {
            "id": oid,
            "status": "pending",
            "reason": f"missing {kind} observation {oid}",
            "references": [],
            "counts": {},
            "offline_verified": False,
        }
    evaluated: list[t.Record] = []
    for rec in records_for_obs:
        run_id = str(rec.get("run_id", oid))
        ref = f"observation:{oid}:{run_id}"
        if rec.get("target") != expected_target:
            evaluated.append({"status": "stale", "reason": f"wrong target {rec.get('target')!r}", "ref": ref})
            continue
        if (rec.get("kind") != kind or rec.get("observation_id") != oid
                or rec.get("producer") != spec.get("producer") or type(rec.get("exit_code")) is not int):
            evaluated.append({"status": "unverifiable", "reason": "missing exit or wrong observation identity", "ref": ref})
            continue
        if spec.get("case_path"):
            case = project.local(root, str(spec["case_path"]))
            if not case.is_file() or outputs.sha(case.read_bytes()) != rec.get("case_sha256"):
                evaluated.append({"status": "stale", "reason": "missing or changed case", "ref": ref})
                continue
        if spec.get("test_paths"):
            digests = rec.get("test_digests")
            if not isinstance(digests, dict) or any(
                not project.local(root, path).is_file()
                or outputs.sha(project.local(root, path).read_bytes()) != digests.get(path)
                for path in spec["test_paths"]
            ):
                evaluated.append({"status": "stale", "reason": "missing or changed test", "ref": ref})
                continue
        if spec.get("subject"):
            sfile = project.local(root, str(spec["subject"]))
            if not sfile.is_file() or outputs.sha(sfile.read_bytes()) != rec.get("source_sha256"):
                evaluated.append({"status": "stale", "reason": f"changed subject {spec['subject']}", "ref": ref})
                continue
        if spec.get("evaluator_path"):
            efile = project.local(root, str(spec["evaluator_path"]))
            if not efile.is_file() or outputs.sha(efile.read_bytes()) != rec.get("evaluator_sha256"):
                evaluated.append({"status": "stale", "reason": f"changed evaluator {spec['evaluator_path']}", "ref": ref})
                continue
        if "config" in spec:
            if rec.get("config_sha256") != outputs.sha(canonical(spec["config"]).encode("utf-8")):
                evaluated.append({"status": "stale", "reason": "changed configuration digest", "ref": ref})
                continue

        auth_state, auth_note = authenticate_producer(rec, producers, root, ledger, ledger_available)
        if auth_state == "stale":
            evaluated.append({"status": "stale", "reason": auth_note, "ref": ref})
            continue

        sig = canonical(
            {
                "counts": rec.get("counts", {}),
                "exit_code": rec.get("exit_code", 0),
                "baseline_digests": rec.get("baseline_digests"),
            }
        )
        fail_reason: str | None = None
        if rec.get("exit_code", 0) != 0:
            fail_reason = f"{oid} exited with non-zero status {rec.get('exit_code')}"
        elif "expected_baseline" in spec and rec.get("baseline_digests") != spec["expected_baseline"]:
            fail_reason = f"{oid} baseline digests differ from pinned baseline"
        elif (
            "expected_baseline" in spec
            and spec.get("require_equal_candidate", False)
            and rec.get("candidate_digests") != spec["expected_baseline"]
        ):
            fail_reason = "candidate digests differ"
        elif "expected_counts" in spec:
            obs_counts = rec.get("counts")
            if not isinstance(obs_counts, dict) or any(
                obs_counts.get(k) != v for k, v in spec["expected_counts"].items()
            ):
                fail_reason = f"{oid} missing or mismatched expected counts"

        if fail_reason is not None:
            evaluated.append(
                {
                    "status": "unverifiable",
                    "reason": fail_reason,
                    "ref": ref,
                    "raw_ref": ref,
                    "signature": ("failed", sig),
                    "auth": auth_state,
                    "counts": rec.get("counts", {}) if isinstance(rec.get("counts"), dict) else {},
                }
            )
            continue
        if auth_state != "authenticated":
            evaluated.append({"status": "unverifiable", "reason": auth_note, "ref": ref, "offline_verified": True})
            continue
        evaluated.append(
            {
                "status": "supported",
                "reason": f"verified {kind} observation",
                "ref": f"{ref} ({auth_note})",
                "raw_ref": ref,
                "signature": ("passed", sig),
                "auth": auth_state,
                "counts": rec.get("counts", {}) if isinstance(rec.get("counts"), dict) else {},
                "offline_verified": True,
            }
        )

    auth_records = [e for e in evaluated if "signature" in e and e.get("auth") == "authenticated"]
    if len({e["signature"] for e in auth_records}) > 1:
        refs = [str(e.get("raw_ref") or e["ref"]) for e in auth_records]
        return {
            "id": oid,
            "status": "disputed",
            "reason": f"contradictory observations for {oid}: {', '.join(refs)}",
            "references": refs,
            "counts": {},
            "offline_verified": True,
        }
    supported = [e for e in evaluated if e["status"] == "supported"]
    if supported:
        best = supported[-1]
        return {
            "id": oid,
            "status": "supported",
            "reason": best["reason"],
            "references": [best["ref"]],
            "counts": best.get("counts", {}),
            "offline_verified": True,
        }
    latest = evaluated[-1]
    return {
        "id": oid,
        "status": latest["status"],
        "reason": latest["reason"],
        "references": [latest["ref"]],
        "counts": latest.get("counts", {}),
        "offline_verified": bool(latest.get("offline_verified", False)),
    }


def sanitize_public_id(identifier: str, allowed_parents: set[str] | None = None) -> str:
    base = re.split(r"[\(\[]", identifier.strip(), maxsplit=1)[0].strip()
    if not base or not SAFE_PUBLIC_ID.fullmatch(base):
        return "redacted"
    if allowed_parents is not None and base not in allowed_parents:
        return "redacted"
    return base


def render_public_view(observation_or_report: t.Record, fmt: str = "json") -> str:
    if fmt not in ("json", "text", "html"):
        raise ValueError(f"unsupported public output format {fmt}")
    allowed_count_keys = (
        "obligations",
        "generated",
        "ungenerated",
        "invalid",
        "executed",
        "unexecuted",
        "killed",
        "confirmed_survivors",
        "pending_confirmations",
        "discovered",
        "selected",
        "started",
        "completed",
        "skipped",
        "passed",
        "subtest_failures",
    )
    merged_counts: dict[str, int] = {}
    ex_sum = observation_or_report.get("execution_summary")
    if isinstance(ex_sum, dict):
        for k in allowed_count_keys:
            if isinstance(ex_sum.get(k), int):
                merged_counts[k] = int(ex_sum[k])
    if isinstance(observation_or_report.get("claims"), list):
        for c_item in observation_or_report["claims"]:
            if isinstance(c_item, dict) and isinstance(c_item.get("counts"), dict):
                for k in allowed_count_keys:
                    if isinstance(c_item["counts"].get(k), int):
                        merged_counts[k] = int(c_item["counts"][k])
    top_counts = observation_or_report.get("counts")
    if isinstance(top_counts, dict):
        for k in allowed_count_keys:
            if isinstance(top_counts.get(k), int):
                merged_counts[k] = int(top_counts[k])
    safe_counts = merged_counts
    witnesses: list[str] = []
    for m in observation_or_report.get("mutants", []):
        if isinstance(m, dict):
            for w in m.get("witnesses", []):
                if isinstance(w, str):
                    clean = sanitize_public_id(w)
                    if clean != "redacted" and clean not in witnesses:
                        witnesses.append(clean)
    for c_item in observation_or_report.get("claims", []):
        if isinstance(c_item, dict):
            for w in c_item.get("witnesses", []):
                if isinstance(w, str):
                    clean = sanitize_public_id(w)
                    if clean != "redacted" and clean not in witnesses:
                        witnesses.append(clean)
    for w in observation_or_report.get("witnesses", []):
        if isinstance(w, str):
            clean = sanitize_public_id(w)
            if clean != "redacted" and clean not in witnesses:
                witnesses.append(clean)

    scope_val = observation_or_report.get("scope")
    conf_val = observation_or_report.get("confirmation")
    if (not scope_val or not conf_val) and isinstance(observation_or_report.get("claims"), list):
        for c_item in observation_or_report["claims"]:
            if isinstance(c_item, dict) and c_item.get("scope"):
                scope_val = scope_val or c_item.get("scope")
                conf_val = conf_val or c_item.get("confirmation")
                break

    public_record: t.Record = {
        "version": 1,
        "target": sanitize_public_id(str(observation_or_report.get("target", "python"))),
        "status": sanitize_public_id(str(observation_or_report.get("status", "recorded"))),
        "counts": safe_counts,
        "witnesses": sorted(witnesses),
    }
    if isinstance(scope_val, str) and scope_val:
        public_record["scope"] = sanitize_public_id(scope_val)
    if isinstance(conf_val, str) and conf_val:
        public_record["confirmation"] = sanitize_public_id(conf_val)
    if isinstance(observation_or_report.get("requirement"), str):
        public_record["requirement"] = sanitize_public_id(str(observation_or_report["requirement"]))
    if isinstance(observation_or_report.get("claim_id"), str):
        public_record["claim"] = sanitize_public_id(str(observation_or_report["claim_id"]))
    if isinstance(observation_or_report.get("revision"), str):
        public_record["revision"] = sanitize_public_id(str(observation_or_report["revision"]))

    if fmt == "json":
        return json.dumps(public_record, indent=2, sort_keys=True) + "\n"
    if fmt == "text":
        lines = [
            f"Target: {public_record['target']}",
            f"Status: {public_record['status']}",
            "Counts: " + (", ".join(f"{k}={v}" for k, v in sorted(safe_counts.items())) or "none"),
            "Witnesses: " + (", ".join(public_record["witnesses"]) or "none"),
        ]
        return "\n".join(lines) + "\n"
    count_cells = "".join(f"<li>{escape(k)}: {v}</li>" for k, v in sorted(safe_counts.items()))
    witness_cells = "".join(f"<li><code>{escape(w)}</code></li>" for w in public_record["witnesses"])
    return (
        '<section class="evidence-summary">'
        f"<h3>Evidence summary ({escape(public_record['status'])})</h3>"
        f"<p>Target: {escape(public_record['target'])}</p>"
        f"<ul>{count_cells}</ul>"
        f"<ul>{witness_cells}</ul>"
        "</section>\n"
    )


def _observation_matches(spec: t.Record, record: t.Record, claim: str) -> bool:
    return (
        record.get("claim_id") == claim
        and record.get("kind") == spec["kind"]
        and record.get("observation_id") == spec["id"]
        and bool(spec.get("producer"))
        and record.get("producer") == spec["producer"]
    )


def evaluate_claims(
    root: t.Path,
    rows: t.Rows,
    *,
    ledger_path: t.Path | None = None,
    passed_tests: set[str] | None = None,
) -> t.Record:
    config = load_claims(root, rows)
    if config is None:
        return {"configured": False, "claims": [], "by_requirement": {}}

    if passed_tests is None:
        _, area = project.config(root)
        receipt_path = project.local(area, "metadata/provenance/tests.json")
        test_record = records.load(receipt_path) if receipt_path.exists() else {}
        dev_path = project.local(area, "metadata/development.json")
        dev_cfg = records.load(dev_path) if dev_path.exists() else {}
        receipt_current = test_record.get("inputs") == development.inputs(root, dev_cfg, rows)
        active_passed = (
            set(test_record.get("passed", [])) if receipt_current and test_record.get("result") == "passed" else set()
        )
    else:
        active_passed = passed_tests

    observations, ledger, ledger_available = load_observations(root, ledger_path=ledger_path)
    producers = config["producers"]
    obs_by_id: dict[str, list[t.Record]] = {}
    for obs_rec in observations:
        oid = obs_rec.get("observation_id")
        if isinstance(oid, str):
            obs_by_id.setdefault(oid, []).append(obs_rec)

    claim_results: t.Records = {}
    ordered_list: list[t.Record] = []
    by_req: dict[str, list[t.Record]] = {}

    review_inputs: t.Records = {}
    fingerprints: t.Strings = {}
    for claim in config["claims"]:
        cid = str(claim["id"])
        ctarget = str(claim["target"])
        # Topological order makes each prerequisite digest available once.
        used = {o["producer"]: producers[o["producer"]] for o in claim["observations"] if o.get("producer")}
        fingerprints[cid] = development.review_digest(
            [claim, used, [fingerprints[pre] for pre in claim["prerequisites"]]]
        )
        review_inputs.setdefault(claim["requirement"], {})[cid] = fingerprints[cid]
        unmet_prereqs = [
            p for p in claim["prerequisites"] if claim_results.get(p, {}).get("status") != "supported"
        ]
        missing_premises: list[str] = []
        reasons: list[str] = []
        refs: list[str] = []
        obs_statuses: list[str] = []
        counts_merged: t.Record = {}
        claim_witnesses: list[str] = []
        claim_scope = ""
        claim_confirmation = ""

        for obs_spec in claim["observations"]:
            oid = str(obs_spec["id"])
            kind = str(obs_spec["kind"])
            if kind in ("classifier_check", "unit_test"):
                tname = str(obs_spec.get("test", ""))
                if tname and tname in active_passed:
                    obs_statuses.append("supported")
                    refs.append(f"tests.json:{tname}")
                else:
                    obs_statuses.append("pending")
                    reason = f"mapped unit check {tname or oid} not current/passed"
                    missing_premises.append(f"{oid}: {reason}")
                    reasons.append(reason)
            elif kind == "mutation_execution":
                res = verify_mutation_observation(
                    obs_spec, [r for r in obs_by_id.get(oid, []) if _observation_matches(obs_spec, r, cid)],
                    root, producers, ledger, ledger_available, expected_target=ctarget
                )
                obs_statuses.append(res["status"])
                refs.extend(res["references"])
                if res["counts"]:
                    counts_merged.update(res["counts"])
                for w in res.get("witnesses", []):
                    if w not in claim_witnesses:
                        claim_witnesses.append(w)
                claim_scope = str(res.get("scope", ""))
                claim_confirmation = str(res.get("confirmation", ""))
                if res["status"] != "supported":
                    missing_premises.append(f"{oid}: {res['reason']}")
                    reasons.append(res["reason"])
            else:
                res = verify_aux_observation(
                    obs_spec, [r for r in obs_by_id.get(oid, []) if _observation_matches(obs_spec, r, cid)],
                    root, producers, ledger, ledger_available, expected_target=ctarget
                )
                obs_statuses.append(res["status"])
                refs.extend(res["references"])
                if res["counts"]:
                    counts_merged.update(res["counts"])
                if res["status"] != "supported":
                    missing_premises.append(f"{oid}: {res['reason']}")
                    reasons.append(res["reason"])

        if "disputed" in obs_statuses:
            c_status = "disputed"
        elif unmet_prereqs:
            c_status = "blocked"
            reasons.insert(0, f"waiting on prerequisite claims: {', '.join(unmet_prereqs)}")
        elif "stale" in obs_statuses:
            c_status = "stale"
        elif "unverifiable" in obs_statuses:
            c_status = "unverifiable"
        elif all(s == "supported" for s in obs_statuses):
            c_status = "supported"
        else:
            c_status = "pending"

        raw_next = claim.get("next_action", {})
        if not isinstance(raw_next, dict):
            raw_next = {}
        next_obj: t.Record = {
            "claim": cid,
            "summary": str(raw_next.get("summary") or f"satisfy {claim['title']} ({cid})"),
            "command": raw_next.get("command"),
            "effects": list(raw_next.get("effects", ["read", "execute"])),
        }
        entry: t.Record = {
            "requirement": str(claim["requirement"]),
            "ac": str(claim["case"]),
            "claim": cid,
            "title": str(claim["title"]),
            "target": ctarget,
            "status": c_status,
            "reason": "; ".join(reasons) if reasons else "all required observations verified",
            "missing": missing_premises,
            "unmet_prerequisites": unmet_prereqs,
            "evidence_references": refs,
            "counts": counts_merged,
            "witnesses": claim_witnesses,
            "scope": claim_scope or None,
            "confirmation": claim_confirmation or None,
            "next_action": None if c_status == "supported" else next_obj,
        }
        claim_results[cid] = entry
        ordered_list.append(entry)
        by_req.setdefault(str(claim["requirement"]), []).append(entry)

    return {"configured": True, "claims": ordered_list, "by_requirement": by_req,
            "review_inputs": review_inputs, "definitions": config["by_id"]}


def apply_claim_gate(
    root: t.Path,
    area: t.Path,
    rows: t.Rows,
    requirements: t.Records,
    *,
    ledger_path: t.Path | None = None,
    evaluated: t.Record | None = None,
) -> t.Records:
    if not claims_config_path(area).exists():
        return requirements
    verdicts = (
        evaluated
        if evaluated is not None
        else evaluate_claims(root, rows, ledger_path=ledger_path)
    )
    for req_id, claim_entries in verdicts["by_requirement"].items():
        if req_id not in requirements:
            continue
        r_obj = requirements[req_id]
        gaps = [c["claim"] for c in claim_entries if c["status"] != "supported"]
        r_obj["claims"] = {c["claim"]: c["status"] for c in claim_entries}
        if gaps:
            r_obj["claim_gaps"] = gaps
            r_obj["ready"] = False
            if r_obj["stage"] in ("verified", "released"):
                r_obj["stage"] = "review required"
        else:
            r_obj.pop("claim_gaps", None)
    return requirements


def _workspace_revision(root: t.Path) -> tuple[str, bool]:
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return "uncommitted", True
    rev = proc.stdout.strip()
    status_proc = subprocess.run(
        ["git", "--no-optional-locks", "status", "--porcelain"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return rev, bool(status_proc.stdout.strip())


@contextmanager
def _inspection() -> t.Iterator[None]:
    """Keep nested indexing and graph projections off the workspace filesystem."""
    token = project.inspection.set(True)
    try:
        yield
    finally:
        project.inspection.reset(token)


@_inspection()
def inspect_requirement(
    root: t.Path,
    index: t.Index,
    requirement: str,
    *,
    target: str | None = None,
    ledger_path: t.Path | None = None,
) -> t.Record:
    revision, dirty = _workspace_revision(root)
    effective_target = target or "python"
    groups: t.Records = {}
    rows = index(root, interventions=groups)
    row_ids = {str(r["id"]) for r in rows}
    empty_exec: t.Record = {
        "discovered": 0,
        "selected": 0,
        "started": 0,
        "completed": 0,
        "skipped": 0,
        "passed": 0,
    }
    if requirement not in row_ids or not requirement.startswith("FR-"):
        return {
            "version": 1,
            "revision": revision,
            "dirty": dirty,
            "target": effective_target,
            "requirement": requirement,
            "status": "unknown",
            "mapped_tests": [],
            "execution_summary": empty_exec,
            "acceptance": "unmapped",
            "claims": [],
            "next_action": None,
        }

    _, area = project.config(root)
    receipt_path = project.local(area, "metadata/provenance/tests.json")
    test_record = records.load(receipt_path) if receipt_path.exists() else {}
    dev_path = project.local(area, "metadata/development.json")
    dev_cfg = records.load(dev_path) if dev_path.exists() else {}
    current_receipt = test_record.get("inputs") == development.inputs(root, dev_cfg, rows)
    passed_set = set(test_record.get("passed", [])) if current_receipt and test_record.get("result") == "passed" else set()

    evaluated: t.Record = {"configured": False, "by_requirement": {}}
    assessed = development.assess(root, rows, groups, claim_ledger=ledger_path, claim_results=evaluated)
    req_data = assessed["requirements"].get(requirement, {})

    mapped_tests: list[t.Record] = []
    for tname in req_data.get("tests", []):
        if str(tname).startswith("validator:"):
            vname = str(tname).partition(":")[2]
            t_status = assessed["validators"].get(vname, "missing")
        elif tname in passed_set:
            t_status = "passed"
        elif test_record and not current_receipt:
            t_status = "stale"
        else:
            t_status = "missing"
        mapped_tests.append({"id": tname, "status": t_status})

    exec_summary: t.Record = {
        "discovered": len(mapped_tests),
        "selected": len(mapped_tests),
        "started": sum(1 for t in mapped_tests if current_receipt and t["status"] == "passed"),
        "completed": sum(1 for t in mapped_tests if current_receipt and t["status"] == "passed"),
        "skipped": 0,
        "passed": sum(1 for t in mapped_tests if t["status"] == "passed"),
    }
    req_claims = evaluated["by_requirement"].get(requirement, [])
    if evaluated["configured"] and target is not None:
        selected = {c["claim"] for c in req_claims if c["target"] in (target, "*")}
        if not selected and (req_claims or not any(c["target"] == target for c in evaluated["claims"])):
            raise ValueError(f"unknown target {target} for {requirement}")
        for item in reversed(evaluated["claims"]):
            if item["claim"] in selected:
                selected.update(evaluated["definitions"][item["claim"]]["prerequisites"])
        req_claims = [c for c in evaluated["claims"] if c["claim"] in selected]
    elif req_claims:
        targets = {c["target"] for c in req_claims}
        effective_target = next(iter(targets)) if len(targets) == 1 else "*"
    for c_item in req_claims:
        c_counts = c_item.get("counts", {})
        if isinstance(c_counts, dict) and "selected" in c_counts:
            exec_summary = {
                "discovered": int(c_counts.get("discovered") or c_counts.get("selected") or 0),
                "selected": int(c_counts.get("selected") or 0),
                "started": int(c_counts.get("started") or 0),
                "completed": int(c_counts.get("completed") or 0),
                "skipped": int(c_counts.get("skipped") or 0),
                "passed": int(c_counts.get("passed") or 0),
            }
            break

    raw_review = str(req_data.get("review", "—"))
    acceptance = raw_review if raw_review in ("current", "retained") else ("unmapped" if raw_review == "—" else "pending")

    if not evaluated["configured"] or not req_claims:
        return {
            "version": 1,
            "revision": revision,
            "dirty": dirty,
            "target": effective_target,
            "requirement": requirement,
            "status": "unconfigured",
            "mapped_tests": mapped_tests,
            "execution_summary": exec_summary,
            "acceptance": raw_review if raw_review != "—" else "unmapped",
            "claims": [],
            "next_action": None,
        }

    first_open = next((c for c in req_claims if c["status"] != "supported"), None)
    if any(c["status"] == "disputed" for c in req_claims):
        overall = "disputed"
    elif first_open is not None:
        overall = "pending"
    elif acceptance not in ("current", "retained") or req_data.get("evidence") != "passed":
        overall = "pending"
    else:
        overall = "complete"

    next_action: t.Record | None = None
    if first_open is not None:
        next_action = first_open["next_action"]
    elif overall == "pending":
        if req_data.get("evidence") != "passed":
            next_action = {
                "claim": requirement,
                "summary": f"refresh passing test receipt for {requirement}",
                "command": f"python3 implementations/python/specmake.py test {requirement}",
                "effects": ["read", "execute"],
            }
        else:
            next_action = {
                "claim": requirement,
                "summary": f"inspect and record human contract review for {requirement}",
                "command": f"python3 implementations/python/specmake.py review {requirement}",
                "effects": ["read"],
            }

    return {
        "version": 1,
        "revision": revision,
        "dirty": dirty,
        "target": effective_target,
        "requirement": requirement,
        "status": overall,
        "mapped_tests": mapped_tests,
        "execution_summary": exec_summary,
        "acceptance": acceptance,
        "claims": req_claims,
        "next_action": next_action,
    }


def format_next_text(report: t.Record) -> str:
    req = str(report["requirement"])
    status = str(report["status"])
    if status == "unknown":
        return f"{req}   unknown requirement (revision {report['revision']})\n"
    ex = report.get("execution_summary", {})
    counts_line = (
        f"discovered={ex.get('discovered', 0)}, selected={ex.get('selected', 0)}, "
        f"started={ex.get('started', 0)}, completed={ex.get('completed', 0)}, "
        f"skipped={ex.get('skipped', 0)}, passed={ex.get('passed', 0)}"
    )
    if status == "unconfigured":
        tests_str = ", ".join(f"{t['id']} ({t['status']})" for t in report["mapped_tests"]) or "none"
        return (
            f"{req}   unconfigured (no behavioural claims declared)\n"
            f"Revision                 {report['revision']}\n"
            f"Mapped checks            {tests_str}\n"
            f"Execution summary        {counts_line}\n"
            f"Acceptance               {report['acceptance']}\n"
        )
    lines: list[str] = []
    mapped_summary = (
        "passed"
        if report["mapped_tests"] and all(t["status"] == "passed" for t in report["mapped_tests"])
        else (", ".join(f"{t['id']}={t['status']}" for t in report["mapped_tests"]) or "unmapped")
    )
    for idx, claim in enumerate(report["claims"]):
        lines.append(f"{req} / {claim['ac']}   {claim['title']} ({claim['claim']})")
        if idx == 0:
            lines.append(f"Revision                 {report['revision']}")
            lines.append(f"Mapped classifier test   {mapped_summary}")
            lines.append(f"Execution summary        {counts_line}")
        lines.append(f"Execution claim          {claim['status']}")
        if claim["missing"]:
            lines.append(f"Missing                  {'; '.join(claim['missing'])}")
        if claim["unmet_prerequisites"]:
            lines.append(f"Unmet prerequisites      {', '.join(claim['unmet_prerequisites'])}")
        if claim["evidence_references"]:
            lines.append(f"Evidence                 {', '.join(claim['evidence_references'])}")
    if report["next_action"] is not None:
        nxt = report["next_action"]
        lines.append(f"Next                     {nxt['summary']}")
        if nxt.get("command"):
            eff = ", ".join(nxt.get("effects", []))
            lines.append(f"Command                  {nxt['command']} (effects: {eff})")
    else:
        lines.append("Next                     none (all configured claims and review complete)")
    lines.append(f"Acceptance               {report['acceptance']}")
    return "\n".join(lines) + "\n"


def normalize_review_reason(
    reason: str, known_cases: t.Iterable[str], known_checks: t.Iterable[str]
) -> tuple[str, str]:
    text = reason
    for check_name in sorted({c for c in known_checks if c}, key=len, reverse=True):
        text = text.replace(check_name, " <CHECK> ")
    text = VALIDATOR_PATTERN.sub(" <CHECK> ", text)
    text = TEST_FQ_PATTERN.sub(" <CHECK> ", text)
    for ac_id in sorted({a for a in known_cases if a}, key=len, reverse=True):
        text = re.sub(r"\b" + re.escape(ac_id) + r"\b", " <AC> ", text)
    text = AC_PATTERN.sub(" <AC> ", text)
    tokens: list[str] = []
    for raw_tok in text.split():
        cleaned = raw_tok.strip(".,:;()[]`\"'")
        if cleaned in ("<AC>", "<CHECK>"):
            tokens.append(cleaned)
        else:
            tokens.append(raw_tok.lower())
    normalized = " ".join(tokens)
    last_idx = -1
    for i, tok in enumerate(tokens):
        if tok in ("<AC>", "<CHECK>"):
            last_idx = i
    suffix_tokens = tokens[last_idx + 1 :] if last_idx != -1 else []
    while suffix_tokens and not suffix_tokens[0].strip(".,:;()[]`\"'"):
        suffix_tokens = suffix_tokens[1:]
    if suffix_tokens:
        first_clean = suffix_tokens[0].lstrip(".,:;)")
        if first_clean:
            suffix_tokens[0] = first_clean
        else:
            suffix_tokens = suffix_tokens[1:]
    suffix = " ".join(suffix_tokens) if len(suffix_tokens) >= 5 else ""
    return normalized, suffix


@_inspection()
def inspect_renewals(
    root: t.Path,
    index: t.Index,
    *,
    baseline: str | None = None,
    prior_reviews: t.Records | None = None,
    ledger_path: t.Path | None = None,
) -> t.Record:
    revision, dirty = _workspace_revision(root)
    _, area = project.config(root)
    groups: t.Records = {}
    rows = index(root, interventions=groups)
    evaluated_claims: t.Record = {"by_requirement": {}}
    assessed = development.assess(root, rows, groups, claim_ledger=ledger_path, claim_results=evaluated_claims)
    current_reviews = development.review_store(area)[2]

    baseline_status = "ok"
    loaded_prior: t.Records = {}
    baseline_files: t.Strings = {}
    current_dev_path = project.local(area, "metadata/development.json")
    current_dev_cfg = records.load(current_dev_path) if current_dev_path.exists() else {}
    current_files = development.evidence_files(root, current_dev_cfg)
    if prior_reviews is not None:
        loaded_prior = prior_reviews
    elif baseline is not None:
        with revisions.tree(root, baseline) as (snap, _):
            rel_area = area.relative_to(root)
            rel_rev = (rel_area / "metadata/provenance/reviews.json").as_posix()
            snap_file = project.local(snap, rel_rev)
            if snap_file.is_file():
                loaded_prior = records.load(snap_file)
            else:
                baseline_status = "missing_prior_snapshot"
            snap_dev = project.local(snap, (rel_area / "metadata/development.json").as_posix())
            snap_cfg = records.load(snap_dev) if snap_dev.is_file() else {}
            baseline_files = development.evidence_files(snap, snap_cfg)
    else:
        baseline_status = "missing_prior_snapshot"

    all_cases: set[str] = {str(r["id"]) for r in rows if str(r["id"]).startswith("AC-")}
    all_checks: set[str] = set()
    for rdata in assessed["requirements"].values():
        all_cases.update(rdata.get("cases", []))
        all_checks.update(rdata.get("tests", []))

    renewals: t.Records = {}
    by_template: dict[str, list[str]] = {}
    by_suffix: dict[str, list[str]] = {}

    for req_id in sorted(set(current_reviews) | set(loaded_prior)):
        cur_entry = current_reviews.get(req_id, {})
        old_entry = loaded_prior.get(req_id, {})
        req_assess = assessed["requirements"].get(req_id, {})
        live_manifest = req_assess.get("manifest")
        cur_manifest = (
            live_manifest
            if isinstance(live_manifest, dict) and live_manifest
            else (cur_entry.get("manifest") if isinstance(cur_entry.get("manifest"), dict) else {})
        )
        old_manifest = old_entry.get("manifest") if isinstance(old_entry.get("manifest"), dict) else {}

        if isinstance(old_manifest, dict) and old_manifest and isinstance(cur_manifest, dict) and cur_manifest:
            added = sorted(k for k in cur_manifest if k not in old_manifest)
            removed = sorted(k for k in old_manifest if k not in cur_manifest)
            changed = sorted(k for k in cur_manifest.keys() & old_manifest.keys() if cur_manifest[k] != old_manifest[k])
            manifest_diff: t.Record = {"available": True, "added": added, "removed": removed, "changed": changed}
        elif baseline_files:
            added = sorted(k for k in current_files if k not in baseline_files)
            removed = sorted(k for k in baseline_files if k not in current_files)
            changed = sorted(k for k in current_files.keys() & baseline_files.keys() if current_files[k] != baseline_files[k])
            manifest_diff = {"available": True, "added": added, "removed": removed, "changed": changed}
        elif old_entry and cur_entry and old_entry.get("inputs") != cur_entry.get("inputs"):
            manifest_diff = {"available": False, "added": [], "removed": [], "changed": ["inputs_token"]}
        else:
            manifest_diff = {"available": False, "added": [], "removed": [], "changed": []}

        pres = assessed["preservation"]["consumers"].get(req_id, {})
        req_claims = evaluated_claims["by_requirement"].get(req_id, [])
        missing_witnesses: list[str] = [
            f"claim:{c['claim']}:{c['status']}" for c in req_claims if c["status"] != "supported"
        ]
        if req_assess.get("evidence") not in ("passed", "unmapped", None):
            missing_witnesses.append(f"evidence:{req_assess.get('evidence')}")

        cur_reason = str(cur_entry.get("reason", ""))
        prev_reason = str(old_entry.get("reason", "")) if old_entry else None
        norm_template, norm_suffix = normalize_review_reason(cur_reason, all_cases, all_checks) if cur_reason else ("", "")

        renewed_or_active = bool(cur_entry) and (
            baseline_status != "ok" or not old_entry or old_entry.get("inputs") != cur_entry.get("inputs") or prev_reason != cur_reason
        )
        renewals[req_id] = {
            "requirement": req_id,
            "renewed": renewed_or_active,
            "review_state": req_assess.get("review", "—"),
            "previous_reason": prev_reason,
            "current_reason": cur_reason or None,
            "changed_inputs": manifest_diff,
            "mapped_checks": list(req_assess.get("tests", [])),
            "cases": list(req_assess.get("cases", [])),
            "affected_claims": [{"claim": c["claim"], "status": c["status"]} for c in req_claims],
            "shared_preservation": {
                "support": list(pres.get("support", [])),
                "residual": sorted(pres.get("residual", {})),
            },
            "missing_witnesses": missing_witnesses,
            "normalized_template": norm_template,
            "normalized_suffix": norm_suffix,
        }
        if renewed_or_active and cur_reason:
            if norm_template:
                by_template.setdefault(norm_template, []).append(req_id)
            if norm_suffix:
                by_suffix.setdefault(norm_suffix, []).append(req_id)

    advisory_groups: list[t.Record] = []
    exact_grouped_pairs: set[frozenset[str]] = set()
    for tmpl, members in sorted(by_template.items()):
        if len(members) < 2:
            continue
        exact_grouped_pairs.add(frozenset(members))
        member_changes = [
            set(renewals[m]["changed_inputs"]["changed"]) | set(renewals[m]["changed_inputs"]["added"])
            for m in members
        ]
        common = sorted(set.intersection(*member_changes)) if member_changes else []
        advisory_groups.append(
            {
                "kind": "substituted_template",
                "advisory": True,
                "pattern": tmpl,
                "common_changes": common,
                "note": "Advisory similarity only; verify individual changed inputs and witnesses without inferring misconduct.",
                "members": [
                    {
                        "requirement": m,
                        "cases": renewals[m]["cases"],
                        "checks": renewals[m]["mapped_checks"],
                        "reason": renewals[m]["current_reason"],
                        "preservation_support": renewals[m]["shared_preservation"]["support"],
                        "missing_witnesses": renewals[m]["missing_witnesses"],
                    }
                    for m in members
                ],
            }
        )

    for sfx, members in sorted(by_suffix.items()):
        if len(members) < 2 or frozenset(members) in exact_grouped_pairs:
            continue
        member_changes = [
            set(renewals[m]["changed_inputs"]["changed"]) | set(renewals[m]["changed_inputs"]["added"])
            for m in members
        ]
        common = sorted(set.intersection(*member_changes)) if member_changes else []
        advisory_groups.append(
            {
                "kind": "shared_suffix",
                "advisory": True,
                "pattern": sfx,
                "common_changes": common,
                "note": "Advisory post-citation suffix match; inspect shared change versus individual evidence.",
                "members": [
                    {
                        "requirement": m,
                        "cases": renewals[m]["cases"],
                        "checks": renewals[m]["mapped_checks"],
                        "reason": renewals[m]["current_reason"],
                        "preservation_support": renewals[m]["shared_preservation"]["support"],
                        "missing_witnesses": renewals[m]["missing_witnesses"],
                    }
                    for m in members
                ],
            }
        )

    return {
        "version": 1,
        "revision": revision,
        "dirty": dirty,
        "baseline": baseline,
        "baseline_status": baseline_status,
        "active_preservation_decisions": list(assessed.get("active_preservation", [])),
        "renewals": renewals,
        "advisory_groups": advisory_groups,
    }


def format_renewals_text(report: t.Record) -> str:
    lines = [
        f"Review renewal inspection · revision {report['revision']} · baseline {report['baseline_status']}",
        f"Reviewed entries: {len(report['renewals'])} · Advisory groups: {len(report['advisory_groups'])}",
    ]
    if report.get("active_preservation_decisions"):
        lines.append("Active shared preservation: " + ", ".join(report["active_preservation_decisions"]))
    for grp in report["advisory_groups"]:
        reqs = ", ".join(m["requirement"] for m in grp["members"])
        lines.append(f"Advisory {grp['kind']} ({len(grp['members'])}): {reqs}")
        lines.append(f"  Pattern: {grp['pattern']}")
        if grp["common_changes"]:
            lines.append(f"  Common changes: {', '.join(grp['common_changes'])}")
    for req_id, entry in sorted(report["renewals"].items()):
        if entry["shared_preservation"]["support"]:
            lines.append(f"Preservation witness on {req_id}: {', '.join(entry['shared_preservation']['support'])}")
        if entry["missing_witnesses"]:
            lines.append(f"Missing witness on {req_id}: {', '.join(entry['missing_witnesses'])}")
    return "\n".join(lines) + "\n"


def _instrument_subject_for_branches(source_text: str, probe_file: Path) -> str:
    lines = [
        f"def __specmake_branch_probe(val):\n"
        f"    with open({str(probe_file)!r}, 'a', encoding='utf-8') as _f:\n"
        f"        _f.write(('True' if bool(val) else 'False') + '\\n')\n"
        f"    return val\n\n"
    ]
    patched = re.sub(
        r"(\b[A-Za-z_][A-Za-z0-9_]*\s*(?:>=|<=|>|<|==|!=)\s*[0-9A-Za-z_]+)",
        r"__specmake_branch_probe(\1)",
        source_text,
    )
    lines.append(patched)
    return "".join(lines)


def _apply_single_mutation(source_text: str, operator: str, site: int = 0) -> tuple[str, t.Record]:
    replacements = {
        "ge_to_gt": (">=", ">"),
        "ge_to_gt_2": (">=", ">"),
        "gt_to_ge": (">", ">="),
        "le_to_lt": ("<=", "<"),
        "eq_to_ne": ("==", "!="),
        "true_to_false": ("True", "False"),
    }
    before_tok, after_tok = replacements.get(operator, (">=", ">"))
    matches = list(re.finditer(re.escape(before_tok), source_text))
    if site >= len(matches):
        return source_text, {"operator": operator, "before": before_tok, "after": before_tok, "site": site}
    target_match = matches[site]
    mutated = source_text[: target_match.start()] + after_tok + source_text[target_match.end() :]
    return mutated, {"operator": operator, "before": before_tok, "after": after_tok, "site": site}


def run_reference_campaign(
    root: t.Path,
    campaign_spec: t.Record,
    *,
    ledger_path: t.Path,
    write_provenance: bool = True,
) -> t.Record:
    """Execute an explicitly authorized reference mutation campaign inside a disposable copy."""
    _, area = project.config(root)
    subj_rel = str(campaign_spec["subject"])
    subj_bytes = project.local(root, subj_rel).read_bytes()
    source_sha = outputs.sha(subj_bytes)
    test_paths = [str(p) for p in campaign_spec["test_paths"]]
    focused_paths = [str(p) for p in campaign_spec.get("focused_test_paths", test_paths)]
    test_digests = {tp: outputs.sha(project.local(root, tp).read_bytes()) for tp in test_paths}
    case_sha = (
        outputs.sha(project.local(root, str(campaign_spec["case_path"])).read_bytes())
        if campaign_spec.get("case_path")
        else ""
    )
    eval_sha = (
        outputs.sha(project.local(root, str(campaign_spec["evaluator_path"])).read_bytes())
        if campaign_spec.get("evaluator_path")
        else ""
    )
    cfg_sha = outputs.sha(canonical(campaign_spec.get("config", {})).encode("utf-8"))
    unavail_set = {str(x) for x in campaign_spec.get("simulate_confirmation_unavailable_for", [])}
    obligations = list(campaign_spec.get("obligations", []))

    all_branches: set[bool] = set()
    mutants_out: list[t.Record] = []
    last_exec_totals: t.Record = {}

    with tempfile.TemporaryDirectory() as tmp:
        copy_root = Path(tmp) / "sandbox"
        shutil.copytree(
            root,
            copy_root,
            ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", ".venv", "*.pyc"),
        )
        probe_file = Path(tmp) / "branches.log"

        orig_text = subj_bytes.decode("utf-8")
        (copy_root / subj_rel).write_text(_instrument_subject_for_branches(orig_text, probe_file), encoding="utf-8")
        probe_proc = subprocess.run(
            [sys.executable, "-I", "-B", "-c", RUNNER_HARNESS, "probe", str(copy_root), json.dumps(test_paths), str(probe_file)],
            cwd=copy_root,
            capture_output=True,
            text=True,
            check=True,
        )
        probe_data = json.loads(probe_proc.stdout)
        for bval in probe_data.get("branches_observed", []):
            all_branches.add(bool(bval))
        (copy_root / subj_rel).write_bytes(subj_bytes)

        for idx, obl in enumerate(obligations):
            obl_id = str(obl.get("id", f"MUT-{idx + 1}"))
            site = int(obl.get("site", 0))
            op = str(obl["operator"])
            mutated_text, op_record = _apply_single_mutation(orig_text, op, site=site)
            mut_bytes = mutated_text.encode("utf-8")
            mut_sha = outputs.sha(mut_bytes)
            if mut_sha == source_sha:
                mutants_out.append(
                    {
                        "obligation_id": obl_id,
                        "subject": str(obl["subject"]),
                        "family": str(obl["family"]),
                        "operator": op,
                        "generation_status": "ungenerated",
                        "status": "ungenerated",
                        "attempts": [],
                        "witnesses": [],
                    }
                )
                continue

            phases: list[tuple[str, list[str]]] = []
            if focused_paths != test_paths or obl_id in unavail_set:
                phases.append(("focused", focused_paths))
            if obl_id not in unavail_set:
                phases.append(("full", test_paths))

            valid_runs = True
            attempts_out: list[t.Record] = []
            witnesses_final: list[str] = []
            for a_num, (scope_name, phase_files) in enumerate(phases, start=1):
                (copy_root / subj_rel).write_bytes(subj_bytes)
                b_proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", RUNNER_HARNESS, "base", str(copy_root), json.dumps(phase_files), ""],
                    cwd=copy_root,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                b_run = json.loads(b_proc.stdout)
                b_run.pop("branches_observed", None)

                (copy_root / subj_rel).write_bytes(mut_bytes)
                m_proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", RUNNER_HARNESS, "mut", str(copy_root), json.dumps(phase_files), ""],
                    cwd=copy_root,
                    capture_output=True,
                    text=True,
                    check=True,
                )
                m_run = json.loads(m_proc.stdout)
                m_run.pop("branches_observed", None)
                (copy_root / subj_rel).write_bytes(subj_bytes)

                phase_inv = static_test_inventory(root, phase_files)
                disc_ids = sorted(tid for ids in phase_inv.values() for tid in ids)
                baseline_ok, _, _ = verify_run_completion(b_run, disc_ids)
                mutant_ok, errors, m_sum = verify_run_completion(m_run, disc_ids)
                valid_runs = valid_runs and baseline_ok and not errors and (mutant_ok or bool(m_sum["failing_tests"]))
                last_exec_totals = {
                    "discovered": len(disc_ids),
                    "selected": b_run["totals"]["selected"],
                    "started": b_run["totals"]["started"],
                    "completed": b_run["totals"]["completed"],
                    "skipped": b_run["totals"]["skipped"],
                    "passed": b_run["totals"]["passed"],
                    "subtest_failures": m_sum["subtest_failures"],
                }
                att_witnesses = sorted(
                    tid
                    for tid in m_sum["failing_tests"]
                    if b_run["completed"].get(tid, {}).get("status") == "passed"
                )
                att_rec: t.Record = {
                    "attempt": a_num,
                    "scope": scope_name,
                    "test_paths": phase_files,
                    "discovered_ids": disc_ids,
                    "baseline_run": b_run,
                    "mutant_run": m_run,
                    "witnesses": att_witnesses,
                }
                if obl_id in unavail_set and a_num == len(phases):
                    att_rec["confirmation_unavailable"] = True
                attempts_out.append(att_rec)
                witnesses_final = att_witnesses

            if not valid_runs or not attempts_out:
                m_status = "unverifiable"
                witnesses_final = []
            elif witnesses_final:
                m_status = "killed"
            elif obl_id in unavail_set:
                m_status = "confirmation_pending"
            else:
                m_status = "confirmed_survived"

            mutants_out.append(
                {
                    "obligation_id": obl_id,
                    "subject": str(obl["subject"]),
                    "family": str(obl["family"]),
                    "operator": op,
                    "generation_status": "generated",
                    "mutant_sha256": mut_sha,
                    "operation": op_record,
                    "status": m_status,
                    "attempts": attempts_out,
                    "witnesses": witnesses_final,
                }
            )

    killed_n = sum(1 for m in mutants_out if m["status"] == "killed")
    survived_n = sum(1 for m in mutants_out if m["status"] == "confirmed_survived")
    pending_n = sum(1 for m in mutants_out if m["status"] == "confirmation_pending")
    gen_n = sum(1 for m in mutants_out if m["generation_status"] == "generated")
    ungen_n = sum(1 for m in mutants_out if m["generation_status"] == "ungenerated")

    run_id = str(campaign_spec.get("run_id") or f"run-{uuid.uuid4().hex[:12]}")
    record: t.Record = {
        "observation_id": str(campaign_spec["observation_id"]),
        "claim_id": str(campaign_spec.get("claim_id", "")),
        "kind": "mutation_execution",
        "run_id": run_id,
        "producer": str(campaign_spec["producer"]),
        "target": str(campaign_spec.get("target", "python")),
        "subject": subj_rel,
        "source_sha256": source_sha,
        "case_sha256": case_sha,
        "evaluator_sha256": eval_sha,
        "config_sha256": cfg_sha,
        "test_digests": test_digests,
        "branches_observed": sorted(all_branches),
        "mutants": mutants_out,
        "counts": {
            "obligations": len(obligations),
            "generated": gen_n,
            "ungenerated": ungen_n,
            "invalid": 0,
            "executed": gen_n,
            "unexecuted": 0,
            "killed": killed_n,
            "confirmed_survivors": survived_n,
            "pending_confirmations": pending_n,
            **last_exec_totals,
        },
    }

    if write_provenance:
        prov_path = project.local(area, "metadata/provenance/claims.json")
        existing: list[t.Record] = []
        if prov_path.exists():
            loaded = records.load(prov_path)
            if isinstance(loaded, dict) and isinstance(loaded.get("observations"), list):
                existing = [
                    item for item in loaded["observations"] if item.get("observation_id") != record["observation_id"]
                ]
        existing.append(record)
        prov_path.parent.mkdir(parents=True, exist_ok=True)
        prov_path.write_bytes(
            (json.dumps({"version": 1, "observations": existing}, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )

    effective_ledger = ledger_path
    ledger_data: t.Strings = {}
    if effective_ledger.exists():
        ledger_data = dict(records.load(effective_ledger))
    ledger_data[f"{record['producer']}:{run_id}"] = observation_core_digest(record)
    effective_ledger.parent.mkdir(parents=True, exist_ok=True)
    effective_ledger.write_bytes((json.dumps(ledger_data, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    return record


def run_cli(root: t.Path, index: t.Index, args: t.Namespace) -> int:
    ledger = args.ledger.resolve() if getattr(args, "ledger", None) is not None else None
    if getattr(args, "renewals", False):
        rep = inspect_renewals(root, index, baseline=getattr(args, "baseline", None), ledger_path=ledger)
        if getattr(args, "json", False):
            print(json.dumps(rep, indent=2, sort_keys=True))
        else:
            print(format_renewals_text(rep), end="")
        return 0
    requirement = getattr(args, "requirement", None)
    if not requirement:
        raise ValueError("specify a requirement ID or --renewals")
    rep = inspect_requirement(
        root,
        index,
        str(requirement),
        target=getattr(args, "target", None),
        ledger_path=ledger,
    )
    if getattr(args, "public", False):
        pub_fmt = "html" if getattr(args, "html", False) else ("json" if getattr(args, "json", False) else "text")
        print(render_public_view(rep, fmt=pub_fmt), end="")
    elif getattr(args, "json", False):
        print(json.dumps(rep, indent=2, sort_keys=True))
    else:
        print(format_next_text(rep), end="")
    if rep["status"] == "unknown":
        return 2
    if rep["status"] in ("pending", "disputed"):
        return 1
    return 0
