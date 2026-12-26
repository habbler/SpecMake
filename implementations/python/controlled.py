"""Preview and apply one trusted proposal per invocation. Copies are not sandboxes."""

import contextlib
import difflib
import io
import json
from pathlib import Path
import shutil
import tempfile

if __package__:
    from . import outputs, ownership, project, verification
    from .vocabulary import check
else:
    import outputs, ownership, project, verification
    from vocabulary import check


def ignore(directory, names):
    return [
        n
        for n in names
        if n in (".git", ".build", ".venv", "__pycache__")
        or n.endswith(".pyc")
        or (Path(directory) / n).is_symlink()
    ]


def snapshot(root):
    files = {}

    def scan(folder):
        children = list(folder.iterdir())
        omitted = ignore(folder, [p.name for p in children])
        for path in children:
            if path.name in omitted:
                continue
            if path.is_dir():
                scan(path)
            else:
                check(path.is_file(), f"unsupported input {path}")
                files[path.relative_to(root).as_posix()] = outputs.sha(outputs.read(path))

    scan(root)
    return files


def proposal(root, folder, paths):
    changes = {}
    diffs = {}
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
        if before == after:
            continue
        region = paths[rel]["region"]
        if region:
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


def inspect(root, index):
    groups = {}
    texts = {}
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


def run_checks(stage, index):
    # Keep stdout machine readable even for validators that log to stdout.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = verification.verify(stage, index, capture=True)
    checks = verification.inspect(stage, index(stage))[0]
    return rc, {k: c["state"] for k, c in checks.items()}


def validate(root, index, plan, patch, base):
    _, area = project.config(root)
    evidence = (area / "metadata/provenance/validators.json").relative_to(root).as_posix()
    result = {}
    with tempfile.TemporaryDirectory() as tmp:

        def copy(name):
            stage = Path(tmp).resolve() / name
            check(not stage.is_relative_to(root), "temporary directory inside project")
            shutil.copytree(root, stage, ignore=ignore)
            check(snapshot(stage) == base and inspect(stage, index) == plan, "staged inputs differ")
            return stage

        def variant(name, files):
            stage = copy(name)
            for rel, data in files.items():
                outputs.replace(ownership.destination(stage, rel), data)
            return stage

        def checked(stage):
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


def run(root, index, folder=None, accept=None, execute=False):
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
    token = outputs.sha(verification.encode(plan))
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
