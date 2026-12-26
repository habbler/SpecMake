"""Join reviewed requirement links to Python declarations for local and public reports."""

from html import escape
from pathlib import Path
import re
from string import Template
from urllib.parse import quote

if __package__:
    from . import project, python_facts
else:
    import project, python_facts


CORE = {
    "project.closure": "FR-03",
    "development.review_state": "FR-12",
    "github_issues.reconcile": "FR-10",
}


def audit(root, graph):
    by_span = {}
    inventory = {}
    errors = []
    for file in sorted((root / "implementations/python").rglob("*.py")):
        path = file.relative_to(root).as_posix()
        facts = python_facts.extract(path, project.local(root, path).read_bytes())
        errors.extend(facts["diagnostics"])
        for key, node in facts["nodes"].items():
            if node["kind"] != "Function":
                continue
            loc = node["location"]
            short = key.removeprefix("implementations.python.")
            by_span[path, loc["start"]] = short
            inventory[short] = dict(path=path, line=loc["line"], requirements=[])
    for edge in graph["edges"].values():
        if edge["relation"] != "implements" or edge["standing"] != "accepted":
            continue
        node = graph["nodes"].get(edge["source"], {})
        if node.get("kind") != "Function":
            continue
        dest = edge["target"]
        if (
            node.get("resolution") != "resolved"
            or graph["nodes"].get(dest, {}).get("kind") != "Requirement"
        ):
            errors.append(f"{edge['id']}: unresolved function or requirement")
            continue
        for region in node["regions"]:
            span = region["selected"]
            name = by_span.get((span["path"], span["start"]))
            if not name:
                errors.append(f"{edge['id']}: anchor does not start a function")
            elif dest not in inventory[name]["requirements"]:
                inventory[name]["requirements"].append(dest)
    for name, requirement in CORE.items():
        if requirement not in inventory.get(name, {}).get("requirements", []):
            errors.append(f"missing core link {name} -> {requirement}")
    gaps = sorted(k for k, v in inventory.items() if not v["requirements"])
    return dict(
        total=len(inventory),
        linked=len(inventory) - len(gaps),
        unlinked=gaps,
        functions=inventory,
        errors=errors,
    )


def render(root, graph, rows, target):
    """Export only public names, locations and requirement IDs. Never include source text."""
    repo = target.get("repository")
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("invalid coverage repository")
    modules = target.get("modules")
    if not isinstance(modules, list) or not modules or not all(isinstance(m, str) for m in modules):
        raise ValueError("declare public coverage modules")
    result = audit(root, graph)
    if result["errors"]:
        raise ValueError("incomplete function coverage: " + "; ".join(result["errors"]))
    allowed = set(modules)
    ids = {r["id"] for r in rows if r["id"].startswith("FR-")}
    lines = []
    counts = {}
    for key, row in sorted(result["functions"].items()):
        path = row["path"]
        if path not in allowed:
            raise ValueError(f"review coverage publication for {path}")
        module = path.removeprefix("implementations/python/").removesuffix(".py").replace("/", ".")
        counts[module] = counts.get(module, 0) + 1
        number = row["line"]
        reqs = sorted(row["requirements"])
        if not set(reqs) <= ids:
            raise ValueError(f"unpublished coverage requirement for {key}")
        status = "linked" if reqs else "unlinked"
        links = " ".join(f'<a href="index.html#{req}">{req}</a>' for req in reqs)
        url = f"https://github.com/{repo}/blob/main/{quote(path)}#L{number}"
        lines.append(
            f'<tr data-module="{escape(module)}" data-status="{status}">'
            f'<th scope="row"><code>{escape(key.removeprefix(module + "."))}</code></th>'
            f'<td><a href="{url}">{escape(module)}.py:{number}</a></td>'
            f'<td><span class="{status}">{status.capitalize()}</span></td>'
            f"<td>{links or '—'}</td></tr>"
        )
    options = "".join(
        f'<option value="{escape(k)}">{escape(k)} ({v})</option>' for k, v in sorted(counts.items())
    )
    template = Template(Path(__file__).with_name("coverage.html").read_text("utf8"))
    return template.substitute(
        repo=repo,
        rows="\n".join(lines),
        options=options,
        total=result["total"],
        linked=result["linked"],
        unlinked=len(result["unlinked"]),
        percent=round(100 * result["linked"] / max(result["total"], 1), 1),
    ).encode()
