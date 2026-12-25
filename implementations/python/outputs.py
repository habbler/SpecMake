"""Guarded file replacement shared by reports, agent workflows and receipts."""
import hashlib
import os
from pathlib import Path
import tempfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    if path.is_symlink() or path.absolute() != path.resolve():
        raise ValueError(f"unsafe destination {path}")
    return path.read_bytes() if path.exists() else None


def replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".specmake-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.chmod(name, (path.stat().st_mode & 0o777) if path.exists() else 0o644)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class Batch(dict):
    """Keep the original bytes with a plan. Never overwrite an unexpected edit."""
    def __init__(self):
        super().__init__()
        self.before = {}
        self.conflicts = []

    def add(self, path, data, original, conflict=False):
        if original != data:
            self[path] = data
            self.before[path] = original
            if conflict:
                self.conflicts.append(path)

    def apply(self):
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
                    if self.before[path] is None:
                        path.unlink()
                    else:
                        replace(path, self.before[path])
            raise


def report(target, rendered, original, prior):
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
