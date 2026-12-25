"""Offline bootstrap for the SpecMake repository. Python 3.10+."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3

if __package__:
    from .handbook import render_site
else:
    from handbook import render_site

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
        yield region(match[1].decode(), match[2].decode(), path, data, start, end)


def region(key, title, path, data, start, end):
    body = data[start:end]
    text = body.decode()
    return (key, title, path, start, end, data.count(b"\n", 0, start) + 1,
            data[:start].decode()[-48:], text[:64], text[-64:],
            data[end:].decode()[:48], digest(body))


def workflows(root, links, texts=None):
    """Read the repository's deliberately small, single-line frontmatter subset."""
    for folder in sorted((root / ".agents/skills").glob("*")):
        if not folder.is_dir():
            continue
        name = folder.name
        contract = folder / "contract.json"
        procedure = folder / "SKILL.md"
        raw = contract.read_bytes()
        spec = json.loads(raw)
        instructions = procedure.read_bytes()
        header = instructions.decode().splitlines()
        if (not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)
                or len(header) < 5 or header[:2] != ["---", f"name: {name}"]
                or not re.fullmatch(r"description: \S.*", header[2])
                or header[3] != "---" or not "".join(header[4:]).strip()
                or not isinstance(spec, dict) or spec.get("name") != name):
            raise ValueError(f"invalid workflow metadata in {folder}")
        key = spec.get("id")
        if (not isinstance(key, str) or not re.fullmatch(r"SK-[0-9]+", key)
                or type(spec.get("version")) is not int or spec["version"] < 1):
            raise ValueError(f"invalid workflow ID or version in {contract}")
        for field in ("requires", "inputs", "outputs", "validators", "preserves"):
            items = spec.get(field)
            if (not isinstance(items, list) or not items
                    or any(not isinstance(x, str) or not x.strip() for x in items)
                    or len(set(items)) != len(items)):
                raise ValueError(f"invalid {field} in {contract}")
        proc = key.replace("SK-", "PROC-")
        if key in links or proc in links:
            raise ValueError(f"duplicate workflow or manual edge for {key}")
        links[key] = spec["requires"]
        links[proc] = [key]
        if texts is not None:
            texts[key], texts[proc] = raw.decode(), instructions.decode()
        yield region(key, f"{name} contract", contract.relative_to(root).as_posix(),
                     raw, 0, len(raw))
        yield region(proc, name, procedure.relative_to(root).as_posix(),
                     instructions, 0, len(instructions))


def index(root, texts=None):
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
                    data = file.read_bytes()
                    for row in fragments(file.relative_to(root).as_posix(), data):
                        if texts is not None:
                            texts[row[0]] = data[row[3]:row[4]].decode()
                        try:
                            db.execute("INSERT INTO artifact VALUES (?,?,?,?,?,?,?,?,?,?,?)", row)
                        except sqlite3.IntegrityError as exc:
                            raise ValueError(f"duplicate ID {row[0]} in {file}") from exc
            links = json.loads((root / "metadata/dependencies/trace.json").read_text("utf8"))
            db.executemany("INSERT INTO artifact VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           workflows(root, links, texts))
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
    texts = {}
    rows = index(root, texts)
    outputs = {}
    receipts = {}
    for file in sorted((root / "targets").glob("*.json")):
        target = json.loads(file.read_text("utf8"))
        name = target["output"]
        pages = target["format"] == "github-pages"
        valid = name == "docs/index.html" if pages else re.fullmatch(r"[a-z0-9_-]+\.(md|json)", name)
        if not valid or name in outputs:
            raise ValueError(f"invalid or conflicting output {name}")
        data = (render_site(root, rows, texts, target["repository"]) if pages
                else render(target["format"], rows))
        outputs[name] = data
        receipts[file.stem] = dict(target=target, sha256=digest(data))
    previous = root / "metadata/provenance/reports.json"
    old = json.loads(previous.read_text("utf8")) if previous.exists() else {}
    expected = {root / ("" if n == "docs/index.html" else "documentation") / n: data for n, data in outputs.items()}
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
