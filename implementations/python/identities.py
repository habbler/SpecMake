"""Offline identity inventories, cross-branch collision reports and reservations."""

from __future__ import annotations

import json
import re
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

if __package__:
    from . import contracts as t
    from . import outputs, project, records, revisions, semantic
else:
    import contracts as t
    import outputs
    import project
    import records
    import revisions
    import semantic

GLOBAL_ID = re.compile(r"^[A-Z]+-[0-9]+$")
FULL_SHA = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
LEDGER_NAME = "metadata/identity-reservations.json"


def canonical_id(value: object) -> bool:
    """Accept the exact global numeric spelling used by declared sources."""
    return isinstance(value, str) and bool(GLOBAL_ID.fullmatch(value))


def _git(root: t.Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        text=True,
        capture_output=True,
    )
    if result.returncode:
        raise ValueError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout.strip()


def _resolve(root: t.Path, revision: str) -> str:
    if not isinstance(revision, str) or not revision or revision.startswith("-"):
        raise ValueError("expected a Git revision")
    value = _git(root, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}")
    if not FULL_SHA.fullmatch(value):
        raise ValueError(f"expected a full commit SHA for {revision}")
    return value


def _merge_bases(root: t.Path, left: str, right: str) -> list[str]:
    result = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "merge-base", "--all", left, right],
        cwd=root,
        text=True,
        capture_output=True,
    )
    if result.returncode not in (0, 1):
        raise ValueError(f"cannot inspect merge base: {result.stderr.strip()}")
    return sorted({line for line in result.stdout.splitlines() if FULL_SHA.fullmatch(line)})


def _semantic_anchor(text: str) -> str:
    value = text.strip()
    match = re.match(r"(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)", value)
    return match.group(1) if match else value[:120]


