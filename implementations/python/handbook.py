"""Static handbook for SpecMake. Only the trusted template supplies HTML."""

from __future__ import annotations

import json
import posixpath
import re
from collections import defaultdict
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import quote

if __package__:
    from . import contracts as t
    from .project import local
else:
    import contracts as t
    from project import local

CHAPTERS = {
    "BR": "Product goals", "FR": "Functional requirements",
    "FM": "Formal model", "ARCH": "Architecture",
    "ADR": "Design decisions", "RULE": "Rules and evidence",
    "AC": "Acceptance scenarios", "PROC": "Agent procedures", "SK": "Skill contracts",
    "UC": "Use cases", "NFR": "Quality", "ONT": "Vocabulary", "INV": "Invariants",
    "PLAN": "Delivery plan", "EX": "Worked histories",
    "SRC": "Implementation", "TEST": "Executable tests",
}

RESERVED_SLUGS = {"index", "ontology", "usage", "development"}

SEARCH_SCRIPT = """<script>
const query = document.querySelector('#query');
const results = document.querySelector('#results');
const entries = $searchdata;
if (query && results) {
  query.addEventListener('input', () => {
    const term = query.value.toLowerCase().trim();
    results.replaceChildren();
    if (!term) return;
    for (const item of entries) {
      if (!item.search.includes(term)) continue;
      const link = document.createElement('a');
      link.href = item.href;
      link.textContent = item.label;
      results.append(link);
    }
    if (!results.childElementCount) results.textContent = 'No matching entries';
  });
}
</script>"""


def inline(text: str) -> str:
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", escape(text))


def blocks(text: str) -> t.Iterator[str]:
    """Render the paragraph, table, code and ordered list subset used here."""
    for block in text.strip("\n").split("\n\n"):
        lines = block.splitlines()
        if not lines:
            continue
        if block.startswith("    "):
            yield "<pre>" + escape("\n".join(line[4:] for line in lines)) + "</pre>"
        elif block.startswith("|") and len(lines) > 1:
            yield '<div class="scroll"><table>'
            for i, line in enumerate(lines):
                if i == 1 and re.fullmatch(r"[| :\-]+", line):
                    continue
                tag = "td" if i else "th"
                yield "<tr>" + "".join(f"<{tag}>{inline(x.strip())}</{tag}>"
                                      for x in line.strip("|").split("|")) + "</tr>"
            yield "</table></div>"
        elif all(re.match(r"^\d+\. ", line) for line in lines):
            yield "<ol>" + "".join("<li>" + inline(line.split(". ", 1)[1]) + "</li>"
                                   for line in lines) + "</ol>"
        else:
            yield "<p>" + inline(block) + "</p>"


def body(row: t.Record, raw: str) -> t.Iterator[str]:
    if row["path"].endswith("/contract.json"):
        spec = json.loads(raw)
        yield f'<p>Contract version {spec["version"]}</p><dl>'
        for field in ("inputs", "outputs", "validators", "preserves"):
            yield f'<dt>{field.title()}</dt><dd>{escape(" · ".join(spec[field]))}</dd>'
        yield "</dl>"
    elif row["path"].endswith("/SKILL.md"):
        yield from blocks(raw.split("---", 2)[2].replace("[contract](contract.json)", "contract"))
    elif row["path"].lower().endswith(".md"):
        yield from blocks(raw.partition("\n")[2] if raw.startswith("## " + row["id"] + " ") else raw)
    else:
        yield "<pre><code>" + escape(raw) + "</code></pre>"


def _rel(source_page: str, target_page: str) -> str:
    return posixpath.relpath(target_page, posixpath.dirname(source_page))


def _rewrite_links(html: str, page_path: str, targets: dict[str, str], current_anchor: str) -> str:
    html = re.sub(
        r'href="#([^"]+)"',
        lambda m: (
            m[0]
            if (owner := targets.get(m[1])) is None or owner == page_path
            else f'href="{_rel(page_path, owner)}#{m[1]}"'
        ),
        html,
    )
    html = re.sub(
        r'href="(trace\.html|coverage\.html)"',
        lambda m: f'href="{_rel(page_path, "docs/" + m[1])}"',
        html,
    )
    marker = f'<a href="#{current_anchor}">'
    if marker in html:
        html = html.replace(marker, f'<a href="#{current_anchor}" aria-current="page">', 1)
    return html


