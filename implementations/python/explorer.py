"""A static allowlisted graph. Do not embed the private snapshot or provide a raw dump."""

from __future__ import annotations

from collections import defaultdict
from html import escape

if __package__:
    from . import contracts as t
    from .vocabulary import check
else:
    import contracts as t
    from vocabulary import check


def render(graph: t.Record, publication: t.Record) -> t.Iterator[str]:
    check(
        set(publication) == {"nodes", "edges"}
        and isinstance(publication["nodes"], dict)
        and isinstance(publication["edges"], list),
        "expected public node labels and edge IDs",
    )
    labels = publication["nodes"]
    check(
        all(k in graph["nodes"] and isinstance(v, str) for k, v in labels.items()),
        "unknown public node or invalid public label",
    )
    check("index" not in labels, "reserved public ID index")
    links = defaultdict(list)
    check(all(isinstance(e, str) for e in publication["edges"]), "invalid public edge")
    for eid in sorted(publication["edges"]):
        check(isinstance(eid, str) and eid in graph["edges"], "unknown public edge")
        e = graph["edges"][eid]
        a, b = e["source"], e["target"]
        check(a in labels and b in labels, "edge outside publication scope")
        for key, other, direction in ((a, b, "to"), (b, a, "from")):
            links[key].append((direction, e, other))

    def link(k: str) -> str:
        return f'<a href="#{escape(k)}">{escape(k)} · {escape(labels[k])}</a>'

    yield """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SpecMake · Public trace</title>
<style>body{margin:auto;max-width:60rem;padding:2rem;font:1rem/1.6 system-ui;color:#172e35;background:#fbfaf6}
a{color:#08675e}a:focus{outline:3px solid orange}article{border-top:1px solid #999;padding:1rem}
article:target{background:#e4efea}h1,h2{font-family:Georgia,serif;letter-spacing:-.03em}h1{font-size:clamp(2rem,7vw,4rem);line-height:1.04;margin:.4em 0}
input{display:block;width:100%;padding:.7rem;font:inherit;border:1px solid #819994;background:white;box-sizing:border-box}
small,label{font:bold .9rem monospace;color:#08675e}nav{margin:1rem 0 2rem}nav a{padding:.35rem .7rem;background:#edf0eb;text-decoration:none}
nav a:hover{text-decoration:underline}article h2{margin-bottom:0}article p{margin-top:.25rem;font:1rem monospace}
@media(min-width:42rem){nav{grid-template-columns:1fr 1fr}}nav{display:grid;gap:.45rem}
li{margin-bottom:.55rem}body{overflow-wrap:anywhere}</style>
<small>SpecMake / Trace explorer</small>
<h1 id="index">Follow a requirement</h1><p>Select an entry to follow its relationships in either direction.
Only links selected for publication appear here. A missing link does not establish absence.</p>
<label hidden>Find an ID or title<input type="search" autocomplete="off"></label>
<div aria-live="polite"></div><nav>"""
    for key in sorted(labels):
        yield link(key)
    yield "</nav><main>"
    for key in sorted(labels):
        node = graph["nodes"][key]
        yield f'<article tabindex="-1" id="{escape(key)}"><h2>{escape(labels[key])}</h2>'
        yield f"<p>{escape(key)} · {escape(node['kind'])} · {escape(node.get('resolution', 'resolved'))}</p><ul>"
        status = graph.get("assurance", {}).get(key)
        if status:
            yield f"<li>Stage: {escape(status['status'])} · Evidence: {escape(status['execution'] or 'unmapped')} · Review: {escape(status['review'] or 'unmapped')}</li>"
        for direction, e, other in links[key]:
            yield f"<li>{escape(e['relation'])} {direction} {link(other)} ({escape(e['standing'])})</li>"
        yield '</ul><a href="#index">Back to index</a></article>'
    yield """</main><script>
const field = document.querySelector("input");
field.parentNode.hidden = false;
field.addEventListener("input", () => {
  let count = 0;
  for (const link of document.querySelectorAll("nav a")) {
    link.hidden = !link.textContent.toLowerCase().includes(field.value.trim().toLowerCase());
    if (!link.hidden) count++;
  }
  document.querySelector("[aria-live]").textContent = count + " matches";
});
</script></html>"""