def _ref_key(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _walk_refs(
    value: object,
    path: str,
    base: t.Record,
    add: t.Callable[[str, t.Record], None],
) -> None:
    if isinstance(value, str):
        if GLOBAL_ID.fullmatch(value):
            add(value, {**base, "field": path, "target": value})
    elif isinstance(value, dict):
        for key in sorted(value):
            child = f"{path}.{key}" if path else str(key)
            if path.endswith(("resolution", "links", "blocked_by")) and GLOBAL_ID.fullmatch(str(key)):
                add(str(key), {**base, "field": child, "target": str(key)})
            _walk_refs(value[key], child, base, add)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _walk_refs(item, f"{path}[{index}]", base, add)


def _declaration(
    key: str,
    title: str,
    path: str | None,
    locator: t.Record,
    digest: str,
    source: str,
    anchor_text: str,
    *,
    kind: str = "Artifact",
    role: str = "body",
    ordinal: int = 0,
    raw_text: str | None = None,
    node: str | None = None,
) -> t.Record:
    declaration: t.Record = {
        "id": key,
        "kind": kind,
        "title": title,
        "path": path,
        "locator": dict(locator, path=path),
        "anchor_text": anchor_text,
        "anchor": {
            "text": anchor_text,
            "raw_text": raw_text if raw_text is not None else anchor_text,
            "role": role,
            "ordinal": ordinal,
        },
        "digest": digest,
        "source": source,
    }
    if node is not None:
        declaration["source_witness"] = node
    return declaration


def _inventory_tree(tree_root: t.Path, revision: str, *, collect_refs: bool = True) -> t.Record:
    diagnostics: list[str] = []
    declarations: dict[str, list[t.Record]] = defaultdict(list)
    targets: dict[str, set[str]] = defaultdict(set)
    contexts: dict[str, list[t.Record]] = defaultdict(list)
    references: dict[str, list[t.Record]] = defaultdict(list)

    def add_ref(target_id: str, ref: t.Record) -> None:
        references[target_id].append(ref)

    try:
        cfg, area = project.config(tree_root)
    except (ValueError, OSError) as exc:
        return {"revision": revision, "project": None, "known": False,
                "diagnostics": [f"{revision}: {exc}"], "ids": {}}
    if __package__:
        from . import specmake as engine
    else:
        import specmake as engine
    locations: t.Records = {}
    groups: t.Records = {}
    token = project.inspection.set(True)
    try:
        try:
            rows = engine.index(tree_root, locations=locations, interventions=groups)
        except (ValueError, OSError) as exc:
            return {"revision": revision, "project": None, "known": False,
                    "diagnostics": [f"{revision}: {exc}"], "ids": {}}
        data: t.Record = {"version": "1", "nodes": {}, "edges": []}
        sem_path = project.local(area, "metadata/semantic.json")
        if sem_path.is_file():
            try:
                data = semantic.read_config(area)
            except (ValueError, OSError) as exc:
                diagnostics.append(f"{revision}: {exc}")
        rows_with_locations = [
            dict(row, location=locations.get(row["id"], {"path": row["path"]}))
            for row in rows
        ]
        try:
            nodes = semantic.import_nodes(tree_root, rows_with_locations, data.get("nodes", {}))
        except (ValueError, OSError) as exc:
            diagnostics.append(f"{revision}: {exc}")
            nodes = semantic.import_nodes(tree_root, rows_with_locations, {})
    finally:
        project.inspection.reset(token)

    project_name = cfg["project"]["name"]
    workspace = area.relative_to(tree_root).as_posix()
    file_keys = set(cfg.get("files", {}))
    row_ids = {row["id"] for row in rows}
    for row in rows:
        key = row["id"]
        loc = locations.get(key, {"path": row["path"]})
        node = nodes.get(key, {})
        if key in file_keys:
            source, anchor = "file", key
        elif str(row["path"]).startswith(".agents/skills/"):
            source, anchor = "workflow", key
        else:
            source, anchor = "section", row["title"]
        locator = {"start": loc.get("start", 0), "end": loc.get("end", 0),
                   "line": loc.get("line", 1)}
        declarations[key].append(_declaration(
            key, row["title"], row["path"], locator, row["digest"], source, anchor,
            kind=str(node.get("kind", "Artifact")),
        ))

    # Semantic global nodes not indexed from configured sources (for example tests).
    for key in sorted(nodes):
        if not GLOBAL_ID.fullmatch(key) or key in row_ids or key in groups:
            continue
        node = nodes[key]
        if not isinstance(node, dict):
            continue
        kind = str(node.get("kind", "Artifact"))
        title = str(node.get("title", key))
        regions = node.get("regions")
        if isinstance(regions, list) and regions:
            if node.get("resolution") not in ("resolved", None):
                diagnostics.append(f"{revision}: {key}: semantic region {node.get('resolution')}")
            for region in regions:
                if not isinstance(region, dict):
                    continue
                span = region.get("selected")
                role = str(region.get("role", "declaration"))
                ordinal = int(region.get("ordinal", 0))
                if isinstance(span, dict):
                    path = str(span.get("path"))
                    start, end = int(span.get("start", 0)), int(span.get("end", 0))
                    try:
                        raw = project.local(tree_root, path).read_bytes()
                        raw_text = raw[start:end].decode("utf-8", errors="replace")
                    except (ValueError, OSError, UnicodeDecodeError):
                        raw_text = ""
                    locator = {"start": start, "end": end, "line": int(span.get("line", 1))}
                    declarations[key].append(_declaration(
                        key, title, path, locator, str(span.get("digest", "")), "semantic",
                        _semantic_anchor(raw_text), kind=kind, role=role, ordinal=ordinal,
                        raw_text=raw_text, node=key,
                    ))
                else:
                    declarations[key].append(_declaration(
                        key, title, None, {"start": 0, "end": 0, "line": 1},
                        str(node.get("digest", "")), "semantic", title, kind=kind,
                        role=role, ordinal=ordinal, node=key,
                    ))
        else:
            declarations[key].append(_declaration(
                key, title, None, {"start": 0, "end": 0, "line": 1},
                str(node.get("digest", "")), "semantic", title, kind=kind, node=key,
            ))

    # Obligations are validated by index(); only filename and structured metadata remain.
    for key, group in sorted(groups.items()):
        rel = f"metadata/obligations/{key}.json"
        ob_path = project.local(area, rel)
        try:
            raw = ob_path.read_bytes()
            digest = outputs.sha(raw)
        except OSError:
            raw, digest = b"", outputs.sha(b"")
        declarations[key].append(_declaration(
            key, str(group.get("title", key)), rel,
            {"start": 0, "end": len(raw), "line": 1}, digest, "obligation", key,
            kind="Obligation",
        ))
        for target in group.get("targets", []):
            if isinstance(target, str) and target:
                targets[key].add(target)

    if collect_refs:
        for row in rows:
            for dep in row["depends"]:
                add_ref(dep, {"kind": "trace", "witness": row["id"], "consumer": row["id"],
                              "producer": dep, "field": "depends", "target": dep})
        for key, group in sorted(groups.items()):
            base_ref: t.Record = {"kind": "obligation", "witness": key, "obligation": key}
            for field in ("links", "blocked_by", "resolution"):
                _walk_refs(group.get(field, {}), field, base_ref, add_ref)
        github_path = project.local(area, "metadata/github.json")
        if github_path.is_file():
            try:
                bindings = records.load(github_path)
                if isinstance(bindings, dict):
                    for key, issue in sorted(bindings.items()):
                        if GLOBAL_ID.fullmatch(str(key)):
                            add_ref(str(key), {"kind": "github_binding", "witness": key,
                                               "field": "binding", "target": key, "issue": issue})
            except (ValueError, OSError) as exc:
                diagnostics.append(f"{revision}: {exc}")
        known_ids = set(declarations) | set(nodes) | set(groups)
        for key in sorted(nodes):
            node = nodes[key]
            if isinstance(node, dict):
                base_ref = {"kind": "semantic_node", "witness": key, "node": key}
                _walk_refs(node.get("properties", {}), "properties", base_ref, add_ref)
        edges = data.get("edges", [])
        if not isinstance(edges, list):
            diagnostics.append(f"{revision}: invalid semantic edges")
            edges = []
        for edge in edges:
            if not isinstance(edge, dict):
                diagnostics.append(f"{revision}: invalid semantic edge")
                continue
            base_ref = {"kind": "semantic_edge", "witness": edge.get("id"),
                        "source": edge.get("source"), "target": edge.get("target"),
                        "relation": edge.get("relation"), "context": edge.get("context"),
                        "standing": edge.get("standing"), "origin": edge.get("origin")}
            _walk_refs(edge, "", base_ref, add_ref)
            for endpoint in (edge.get("source"), edge.get("target")):
                if isinstance(endpoint, str) and GLOBAL_ID.fullmatch(endpoint):
                    if isinstance(edge.get("context"), dict) and edge.get("context"):
                        contexts[endpoint].append(dict(edge["context"]))
                    if endpoint not in known_ids:
                        diagnostics.append(f"{revision}: dangling semantic edge {edge.get('id')}: {endpoint}")
            basis = edge.get("basis")
            if isinstance(basis, dict):
                for value in basis.values():
                    if isinstance(value, str) and GLOBAL_ID.fullmatch(value) and value not in known_ids:
                        diagnostics.append(f"{revision}: dangling semantic reference {edge.get('id')}: {value}")

    ids: t.Records = {}
    for key in sorted(declarations):
        items = sorted(
            declarations[key],
            key=lambda item: (
                str(item.get("path") or ""),
                int(item.get("locator", {}).get("start", 0)),
                str(item.get("anchor", {}).get("role", "")),
                int(item.get("anchor", {}).get("ordinal", 0)),
            ),
        )
        unique_refs = {_ref_key(ref): ref for ref in references.get(key, [])}
        unique_contexts = {_ref_key(value): value for value in contexts.get(key, [])}
        ids[key] = {
            "declarations": items,
            "targets": sorted(targets.get(key, set())),
            "contexts": [unique_contexts[k] for k in sorted(unique_contexts)],
            "references": [unique_refs[k] for k in sorted(unique_refs)],
        }
    diagnostics = sorted(set(diagnostics))
    return {
        "revision": revision,
        "project": {"name": project_name, "workspace": workspace},
        "known": not diagnostics,
        "diagnostics": diagnostics,
        "ids": ids,
    }


def inventory(root: t.Path, revision: str) -> t.Record:
    sha = _resolve(root, revision)
    with revisions.tree(root, sha) as (tree_root, commit):
        return _inventory_tree(tree_root, commit)


def _decl_key(declaration: t.Record) -> tuple[str, str, int]:
    anchor = declaration.get("anchor", {})
    return (str(declaration.get("anchor_text")), str(anchor.get("role", "body")),
            int(anchor.get("ordinal", 0)))


def _signature(declarations: list[t.Record]) -> tuple[object, ...]:
    return tuple(sorted(
        (_decl_key(item), str(item.get("path")), item.get("locator", {}).get("start"),
         item.get("locator", {}).get("end"), str(item.get("digest")))
        for item in declarations
    ))


def _relation(base: t.Record, side: t.Record) -> str:
    a, b = base.get("locator", {}), side.get("locator", {})
    if a.get("path") != b.get("path") or a.get("start") != b.get("start"):
        return "move"
    if base.get("digest") != side.get("digest"):
        return "edit"
    return "same"


def _lineage_commits(root: t.Path, base: str, side: str) -> list[str] | None:
    result = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "rev-list", "--reverse", "--first-parent",
         f"{base}..{side}"],
        cwd=root, text=True, capture_output=True,
    )
    if result.returncode:
        return None
    return [line for line in result.stdout.splitlines() if FULL_SHA.fullmatch(line)]


