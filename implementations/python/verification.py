"""Explicit project validators. No subprocess is started during indexing or reporting."""
import json
import shlex
import subprocess
import sys

if __package__:
    from . import records
    from . import project, outputs
else:
    import records
    import project, outputs


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def inspect(root, rows):
    cfg, area = project.config(root)
    path = project.local(area, "metadata/provenance/validators.json")
    original = outputs.read(path)
    saved = records.parse(path,original) if original is not None else {}
    checks = {}
    for name, spec in cfg.get("validators", {}).items():
        if not isinstance(spec, dict) or set(spec) - {"command", "kind", "subjects", "inputs", "timeout", "version"}:
            raise ValueError(f"invalid validator {name}")
        cmd = spec.get("command")
        if isinstance(cmd, str):
            cmd = shlex.split(cmd)
        timeout = spec.get("timeout", 300)
        if (not isinstance(cmd, list) or not cmd or not all(isinstance(s, str) and s for s in cmd)
                or type(timeout) is not int or timeout < 1):
            raise ValueError(f"invalid command or timeout for {name}")
        subjects = spec.get("subjects", [r["id"] for r in rows])
        patterns = spec.get("inputs", [])
        if not all(isinstance(a, list) and all(isinstance(x, str) for x in a)
                   for a in (subjects, patterns)) or not (subjects or patterns):
            raise ValueError(f"declare subjects or inputs for {name}")
        scope = project.closure(rows, subjects)
        files = {}
        for pattern in patterns:
            project.local(root, pattern)
            for file in sorted(root.glob(pattern)):
                if file.is_file():
                    rel = file.relative_to(root).as_posix()
                    files[rel] = outputs.sha(project.local(root, rel).read_bytes())
        fingerprint = outputs.sha(encode([spec, scope, files]))
        receipt = saved.get(name, {})
        state = ("missing" if not receipt else "stale" if receipt.get("inputs") != fingerprint
                 else receipt.get("result", "unknown"))
        checks[name] = dict(state=state, scope=scope, fingerprint=fingerprint,
                            cmd=[sys.executable if a == "{python}" else a for a in cmd],
                            timeout=timeout, spec=spec)
    return checks, path, original, saved


def verify(root, index, subject=None, affected=False):
    checks, path, original, saved = inspect(root, index(root))
    selected = {n: c for n, c in checks.items() if not subject or subject in c["scope"]}
    if not selected:
        raise ValueError("no configured validator covers this selection")
    failed = False
    for name, check in selected.items():
        if affected and check["state"] == "passed":
            print(name, "current")
            continue
        print("running", name, flush=True)
        try:
            code = subprocess.run(check["cmd"], cwd=root, timeout=check["timeout"],
                                  shell=False, check=False).returncode
            result = "passed" if code == 0 else "failed"
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(name, exc, file=sys.stderr)
            code, result = None, "unknown"
        failed |= result != "passed"
        saved[name] = dict(inputs=check["fingerprint"], result=result, exit_code=code,
                           validator=check["spec"], artifacts=list(check["scope"]))
        print(name, result)
    fresh, new_path, _, _ = inspect(root, index(root))
    if new_path != path or checks != fresh:
        raise ValueError("inputs changed during validation, discarding results")
    batch = outputs.Batch()
    batch.add(path, encode({k: v for k, v in saved.items() if k in checks}), original)
    batch.apply()
    return int(failed)
