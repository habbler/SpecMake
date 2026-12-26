"""Materialize tracked regular files from Git objects, without checkout or filters."""

from __future__ import annotations

import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

if __package__:
    from . import contracts as t
    from .vocabulary import check
else:
    import contracts as t
    from vocabulary import check


@contextmanager
def tree(root: t.Path, revision: str | None) -> t.Iterator[tuple[t.Path, str]]:
    if revision is None:
        yield root, "worktree"
        return

    def git(*args: str) -> bytes:
        p = subprocess.run(["git", *args], cwd=root, capture_output=True)
        check(
            p.returncode == 0,
            f"cannot read {revision}: {p.stderr.decode(errors='replace').strip()}",
        )
        return p.stdout

    check(revision and not revision.startswith("-"), "expected a Git revision")
    commit = (
        git("rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    )
    entries = git("ls-tree", "-rz", commit, "--", ".").split(b"\0")
    with tempfile.TemporaryDirectory(prefix="specmake-history-") as tmp:
        base = Path(tmp).resolve()
        # One process for all objects, with no executable input from the selected tree.
        with subprocess.Popen(
            ["git", "cat-file", "--batch"], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as blobs:
            assert blobs.stdin is not None and blobs.stdout is not None
            try:
                for entry in entries:
                    if not entry:
                        continue
                    header, raw_path = entry.split(b"\t", 1)
                    mode, kind, oid = header.split()
                    path = Path(raw_path.decode())
                    check(
                        mode in (b"100644", b"100755") and kind == b"blob",
                        f"unsupported symlink or submodule in history: {path}",
                    )
                    check(
                        not path.is_absolute()
                        and ".." not in path.parts
                        and ".git" not in path.parts
                        and ".build" not in path.parts,
                        f"unexpected tracked path {path}",
                    )
                    blobs.stdin.write(oid + b"\n")
                    blobs.stdin.flush()
                    response = blobs.stdout.readline().split()
                    check(
                        len(response) == 3 and response[:2] == [oid, b"blob"],
                        f"unavailable blob for {path}",
                    )
                    dest = base / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with dest.open("xb") as output:
                        remaining = int(response[2])
                        while remaining:
                            chunk = blobs.stdout.read(min(remaining, 1024 * 1024))
                            check(chunk, f"missing bytes for {path}")
                            output.write(chunk)
                            remaining -= len(chunk)
                    check(blobs.stdout.read(1) == b"\n", f"invalid Git object for {path}")
            finally:
                blobs.stdin.close()
                blobs.stdout.close()
            check(blobs.wait() == 0, "Git object reader failed")
        yield base, commit


def require_merged(root: t.Path) -> None:
    """Git may report a clean textual merge while duplicate IDs remain in different files."""
    if not any((p / ".git").exists() for p in (root, *root.parents)):
        return
    status = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "ls-files", "--unmerged", "-z", "--", "."],
        cwd=root,
        capture_output=True,
    )
    check(status.returncode == 0, "cannot inspect Git merge state")
    paths = {
        item.split(b"\t", 1)[1].decode(errors="replace")
        for item in status.stdout.split(b"\0")
        if item
    }
    check(not paths, f"unresolved Git merge {sorted(paths)}")


def check_markers(path: t.Path, data: bytes) -> None:
    if b"<<<<<<<" not in data:
        return
    state = 0
    for line in data.splitlines():
        if re.fullmatch(rb"<{7,}(?: .*)?", line):
            state = 1
        elif state == 1 and re.fullmatch(rb"={7,}", line):
            state = 2
        elif state == 2 and re.fullmatch(rb">{7,}(?: .*)?", line):
            raise ValueError(f"unresolved merge markers in {path}")