def _meaningful_change(base_decls: list[t.Record], side_decls: list[t.Record]) -> bool:
    base_sig, side_sig = _signature(base_decls), _signature(side_decls)
    if base_sig == side_sig:
        return False
    base_keys = {_decl_key(item) for item in base_decls}
    side_keys = {_decl_key(item) for item in side_decls}
    if base_keys != side_keys or len(base_decls) != len(side_decls):
        return True
    base_by_key = {_decl_key(item): item for item in base_decls}
    side_by_key = {_decl_key(item): item for item in side_decls}
    for key in base_keys:
        before, after = base_by_key[key], side_by_key[key]
        if before.get("path") != after.get("path") or before.get("digest") != after.get("digest"):
            return True
    return False


def _declared_keys_at(
    root: t.Path,
    commit: str,
    cache: dict[str, set[str] | None],
) -> set[str] | None:
    if commit in cache:
        return cache[commit]
    if __package__:
        from . import specmake as engine
    else:
        import specmake as engine
    try:
        with revisions.tree(root, commit) as (tree_root, sha):
            cfg, area = project.config(tree_root)
            token = project.inspection.set(True)
            try:
                groups: t.Records = {}
                rows = engine.index(tree_root, interventions=groups)
            finally:
                project.inspection.reset(token)
            keys = {row["id"] for row in rows} | set(groups)
            sem_path = project.local(area, "metadata/semantic.json")
            if sem_path.is_file():
                data = semantic.read_config(area)
                keys.update(str(key) for key in data.get("nodes", {}) if GLOBAL_ID.fullmatch(str(key)))
            cache[commit] = keys
            return keys
    except (ValueError, OSError):
        cache[commit] = None
        return None


