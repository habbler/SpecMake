"""Offline bootstrap for the SpecMake repository. Python 3.10+."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3

ROOT = Path(__file__).resolve().parents[2]
HEADING = re.compile(rb"^## ([A-Z]+-[0-9]+) ([^\r\n]+)", re.M)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def fragments(path, data):
    headings = list(HEADING.finditer(data))
    for i, match in enumerate(headings):
        start = match.start()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(data)
        body = data[start:end]
        text = body.decode()
        yield (match[1].decode(), match[2].decode(), path, start, end,
               data.count(b"\n", 0, start) + 1, data[:start].decode()[-48:],
               text[:64], text[-64:], data[end:].decode()[:48], digest(body))


def index(root):
    cache = root / ".build"
    cache.mkdir(exist_ok=True)
    db = sqlite3.connect(cache / "index.sqlite")
    try:
        with db:
            db.execute("BEGIN")
            db.execute("DROP TABLE IF EXISTS artifact")
            db.execute("""CREATE TABLE artifact(
                id TEXT PRIMARY KEY, title, path, start_byte, end_byte,
                start_line, prefix, opening, closing, suffix, digest)""")
            for folder in ("specifications", "architecture", "rules", "tests/abstract"):
                for file in sorted((root / folder).rglob("*.md")):
                    for row in fragments(file.relative_to(root).as_posix(), file.read_bytes()):
                        try:
                            db.execute("INSERT INTO artifact VALUES (?,?,?,?,?,?,?,?,?,?,?)", row)
                        except sqlite3.IntegrityError as exc:
                            raise ValueError(f"duplicate ID {row[0]} in {file}") from exc
            links = json.loads((root / "metadata/dependencies/trace.json").read_text("utf8"))
            rows = db.execute("SELECT id,title,path,digest FROM artifact ORDER BY id").fetchall()
            missing = (set(links) | {v for vs in links.values() for v in vs}) - {r[0] for r in rows}
            if missing:
                raise ValueError(f"unknown IDs {sorted(missing)}")
            db.execute("DROP TABLE IF EXISTS trace")
            db.execute("CREATE TABLE trace(consumer, producer, PRIMARY KEY(consumer,producer))")
            db.executemany("INSERT INTO trace VALUES (?,?)",
                           [(k, v) for k, vs in links.items() for v in vs])
            return [dict(id=k, title=t, path=p, digest=h, depends=sorted(links.get(k, [])))
                    for k, t, p, h in rows]
    finally:
        db.close()


def render(fmt, rows):
    if fmt == "json":
        return encode(rows)
    if fmt != "markdown":
        raise ValueError(f"unsupported format {fmt}")
    lines = ["# SpecMake catalog", "", "Generated from identified sections. Edit the sources.", "",
             "| ID | Section | Depends on |", "|---|---|---|"]
    for row in rows:
        title = row["title"].replace("|", "&#124;")
        lines.append(f"| {row['id']} | [{title}](../{row['path']}) | {', '.join(row['depends'])} |")
    return ("\n".join(lines) + "\n").encode()


def plan(root):
    rows = index(root)
    outputs = {}
    receipts = {}
    for file in sorted((root / "targets").glob("*.json")):
        target = json.loads(file.read_text("utf8"))
        name = target["output"]
        if not re.fullmatch(r"[a-z0-9_-]+\.(md|json)", name) or name in outputs:
            raise ValueError(f"invalid or conflicting output {name}")
        data = render(target["format"], rows)
        outputs[name] = data
        receipts[file.stem] = dict(target=target, sha256=digest(data))
    previous = root / "metadata/provenance/reports.json"
    old = json.loads(previous.read_text("utf8")) if previous.exists() else {}
    expected = {root / "documentation" / n: data for n, data in outputs.items()}
    for key, receipt in old.items():
        name = receipt["target"]["output"]
        if name not in outputs:
            print("retired output retained for review:", name)
    expected[previous] = encode(receipts)
    for path in expected:
        if path.is_symlink() or path.parent.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"unsafe destination {path}")
    return {p: d for p, d in expected.items() if not p.exists() or p.read_bytes() != d}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "build", "check"])
    args = parser.parse_args()
    try:
        changes = plan(ROOT)
        for path, data in changes.items():
            print("write" if args.command == "build" else "stale", path.relative_to(ROOT))
            if args.command == "build":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        if not changes:
            print("Reports current")
        return int(args.command == "check" and bool(changes))
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
