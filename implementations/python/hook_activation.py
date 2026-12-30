"""FR-29. Inspect Git's effective hook without running existing scripts."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

if __package__:
    from . import project
else:
    import project


def git(root: Path, *args: str, optional: bool = False) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if optional and result.returncode == 1:
        return ""
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Git hook inspection failed")
    return result.stdout.rstrip("\n")


def launcher() -> list[str]:
    if __package__ == "specmake":
        return [sys.executable, "-m", "specmake.specmake"]
    return [sys.executable, str(Path(__file__).with_name("specmake.py").resolve())]


def framework(root: Path) -> bool:
    expected = project.config(root)[0]["project"].get("framework_hook_sha256")
    if expected is None:
        return False
    gate = project.local(root, ".githooks/pre-commit")
    if not gate.is_file() or hashlib.sha256(gate.read_bytes()).hexdigest() != expected:
        raise ValueError("missing or changed framework hook")
    return True


def activation(root: Path, operation: str) -> str:
    """Return a diagnostic for inactive Git enforcement, otherwise the empty string."""
    if not (root / ".git").exists():
        return "" if operation in ("init", "check", "build") else "outside a Git project root"
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        return "unexpected Git project root"
    path = Path(git(root, "rev-parse", "--path-format=absolute", "--git-path", "hooks/pre-commit"))
    native = framework(root)
    script = ("#!/bin/sh\nexec " + shlex.join([*launcher(), "hooks", "run"]) + "\n").encode()
    if not path.exists() and not path.is_symlink() and operation in ("init", "install"):
        default = root / ".git/hooks/pre-commit"
        if (path == default and path.resolve() == default and
                not git(root, "config", "--get", "core.hooksPath", optional=True)):
            path.parent.mkdir(exist_ok=True)
            with path.open("xb") as stream:
                stream.write(script)
            path.chmod(0o755)
    if path.is_symlink() or not path.is_file() or not os.access(path, os.X_OK):
        return f"missing or disabled {path}"
    raw = path.read_bytes()
    if raw == script or (native and path == root / ".githooks/pre-commit"):
        return ""
    digest = hashlib.sha256(os.fsencode(path) + b"\0" + raw).hexdigest()
    key = "specmake.reviewedHook"
    if operation == "register":
        if not any(line.strip() in (b"specmake hooks run || exit $?", b"exec specmake hooks run")
                   for line in raw.splitlines()):
            return "review the manager and add a failure-propagating specmake hooks run line"
        git(root, "config", "--local", key, digest)
    if git(root, "config", "--local", "--get", key, optional=True) != digest:
        return f"unrecognized {path}. Preserve it and follow the manager instructions in USING.md"
    return ""


def enforce(root: Path, operation: str) -> int:
    try:
        reason = activation(root, operation)
    except (OSError, ValueError) as exc:
        reason = str(exc)
    if reason:
        warn = operation in ("init", "build")
        level = "warning" if warn else "error"
        print(f"{level}: pre-commit inactive ({reason}). See specmake hooks install or register.",
              file=sys.stderr)
        return 0 if warn else 1
    if operation in ("status", "install", "register"):
        print("SpecMake pre-commit active")
    return 0


def run(root: Path, base: str | None = None) -> int:
    """Run the project check on the index, including before the first commit."""
    if not (root / ".git").exists() or Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("run hooks from the Git project root")
    if framework(root):
        return subprocess.run(["sh", ".githooks/pre-commit", *([] if base is None else [base])], cwd=root).returncode
    tree = git(root, "write-tree")
    if any(not entry.startswith(("100644 blob ", "100755 blob "))
           for entry in git(root, "ls-tree", "-rz", tree).split("\0") if entry):
        raise ValueError("staged check requires regular tracked files")
    with tempfile.TemporaryDirectory() as tmp:
        git(root, "checkout-index", "--all", "--prefix=" + Path(tmp).resolve().as_posix() + "/")
        candidate = Path(tmp).resolve()
        if __package__:
            from . import mutation, relevance_gate, revisions, specmake
        else:
            import mutation
            import relevance_gate
            import revisions
            import specmake
        if base is None and subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"],
                                           cwd=root, stdout=subprocess.DEVNULL).returncode == 0:
            base = "HEAD"
        with revisions.tree(root, base) as (previous, _):
            errors = mutation.violations(candidate, previous if base else None)
            if "relevance" in project.config(candidate)[0]:
                errors.extend(relevance_gate.violations(candidate, specmake.index, previous if base else None))
        if errors:
            raise ValueError("\n".join(errors))
        result = subprocess.run([*launcher(), "--project", tmp, "check"], cwd=root)
    if git(root, "write-tree") != tree:
        raise ValueError("index changed during staged check")
    return result.returncode