def _lineages(
    root: t.Path,
    base: str,
    side: str,
    ids: set[str],
    cache: dict[str, set[str] | None],
) -> dict[str, t.Record]:
    result: dict[str, t.Record] = {
        key: {"available": True, "disappeared": False, "witness": None} for key in ids
    }
    if not ids:
        return result
    commits = _lineage_commits(root, base, side)
    if commits is None:
        return {key: {"available": False, "disappeared": False, "witness": None} for key in ids}
    present = {key: True for key in ids}
    for commit in commits:
        known = _declared_keys_at(root, commit, cache)
        if known is None:
            for key in ids:
                result[key] = {"available": False, "disappeared": False, "witness": None}
            continue
        for key in ids:
            now = key in known
            if result[key]["available"] and present[key] and not now:
                result[key]["disappeared"] = True
                result[key]["witness"] = commit
            present[key] = now
    return result


def _classify_inherited(
    base_decls: list[t.Record],
    left_decls: list[t.Record],
    right_decls: list[t.Record],
    left_lineage: t.Record,
    right_lineage: t.Record,
) -> tuple[str, t.Record]:
    base_sig = _signature(base_decls)
    left_sig, right_sig = _signature(left_decls), _signature(right_decls)
    if base_sig == left_sig == right_sig:
        return "inherited_unchanged", {}
    base_by_key = {_decl_key(item): item for item in base_decls}
    details: t.Record = {}

    def side_info(decls: list[t.Record], lineage: t.Record) -> tuple[str, str]:
        by_key: dict[tuple[str, str, int], t.Record] = {}
        for item in decls:
            key = _decl_key(item)
            if key in by_key:
                return "competing", "competing locators for inherited declaration anchor"
            by_key[key] = item
        if set(by_key) != set(base_by_key):
            if not lineage.get("available", False):
                return "unknown", "lineage history unavailable"
            if lineage.get("disappeared"):
                return "unknown", f"disappearance or reintroduction at {lineage.get('witness')}"
            paths = {item.get("path") for item in decls}
            base_paths = {item.get("path") for item in base_decls}
            return ("edit", "") if paths == base_paths else ("unknown", "competing locators")
        relations = [_relation(base_by_key[key], by_key[key]) for key in base_by_key]
        if not lineage.get("available", False):
            return "unknown", "lineage history unavailable"
        if lineage.get("disappeared"):
            return "unknown", f"disappearance or reintroduction at {lineage.get('witness')}"
        if "move" in relations:
            return "move", ""
        if "edit" in relations:
            return "edit", ""
        return "same", ""

    left_rel, left_reason = side_info(left_decls, left_lineage)
    right_rel, right_reason = side_info(right_decls, right_lineage)
    details["left"] = {"relation": left_rel, "reason": left_reason}
    details["right"] = {"relation": right_rel, "reason": right_reason}
    for relation, reason in ((left_rel, left_reason), (right_rel, right_reason)):
        if relation in ("unknown", "competing"):
            return "unknown", {**details, "reason": reason or "uncertain lineage"}
    if left_rel == right_rel == "same":
        return "inherited_unchanged", details
    return ("inherited_move" if "move" in (left_rel, right_rel) else "inherited_edit"), details


def _side(entry: t.Record, include_refs: bool = True) -> t.Record:
    if include_refs:
        return {
            "declarations": entry["declarations"],
            "targets": entry["targets"],
            "contexts": entry["contexts"],
            "references": entry["references"],
        }
    return {"declarations": entry["declarations"]}


