"""Join reviewed requirement links to Python declarations for local and public reports."""

from __future__ import annotations

import ast
import re
from collections import Counter
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import quote

if __package__:
    from . import contracts as t
    from . import project, python_facts, records
else:
    import contracts as t
    import project
    import python_facts
    import records


CORE = {
    "project.closure": "FR-03",
    "development.review_state": "FR-12",
    "github_issues.reconcile": "FR-10",
}


def audit(root: t.Path, graph: t.Record) -> t.Record:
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


def active_targets(root: t.Path) -> set[str]:
    targets: set[str] = {"*"}
    if (root / "tests/python").is_dir():
        targets.add("python")
    cfg, area = project.config(root)
    agents_cfg = cfg.get("agents")
    if isinstance(agents_cfg, dict):
        lang = agents_cfg.get("language")
        if isinstance(lang, str) and lang.strip():
            targets.add(lang.strip())
    test_cfg = cfg.get("test")
    if isinstance(test_cfg, dict):
        target = test_cfg.get("target")
        if isinstance(target, str) and target.strip():
            targets.add(target.strip())
    validators_cfg = cfg.get("validators")
    if isinstance(validators_cfg, dict):
        for spec in validators_cfg.values():
            if isinstance(spec, dict):
                vtarget = spec.get("target")
                if isinstance(vtarget, str) and vtarget.strip():
                    targets.add(vtarget.strip())
    impl_path = project.local(area, "metadata/implementations.json")
    if impl_path.is_file():
        impl_data = records.load(impl_path)
        impl_targets = impl_data.get("targets")
        if isinstance(impl_targets, dict):
            for tname, tspec in impl_targets.items():
                if isinstance(tname, str) and tname.strip():
                    targets.add(tname.strip())
                if isinstance(tspec, dict):
                    dims = tspec.get("dimensions")
                    if isinstance(dims, dict):
                        dlang = dims.get("language")
                        if isinstance(dlang, str) and dlang.strip():
                            targets.add(dlang.strip())
    return targets


