"""FM-47: isolated project-owned mutation campaigns and offline admission."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

if __package__:
    from . import project, hook_activation, records, revisions
else:
    import project
    import hook_activation
    import records
    import revisions

RECEIPT = "metadata/provenance/mutation.json"
OUTCOMES = {"killed", "survived", "static", "formal", "propagation", "preserved", "equivalent"}


def policy(root: Path) -> dict[str, Any] | None:
    options = project.config(root)[0].get("mutation")
    if options is None:
        return None
    if not isinstance(options, dict) or set(options) != {"policy"}:
        raise ValueError("mutation: specify a project policy file")
    data = records.load(project.local(root, options["policy"]))
    if type(data.get("version")) is not int or data["version"] != 1:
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
        if not key.strip() or not isinstance(case, dict) or not all(isinstance(case.get(k), str) and case[k].strip()
                for k in ("subject", "kind", "target", "operator", "path")):
            raise ValueError(f"mutation: invalid case {key}")
        project.local(root, case["path"])
        if not isinstance(case.get("old"), str) or not case["old"] or not isinstance(case.get("new"), str) or case["old"] == case["new"]:
            raise ValueError(f"mutation: case {key} needs an independent nontrivial substitution")
        for field in ("control", "expected"):
            observation = case.get(field)
            if not isinstance(observation, dict) or not isinstance(observation.get("outcome"), str):
                raise ValueError(f"mutation: missing {field} observation for {key}")
        if case["control"]["outcome"] != "pass":
            raise ValueError(f"mutation: case {key} needs a passing control")
        if case["expected"]["outcome"] not in OUTCOMES - {"survived"}:
            raise ValueError(f"mutation: invalid expected outcome for {key}")
        if case["expected"]["outcome"] == "equivalent" and not case.get("rationale"):
            raise ValueError(f"mutation: equivalence needs reviewed rationale for {key}")
        if not isinstance(case.get("covers"), list) or not case["covers"] or not all(
                isinstance(p, str) and p for p in case["covers"]):
            raise ValueError(f"mutation: missing coverage selectors for {key}")
        command(case.get("check"), root, root)
    command(data.get("mutator"), root, root)
    for field in ("exclusions", "retirements"):
        reasons = data.get(field, {})
        if not isinstance(reasons, dict) or not all(isinstance(k, str) and k.strip() and isinstance(v, str) and v.strip()
                                                    for k, v in reasons.items()):
            raise ValueError(f"mutation: {field} require identities and rationale")
    if set(data.get("retirements", {})) & set(cases):
        raise ValueError("mutation: retired case is still required")
    return data


def command(value: object, controller: Path, tree: Path) -> list[str]:
    if not isinstance(value, list) or not value or not all(isinstance(s, str) and s for s in value):
        raise ValueError("mutation: expected nonempty command array")
    return [s.replace("{python}", sys.executable).replace("{controller}", str(controller)).replace("{tree}", str(tree))
            for s in value]


def inputs(root: Path) -> dict[str, str]:
    result = {}
    for file in sorted(root.rglob("*")):
        relative = file.relative_to(root)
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
        return records.parse("mutation response", result.stdout), ""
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


def admission_scope(data: dict[str, Any] | None, old: dict[str, Any] | None,
                    before: dict[str, str], after: dict[str, str]) -> tuple[list[str], list[str]]:
    """Require a policy for changed inputs and a full campaign for policy revisions."""
    if data is None:
        if old is not None:
            return [], ["mutation: existing policy removed"]
        if before != after:
            return [], ["mutation: missing project policy for changed inputs"]
        return [], []
    if old is not None:
        removed = set(old["cases"]) - set(data["cases"]) - set(data.get("retirements", {}))
        if removed:
            return [], [f"mutation: required case {key} removed without reviewed rationale" for key in sorted(removed)]
    required, uncovered = selected(data, before, after)
    if old != data:
        required = sorted(data["cases"])
    return required, [f"mutation: no required case or reviewed exclusion for {path}" for path in uncovered]


def violations(root: Path, base: Path | None) -> list[str]:
    data = policy(root)
    old = policy(base) if base is not None and (base / "specmake.toml").is_file() else None
    after = inputs(root)
    before = inputs(base) if base is not None else {}
    required, errors = admission_scope(data, old, before, after)
    if errors:
        return errors
    path = root / RECEIPT
    prior_path = base / RECEIPT if base is not None else None
    prior_bytes = prior_path.read_bytes() if prior_path is not None and prior_path.is_file() else None
    current_bytes = path.read_bytes() if path.is_file() else None
    if current_bytes != prior_bytes and not required:
        if data is None:
            return ["mutation: missing project policy for evidence change"]
        if prior_bytes is None:
            required = sorted(data["cases"])
        else:
            prior = records.parse(RECEIPT, prior_bytes).get("required")
            if not isinstance(prior, list) or not all(isinstance(k, str) for k in prior):
                return ["mutation: malformed prior evidence"]
            required = sorted(set(prior) & data["cases"].keys()) or sorted(data["cases"])
    if not required or data is None:
        return []
    if current_bytes is None:
        return ["mutation: missing evidence; run specmake mutation run"]
    receipt = records.parse(path, current_bytes)
    recorded = receipt.get("required")
    results = receipt.get("results")
    if (type(receipt.get("version")) is not int or receipt["version"] != 1 or receipt.get("inputs") != after
            or not isinstance(recorded, list) or not all(isinstance(k, str) for k in recorded)
            or len(recorded) != len(set(recorded)) or not set(required) <= set(recorded)
            or not set(recorded) <= set(data["cases"]) or not isinstance(results, dict)
            or set(results) != set(recorded)):
        return ["mutation: stale or incomplete evidence"]
    fingerprints = set()
    for key in recorded:
        result = results[key]
        case = data["cases"][key]
        if (not isinstance(result, dict) or result.get("matched") is not True or result.get("control") != case["control"]
                or result.get("actual") != case["expected"] or result.get("outcome") != case["expected"]["outcome"]):
            return [f"mutation: required case {key} did not match ({case['subject']})"]
        expected = {"id": key, "path": case["path"], "old": case["old"], "new": case["new"]}
        if result.get("mutation") != expected:
            return [f"mutation: required descriptor {key} differs"]
        source = project.local(root, case["path"]).read_bytes()
        old_bytes, new_bytes = case["old"].encode(), case["new"].encode()
        digests = [hashlib.sha256(source).hexdigest(), hashlib.sha256(source.replace(old_bytes, new_bytes, 1)).hexdigest()]
        fingerprint = (case["path"], *digests)
        if source.count(old_bytes) != 1 or result.get("digests") != digests or fingerprint in fingerprints:
            return [f"mutation: required mutation {key} has invalid or duplicate artifact digests"]
        fingerprints.add(fingerprint)
    summary = summarize(data, recorded, results, [])
    if receipt.get("summary") != summary or not summary["passed"]:
        return ["mutation: inconsistent or failing campaign summary"]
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
            old = policy(previous) if base and (previous / "specmake.toml").is_file() else None
            required, errors = admission_scope(data, old, inputs(previous) if base else {}, inputs(snapshot))
            if errors:
                raise ValueError("\n".join(errors))
            prior_receipt = previous / RECEIPT if base else None
            current_receipt = snapshot / RECEIPT
            prior_bytes = prior_receipt.read_bytes() if prior_receipt is not None and prior_receipt.is_file() else None
            current_bytes = current_receipt.read_bytes() if current_receipt.is_file() else None
            full = full or (not required and prior_bytes != current_bytes)
        if full:
            required = sorted(data["cases"])
        if not required:
            print("mutation: no applicable staged changes; existing evidence retained")
            return 0
        receipt = campaign(snapshot, data, required, [])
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