def collisions(root: t.Path, left_revision: str, right_revision: str) -> t.Record:
    diagnostics: list[str] = []
    left_sha = _resolve(root, left_revision)
    right_sha = _resolve(root, right_revision)
    bases = _merge_bases(root, left_sha, right_sha)
    report: t.Record = {
        "version": 1, "left": left_sha, "right": right_sha, "base": None,
        "merge_bases": bases, "known": [], "unknown": [], "collisions": [],
        "inherited": [], "diagnostics": diagnostics, "complete": False, "clean": False,
    }
    if len(bases) != 1:
        diagnostics.append("no merge base: unrelated repository histories" if not bases
                           else f"multiple merge bases: {', '.join(bases)}")
        return report
    base_sha = bases[0]
    report["base"] = base_sha
    base_inv = inventory(root, base_sha)
    left_inv = inventory(root, left_sha)
    right_inv = inventory(root, right_sha)
    for side_name, inv in (("base", base_inv), ("left", left_inv), ("right", right_inv)):
        diagnostics.extend(f"{side_name}: {item}" for item in inv.get("diagnostics", []))
    try:
        cfg, area = project.config(root)
        root_scope = (cfg["project"]["name"], area.relative_to(root).as_posix())
    except (ValueError, OSError) as exc:
        root_scope = None
        diagnostics.append(f"root project scope: {exc}")
    scopes = {
        "base": (base_inv["project"]["name"], base_inv["project"]["workspace"]) if base_inv.get("project") else None,
        "left": (left_inv["project"]["name"], left_inv["project"]["workspace"]) if left_inv.get("project") else None,
        "right": (right_inv["project"]["name"], right_inv["project"]["workspace"]) if right_inv.get("project") else None,
    }
    distinct = {value for value in scopes.values() if value is not None}
    scope_ok = not (
        len(distinct) != 1 or any(value is None for value in scopes.values()) or (
            root_scope is not None and distinct != {root_scope}
        )
    )
    if not scope_ok:
        diagnostics.append(f"incompatible project scope: {scopes} root={root_scope}")
    diagnostics[:] = sorted(set(diagnostics))
    report["complete"] = not diagnostics
    base_ids, left_ids, right_ids = base_inv["ids"], left_inv["ids"], right_inv["ids"]
    available = all(inv.get("project") is not None for inv in (base_inv, left_inv, right_inv))
    if not scope_ok or not available:
        return report

    for key in sorted(set(left_ids) & set(right_ids) - set(base_ids)):
        report["known"].append(key)
        report["collisions"].append({
            "id": key, "status": "collision", "origin": "independent_introduction",
            "base": None, "left": _side(left_ids[key]), "right": _side(right_ids[key]),
            "proposed_resolution": {
                "policy": "independent additions require manual review",
                "left": {"action": "pending", "target": None},
                "right": {"action": "pending", "target": None},
                "unresolved": True,
            },
        })

    inherited_candidates = sorted(set(base_ids) & set(left_ids) & set(right_ids))
    cache: dict[str, set[str] | None] = {}
    inherited_set = set(inherited_candidates)
    left_hist = _lineages(root, base_sha, left_sha, inherited_set, cache)
    right_hist = _lineages(root, base_sha, right_sha, inherited_set, cache)
    for key in inherited_candidates:
        base_decls = base_ids[key]["declarations"]
        left_decls, right_decls = left_ids[key]["declarations"], right_ids[key]["declarations"]
        left_lineage = left_hist.get(key, {"available": False, "disappeared": False})
        right_lineage = right_hist.get(key, {"available": False, "disappeared": False})
        lineage_issue = None
        for side_name, lineage in (("left", left_lineage), ("right", right_lineage)):
            if not lineage.get("available", False):
                lineage_issue = f"{side_name} lineage history unavailable"
            elif lineage.get("disappeared"):
                lineage_issue = f"{side_name} disappearance or reintroduction at {lineage.get('witness')}"
        changed = _meaningful_change(base_decls, left_decls) or _meaningful_change(base_decls, right_decls)
        if not changed and not lineage_issue:
            continue
        if lineage_issue:
            status, details = "unknown", {"reason": lineage_issue, "left": left_lineage, "right": right_lineage}
        else:
            status, details = _classify_inherited(
                base_decls, left_decls, right_decls, left_lineage, right_lineage,
            )
        if status == "inherited_unchanged":
            continue
        if status == "unknown":
            report["unknown"].append(key)
            report["collisions"].append({
                "id": key, "status": "unknown", "origin": "uncertain", "base": _side(base_ids[key], False),
                "left": _side(left_ids[key], False), "right": _side(right_ids[key], False),
                "proposed_resolution": {
                    "policy": "keep inherited meaning only after lineage review",
                    "left": {"action": "pending", "target": None},
                    "right": {"action": "pending", "target": None},
                    "unresolved": True,
                },
                "details": details,
            })
        else:
            report["inherited"].append({
                "id": key, "status": status, "base": base_decls, "left": left_decls,
                "right": right_decls, "details": details,
            })
    report["known"].sort()
    report["unknown"].sort()
    report["clean"] = report["complete"] and not report["known"] and not report["unknown"]
    return report


def verify_reference_witnesses(inventory_data: t.Record, expected: list[t.Record]) -> list[str]:
    errors: list[str] = []
    ids = inventory_data.get("ids", {})
    for wanted in expected:
        target = wanted.get("target")
        entry = ids.get(target) if isinstance(target, str) else None
        if not isinstance(entry, dict):
            errors.append(f"missing identity {target!r}")
            continue
        if not any(
            isinstance(ref, dict) and all(ref.get(key) == value for key, value in wanted.items())
            for ref in entry.get("references", [])
        ):
            errors.append(f"missing reference witness {wanted}")
    return errors


def validate_ledger(data: object, project_name: str | None = None) -> t.Record:
    if not isinstance(data, dict):
        raise ValueError("identity reservations ledger must be an object")
    if set(data) != {"version", "project", "allocations"}:
        raise ValueError("identity reservations ledger has unknown or missing keys")
    if type(data.get("version")) is not int or data.get("version") != 1:
        raise ValueError("identity reservations ledger requires version 1")
    project = data.get("project")
    if not isinstance(project, str) or not project.strip():
        raise ValueError("identity reservations ledger requires a project name")
    if project_name is not None and project != project_name:
        raise ValueError(f"identity reservations ledger project {project!r} does not match {project_name!r}")
    raw_allocations = data.get("allocations")
    if not isinstance(raw_allocations, list):
        raise ValueError("identity reservations ledger allocations must be an array")
    seen: set[str] = set()
    rows: list[t.Record] = []
    for raw in raw_allocations:
        if not isinstance(raw, dict) or set(raw) != {"issue", "base", "ids", "status"}:
            raise ValueError("identity reservations allocation has unknown or missing keys")
        issue = raw.get("issue")
        if type(issue) is not int or issue <= 0:
            raise ValueError(f"malformed allocation issue {issue!r}")
        base = raw.get("base")
        if not isinstance(base, str) or not FULL_SHA.fullmatch(base):
            raise ValueError(f"malformed allocation base {base!r}")
        status = raw.get("status")
        if status not in ("active", "retired"):
            raise ValueError(f"unknown allocation status {status!r}")
        ids = raw.get("ids")
        if not isinstance(ids, list) or not ids:
            raise ValueError("allocation ids must be a nonempty array")
        normalized_ids: list[str] = []
        for value in ids:
            if not canonical_id(value):
                raise ValueError(f"malformed global numeric ID {value!r}")
            assert isinstance(value, str)
            if value in seen:
                raise ValueError(f"identity {value} is already reserved")
            seen.add(value)
            normalized_ids.append(value)
        rows.append({"issue": issue, "base": base, "ids": sorted(normalized_ids), "status": status})
    rows.sort(key=lambda row: (row["issue"], row["base"], tuple(row["ids"]), row["status"]))
    return {"version": 1, "project": project, "allocations": rows}


