"""Preview and apply one trusted proposal per invocation. Copies are not sandboxes."""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import shutil
import tempfile
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import outputs, ownership, project, verification
    from .vocabulary import check
else:
    import contracts as t
    import outputs
    import ownership
    import project
    import verification
    from vocabulary import check


def ignore(directory: str | t.Path, names: t.Iterable[str]) -> list[str]:
    return [
        n
        for n in names
        if n in (".git", ".build", ".venv", "__pycache__")
        or n.endswith(".pyc")
        or (Path(directory) / n).is_symlink()
    ]


def snapshot(root: t.Path) -> t.Strings:
    files = {}

    def scan(folder: t.Path) -> None:
        children = list(folder.iterdir())
        omitted = ignore(folder, [p.name for p in children])
        for path in children:
            if path.name in omitted:
                continue
            if path.is_dir():
                scan(path)
            else:
                check(path.is_file(), f"unsupported input {path}")
                data = outputs.read(path)
                if data is None:
                    raise ValueError(f"input disappeared: {path}")
                files[path.relative_to(root).as_posix()] = outputs.sha(data)

    scan(root)
    return files


def proposal(root: t.Path, folder: t.Path | None, paths: t.Records) -> tuple[t.Patch, t.Strings]:
    changes: t.Patch = {}
    diffs: t.Strings = {}
    if folder is None:
        return changes, diffs
    folder = folder.resolve()
    check(
        folder.is_dir() and not folder.is_relative_to(root) and not root.is_relative_to(folder),
        "use a separate candidate directory",
    )
    for file in sorted(folder.rglob("*")):
        check(not file.is_symlink(), "candidate contains symlink")
        if file.is_dir():
            continue
        rel = file.relative_to(folder).as_posix()
        check(file.is_file() and rel in paths, f"protected or undeclared candidate {rel}")
        before = outputs.read(ownership.destination(root, rel))
        after = outputs.read(file)
        if after is None:
            raise ValueError(f"candidate disappeared: {rel}")
        if before == after:
            continue
        region = paths[rel]["region"]
        if region:
            if before is None:
                raise ValueError(f"missing protected destination: {rel}")
            check(
                ownership.outside(before, region) == ownership.outside(after, region),
                f"protected region changed in {rel}",
            )
        changes[rel] = after
        diffs[rel] = "".join(
            difflib.unified_diff(
                (before or b"").decode().splitlines(True),
                after.decode().splitlines(True),
                "a/" + rel if before is not None else "/dev/null",
                "b/" + rel,
            )
        )
    return changes, diffs


def inspect(root: t.Path, index: t.Index) -> t.Record:
    groups: t.Records = {}
    texts: t.Strings = {}
    rows = index(root, texts=texts, interventions=groups)
    checks = verification.inspect(root, rows)[0]
    targets, paths = ownership.resolve(root, rows, checks, groups)
    return dict(
        cases={k: texts[k] for c in checks.values() for k in c["scope"] if k.startswith("AC-")},
        targets=targets,
        outputs=paths,
        validators={
            k: dict(
                state=c["state"], inputs=c["fingerprint"], claim=c.get("claim"), scope=c["scope"]
            )
            for k, c in checks.items()
        },
        missing=sorted(p for p in paths if not (root / p).exists()),
    )


def run_checks(stage: t.Path, index: t.Index) -> tuple[int, t.Strings]:
    # Keep stdout machine readable even for validators that log to stdout.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = verification.verify(stage, index, capture=True)
    checks = verification.inspect(stage, index(stage))[0]
    return rc, {k: c["state"] for k, c in checks.items()}


