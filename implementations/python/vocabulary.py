"""Versioned, additive ontology. No project imports or dynamic dispatch."""

from __future__ import annotations

import hashlib
import json
import re
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

ONTOLOGY = "specmake"
PROFILE = Path(__file__).with_name("ontology") / "semantic-index.json"
if not PROFILE.exists():  # source checkout
    PROFILE = Path(__file__).resolve().parents[2] / "ontology/semantic-index.json"


if __package__:
    from . import contracts as t
    from .records import load as load
else:
    import contracts as t
    from records import load as load


def check(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def name(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.:-]*", value))


def registry(extension: t.Record | None = None) -> t.Record:
    spec = load(PROFILE)
    if extension is None:
        extension = {"version": "1"}
    check(
        isinstance(extension, dict) and extension.get("version") == spec["version"] == "1",
        "unsupported vocabulary version",
    )
    check(not set(extension) - {"version", "parents", "relations"}, "unknown vocabulary field")
    parents, relations = spec["parents"], spec["relations"]
    roles = {r["role"] for r in relations.values()}
    errors = []
    for field in ("parents", "relations"):
        additions = extension.get(field, {})
        check(isinstance(additions, dict), f"{field}: expected an object")
        for key, value in additions.items():
            if key in parents or key in relations:
                errors.append(f"{field}.{key}: duplicate definition")
            elif not name(key) or "." not in key or key.endswith("."):
                errors.append(f"{field}.{key}: expected namespace.name")
            else:
                spec[field][key] = value
    graph: dict[str, list[str]] = {}
    for kind, parent in parents.items():
        if kind == "Entity" and parent is None:
            graph[kind] = []
        elif not name(parent) or parent not in parents:
            errors.append(f"parents.{kind}: invalid parent {parent}")
        else:
            graph[kind] = [parent]
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        errors.append(f"inheritance cycle: {exc.args[1]}")
    for key, rel in relations.items():
        if (
            not isinstance(rel, dict)
            or set(rel) != {"source", "target", "role"}
            or not all(name(rel[k]) and rel[k] in parents for k in ("source", "target"))
            or not name(rel["role"])
            or rel["role"] not in roles
        ):
            errors.append(f"relations.{key}: invalid signature")
    check(not errors, "\n".join(errors))
    return spec


def subtype(schema: t.Record, child: str, parent: str) -> bool:
    while child is not None:
        if child == parent:
            return True
        child = schema["parents"][child]
    return False


def validate(schema: t.Record, nodes: t.Records, edges: t.Rows) -> t.Rows:
    """Reject malformed assertions. Dangling identities remain explicit gaps."""
    seen: set[str] = set()
    errors: list[str] = []
    gaps: t.Rows = []
    for key, node in nodes.items():
        kind = node.get("kind")
        if not name(key) or not name(kind) or kind not in schema["parents"]:
            errors.append(f"nodes.{key}: invalid ID or kind {kind}")
    for i, edge in enumerate(edges):
        label = f"edges[{i}]"
        if not isinstance(edge, dict) or set(edge) != set(schema["requiredEdgeFields"]):
            errors.append(f"{label}: expected {schema['requiredEdgeFields']}")
            continue
        label += f" {edge['id']}"
        if not all(name(edge[k]) for k in ("id", "source", "target", "relation")):
            errors.append(f"{label}: invalid identifier")
            continue
        if edge["id"] in seen:
            errors.append(f"{label}: duplicate edge")
        seen.add(edge["id"])
        rel = schema["relations"].get(edge["relation"])
        if rel is None:
            errors.append(f"{label}: unknown relation {edge['relation']}")
            continue
        if (
            edge["standing"] not in schema["standing"]
            or edge["origin"] not in schema["origin"]
            or not isinstance(edge["basis"], dict)
            or not edge["basis"]
            or not isinstance(edge["context"], dict)
            or not isinstance(edge["property"], str)
            or not edge["property"].strip()
            or not isinstance(edge["context"].get("target", "*"), str)
        ):
            errors.append(f"{label}: invalid provenance, property or context")
        if not isinstance(edge["basis"], dict):
            continue
        if edge["origin"] != "authored" and not all(
            edge["basis"].get(k) for k in ("provider", "version", "revision", "locator")
        ):
            errors.append(f"{label}: incomplete provider basis")
        for side in ("source", "target"):
            endpoint = nodes.get(edge[side])
            if not endpoint or (
                endpoint.get("resolution", "resolved") != "resolved"
                and not (endpoint.get("resolution") == "retired" and rel["role"] == "history")
            ):
                gaps.append(
                    dict(
                        edge=edge["id"],
                        endpoint=edge[side],
                        reason=endpoint["resolution"] if endpoint else "missing",
                    )
                )
            if endpoint and name(endpoint["kind"]) and endpoint["kind"] in schema["parents"]:
                if not subtype(schema, endpoint["kind"], rel[side]):
                    errors.append(f"{label}: {side} {edge[side]} requires {rel[side]}")
    check(not errors, "\n".join(errors))
    return gaps


def _canonical(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf8")).hexdigest()


def kind_id(kind_name: str, version: str = "1", ontology: str = ONTOLOGY) -> str:
    return f"ontology:{ontology}:{version}:kind:{kind_name}"


def relation_id(rel_name: str, version: str = "1", ontology: str = ONTOLOGY) -> str:
    return f"ontology:{ontology}:{version}:relation:{rel_name}"


def normalize(schema: t.Record) -> t.Record:
    version = schema["version"]
    return {
        "ontology": ONTOLOGY,
        "version": version,
        "parents": {k: schema["parents"][k] for k in sorted(schema["parents"])},
        "relations": {
            k: {
                "source": schema["relations"][k]["source"],
                "target": schema["relations"][k]["target"],
                "role": schema["relations"][k]["role"],
            }
            for k in sorted(schema["relations"])
        },
    }


def project(
    schema: t.Record,
    *,
    base_path: str = "ontology/semantic-index.json",
    extension_path: str = "metadata/semantic.json",
) -> t.Record:
    """Emit the canonical reflective projection R(S) of a validated schema."""
    norm = normalize(schema)
    version = norm["version"]
    schema_digest = _digest(norm)
    base_spec = load(PROFILE)
    base_parents = base_spec["parents"]
    base_relations = base_spec["relations"]
    nodes: t.Records = {}
    edges: t.Records = {}
    for kind_name, parent in norm["parents"].items():
        locator = (
            {"path": base_path, "pointer": f"/parents/{kind_name}"}
            if kind_name in base_parents
            else {"path": extension_path, "pointer": f"/vocabulary/parents/{kind_name}"}
        )
        definition: t.Record = {
            "identity": [ONTOLOGY, version, "kind", kind_name],
            "ontology": ONTOLOGY,
            "version": version,
            "category": "kind",
            "name": kind_name,
            "parent": parent,
            "locator": locator,
        }
        nid = kind_id(kind_name, version)
        nodes[nid] = {
            "kind": "EntityKind",
            "title": kind_name,
            "digest": _digest(definition),
            "location": locator,
            "properties": {
                "definition@1": definition,
                "ontology@1": ONTOLOGY,
                "version@1": version,
                "parent@1": parent,
                "locator@1": locator,
            },
        }
        if parent is not None:
            eid = f"ontology:parent:{kind_name}"
            edges[eid] = {
                "id": eid,
                "source": nid,
                "target": kind_id(parent, version),
                "relation": "depends_on",
                "property": "definition@1",
                "context": {},
                "origin": "extracted",
                "standing": "accepted",
                "basis": {
                    "provider": "vocabulary",
                    "version": version,
                    "revision": schema_digest,
                    "locator": locator,
                },
            }
    for rel_name, rel in norm["relations"].items():
        locator = (
            {"path": base_path, "pointer": f"/relations/{rel_name}"}
            if rel_name in base_relations
            else {"path": extension_path, "pointer": f"/vocabulary/relations/{rel_name}"}
        )
        definition = {
            "identity": [ONTOLOGY, version, "relation", rel_name],
            "ontology": ONTOLOGY,
            "version": version,
            "category": "relation",
            "name": rel_name,
            "endpoint_roles": ["source", "target"],
            "endpoints": {"source": rel["source"], "target": rel["target"]},
            "role": rel["role"],
            "locator": locator,
        }
        nid = relation_id(rel_name, version)
        nodes[nid] = {
            "kind": "RelationKind",
            "title": rel_name,
            "digest": _digest(definition),
            "location": locator,
            "properties": {
                "definition@1": definition,
                "ontology@1": ONTOLOGY,
                "version@1": version,
                "endpoint_roles@1": ["source", "target"],
                "endpoints@1": {"source": rel["source"], "target": rel["target"]},
                "source_type@1": rel["source"],
                "target_type@1": rel["target"],
                "role@1": rel["role"],
                "locator@1": locator,
            },
        }
        for side in ("source", "target"):
            eid = f"ontology:{side}:{rel_name}"
            edges[eid] = {
                "id": eid,
                "source": nid,
                "target": kind_id(rel[side], version),
                "relation": "depends_on",
                "property": "definition@1",
                "context": {},
                "origin": "extracted",
                "standing": "accepted",
                "basis": {
                    "provider": "vocabulary",
                    "version": version,
                    "revision": schema_digest,
                    "locator": locator,
                },
            }
    return {
        "ontology": ONTOLOGY,
        "version": version,
        "digest": schema_digest,
        "nodes": {k: nodes[k] for k in sorted(nodes)},
        "edges": {k: edges[k] for k in sorted(edges)},
    }


def decode(projection: t.Record) -> t.Record:
    """Reconstruct normalized schema declarations from a reflective registry projection."""
    check(
        isinstance(projection, dict)
        and isinstance(projection.get("ontology"), str)
        and isinstance(projection.get("version"), str)
        and isinstance(projection.get("nodes"), dict),
        "malformed registry projection",
    )
    ontology = projection["ontology"]
    version = projection["version"]
    parents: dict[str, str | None] = {}
    relations: dict[str, dict[str, str]] = {}
    for nid, node in sorted(projection["nodes"].items()):
        definition = node.get("properties", {}).get("definition@1")
        check(isinstance(definition, dict), f"{nid}: missing definition@1")
        category = definition.get("category")
        if node.get("kind") == "EntityKind":
            check(category == "kind", f"{nid}: expected kind definition")
            kind_name = definition["name"]
            check(
                nid == kind_id(kind_name, version, ontology)
                and definition.get("identity") == [ontology, version, "kind", kind_name],
                f"{nid}: mismatched kind identity",
            )
            parents[kind_name] = definition["parent"]
        elif node.get("kind") == "RelationKind":
            check(category == "relation", f"{nid}: expected relation definition")
            rel_name = definition["name"]
            check(
                nid == relation_id(rel_name, version, ontology)
                and definition.get("identity") == [ontology, version, "relation", rel_name]
                and definition.get("endpoint_roles") == ["source", "target"],
                f"{nid}: mismatched relation identity or endpoint roles",
            )
            endpoints = definition["endpoints"]
            relations[rel_name] = {
                "source": endpoints["source"],
                "target": endpoints["target"],
                "role": definition["role"],
            }
        else:
            raise ValueError(f"{nid}: unexpected registry node kind {node.get('kind')}")
    return {
        "ontology": ontology,
        "version": version,
        "parents": {k: parents[k] for k in sorted(parents)},
        "relations": {k: relations[k] for k in sorted(relations)},
    }