def validate_transition(
    old: object,
    new: object,
    project_name: str | None = None,
    declared_ids: set[str] | None = None,
    authority_base: str | None = None,
) -> t.Record:
    old_ledger = validate_ledger(old, project_name)
    new_ledger = validate_ledger(new, project_name)
    if old_ledger["project"] != new_ledger["project"]:
        raise ValueError("identity reservations ledger project changed")
    old_rows = {(row["issue"], row["base"], tuple(row["ids"])): row for row in old_ledger["allocations"]}
    new_rows = {(row["issue"], row["base"], tuple(row["ids"])): row for row in new_ledger["allocations"]}
    old_ids = {value for row in old_ledger["allocations"] for value in row["ids"]}
    added_ids: set[str] = set()
    for key, row in old_rows.items():
        if key not in new_rows:
            raise ValueError(f"allocation deleted: issue {row['issue']} ids {row['ids']}")
        updated = new_rows[key]
        if updated["status"] != row["status"] and not (
            row["status"] == "active" and updated["status"] == "retired"
        ):
            raise ValueError(f"allocation status may only move from active to retired: {row['ids']}")
    for key, row in new_rows.items():
        if key in old_rows:
            continue
        if row["status"] != "active":
            raise ValueError(f"new allocation must be active: {row['ids']}")
        if not isinstance(authority_base, str) or not FULL_SHA.fullmatch(authority_base):
            raise ValueError("new allocations require a pinned full authority revision")
        if row["base"] != authority_base:
            raise ValueError(f"new allocation base {row['base']} does not match pinned authority {authority_base}")
        reused = old_ids & set(row["ids"])
        if reused:
            raise ValueError(f"retired or existing identifiers cannot be reused: {sorted(reused)}")
        added_ids.update(row["ids"])
    if declared_ids is not None:
        conflicts = added_ids & set(declared_ids)
        if conflicts:
            raise ValueError(f"declared identifiers cannot be reserved: {sorted(conflicts)}")
    return new_ledger


def _ledger_from_tree(tree_root: t.Path, project_name: str) -> tuple[bool, t.Record | None, list[str]]:
    cfg, area = project.config(tree_root)
    path = project.local(area, LEDGER_NAME)
    if not path.is_file():
        return False, None, []
    try:
        return True, validate_ledger(records.load(path), project_name), []
    except (ValueError, OSError) as exc:
        return True, None, [str(exc)]


def _historically_declared(root: t.Path, authority: str, key: str, cfg: t.Record) -> bool | None:
    """Check configured declaration scopes across authority history; None means uncertainty."""
    shallow = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "rev-parse", "--is-shallow-repository"],
        cwd=root, text=True, capture_output=True,
    )
    if shallow.returncode or shallow.stdout.strip() == "true":
        return None
    workspace = str(cfg["project"].get("workspace", "."))
    prefix = "" if workspace in ("", ".") else workspace.rstrip("/") + "/"
    source_paths = [":(glob)" + str(pattern) for pattern in cfg["sources"]["sections"]]
    source_paths += [":(literal)" + str(path) for path in cfg.get("files", {}).values()]
    checks: list[list[str]] = []
    if source_paths:
        checks.append(["log", "--format=%H", "-G", f"^## {key} ", authority, "--", *source_paths])
    checks.append(["log", "--format=%H", "-G", f"^[[:space:]]*{key}[[:space:]]*=",
                   authority, "--", "specmake.toml"])
    workflow_ids = [key] + (["SK-" + key[5:]] if key.startswith("PROC-") else [])
    for workflow_id in workflow_ids:
        checks.append(["log", "--format=%H", "-S", f'"{workflow_id}"',
                       authority, "--", ".agents/skills"])
    checks.append(["log", "--format=%H", authority, "--",
                   prefix + f"metadata/obligations/{key}.json"])
    checks.append(["log", "--format=%H", "-G", f'"{key}"[[:space:]]*:',
                   authority, "--", prefix + "metadata/semantic.json"])
    for args in checks:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", *args],
            cwd=root, text=True, capture_output=True,
        )
        if result.returncode:
            return None
        if result.stdout.strip():
            return True
    return False


