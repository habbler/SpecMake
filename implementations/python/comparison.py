"""Differential checks against executable contracts. Only explicit commands run code."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import outputs, project, records
    from .revalidation import digest
    from .vocabulary import check
else:
    import contracts as t
    import outputs
    import project
    import records
    from revalidation import digest
    from vocabulary import check


def canonical(value: object) -> bytes:
    # Keep booleans, integers, floats and strings distinct, including nested values.
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False).encode()


def cases(items: t.Records) -> t.Records:
    check(isinstance(items, dict) and items, "expected nonempty cases keyed by ID")
    for key, item in items.items():
        check(
            key.strip()
            and isinstance(item, dict)
            and set(item) == {"input", "allowed"}
            and isinstance(item["allowed"], list)
            and item["allowed"],
            f"invalid case {key}",
        )
        check(
            len({canonical(x) for x in item["allowed"]}) == len(item["allowed"]),
            f"duplicate outcome for {key}",
        )
    return items


def load(root: t.Path, spec: t.Record, files: t.Strings) -> tuple[t.Record, list[str]]:
    """Fingerprint the manifest and each explicitly identified adapter dependency."""

    def read(rel: str) -> tuple[str, bytes]:
        path = project.local(root, rel)
        key = path.relative_to(root).as_posix()
        data = path.read_bytes()
        files[key] = outputs.sha(data)
        return key, data

    key, data = read(spec["comparison"])
    policy = records.parse(key, data)
    canonical(policy)
    check(
        set(policy) == {"version", "oracle", "targets", "examples"}
        and type(policy["version"]) is int
        and policy["version"] == 1,
        "expected comparison schema 1",
    )
    cases(policy["examples"])
    targets = policy["targets"]
    check(
        isinstance(targets, dict) and targets and "oracle" not in targets, "need comparison targets"
    )
    protected = {key}
    oracle_files = set()
    commands = set()
    for name, adapter in [("oracle", policy["oracle"]), *targets.items()]:
        fields = {"command", "files", "version"}
        options = set() if name == "oracle" else {"normalize", "reference"}
        check(
            name.strip()
            and isinstance(adapter, dict)
            and fields <= adapter.keys() <= fields | options
            and isinstance(adapter["version"], str)
            and adapter["version"].strip()
            and type(adapter.get("reference", False)) is bool,
            f"invalid adapter {name}",
        )
        for field in ("files", "command"):
            items = adapter[field]
            check(
                isinstance(items, list) and items and all(isinstance(s, str) and s for s in items),
                f"invalid {name} {field}",
            )
        command = tuple(adapter["command"])
        check(command not in commands, f"duplicate adapter command {name}")
        commands.add(command)
        paths = {read(p)[0] for p in adapter["files"]}
        if name == "oracle":
            oracle_files.update(paths)
            protected.update(paths)
        else:
            check(
                not paths.intersection(oracle_files), f"{name}: separate oracle from implementation"
            )
        for arg in command:
            if not Path(arg).is_absolute() and (root / arg).is_file():
                path = project.local(root, arg).relative_to(root).as_posix()
                check(path in paths, f"{name}: declare {path} in adapter files")
                protected.add(path)
        if "normalize" in adapter:
            table = adapter["normalize"]
            check(
                isinstance(table, list)
                and table
                and all(isinstance(p, list) and len(p) == 2 for p in table)
                and len({canonical(p[0]) for p in table}) == len(table),
                f"invalid normalization {name}",
            )
    check(any(not a.get("reference") for a in targets.values()), "need a required implementation")
    return policy, sorted(protected)


def invoke(root: t.Path, adapter: t.Record, request: t.Record, deadline: float) -> t.Record:
    cmd = [sys.executable if a == "{python}" else a for a in adapter["command"]]
    remaining = deadline - time.monotonic()
    check(remaining > 0, "comparison timed out")
    result = subprocess.run(
        cmd, cwd=root, input=canonical(request), capture_output=True, timeout=remaining, check=False
    )
    check(result.returncode == 0, f"adapter exited {result.returncode}")
    reply = records.parse("adapter response", result.stdout)
    canonical(reply)
    return reply


def normalize(adapter: t.Record, reply: t.Record) -> object:
    check(set(reply) == {"observation"}, "expected one observation")
    raw = reply["observation"]
    if "normalize" not in adapter:
        return raw
    for value, meaning in adapter["normalize"]:
        if canonical(raw) == canonical(value):
            return meaning
    raise ValueError("unmapped observation")


def run(root: t.Path, c: t.Check, fixture: t.Record | None = None) -> t.Record:
    """Return one independent observation per target and case, with no checkout writes."""
    policy = c["comparison"]
    deadline = time.monotonic() + c["timeout"]
    report: t.Record = dict(
        inputs=c["fingerprint"],
        versions={
            n: a["version"] for n, a in [("oracle", policy["oracle"]), *policy["targets"].items()]
        },
        references=sorted(k for k, a in policy["targets"].items() if a.get("reference")),
        result="unknown",
        cases={},
        fixtures={},
        errors=[],
    )
    errors = report["errors"]
    first = None
    problems = (ValueError, OSError, subprocess.TimeoutExpired, RecursionError)
    if fixture is None:
        try:
            reply = invoke(root, policy["oracle"], c["values"], deadline)
            check(set(reply) == {"cases"}, "expected oracle cases")
            suite = cases(reply["cases"])
            for key, example in policy["examples"].items():
                check(
                    key in suite
                    and canonical(suite[key]["input"]) == canonical(example["input"])
                    and {canonical(x) for x in suite[key]["allowed"]}
                    == {canonical(x) for x in example["allowed"]},
                    f"oracle contradicts or omits reviewed example {key}",
                )
        except problems as exc:
            errors.append(dict(adapter="oracle", reason=str(exc)))
            return report
    else:
        suite = cases({fixture["id"]: fixture["case"]})
        report["replay_of"] = digest(fixture)
        report["original"] = fixture
    for key, item in sorted(suite.items()):
        allowed = {canonical(x) for x in item["allowed"]}
        actual = {}
        failed: list[str] = []
        references: list[str] = []
        for name, adapter in sorted(policy["targets"].items()):
            try:
                value = normalize(
                    adapter, invoke(root, adapter, {"input": item["input"]}, deadline)
                )
                actual[name] = value
                if canonical(value) not in allowed:
                    (references if adapter.get("reference") else failed).append(name)
            except problems as exc:
                errors.append(dict(adapter=name, case=key, reason=str(exc)))
        different = len({canonical(x) for x in actual.values()}) > 1
        row = dict(
            **item,
            actual=actual,
            failed=failed,
            reference_mismatches=references,
            different=different,
        )
        report["cases"][key] = row
        if failed or references or different:
            frozen = dict(id=key, case=item, observed=actual, inputs=c["fingerprint"])
            token = digest(frozen)
            report["fixtures"][token] = frozen
            row["fixture"] = token
            if failed and first is None:
                first = dict(
                    id=key,
                    input=item["input"],
                    expected=item["allowed"],
                    actual=actual,
                    failed=failed,
                    fixture=token,
                )
    if not errors:
        report["result"] = "failed" if first else "passed"
    report["witness"] = first
    return report


def compare(root: t.Path, index: t.Index, name: str, replay: str | None) -> int:
    if __package__:
        from . import revalidation, verification
    else:
        import revalidation
        import verification
    checks, _, _, saved = verification.inspect(root, index(root))
    c = checks.get(name)
    if c is None or "comparison" not in c:
        raise ValueError("select a comparison validator")
    reasons = revalidation.blocked(c, checks)
    check(not reasons, f"blocked: {reasons}")
    fixture = None
    if replay is not None:
        fixture = saved.get(name, {}).get("fixtures", {}).get(replay)
        check(
            isinstance(fixture, dict) and digest(fixture) == replay,
            "missing or modified fixture",
        )
    report = run(root, c, fixture)
    check(verification.inspect(root, index(root))[0] == checks, "inputs changed during comparison")
    print(verification.encode(report).decode(), end="")
    return int(report["result"] != "passed")