def _render_group(
    group: str,
    group_rows: t.Rows,
    texts: t.Strings,
    url: str,
    guides: set[str],
    users: dict[str, list[str]],
) -> str:
    label = CHAPTERS.get(group, group)
    parts = [f'<section id="group-{group}"><h2>{label}</h2>']
    for row in group_rows:
        key = row["id"]
        src = url + "/blob/main/" + quote(row["path"])
        parts.append(
            f'<article id="{key}"><a class="source" href="{src}">Source ↗</a>'
            f'<a class="id" href="#{key}">{key}</a><h3>{escape(row["title"])}</h3>'
        )
        parts.extend(body(row, texts[key]))
        if key in guides:
            parts.append(f'<a class="usage" href="#use-{key}">How to use {key} →</a>')
        for caption, ids in (("Depends on", row["depends"]), ("Used by", users[key])):
            if ids:
                links = " ".join(f'<a href="#{k}">{k}</a>' for k in ids)
                parts.append(f'<div class="links">{caption} {links}</div>')
        parts.append("</article>")
    parts.append("</section>")
    return "\n".join(parts)


def _split_builtin(raw: str) -> tuple[str, dict[str, str]]:
    start_marker = "<!-- section:home -->"
    end_marker = "<!-- section:end -->"
    head, sep, rest = raw.partition(start_marker)
    inner, end_sep, tail = rest.partition(end_marker)
    if not sep or not end_sep:
        raise ValueError("built-in handbook template is missing section markers")
    shell = head + "$content" + tail
    sections: dict[str, str] = {}
    parts = re.split(r"<!-- section:([a-z-]+) -->\n?", start_marker + "\n" + inner)
    for i in range(1, len(parts), 2):
        sections[parts[i]] = parts[i + 1].strip()
    return shell, sections


def render_site(
    root: t.Path,
    rows: t.Rows,
    texts: t.Strings,
    repo: str,
    development: str = "",
    *,
    template_path: str | None = None,
    example_path: str | None = None,
    coverage: bool = False,
) -> bytes:
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("invalid Pages repository")
    url = "https://github.com/" + repo
    if template_path is None:
        return render_pages(
            root, rows, texts, repo, development,
            template_path=None, example_path=example_path, coverage=coverage,
        )["docs/index.html"]
    source = local(root, template_path)
    template = Template(source.read_text("utf8"))
    guides = set(re.findall(r'<section id="use-(FR-[0-9]+)">', template.template))
    groups: dict[str, list[t.Record]] = defaultdict(list)
    users: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        groups[row["id"].split("-")[0]].append(row)
        for key in row["depends"]:
            users[key].append(row["id"])
    topics, articles = [], []
    for group in dict.fromkeys([*CHAPTERS, *groups]):
        if not groups[group]:
            continue
        label = CHAPTERS.get(group, group)
        topics.append(f'<a href="#group-{group}">{label}</a>')
        articles.append(_render_group(group, groups[group], texts, url, guides, users))
    example = ""
    if example_path is not None:
        example = local(root, example_path).read_text("utf8")
        if example.startswith("# "):
            example = example.partition("\n")[2]
    return template.substitute(
        repo=url,
        development=development,
        coveragelink='<a href="coverage.html">Specification coverage</a>' if coverage else "",
        statuslink='<a href="#development">Development status</a>' if development else "",
        topics="\n".join(topics),
        count=len(rows),
        articles="\n".join(articles),
        example="\n".join(blocks(example)),
    ).encode()


