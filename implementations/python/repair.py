"""Explicit trials for trusted checkouts and trusted replacement source files."""

from __future__ import annotations

import difflib
import shutil
import tempfile
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import outputs, project, verification
    from .controlled import ignore
    from .vocabulary import check
else:
    import contracts as t
    import outputs
    import project
    import verification
    from controlled import ignore
    from vocabulary import check


def boundary(root: t.Path, index: t.Index, key: str) -> tuple[t.Path, t.Strings]:
    cfg, area = project.config(root)
    check(
        not (area / "metadata/implementations.json").exists(),
        "use repair preview for managed outputs",
    )
    rel = cfg.get("files", {}).get(key)
    check(key.startswith("SRC-") and rel, "select an existing SRC- implementation")
    path = project.local(root, rel)
    check(
        path.is_file()
        and len([n for n in cfg["files"].values() if project.local(root, n) == path]) == 1
        and path.stat().st_nlink == 1,
        "destination must be an unshared source file",
    )
    checks = verification.inspect(root, index(root))[0]
    check(
        any(
            key in c["scope"] and any(k.startswith("TEST-") for k in c["scope"])
            for c in checks.values()
        ),
        "need a validator covering source and independent tests",
    )
    return path, {n: c["fingerprint"] for n, c in checks.items()}


def run(root: t.Path, index: t.Index, key: str, candidate: t.Path, accept: str | None = None) -> int:
    path, inputs = boundary(root, index, key)
    original = outputs.read(path)
    replacement = outputs.read(candidate.resolve())
    if replacement is None or original is None:
        raise ValueError("missing candidate or source")
    if original == replacement:
        print("No changes")
        return 0
    rel = path.relative_to(root)
    token = outputs.sha(
        verification.encode(
            [key, rel.as_posix(), inputs, outputs.sha(original), outputs.sha(replacement)]
        )
    )
    check(accept is None or token == accept, "stale repair preview")
    print(
        "".join(
            difflib.unified_diff(
                original.decode().splitlines(True),
                replacement.decode().splitlines(True),
                "a/" + str(rel),
                "b/" + str(rel),
            )
        )
    )

    # Never carry Git metadata, stale bytecode, or links back into the original tree.
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve() / "trial"
        shutil.copytree(root, stage, ignore=ignore)
        check(
            boundary(stage, index, key) == (stage / rel, inputs),
            "trial copy differs from declared inputs",
        )
        (stage / rel).write_bytes(replacement)
        if verification.verify(stage, index):
            print("Trial rejected")
            return 1
        check(outputs.read(stage / rel) == replacement, "candidate changed in trial")
    check(
        boundary(root, index, key) == (path, inputs) and outputs.read(path) == original,
        "repair inputs changed during trial",
    )
    if accept is None:
        print("Trial passed. Review diff before --accept", token)
    else:
        batch = outputs.Batch()
        batch.add(path, replacement, original)
        batch.apply()
        print("Replaced", key, "only. Verify and review the changed checkout separately.")
    return 0