def reserve(root: t.Path, authority_ref: str, expect: str, issue: int, ids: list[str]) -> t.Record:
    if not isinstance(expect, str) or not FULL_SHA.fullmatch(expect):
        raise ValueError("expected a full commit SHA")
    if type(issue) is not int or issue <= 0:
        raise ValueError("issue must be a positive integer")
    if not isinstance(ids, list) or not ids:
        raise ValueError("supply at least one explicit ID")
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate requested ID")
    for value in ids:
        if not canonical_id(value):
            raise ValueError(f"malformed global numeric ID {value!r}")
    actual = _resolve(root, authority_ref)
    if actual != expect:
        raise ValueError(f"authority ref resolves to {actual}, expected {expect}")
    inv = inventory(root, actual)
    if not inv["known"]:
        raise ValueError("authority inventory invalid: " + "; ".join(inv["diagnostics"]))
    project_name = inv["project"]["name"]
    declared = set(inv["ids"])
    with revisions.tree(root, actual) as (tree_root, _):
        cfg, _ = project.config(tree_root)
        exists, existing, errors = _ledger_from_tree(tree_root, project_name)
    if errors:
        raise ValueError("invalid existing identity reservations ledger: " + "; ".join(errors))
    if not exists or existing is None:
        existing = {"version": 1, "project": project_name, "allocations": []}
    reserved = {value for row in existing["allocations"] for value in row["ids"]}
    conflicts_declared = sorted(set(ids) & declared)
    if conflicts_declared:
        raise ValueError(f"declared identifiers are grandfathered and cannot be reserved: {conflicts_declared}")
    conflicts_reserved = sorted(set(ids) & reserved)
    if conflicts_reserved:
        raise ValueError(f"identifiers already reserved and cannot be reused: {conflicts_reserved}")
    for value in sorted(ids):
        historical = _historically_declared(root, actual, value, cfg)
        if historical is None:
            raise ValueError(f"cannot verify prior history for identifier {value}; historical uncertainty")
        if historical:
            raise ValueError(f"identifier {value} appeared in prior authority history without a ledger account")
    proposed = validate_ledger({
        "version": 1, "project": project_name,
        "allocations": [*existing["allocations"], {
            "issue": issue, "base": actual, "ids": sorted(ids), "status": "active",
        }],
    }, project_name)
    active_ids = {
        value for row in proposed["allocations"]
        if row["status"] == "active" and row["issue"] == issue for value in row["ids"]
    }
    consumed = sorted(active_ids & declared)
    available = sorted(active_ids - declared)
    if _resolve(root, authority_ref) != actual:
        raise ValueError("authority ref changed before output")
    return {
        "ok": True, "version": 1, "project": project_name, "issue": issue, "base": actual,
        "requested": sorted(ids), "available": available, "consumed": consumed,
        "ledger": proposed, "status": "preview",
    }


