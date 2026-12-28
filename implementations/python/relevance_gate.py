"""FM-16 and FM-18. Compare indexed identities independently of engine edits."""
from __future__ import annotations

if __package__:
    from . import contracts as t
    from . import project, records, relevance, relevance_review
else:
    import contracts as t
    import project
    import records
    import relevance
    import relevance_review


def inventory(root: t.Path, index: t.Index) -> t.Strings:
    """Collect source locations without deriving coverage from the declarations."""
    return {r["id"]: r["path"] for r in index(root)
            if r["id"].startswith(relevance_review.GOVERNED)}


def legacy(root: t.Path, index: t.Index) -> set[str]:
    path = project.local(project.config(root)[1], "metadata/semantic.json")
    nodes = records.load(path).get("nodes", {}) if path.exists() else {}
    return {k for k in inventory(root, index)
            if "relevancy" not in nodes.get(k, {}).get("properties", {})}


def views(model: t.Record, lattice: relevance.Lattice) -> str:
    """Generate the complete unhighlighted views using the brief's renderer."""
    if not lattice.legacy:
        lines = ["# Declared contexts", ""]
        for name, row in sorted(model["contexts"].items()):
            lines.append(f"- {name} · " + " / ".join(f"{a}={row[a]}" for a in sorted(row)))
        return "\n".join(lines) + "\n"
    for axis, edges in (("component", "flows"), ("process", "steps")):
        for label, contexts in sorted(lattice.members[axis].items()):
            if not contexts:
                raise ValueError(f"{axis}.{label}: no participating context")
        if not isinstance(model[edges], list):
            raise ValueError(f"{edges}: expected an array")
        for i, edge in enumerate(model[edges]):
            if not isinstance(edge, list) or not all(isinstance(s, str) and s.strip() for s in edge):
                raise ValueError(f"{edges}[{i}]: missing endpoint or label")
            for endpoint in edge[:2]:
                if not lattice.members[axis].get(endpoint):
                    raise ValueError(f"{edges}[{i}]: unknown or unused {axis} {endpoint}")
    sections = ["# Component and process views", "Generated from metadata/relevance.json by `specmake relevance --views`."]
    for axis, title in (("component", "Components and data flow"), ("process", "Processes and participants")):
        diagram = relevance.diagram(model, axis, set())
        sections.append(f"## {title}\n\n```mermaid\n{diagram}\n```")
    return "\n\n".join(sections) + "\n"


def violations(root: t.Path, index: t.Index, base: t.Path | None, *, framework: bool = False) -> list[str]:
    config, area = project.config(root)
    options = config.get("relevance", {})
    if not isinstance(options, dict) or set(options) - {"mode", "views", "review"}:
        raise ValueError("specmake.toml: invalid relevance configuration")
    mode = options.get("mode")
    if framework and options != {"mode": "complete", "views": "documentation/system-views.md"}:
        raise ValueError("specmake.toml: framework requires complete coverage and documentation/system-views.md")
    if mode not in ("complete", "incremental"):
        raise ValueError("specmake.toml: expected complete or incremental relevance mode")
    review = options.get("review", framework)
    if type(review) is not bool:
        raise ValueError("specmake.toml: expected boolean relevance.review")
    sources = inventory(root, index)
    graph, _ = relevance.snapshot(root, index)
    nodes = graph["nodes"]
    path = project.local(area, "metadata/relevance.json")
    try:
        model = records.load(path)
        lattice = relevance.Lattice(model, nodes)
        rendered = views(model, lattice)
        if not lattice.legacy and review:
            raise ValueError("component evidence review requires the architecture model")
        for key in sorted(model.get("requirement", {})):
            if key not in sources:
                raise ValueError(f"requirement.{key}: no indexed requirement")
    except (ValueError, OSError) as exc:
        raise ValueError(f"metadata/relevance.json: {exc}") from exc
    errors = []
    missing = set(sources)
    for key, node in sorted(nodes.items()):
        props = node.get("properties", {})
        if "relevancy" not in props:
            continue
        missing.discard(key)
        try:
            selectors = props["relevancy"]
            lattice.scope(selectors, key)
            reason = props.get("relevancy_reason")
            if {} in selectors and not (isinstance(reason, str) and reason.strip()):
                raise ValueError(f"{key}: universal selector requires relevancy_reason")
            if key not in sources and key.startswith(relevance_review.GOVERNED):
                raise ValueError(f"{key}: no indexed clause")
        except ValueError as exc:
            errors.append(f"metadata/semantic.json: {exc}")
    if mode == "incremental" and missing and base is not None:
        missing -= legacy(base, index)
    errors.extend(f"{key} ({sources[key]}): missing metadata/semantic.json classification" for key in missing)
    if "views" in options:
        target = project.local(area, options["views"])
        if not target.is_file() or target.read_text("utf8") != rendered:
            errors.append(f"{options['views']}: stale views, regenerate with specmake relevance --views")
    if review and not errors:
        result = relevance_review.report(root, index, framework)
        if framework:
            errors.extend(f"{k}: unclassified indexed artifact" for k in result["unclassified"])
        previous: t.Records = {}
        if mode == "incremental" and base is not None:
            _, old_area = project.config(base)
            if project.local(old_area, "metadata/relevance-evidence.json").exists():
                previous = relevance_review.report(base, index)["findings"]
        errors.extend(relevance_review.violations(result["findings"], previous))
    return sorted(errors)
