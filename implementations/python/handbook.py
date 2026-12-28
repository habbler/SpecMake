"""Static handbook for SpecMake. Only the trusted template supplies HTML."""

from __future__ import annotations

import json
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
        source = Path(__file__).with_name("handbook.html")
        if example_path is None:
            example_path = "examples/posting/README.md"
    else:
        source = local(root, template_path)
    template = Template(source.read_text("utf8"))
    guides = set(re.findall(r'<section id="use-(FR-[0-9]+)">', template.template))
    groups, users = defaultdict(list), defaultdict(list)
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
        articles.append(f'<section id="group-{group}"><h2>{label}</h2>')
        for row in groups[group]:
            key = row["id"]
            src = url + "/blob/main/" + quote(row["path"])
            articles.append(f'<article id="{key}"><a class="source" href="{src}">Source ↗</a>'
                            f'<a class="id" href="#{key}">{key}</a><h3>{escape(row["title"])}</h3>')
            articles.extend(body(row, texts[key]))
            if key in guides:
                articles.append(f'<a class="usage" href="#use-{key}">How to use {key} →</a>')
            for caption, ids in (("Depends on", row["depends"]), ("Used by", users[key])):
                if ids:
                    links = " ".join(f'<a href="#{k}">{k}</a>' for k in ids)
                    articles.append(f'<div class="links">{caption} {links}</div>')
            articles.append("</article>")
        articles.append("</section>")
    example = ""
    if example_path is not None:
        example = local(root, example_path).read_text("utf8")
        if example.startswith("# "):
            example = example.partition("\n")[2]
    return template.substitute(repo=url, development=development,
                               coveragelink='<a href="coverage.html">Specification coverage</a>' if coverage else "",
                               statuslink='<a href="#development">Development status</a>' if development else "", topics="\n".join(topics), count=len(rows),
                               articles="\n".join(articles), example="\n".join(blocks(example))).encode()
