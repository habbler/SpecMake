"""Versioned, additive ontology. No project imports or dynamic dispatch."""

from graphlib import CycleError, TopologicalSorter
import json
from pathlib import Path
import re

PROFILE = Path(__file__).with_name("ontology") / "semantic-index.json"
if not PROFILE.exists():  # source checkout
    PROFILE = Path(__file__).resolve().parents[2] / "ontology/semantic-index.json"


def load(path):
    duplicates = []

    def object_pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                duplicates.append(key)
            result[key] = value
        return result

    obj = json.loads(path.read_text("utf8"), object_pairs_hook=object_pairs)
    if duplicates:
        raise ValueError(f"{path}: duplicate keys {duplicates}")
    if not isinstance(obj, dict):
        raise ValueError(f"{path}: expected an object")
    return obj


def check(condition, message):
    if not condition:
        raise ValueError(message)


def name(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.:-]*", value))


def registry(extension=None):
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
    graph = {}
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


def subtype(schema, child, parent):
    while child is not None:
        if child == parent:
            return True
        child = schema["parents"][child]
    return False


def validate(schema, nodes, edges):
    """Reject malformed assertions. Dangling identities remain explicit gaps."""
    seen, errors, gaps = set(), [], []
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
            node = nodes.get(edge[side])
            if not node or (
                node.get("resolution", "resolved") != "resolved"
                and not (node.get("resolution") == "retired" and rel["role"] == "history")
            ):
                gaps.append(
                    dict(
                        edge=edge["id"],
                        endpoint=edge[side],
                        reason=node["resolution"] if node else "missing",
                    )
                )
            if node and name(node["kind"]) and node["kind"] in schema["parents"]:
                if not subtype(schema, node["kind"], rel[side]):
                    errors.append(f"{label}: {side} {edge[side]} requires {rel[side]}")
    check(not errors, "\n".join(errors))
    return gaps