def check(root: t.Path, authority: str, candidate: str, issue: int) -> t.Record:
    if type(issue) is not int or issue <= 0:
        raise ValueError("issue must be a positive integer")
    authority_sha = _resolve(root, authority)
    candidate_sha = _resolve(root, candidate)
    report: t.Record = {
        "ok": False, "status": "invalid", "advisory": False, "issue": issue,
        "authority": authority_sha, "candidate": candidate_sha, "new_ids": [],
        "consumed": [], "remaining": [], "inherited": [], "uncertain": [], "removed": [],
        "diagnostics": [],
    }
    ancestor = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "merge-base", "--is-ancestor", authority_sha, candidate_sha],
        cwd=root, capture_output=True,
    )
    if ancestor.returncode != 0:
        report["diagnostics"].append(
            f"candidate {candidate_sha} is not a descendant of pinned authority {authority_sha}"
        )
        return report
    authority_inv = inventory(root, authority_sha)
    candidate_inv = inventory(root, candidate_sha)
    for side, inv in (("authority", authority_inv), ("candidate", candidate_inv)):
        report["diagnostics"].extend(f"{side}: {item}" for item in inv.get("diagnostics", []))
    if not authority_inv.get("project") or not candidate_inv.get("project"):
        return report
    if authority_inv["project"] != candidate_inv["project"]:
        report["diagnostics"].append("incompatible project scope between authority and candidate")
        return report
    project_name = candidate_inv["project"]["name"]
    with revisions.tree(root, authority_sha) as (authority_tree, _):
        authority_exists, authority_ledger, authority_errors = _ledger_from_tree(authority_tree, project_name)
        authority_cfg, _ = project.config(authority_tree)
    with revisions.tree(root, candidate_sha) as (candidate_tree, _):
        candidate_exists, candidate_ledger, candidate_errors = _ledger_from_tree(candidate_tree, project_name)
    report["diagnostics"].extend(f"authority ledger: {item}" for item in authority_errors)
    report["diagnostics"].extend(f"candidate ledger: {item}" for item in candidate_errors)
    if report["diagnostics"]:
        return report
    authority_ids, candidate_ids = authority_inv["ids"], candidate_inv["ids"]
    new_ids = sorted(set(candidate_ids) - set(authority_ids))
    report["new_ids"] = new_ids
    report["removed"] = sorted(set(authority_ids) - set(candidate_ids))
    if not authority_exists and not candidate_exists:
        report["status"] = "unavailable"
        report["advisory"] = True
        report["ok"] = True
        report["diagnostics"].append(
            "no identity reservations ledger in authority or candidate; advisory unavailable for legacy projects"
        )
        return report
    if authority_exists != candidate_exists or authority_ledger != candidate_ledger:
        report["diagnostics"].append("candidate changed the identity reservations ledger; workers cannot self-reserve")
        return report
    assert authority_ledger is not None
    for row in authority_ledger["allocations"]:
        base = row["base"]
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "merge-base", "--is-ancestor", base, candidate_sha],
            cwd=root, capture_output=True,
        )
        if result.returncode != 0:
            report["diagnostics"].append(
                f"allocation base {base} for issue {row['issue']} is not an ancestor of candidate"
            )
    active_issue = [
        row for row in authority_ledger["allocations"]
        if row["status"] == "active" and row["issue"] == issue
    ]
    active_ids = sorted({value for row in active_issue for value in row["ids"]})
    report["consumed"] = sorted(set(active_ids) & set(candidate_ids))
    report["remaining"] = sorted(set(active_ids) - set(candidate_ids))
    owners: dict[str, list[t.Record]] = defaultdict(list)
    for row in authority_ledger["allocations"]:
        for value in row["ids"]:
            owners[value].append(row)
    for value in new_ids:
        rows = owners.get(value, [])
        active_for_value = [row for row in rows if row["status"] == "active"]
        if any(row["issue"] == issue for row in active_for_value):
            historical = _historically_declared(root, authority_sha, value, authority_cfg)
            if historical is not False:
                report["diagnostics"].append(
                    f"{value} has prior authority history or unavailable history; resolve reuse uncertainty"
                )
            continue
        if any(row["issue"] != issue for row in active_for_value):
            issues = sorted({row["issue"] for row in active_for_value})
            report["diagnostics"].append(f"{value} is reserved for issue {issues}, not requested issue {issue}")
        elif any(row["status"] == "retired" for row in rows):
            report["diagnostics"].append(f"{value} belongs to a retired reservation and cannot be reused")
        elif active_issue and not report["remaining"]:
            report["diagnostics"].append(f"{value} is not reserved for issue {issue}; allocated set is exhausted")
        else:
            report["diagnostics"].append(f"{value} is not reserved for issue {issue} (missing reservation)")
    existing_ids = sorted(set(authority_ids) & set(candidate_ids))
    cache: dict[str, set[str] | None] = {}
    histories = _lineages(root, authority_sha, candidate_sha, set(existing_ids), cache)
    for key in existing_ids:
        base_decls, side_decls = authority_ids[key]["declarations"], candidate_ids[key]["declarations"]
        lineage = histories.get(key, {"available": False, "disappeared": False})
        if not lineage.get("available", False) or lineage.get("disappeared"):
            report["uncertain"].append(key)
            reason = ("lineage history unavailable" if not lineage.get("available", False)
                      else f"disappearance or reintroduction at {lineage.get('witness')}")
            report["diagnostics"].append(f"uncertain lineage for existing identity {key}: {reason}")
            continue
        if not _meaningful_change(base_decls, side_decls):
            continue
        status, details = _classify_inherited(
            base_decls, side_decls, side_decls,
            {"available": True, "disappeared": False}, lineage,
        )
        if status == "unknown":
            report["uncertain"].append(key)
            report["diagnostics"].append(f"uncertain lineage for existing identity {key}: {details.get('reason', details)}")
        elif status != "inherited_unchanged":
            report["inherited"].append({
                "id": key, "status": status, "base": base_decls, "candidate": side_decls,
                "details": details,
            })
    report["diagnostics"] = sorted(set(report["diagnostics"]))
    report["ok"] = not report["diagnostics"]
    report["status"] = "complete" if report["ok"] else "invalid"
    return report


def _read_json(root: t.Path, value: str | None) -> t.Record | None:
    if value is None:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = project.local(root, value)
    return records.load(path)


def run(root: t.Path, args: Any) -> int:
    def emit(payload: object, code: int) -> int:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        return code

    try:
        if args.operation == "collisions":
            report = collisions(root, args.left, args.right)
            return emit(report, 0 if report["complete"] else 1)
        if args.operation == "reserve":
            return emit(reserve(root, args.authority_ref, args.expect, args.issue, args.ids), 0)
        if args.operation == "check":
            report = check(root, args.authority, args.candidate, args.issue)
            return emit(report, 0 if report["ok"] else 1)
        if args.operation == "ledger":
            cfg, _ = project.config(root)
            project_name = cfg["project"]["name"]
            old = _read_json(root, args.old)
            if old is None:
                old = {"version": 1, "project": project_name, "allocations": []}
            new = _read_json(root, args.new)
            if new is None:
                raise ValueError(f"missing ledger {args.new}")
            declared = None
            authority_base = None
            if args.authority:
                authority_base = _resolve(root, args.authority)
                inv = inventory(root, authority_base)
                if not inv["known"]:
                    raise ValueError("authority inventory invalid: " + "; ".join(inv["diagnostics"]))
                declared = set(inv["ids"])
            normalized = validate_transition(
                old, new, project_name, declared_ids=declared, authority_base=authority_base,
            )
            return emit({"ok": True, "ledger": normalized}, 0)
        raise ValueError(f"unknown identities operation {args.operation}")
    except (ValueError, OSError, KeyError) as exc:
        return emit({"ok": False, "diagnostics": [str(exc)]}, 1)
