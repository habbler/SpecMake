"""Explicit project validators. No subprocess is started during indexing or reporting."""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time

if __package__:
    from . import comparison as comparison
    from . import contracts as t
    from . import outputs, project, receipts, records, workflow_effort
    from . import revalidation as revalidation
else:
    import comparison as comparison
    import contracts as t
    import outputs
    import project
    import receipts
    import records
    import revalidation as revalidation
    import workflow_effort


def encode(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def inspect(root: t.Path, rows: t.Rows) -> tuple[t.Checks, t.Path, bytes | None, t.Records]:
    cfg, area = project.config(root)
    path = project.local(area, "metadata/provenance/validators.json")
    original = outputs.read(path)
    saved = records.parse(path, original) if original is not None else {}
    policy = project.local(area, "metadata/implementations.json")
    policy_bytes = outputs.read(policy)
    checks: t.Checks = {}
    for name, spec in cfg.get("validators", {}).items():
        if not isinstance(spec, dict) or set(spec) - revalidation.FIELDS - {
            "command",
            "comparison",
            "kind",
            "subjects",
            "inputs",
            "oracles",
            "runtime",
            "timeout",
            "version",
        }:
            raise ValueError(f"invalid validator {name}")
        if "runtime" in spec and spec["runtime"] not in ("compatible", "minor", "exact"):
            raise ValueError(f"invalid runtime policy for {name}")
        differential = "comparison" in spec
        if differential and (
            "command" in spec or not spec.get("claim") or spec.get("kind") != "differential"
        ):
            raise ValueError(f"{name}: comparison needs a differential claim without command")
        cmd = [] if differential else spec.get("command")
        if isinstance(cmd, str):
            cmd = shlex.split(cmd)
        timeout = spec.get("timeout", 300)
        if (
            not isinstance(cmd, list)
            or (not cmd and not differential)
            or not all(isinstance(s, str) and s for s in cmd)
            or type(timeout) is not int
            or timeout < 1
        ):
            raise ValueError(f"invalid command or timeout for {name}")
        subjects = spec.get("subjects", [r["id"] for r in rows])
        patterns = spec.get("inputs", [])
        if not all(
            isinstance(a, list) and all(isinstance(x, str) for x in a) for a in (subjects, patterns)
        ) or not (subjects or patterns):
            raise ValueError(f"declare subjects or inputs for {name}")
        oracle_patterns = spec.get("oracles", [])
        if not isinstance(oracle_patterns, list) or not all(
            isinstance(x, str) and x for x in oracle_patterns
        ):
            raise ValueError(f"invalid oracles for {name}")
        scope = project.closure(rows, subjects)
        files = {}
        unmatched = []
        for pattern in patterns:
            matched = False
            project.local(root, pattern)
            for file in sorted(root.glob(pattern)):
                if file.is_file():
                    matched = True
                    rel = file.relative_to(root).as_posix()
                    files[rel] = outputs.sha(project.local(root, rel).read_bytes())
            if not matched:
                unmatched.append(pattern)
        oracle_files: set[str] = set()
        for pattern in oracle_patterns:
            matched = False
            project.local(root, pattern)
            for file in sorted(root.glob(pattern)):
                if file.is_file():
                    matched = True
                    rel = file.relative_to(root).as_posix()
                    files[rel] = outputs.sha(project.local(root, rel).read_bytes())
                    oracle_files.add(rel)
            if not matched:
                unmatched.append(pattern)
        if policy_bytes is not None:
            files[policy.relative_to(root).as_posix()] = outputs.sha(policy_bytes)
        if differential:
            policy_data, protected = comparison.load(root, spec, files)
            protected = sorted(set(protected).union(oracle_files))
        fingerprint = outputs.sha(encode([spec, scope, files]))
        static_spec = {k: v for k, v in spec.items() if k != "runtime"}
        static_fingerprint = outputs.sha(encode([static_spec, scope, files]))
        receipt = saved.get(name, {})
        if not isinstance(receipt, dict):
            raise ValueError(f"invalid receipt {name}")
        state: t.Receipt = (
            "missing"
            if not receipt
            else "stale"
            if receipt.get("inputs") != fingerprint
            else receipts.decide("command", receipt.get("result"), receipt.get("exit_code")).state
        )
        checks[name] = dict(
            state=state,
            scope=scope,
            fingerprint=fingerprint,
            claim_fingerprint=static_fingerprint,
            input_files=files,
            cmd=[sys.executable if a == "{python}" else a for a in cmd],
            timeout=timeout,
            spec=spec,
            unmatched=unmatched,
        )
        if differential:
            checks[name]["comparison"] = policy_data
            checks[name]["protected"] = protected
            checks[name]["observed"] = sorted(files)
        elif oracle_files:
            checks[name]["protected"] = sorted(oracle_files)
    if any(revalidation.FIELDS.intersection(c["spec"]) for c in checks.values()):
        checks = revalidation.bind(root, rows, checks, saved)
    return checks, path, original, saved


def verify(
    root: t.Path,
    index: t.Index,
    subject: str | None = None,
    affected: bool = False,
    capture: bool = False,
) -> int:
    checks, path, original, saved = inspect(root, index(root))
    selected = {n for n, c in checks.items() if not subject or subject in c["scope"]}
    if not selected:
        raise ValueError("no configured validator covers this selection")
    pending = list(selected)
    while pending:
        for parent in checks[pending.pop()].get("premises", {}).values():
            if parent not in selected:
                selected.add(parent)
                pending.append(parent)
    failed = False
    completed: dict[str, t.Status] = {}
    for name, c in checks.items():
        if name not in selected:
            continue
        problems = revalidation.blocked(c, completed)
        if problems:
            print(name, "blocked", *problems)
            completed[name] = {"state": "blocked"}
            failed = True
            continue
        if affected and c.get("own", c["state"]) == "passed":
            if "claim" in c:
                saved[name]["active"] = c["active"]
            completed[name] = {"state": "passed"}
            print(name, "current")
            continue
        print("running", name, flush=True)
        witness = None
        report = None
        tracking = workflow_effort.active()
        launch_started = time.monotonic_ns() if tracking else 0
        if "comparison" in c:
            try:
                report = comparison.run(root, c)
            except Exception:
                if tracking:
                    workflow_effort.record_internal(
                        "validator_launch", c["fingerprint"], "unknown",
                        (time.monotonic_ns() - launch_started) // 1_000_000,
                        None, {"validator_launches": 1},
                    )
                raise
            result = report["result"]
            witness = report.get("witness")
            code = {"passed": 0, "failed": 1, "unknown": None}[result]
            for error in report["errors"]:
                print(name, error, file=sys.stderr)
        else:
            try:
                run = subprocess.run(
                    c["cmd"], cwd=root, timeout=c["timeout"], shell=False, check=False,
                    input=encode(c["values"]) if "claim" in c else None,
                    stdout=subprocess.PIPE if capture or "claim" in c else None,
                    stderr=subprocess.PIPE if capture else None,
                )
                code = run.returncode
                if "claim" in c:
                    result, witness = revalidation.verdict(run)
                else:
                    result = "passed" if code == 0 else "failed"
            except (OSError, subprocess.TimeoutExpired) as exc:
                print(name, exc, file=sys.stderr)
                code, result = None, "unknown"
        if tracking:
            launch_outcome = "completed" if result == "passed" else "failed" if result == "failed" else "unknown"
            workflow_effort.record_internal(
                "validator_launch", c["fingerprint"], launch_outcome,
                (time.monotonic_ns() - launch_started) // 1_000_000,
                code, {"validator_launches": 1},
            )
        failed |= result != "passed"
        history = saved.get(name, {}).get("fixtures", {})
        saved[name] = dict(
            inputs=c["fingerprint"],
            result=result,
            exit_code=code,
            validator=c["spec"],
            artifacts=list(c["scope"]),
        )
        if "claim" in c:
            saved[name].update(basis=c["basis"], active=c["active"], witness=witness)
            if c.get("recorded_runtime") is not None:
                saved[name]["recorded_runtime"] = c["recorded_runtime"]
            else:
                saved[name].pop("recorded_runtime", None)
        if report is not None:
            for token, fixture in report["fixtures"].items():
                print(name, "case", fixture["id"], "fixture", token)
            history = {**history, **report.pop("fixtures")}
            saved[name]["comparison"] = report
        if history:
            saved[name]["fixtures"] = history
        completed[name] = {"state": result}
        print(name, result)
    fresh, new_path, _, _ = inspect(root, index(root))
    if new_path != path or checks != fresh:
        raise ValueError("inputs changed during validation, discarding results")
    batch = outputs.Batch()
    batch.add(path, encode({k: v for k, v in saved.items() if k in checks}), original)
    batch.apply()
    return int(failed)
