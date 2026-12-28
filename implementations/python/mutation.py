"""FM-47: isolated project-owned mutation campaigns and offline admission."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import platform
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Any

if __package__:
    from . import project, hook_activation, revisions
else:
    import project
    import hook_activation
    import revisions

RECEIPT = "metadata/provenance/mutation.json"
OUTCOMES = {"killed", "survived", "static", "formal", "propagation", "preserved", "equivalent"}


def policy(root: Path) -> dict[str, Any] | None:
    options = project.config(root)[0].get("mutation")
    if options is None:
        return None
    if not isinstance(options, dict) or set(options) != {"policy"}:
        raise ValueError("mutation: specify a project policy file")
    data = json.loads(project.local(root, options["policy"]).read_text("utf8"))
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("mutation: expected policy version 1")
    if type(data.get("timeout")) is not int or data["timeout"] <= 0:
        raise ValueError("mutation: positive timeout required")
    threshold = data.get("minimum_score")
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or not 0 <= threshold <= 1:
        raise ValueError("mutation: minimum_score must be between zero and one")
    cases = data.get("cases")
    if not isinstance(cases, dict) or not cases:
        raise ValueError("mutation: independently required cases missing")
    for key, case in cases.items():
        if not isinstance(case, dict) or not all(isinstance(case.get(k), str) and case[k].strip()
                for k in ("subject", "kind", "target", "operator", "path")):
            raise ValueError(f"mutation: invalid case {key}")
        project.local(root, case["path"])
        if not isinstance(case.get("old"), str) or not case["old"] or not isinstance(case.get("new"), str) or case["old"] == case["new"]:
            raise ValueError(f"mutation: case {key} needs an independent nontrivial substitution")
        for field in ("control", "expected"):
            observation = case.get(field)
            if not isinstance(observation, dict) or not isinstance(observation.get("outcome"), str):
                raise ValueError(f"mutation: missing {field} observation for {key}")
        if case["expected"]["outcome"] not in OUTCOMES - {"survived"}:
            raise ValueError(f"mutation: invalid expected outcome for {key}")
        if case["expected"]["outcome"] == "equivalent" and not case.get("rationale"):
            raise ValueError(f"mutation: equivalence needs reviewed rationale for {key}")
        if not isinstance(case.get("covers"), list) or not case["covers"] or not all(
                isinstance(p, str) and p for p in case["covers"]):
            raise ValueError(f"mutation: missing coverage selectors for {key}")
        command(case.get("check"), root, root)
    command(data.get("mutator"), root, root)
    exclusions = data.get("exclusions", {})
    if not isinstance(exclusions, dict) or not all(isinstance(k, str) and k and isinstance(v, str) and v.strip()
                                                  for k, v in exclusions.items()):
        raise ValueError("mutation: exclusions require path patterns and rationale")
    return data


def command(value: object, controller: Path, tree: Path) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(s, str) and s for s in value):
        raise ValueError("mutation: expected nonempty command array")
    return [s.replace("{controller}", str(controller)).replace("{tree}", str(tree)) for s in value]


def inputs(root: Path) -> dict[str, str]:
    result = {}
    for file in sorted(root.rglob("*")):
        relative = file.relative_to(root)
        if any(part in (".git", ".build", "__pycache__") for part in relative.parts):
            continue
        if relative.as_posix() == RECEIPT:
            continue
        if file.is_symlink():
            raise ValueError(f"mutation: unsupported symlink {relative}")
        if file.is_file():
            result[relative.as_posix()] = hashlib.sha256(file.read_bytes()).hexdigest()
    return result


def selected(data: dict[str, Any], before: dict[str, str], after: dict[str, str]) -> tuple[list[str], list[str]]:
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    cases = data["cases"]
    required = set()
    uncovered = []
    for path in sorted(changed):
        matches = {key for key, case in cases.items() if any(fnmatch.fnmatchcase(path, pattern)
                                                            for pattern in case["covers"])}
        if matches:
            required.update(matches)
        elif not any(fnmatch.fnmatchcase(path, p) for p in data.get("exclusions", {})):
            uncovered.append(path)
    return sorted(required), uncovered


def invoke(argv: list[str], cwd: Path, request: object, timeout: int) -> tuple[object, str]:
    try:
        result = subprocess.run(argv, cwd=cwd, input=json.dumps(request), text=True,
                                capture_output=True, timeout=timeout, check=False)
        if result.returncode:
            return None, f"runner error ({result.returncode})"
        return json.loads(result.stdout), ""
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except (OSError, ValueError) as exc:
        return None, f"runner error: {exc}"


def substitute(tree: Path, case: dict[str, Any], mutant: object) -> tuple[str, str]:
    if not isinstance(mutant, dict) or set(mutant) != {"id", "path", "old", "new"} or mutant["path"] != case["path"]:
        raise ValueError("invalid mutation descriptor")
    old, new = mutant["old"], mutant["new"]
    if not isinstance(old, str) or not isinstance(new, str) or not old or old == new:
        raise ValueError("no-op or invalid mutation")
    if old != case["old"] or new != case["new"]:
        raise ValueError("mutation differs from independently required fault")
    path = project.local(tree, case["path"])
    source = path.read_bytes().decode("utf8")
    if source.count(old) != 1:
        raise ValueError("mutation must match exactly once")
    changed = source.replace(old, new, 1)
    path.write_bytes(changed.encode("utf8"))
    return hashlib.sha256(source.encode()).hexdigest(), hashlib.sha256(changed.encode()).hexdigest()


def summarize(data: dict[str, Any], required: list[str], results: dict[str, Any], uncovered: list[str]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    kinds: dict[str, dict[str, int]] = {}
    for key in required:
        result = results.get(key, {})
        outcome = result.get("outcome", "missing")
        counts[outcome] = counts.get(outcome, 0) + 1
        kind = data["cases"][key]["kind"]
        group = kinds.setdefault(kind, {"required": 0, "executed": 0, "matched": 0})
        group["required"] += 1
        group["executed"] += int("actual" in result)
        group["matched"] += int(result.get("matched") is True)
    kills, survivors = counts.get("killed", 0), counts.get("survived", 0)
    score = kills / (kills + survivors) if kills + survivors else None
    passed = not uncovered and all(results.get(key, {}).get("matched") is True for key in required)
    passed = passed and (score is None or score >= data["minimum_score"])
    return {"counts": counts, "kinds": kinds, "dynamic_score": score, "passed": passed, "uncovered": uncovered}


def campaign(root: Path, data: dict[str, Any], required: list[str], uncovered: list[str]) -> dict[str, Any]:
    start = time.monotonic()
    original = inputs(root)
    results: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="specmake-mutation-") as temp:
        folder = Path(temp)
        controller = folder / "controller"
        shutil.copytree(root, controller)
        plugin = folder / "plugin"
        shutil.copytree(root, plugin)
        emitted, error = invoke(command(data["mutator"], plugin, plugin), plugin,
                                {"version": 1, "cases": {key: data["cases"][key] for key in required}}, data["timeout"])
        mutants: dict[str, Any] = {}
        if error or not isinstance(emitted, dict) or emitted.get("version") != 1 or not isinstance(emitted.get("mutants"), list):
            error = error or "invalid mutator response"
        else:
            for mutant in emitted["mutants"]:
                key = mutant.get("id") if isinstance(mutant, dict) else None
                if not isinstance(key, str) or key not in required or key in mutants:
                    error = "unknown or duplicate mutant ID"
                    break
                mutants[key] = mutant
        fingerprints = set()
        for key in required:
            case = data["cases"][key]
            if error or key not in mutants:
                results[key] = {"outcome": "missing", "diagnostic": error or "required mutant omitted"}
                continue
            tree = folder / "trial"
            shutil.copytree(root, tree)
            request = {"version": 1, "id": key, "subject": case["subject"]}
            control, failure = invoke(command(case["check"], controller, tree), tree, request, data["timeout"])
            shutil.rmtree(tree)
            if failure or control != case["control"]:
                results[key] = {"outcome": "inconclusive", "control": control, "diagnostic": failure or "failed control"}
                continue
            shutil.copytree(root, tree)
            try:
                digests = substitute(tree, case, mutants[key])
                fingerprint = (case["path"], *digests)
                if fingerprint in fingerprints:
                    raise ValueError("duplicate mutation")
                fingerprints.add(fingerprint)
            except (ValueError, OSError) as exc:
                results[key] = {"outcome": "invalid", "diagnostic": str(exc)}
            else:
                actual, failure = invoke(command(case["check"], controller, tree), tree, request, data["timeout"])
                matched = not failure and actual == case["expected"]
                outcome = case["expected"]["outcome"] if matched else "inconclusive"
                if not matched and not failure and (actual == case["control"] or
                        isinstance(actual, dict) and actual.get("outcome") == "survived") and case["expected"]["outcome"] == "killed":
                    outcome = "survived"
                results[key] = {"outcome": outcome, "control": control, "actual": actual,
                                "matched": matched, "diagnostic": failure, "digests": list(digests), "mutation": mutants[key]}
            finally:
                shutil.rmtree(tree)
    return {"version": 1, "inputs": original, "required": required, "results": results,
            "environment": {"python": platform.python_version(), "platform": platform.platform()},
            "summary": summarize(data, required, results, uncovered), "seconds": round(time.monotonic() - start, 3)}


def violations(root: Path, base: Path | None) -> list[str]:
    data = policy(root)
    old = policy(base) if base is not None and (base / "specmake.toml").is_file() else None
    if data is None:
        return ["mutation: existing policy removed"] if old is not None else []
    after = inputs(root)
    before = inputs(base) if base is not None else {}
    required, uncovered = selected(data, before, after)
    if uncovered:
        return [f"mutation: no required case or reviewed exclusion for {path}" for path in uncovered]
    if old != data:
        required = sorted(data["cases"])
    if not required:
        return []
    path = root / RECEIPT
    if not path.is_file():
        return ["mutation: missing evidence; run specmake mutation run"]
    receipt = json.loads(path.read_text("utf8"))
    if not isinstance(receipt, dict) or receipt.get("version") != 1 or receipt.get("inputs") != after or not set(required) <= set(receipt.get("required", [])):
        return ["mutation: stale or incomplete evidence"]
    results = receipt.get("results", {})
    for key in required:
        result = results.get(key, {})
        case = data["cases"][key]
        if (result.get("matched") is not True or result.get("control") != case["control"]
                or result.get("actual") != case["expected"] or result.get("outcome") != case["expected"]["outcome"]):
            return [f"mutation: required case {key} did not match ({case['subject']})"]
        expected = {"id": key, "path": case["path"], "old": case["old"], "new": case["new"]}
        if result.get("mutation") != expected:
            return [f"mutation: required descriptor {key} differs"]
        source = project.local(root, case["path"]).read_bytes()
        old_bytes, new_bytes = case["old"].encode(), case["new"].encode()
        digests = [hashlib.sha256(source).hexdigest(), hashlib.sha256(source.replace(old_bytes, new_bytes, 1)).hexdigest()]
        if source.count(old_bytes) != 1 or result.get("digests") != digests:
            return [f"mutation: required mutation {key} has invalid artifact digests"]
    return []


def run(root: Path, base: str | None, full: bool) -> int:
    """Execute a trusted campaign on the staged index, excluding the receipt."""
    with tempfile.TemporaryDirectory(prefix="specmake-mutation-index-") as tmp:
        snapshot = Path(tmp).resolve()
        tree = hook_activation.git(root, "write-tree")
        entries = hook_activation.git(root, "ls-tree", "-rz", tree).split("\0")
        if any(not entry.startswith(("100644 blob ", "100755 blob ")) for entry in entries if entry):
            raise ValueError("mutation: expected regular tracked files")
        hook_activation.git(root, "checkout-index", "--all", "--prefix=" + str(snapshot) + "/")
        data = policy(snapshot)
        if data is None:
            raise ValueError("mutation: missing project policy")
        if base is None and subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"],
                                           cwd=root, stdout=subprocess.DEVNULL).returncode == 0:
            base = "HEAD"
        with revisions.tree(root, base) as (previous, _):
            required, uncovered = selected(data, inputs(previous) if base else {}, inputs(snapshot))
            full = full or base is None or policy(previous) != data
        if full:
            required = sorted(data["cases"])
        receipt = campaign(snapshot, data, required, uncovered)
        if hook_activation.git(root, "write-tree") != tree:
            raise ValueError("mutation: index changed during campaign")
        path = project.local(root, RECEIPT)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as output:
            json.dump(receipt, output, indent=2, sort_keys=True)
            output.write("\n")
        Path(output.name).replace(path)
        print(json.dumps(receipt["summary"], indent=2, sort_keys=True))
        return int(not receipt["summary"]["passed"])