def test_inventory(
    root: t.Path, graph: t.Record, *, all_artifacts: bool = False
) -> t.Records:
    """Match accepted checks to exact unittest declarations or semantic Test nodes."""
    tests: t.Records = {}
    starts: dict[tuple[str, int], str] = {}
    for file in sorted((root / "tests/python").glob("test*.py")):
        path = file.relative_to(root).as_posix()
        raw = project.local(root, path).read_bytes()
        offsets = [0]
        for line in raw.splitlines(keepends=True):
            offsets.append(offsets[-1] + len(line))
        for cls in ast.parse(raw, filename=path).body:
            if not isinstance(cls, ast.ClassDef) or not any(
                ast.unparse(base) in ("unittest.TestCase", "TestCase")
                for base in cls.bases
            ):
                continue
            for method in cls.body:
                if isinstance(
                    method, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and method.name.startswith("test"):
                    name = f"{file.stem}.{cls.name}.{method.name}"
                    if name in tests:
                        raise ValueError(f"duplicate test declaration {name}")
                    tests[name] = dict(path=path, line=method.lineno, requirements=[])
                    starts[path, offsets[method.lineno - 1] + method.col_offset] = name
    external_tests: set[str] = set()
    for key, node in sorted(graph["nodes"].items()):
        if node.get("kind") != "Test" or node.get("resolution") == "retired":
            continue
        if "regions" in node:
            regions = node.get("regions", [])
            selected = [r["selected"] for r in regions if isinstance(r, dict) and r.get("selected")]
            raw_paths = [r.get("path", "") for r in regions if isinstance(r, dict)]
            check_paths = [s["path"] for s in selected] or raw_paths
            if any(isinstance(p, str) and p.startswith("tests/python/") and p.endswith(".py") for p in check_paths):
                continue
            external_tests.add(key)
            if node.get("resolution", "resolved") == "resolved" and selected:
                if key in tests:
                    raise ValueError(f"duplicate test declaration {key}")
                tests[key] = dict(path=selected[0]["path"], line=selected[0].get("line", 1), requirements=[])
        elif isinstance(node.get("location"), dict) and isinstance(node["location"].get("path"), str):
            loc = node["location"]
            if loc["path"].startswith("tests/python/") and loc["path"].endswith(".py"):
                continue
            external_tests.add(key)
            if node.get("resolution", "resolved") == "resolved":
                if key in tests:
                    raise ValueError(f"duplicate test declaration {key}")
                tests[key] = dict(path=loc["path"], line=loc.get("line", 1), requirements=[])
    allowed_targets = active_targets(root)
    for edge in graph["edges"].values():
        if (
            edge["relation"] != "verifies"
            or edge["standing"] != "accepted"
            or edge["context"].get("target", "*") not in allowed_targets
        ):
            continue
        node = graph["nodes"].get(edge["source"], {})
        dest = edge["target"]
        if not node and (all_artifacts or dest.startswith("FR-")):
            raise ValueError(f"{edge['id']}: missing verification source")
        if node.get("kind") != "Test" or not (all_artifacts or dest.startswith("FR-")):
            continue
        if edge["source"] in external_tests:
            if (
                node.get("resolution", "resolved") != "resolved"
                or edge["source"] not in tests
                or dest not in graph["nodes"]
                or (dest.startswith("FR-") and graph["nodes"][dest]["kind"] != "Requirement")
            ):
                raise ValueError(f"{edge['id']}: unresolved test or requirement")
            if dest not in tests[edge["source"]]["requirements"]:
                tests[edge["source"]]["requirements"].append(dest)
            continue
        declarations = [
            r["selected"] for r in node.get("regions", []) if r["role"] == "declaration"
        ]
        if (
            node.get("resolution") != "resolved"
            or len(declarations) != 1
            or dest not in graph["nodes"]
            or (dest.startswith("FR-") and graph["nodes"][dest]["kind"] != "Requirement")
        ):
            raise ValueError(f"{edge['id']}: unresolved test or requirement")
        span = declarations[0]
        linked_name = starts.get((span["path"], span["start"]))
        if not linked_name:
            raise ValueError(f"{edge['id']}: anchor does not start a test")
        if dest not in tests[linked_name]["requirements"]:
            tests[linked_name]["requirements"].append(dest)
    return tests


def symbol_rows(
    inventory: t.Records,
    repo: str,
    allowed: set[str],
    ids: set[str],
) -> tuple[str, t.Counter[str]]:
    lines = []
    counts: Counter[str] = Counter()
    for key, row in sorted(inventory.items()):
        path = row["path"]
        if path not in allowed:
            raise ValueError(f"review coverage publication for {path}")
        number = row["line"]
        if "/python/" in path and path.endswith(".py"):
            module = path.split("/python/", 1)[1].removesuffix(".py").replace("/", ".")
            source_label = f"{escape(module)}.py:{number}"
        else:
            module = Path(path).with_suffix("").as_posix().replace("/", ".")
            source_label = f"{escape(path)}:{number}"
        counts[module] += 1
        reqs = sorted(row["requirements"])
        if not set(reqs) <= ids:
            raise ValueError(f"unpublished coverage requirement for {key}")
        status = "linked" if reqs else "unlinked"
        links = " ".join(f'<a href="handbook/fr.html#{req}">{req}</a>' for req in reqs)
        url = f"https://github.com/{repo}/blob/main/{quote(path)}#L{number}"
        lines.append(
            f'<tr data-module="{escape(module)}" data-status="{status}">'
            f'<th scope="row"><code>{escape(key.removeprefix(module + "."))}</code></th>'
            f'<td><a href="{url}">{source_label}</a></td>'
            f'<td><span class="{status}">{status.capitalize()}</span></td>'
            f"<td>{links or '—'}</td></tr>"
        )
    return "\n".join(lines), counts


def requirement_rows(
    requirements: t.Records,
    functions: t.Records,
    tests: t.Records,
) -> tuple[str, int]:
    counts = [
        Counter(req for row in items.values() for req in row["requirements"])
        for items in (functions, tests)
    ]
    lines = []
    passing = 0
    for key, claim in sorted(requirements.items()):
        nums = [counter[key] for counter in counts]
        complete = all(nums) and claim["evidence"] == "passed"
        passing += int(complete)
        status = "linked" if complete else "unlinked"
        cells = "".join(
            f'<td><a href="#view={view}&amp;q={key}">{n} {label if n != 1 else label[:-1]}</a></td>'
            for view, n, label in zip(
                ("functions", "tests"), nums, ("functions", "tests")
            )
        )
        lines.append(
            f'<tr data-status="{status}"><th scope="row"><a href="handbook/fr.html#{key}">{key}</a> {escape(claim["title"])}</th>'
            f'{cells}<td><span class="{status}">{escape(claim["evidence"])}</span><br>Review {escape(claim["review"])}</td></tr>'
        )
    return "\n".join(lines), passing


def render(root: t.Path, graph: t.Record, target: t.Record, assessment: t.Record) -> bytes:
    """Export public identifiers, locations and evidence states only."""
    repo = target.get("repository")
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("invalid coverage repository")
    modules = target.get("modules")
    if (
        not isinstance(modules, list)
        or not modules
        or not all(isinstance(m, str) for m in modules)
    ):
        raise ValueError("declare public coverage modules")
    result = audit(root, graph)
    if result["errors"]:
        raise ValueError("incomplete function coverage: " + "; ".join(result["errors"]))
    allowed = set(modules)
    requirements = assessment["requirements"]
    tests = assessment["test_inventory"]
    if tests is None:
        raise ValueError("coverage requires semantic test links")
    functions = result["functions"]
    req_rows, passing = requirement_rows(requirements, functions, tests)
    sections = []
    for view, title, note, items in [
        (
            "functions",
            "Implementation",
            "Methods and nested functions count individually. A helper may be covered through its caller.",
            functions,
        ),
        (
            "tests",
            "Unit tests",
            "Each test counts once, even when it verifies several requirements. Helpers are excluded.",
            tests,
        ),
        (
            "requirements",
            "Requirements",
            "Both direct links and passing evidence are required here. Review and lifecycle decisions are separate.",
            requirements,
        ),
    ]:
        if view == "requirements":
            body, linked, counts = req_rows, passing, Counter[str]()
            headers = ["Requirement", "Implementation", "Unit tests", "Evidence"]
            yes, no = "Supported", "Gaps"
        else:
            body, counts = symbol_rows(items, repo, allowed, set(requirements))
            linked = sum(bool(item["requirements"]) for item in items.values())
            headers = [
                "Function" if view == "functions" else "Test",
                "Source on GitHub ↗",
                "Status",
                "Requirements",
            ]
            yes, no = "Linked", "Unlinked"
        options = "".join(
            f'<option value="{escape(k)}">{escape(k)} ({v})</option>'
            for k, v in sorted(counts.items())
        )
        percent = round(100 * linked / max(len(items), 1), 1)
        columns = "".join(f'<th scope="col">{h}</th>' for h in headers)
        sections.append(f'''<section id="{view}">
<div class="overview"><div><h2>{title}</h2><p>{note}</p></div>
<div class="meter"><div class="summary"><strong>{percent}%</strong> {linked} of {len(items)} {yes.lower()}</div>
<div class="bar" aria-hidden="true"><div style="width:{percent}%"></div></div></div></div>
<form hidden>
<fieldset aria-label="Coverage status">
<button type="button" value="all">All <span>{len(items)}</span></button>
<button type="button" value="linked">{yes} <span>{linked}</span></button>
<button type="button" value="unlinked">{no} <span>{len(items) - linked}</span></button>
</fieldset>
<div class="tools"><input type="search" aria-label="Search {view}" placeholder="Search {view} or FR-03…">
<select aria-label="Module" {"" if counts else "hidden"}><option value="">All modules</option>{options}</select>
<button type="reset">Reset</button></div></form>
<div class="summary"><output aria-live="polite">{len(items)} {view}</output>
<a href="https://github.com/{repo}/blob/main/documentation/self-hosting.md">How links are checked ↗</a></div>
<table aria-label="{title} coverage"><thead><tr>{columns}</tr></thead><tbody>
{body}
</tbody></table>
<p class="empty" hidden>No matches. Try another search or reset the filters.</p>
</section>''')
    template = Template(Path(__file__).with_name("coverage.html").read_text("utf8"))
    return template.substitute(repo=repo, sections="\n".join(sections)).encode()
