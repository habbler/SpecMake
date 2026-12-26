"""Guarded file replacement shared by reports, agent workflows and receipts."""

from __future__ import annotations

if __package__:
    from . import contracts as t
else:
    import contracts as t
import hashlib
import os
import tempfile
from pathlib import Path


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path: t.Path) -> bytes | None:
    if path.is_symlink() or path.absolute() != path.resolve():
        raise ValueError(f"unsafe destination {path}")
    return path.read_bytes() if path.exists() else None


def replace(path: t.Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".specmake-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.chmod(name, (path.stat().st_mode & 0o777) if path.exists() else 0o644)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class Batch(dict[Path, bytes]):
    """Keep the original bytes with a plan. Never overwrite an unexpected edit."""
    def __init__(self) -> None:
        super().__init__()
        self.before: dict[Path, bytes | None] = {}
        self.conflicts: list[Path] = []

    def add(self, path: t.Path, data: bytes, original: bytes | None, conflict: bool = False) -> None:
        if original != data:
            self[path] = data
            self.before[path] = original
            if conflict:
                self.conflicts.append(path)

    def apply(self) -> None:
        if self.conflicts:
            raise ValueError("protected or edited output: " + ", ".join(map(str, self.conflicts)))
        for path in self:
            if read(path) != self.before[path]:
                raise ValueError(f"concurrent edit: {path}")
        written = []
        try:
            for path, data in self.items():
                if read(path) != self.before[path]:
                    raise ValueError(f"concurrent edit: {path}")
                replace(path, data)
                written.append(path)
        except (OSError, ValueError):
            for path in reversed(written):
                if read(path) == self[path]:
                    original = self.before[path]
                    if original is None:
                        path.unlink()
                    else:
                        replace(path, original)
            raise


def report(
    target: t.Record,
    rendered: bytes,
    original: bytes | None,
    prior: t.Record,
) -> tuple[bytes, str, bool]:
    """Return candidate bytes, digest of owned bytes, and any write conflict."""
    mode = target.get("ownership", "generated")
    if mode in ("authored", "external"):
        return rendered, sha(rendered), True
    if mode not in ("generated", "mixed"):
        raise ValueError(f"unknown ownership {mode}")
    old = prior.get("sha256")
    same = (prior.get("target", {}).get("output") == target["output"] and
            prior.get("target", {}).get("ownership", "generated") == mode)
    if mode == "generated":
        return rendered, sha(rendered), original is not None and (not same or sha(original) != old)
    start, end = b"<!-- specmake:start -->\n", b"<!-- specmake:end -->"
    if (not target["output"].endswith((".md", ".html")) or original is None
            or original.count(start) != 1 or original.count(end) != 1
            or start in rendered or end in rendered):
        raise ValueError("mixed output needs one existing, unambiguous marker pair")
    head, _, rest = original.partition(start)
    section, sep, tail = rest.partition(end)
    if not sep:
        raise ValueError("reversed mixed output markers")
    conflict = (not same or sha(section) != old) if prior else bool(section)
    return head + start + rendered + end + tail, sha(rendered), conflict
