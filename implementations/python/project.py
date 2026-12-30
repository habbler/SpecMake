"""Portable project layout, explicit source discovery and trace queries."""

from __future__ import annotations

if __package__:
    from . import contracts as t
else:
    import contracts as t
from contextvars import ContextVar
import json
import re
import sys
from pathlib import Path

inspection = ContextVar("inspection", default=False)

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


DEFAULT_EXTENSIONS: frozenset[str] = frozenset({
    ".md", ".py", ".abap",
    ".hs", ".lhs", ".cabal",
    ".shen", ".kl",
    ".c", ".h",
    ".js", ".mjs", ".cjs", ".jsx",
})
DEFAULT_IGNORE: frozenset[str] = frozenset({
    "build", "dist", "venv", "node_modules",
    "dist-newstyle", ".stack-work", "coverage", "target", "out",
})


def local(root: t.Path, name: str) -> t.Path:
    if not isinstance(name, str) or not name or Path(name).is_absolute() or ".." in Path(name).parts:
        raise ValueError(f"invalid project path {name!r}")
    path = root / name
    if path.resolve() != path.absolute():
        raise ValueError(f"symlink in project path {name}")
    return path


def config(root: t.Path) -> tuple[t.Record, t.Path]:
    data = tomllib.loads(local(root, "specmake.toml").read_text("utf8"))
    project = data["project"]
    if project["schema"] != 1 or not isinstance(project["name"], str) or not project["name"].strip():
        raise ValueError("expected project name and schema 1")
    workspace = local(root, project["workspace"])
    sources_cfg = data["sources"]
    if not isinstance(sources_cfg, dict) or not set(sources_cfg) <= {"sections", "extensions", "ignore"}:
        raise ValueError("invalid [sources] keys")
    if not isinstance(sources_cfg.get("sections"), list):
        raise ValueError("sources.sections must be an array of globs")
    if "extensions" in sources_cfg:
        exts = sources_cfg["extensions"]
        if not (
            isinstance(exts, list)
            and all(
                isinstance(s, str)
                and len(s) >= 2
                and s.startswith(".")
                and "/" not in s
                and "\\" not in s
                and not s[1:].startswith(".")
                for s in exts
            )
        ):
            raise ValueError("sources.extensions must list file suffixes like '.dsl'")
    if "ignore" in sources_cfg:
        ign = sources_cfg["ignore"]
        if not (
            isinstance(ign, list)
            and all(
                isinstance(s, str)
                and s.strip() == s
                and bool(s)
                and s not in (".", "..")
                and "/" not in s
                and "\\" not in s
                for s in ign
            )
        ):
            raise ValueError("sources.ignore must list directory names")
    return data, workspace


def initialize(root: t.Path, existing: bool) -> None:
    if not root.is_dir():
        raise ValueError("create the project directory first")
    if not existing and any(p.name != ".git" for p in root.iterdir()):
        raise ValueError("nonempty directory, use init --existing")
    area = "specmake-data"
    if any((root / p).exists() or (root / p).is_symlink() for p in (area, "specmake.toml")):
        raise ValueError("existing SpecMake files, refusing to overwrite")
    data = {
        "specmake.toml": ('[project]\nname = ' + json.dumps(root.name, ensure_ascii=False) +
                          '\nschema = 1\nworkspace = "specmake-data"\n\n[sources]\n'
                          'sections = ["specmake-data/specifications/**/*.md"]\n\n[files]\n'),
        area + "/.gitignore": ".build/\n",
        area + "/metadata/dependencies/trace.json": "{}\n",
        area + "/targets/catalog.json": '{"format":"markdown","output":"catalog.md"}\n',
        area + "/targets/inventory.json": '{"format":"json","output":"inventory.json"}\n',
        area + "/specifications/README.md": "# Project clauses\n\nUse headings like `## BR-01 Intent`.\n",
    }
    for name, contents in data.items():
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("x", encoding="utf8", newline="\n") as out:
            out.write(contents)


def sources(root: t.Path, data: t.Record) -> t.Iterator[tuple[str | None, t.Path]]:
    paths = set()
    for pattern in data["sources"]["sections"]:
        local(root, pattern)
        for file in root.glob(pattern):
            if file.is_file():
                paths.add(local(root, file.relative_to(root).as_posix()))
    for file in sorted(paths):
        yield None, file
    for key, name in sorted(data.get("files", {}).items()):
        if not re.fullmatch(r"[A-Z]+-[0-9]+", key):
            raise ValueError(f"invalid file ID {key}")
        yield key, local(root, name)


def discover(root: t.Path) -> None:
    data, workspace = config(root)
    known = {p for _, p in sources(root, data)}
    extensions = DEFAULT_EXTENSIONS | {s.lower() for s in data["sources"].get("extensions", [])}
    ignored = DEFAULT_IGNORE | set(data["sources"].get("ignore", []))
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if (path.suffix.lower() not in extensions
                or any(x.startswith(".") or x in ignored for x in rel.parts)
                or path in known or path.is_symlink() or not path.is_file()
                or path.is_relative_to(workspace / "documentation")
                or (root != workspace and path.is_relative_to(workspace))):
            continue
        print("candidate", rel.as_posix())


def trace(rows: t.Rows, key: str, reverse: bool) -> list[list[str]]:
    graph: dict[str, list[str]] = {r["id"]: [] for r in rows}
    if key not in graph:
        raise ValueError(f"unknown artifact {key}")
    for row in rows:
        for dep in row["depends"]:
            a, b = row["id"], dep
            if reverse:
                a, b = b, a
            graph[a].append(b)
    paths = {key: [key]}
    queue = [key]
    for node in queue:
        for other in sorted(graph[node]):
            if other not in paths:
                paths[other] = paths[node] + [other]
                queue.append(other)
    return list(paths.values())


def closure(rows: t.Rows, roots: t.Iterable[str]) -> t.Records:
    """Observe every reachable prerequisite, including edges, once even in cycles."""
    graph: t.Records = {r["id"]: r for r in rows}
    pending = list(roots)
    found = {}
    while pending:
        key = pending.pop()
        if key in found:
            continue
        if key not in graph:
            raise ValueError(f"unknown subject {key}")
        row = graph[key]
        found[key] = {k: row[k] for k in ("path", "digest", "depends")}
        pending.extend(row["depends"])
    return dict(sorted(found.items()))