def validate(
    root: t.Path,
    index: t.Index,
    plan: t.Record,
    patch: t.Patch,
    base: t.Strings,
) -> t.Record:
    _, area = project.config(root)
    evidence = (area / "metadata/provenance/validators.json").relative_to(root).as_posix()
    result: t.Record = {}
    with tempfile.TemporaryDirectory() as tmp:

        def copy(name: str) -> t.Path:
            stage = Path(tmp).resolve() / name
            check(not stage.is_relative_to(root), "temporary directory inside project")
            shutil.copytree(root, stage, ignore=ignore)
            check(snapshot(stage) == base and inspect(stage, index) == plan, "staged inputs differ")
            return stage

        def variant(name: str, files: t.Patch) -> t.Path:
            stage = copy(name)
            for rel, data in files.items():
                outputs.replace(ownership.destination(stage, rel), data)
            return stage

        def checked(stage: t.Path) -> tuple[int, t.Strings]:
            # A failing control is evidence too. Guard it like the complete candidate.
            expected = snapshot(stage)
            result = run_checks(stage, index)
            observed = snapshot(stage)
            expected.pop(evidence, None)
            observed.pop(evidence, None)
            check(expected == observed, f"validator modified staged files in {stage.name}")
            return result

        if patch:
            baseline = copy("before")
            _, initial = checked(baseline)
            result["before"] = initial
            for i, rel in enumerate(patch):
                if rel in plan["missing"]:
                    continue
                required = plan["outputs"][rel]["validators"]
                states = initial
                if len(patch) > 1:
                    reduced = variant(f"omit-{i}", {k: v for k, v in patch.items() if k != rel})
                    _, states = checked(reduced)
                    result.setdefault("without", {})[rel] = states
                    shutil.rmtree(reduced)
                check(
                    any(initial[k] == states[k] == "failed" for k in required),
                    f"{rel}: no failing covering check, preserve existing work",
                )
        stage = variant("after", patch)
        staged = inspect(stage, index)
        check(
            not staged["missing"] and staged["outputs"] == plan["outputs"],
            "candidate changed scope",
        )
        rc, result["after"] = checked(stage)
        check(
            not rc and all(s == "passed" for s in result["after"].values()),
            f"candidate failed or inconclusive: {result['after']}",
        )
    return result


def run(
    root: t.Path,
    index: t.Index,
    folder: t.Path | None = None,
    accept: t.RepairToken | None = None,
    execute: bool = False,
) -> int:
    _, area = project.config(root)
    plan = inspect(root, index)
    base = snapshot(root)
    patch, diffs = proposal(root, folder, plan["outputs"])
    plan["diffs"] = diffs
    receipt, original, data, events = ownership.inventory(
        root, area, plan["targets"], plan["outputs"], patch
    )
    batch = outputs.Batch()
    for rel, value in patch.items():
        dest = ownership.destination(root, rel)
        batch.add(dest, value, outputs.read(dest))
    batch.add(receipt, data, original)
    plan["ownership_changes"] = events
    plan["previous_targets"] = json.loads(original)["targets"] if original else {}
    plan["writes"] = [p.relative_to(root).as_posix() for p in batch]
    plan["base"] = outputs.sha(verification.encode(base))
    plan["candidate"] = {k: outputs.sha(v) for k, v in patch.items()}
    if not execute:
        print(verification.encode(plan).decode(), end="")
        return 0
    check(not set(plan["missing"]) - patch.keys(), "missing candidate for declared output")
    check(plan["validators"], "no validators")
    blockers = {rel: item["blockers"] for rel, item in plan["outputs"].items() if item["blockers"]}
    check(not blockers, f"unresolved obligations: {blockers}")
    token = t.RepairToken(outputs.sha(verification.encode(plan)))
    check(accept is None or accept == token, "stale repair preview")
    if batch:
        inputs = {k: plan[k] for k in ("targets", "outputs", "validators", "missing", "cases")}
        plan["checks"] = validate(root, index, inputs, patch, base)
        check(
            snapshot(root) == base
            and inspect(root, index) == inputs
            and proposal(root, folder, inputs["outputs"])[0] == patch,
            "inputs changed during repair",
        )
        if accept is not None:
            batch.apply()
        else:
            plan["accept"] = token
    plan["applied"] = bool(batch and accept is not None)
    print(verification.encode(plan).decode(), end="")
    return 0