def render_pages(
    root: t.Path,
    rows: t.Rows,
    texts: t.Strings,
    repo: str,
    development: str = "",
    *,
    template_path: str | None = None,
    example_path: str | None = None,
    coverage: bool = False,
) -> dict[str, bytes]:
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("invalid Pages repository")
    if template_path is not None:
        return {
            "docs/index.html": render_site(
                root, rows, texts, repo, development,
                template_path=template_path, example_path=example_path, coverage=coverage,
            )
        }
    url = "https://github.com/" + repo
    if example_path is None:
        example_path = "examples/posting/README.md"
    source = Path(__file__).with_name("handbook.html")
    shell_text, sections = _split_builtin(source.read_text("utf8"))
    usage_html = Template(sections["usage"]).substitute(repo=url)
    ontology_html = Template(sections["ontology"]).substitute(repo=url)
    guides = set(re.findall(r'<section id="use-(FR-[0-9]+)">', usage_html))
    guide_entries = re.findall(r'<section id="(use-FR-[0-9]+)">.*?<h3>([^<]+)</h3>', usage_html, re.S)
    groups: dict[str, list[t.Record]] = defaultdict(list)
    users: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        groups[row["id"].split("-")[0]].append(row)
        for key in row["depends"]:
            users[key].append(row["id"])
    example = ""
    if example_path is not None:
        example = local(root, example_path).read_text("utf8")
        if example.startswith("# "):
            example = example.partition("\n")[2]
    home_html = (
        Template(sections["home"]).substitute(repo=url)
        + "\n"
        + Template(sections["home-tail"]).substitute(
            repo=url,
            count=len(rows),
            example="\n".join(blocks(example)),
        )
    )
    topics: list[str] = []
    # (page_path, page_title, short_label, primary_anchor, content_html)
    ordered: list[tuple[str, str, str, str, str]] = [
        ("docs/index.html", "SpecMake · System handbook", "Overview", "start", home_html),
        ("docs/handbook/ontology.html", "Reflective ontology · SpecMake", "Reflective ontology", "ontology", ontology_html),
        ("docs/handbook/usage.html", "How to use each feature · SpecMake", "How to use each feature", "usage", usage_html),
    ]
    if development:
        ordered.append((
            "docs/handbook/development.html",
            "Development status · SpecMake",
            "Development status",
            "development",
            development,
        ))
    search_items: list[dict[str, str]] = [
        {
            "href": f"handbook/usage.html#{gid}",
            "label": f"{gid.replace('use-', 'Guide ')} · {gtitle}",
            "search": f"{gid.replace('use-', 'guide ')} {gtitle}".lower(),
        }
        for gid, gtitle in guide_entries
    ]
    for group in dict.fromkeys([*CHAPTERS, *groups]):
        if not groups[group]:
            continue
        slug = group.lower()
        if not re.fullmatch(r"[a-z0-9_-]+", slug) or slug in RESERVED_SLUGS:
            raise ValueError(f"invalid handbook section slug {slug}")
        label = CHAPTERS.get(group, group)
        page_path = f"docs/handbook/{slug}.html"
        topics.append(f'<a href="#group-{group}">{label}</a>')
        chapter_html = _render_group(group, groups[group], texts, url, guides, users)
        ordered.append((page_path, f"{label} · SpecMake", label, f"group-{group}", chapter_html))
        for row in groups[group]:
            key = row["id"]
            title = row["title"]
            search_items.append({
                "href": f"handbook/{slug}.html#{key}",
                "label": f"{key} · {title}",
                "search": f"{key} {title} {label}".lower(),
            })
    targets: dict[str, str] = {}
    for page_path, _, _, _, content in ordered:
        for frag in re.findall(r' id="([^"]+)"', content):
            if frag in targets:
                raise ValueError(f"duplicate handbook anchor {frag}")
            targets[frag] = page_path
    shell = Template(shell_text)
    search_json = json.dumps(search_items, ensure_ascii=False).replace("<", "\\u003c")
    search_script = Template(SEARCH_SCRIPT).substitute(searchdata=search_json)
    result: dict[str, bytes] = {}
    for i, (page_path, page_title, _, anchor, content) in enumerate(ordered):
        pager_links: list[str] = []
        if i > 0:
            prev_path, _, prev_label, _, _ = ordered[i - 1]
            pager_links.append(f'<a href="{_rel(page_path, prev_path)}">← {escape(prev_label)}</a>')
        else:
            pager_links.append("<span></span>")
        if i + 1 < len(ordered):
            next_path, _, next_label, _, _ = ordered[i + 1]
            pager_links.append(f'<a href="{_rel(page_path, next_path)}">{escape(next_label)} →</a>')
        pager = f'\n<nav class="pager" aria-label="Section navigation">{"".join(pager_links)}</nav>'
        rendered = shell.substitute(
            pagetitle=escape(page_title),
            repo=url,
            coveragelink='<a href="coverage.html">Specification coverage</a>' if coverage else "",
            statuslink='<a href="#development">Development status</a>' if development else "",
            topics="\n".join(topics),
            content=content + pager,
            script=search_script if page_path == "docs/index.html" else "",
        )
        result[page_path] = _rewrite_links(rendered, page_path, targets, anchor).encode()
    return result
