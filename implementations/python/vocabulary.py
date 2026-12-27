"""Versioned, additive ontology. No project imports or dynamic dispatch."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

ONTOLOGY = "specmake"
SEMANTIC_VERSION = "1"
ROLES: dict[str, str] = {
    "read": "source",
    "candidate": "source",
    "context": "both",
    "support": "both",
    "symmetric": "both",
    "history": "both",
}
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


def resolve_profile(
    root: Path | None = None,
    *,
    historical: bool = False,
) -> tuple[t.Record, t.Record]:
    """Resolve the active ontology profile once and record its provenance."""
    candidate = root / "ontology/semantic-index.json" if root is not None else None
    if candidate is not None and candidate.is_file():
        spec = load(candidate)
        meta: t.Record = {
            "path": "ontology/semantic-index.json",
            "origin": "tree",
            "reinterpreted": False,
            "digest": _digest(spec),
            "semantic_version": SEMANTIC_VERSION,
            "interpreter": sys.version.split()[0],
        }
        return spec, meta
    spec = load(PROFILE)
    meta = {
        "path": "ontology/semantic-index.json",
        "origin": "installed",
        "reinterpreted": historical,
        "digest": _digest(spec),
        "semantic_version": SEMANTIC_VERSION,
        "interpreter": sys.version.split()[0],
    }
    return spec, meta


def registry(extension: t.Record | None = None, *, base_spec: t.Record | None = None) -> t.Record:
    spec = copy.deepcopy(base_spec) if base_spec is not None else load(PROFILE)
    if extension is None:
        extension = {"version": "1"}
    check(
        isinstance(extension, dict) and extension.get("version") == spec["version"] == "1",
        "unsupported vocabulary version",
    )
    check(not set(extension) - {"version", "parents", "relations"}, "unknown vocabulary field")
    parents, relations = spec["parents"], spec["relations"]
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
        ):
            errors.append(f"relations.{key}: invalid signature")
        elif not name(rel["role"]) or rel["role"] not in ROLES:
            errors.append(f"relations.{key}: unsupported role {rel['role']!r}")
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


def assertion_id(edge_id: str) -> str:
    return f"ontology:assertion-instance:{edge_id}"


def read_id(query_name: str) -> str:
    return f"ontology:read:{query_name}"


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
    base_spec: t.Record | None = None,
    profile_meta: t.Record | None = None,
    base_path: str = "ontology/semantic-index.json",
    extension_path: str = "metadata/semantic.json",
) -> t.Record:
    """Emit the canonical reflective projection R(S) of a validated schema."""
    norm = normalize(schema)
    version = norm["version"]
    schema_digest = _digest(norm)
    if base_spec is None or profile_meta is None:
        loaded_spec, loaded_meta = resolve_profile()
        if base_spec is None:
            base_spec = loaded_spec
        if profile_meta is None:
            profile_meta = loaded_meta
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
        "profile": dict(profile_meta),
        "nodes": {k: nodes[k] for k in sorted(nodes)},
        "edges": {k: edges[k] for k in sorted(edges)},
    }


def decode(projection: t.Record) -> t.Record:
    """Reconstruct normalized schema declarations and verify projected graph links."""
    check(
        isinstance(projection, dict)
        and isinstance(projection.get("ontology"), str)
        and isinstance(projection.get("version"), str)
        and isinstance(projection.get("nodes"), dict)
        and isinstance(projection.get("edges"), dict),
        "malformed registry projection",
    )
    ontology = projection["ontology"]
    version = projection["version"]
    proj_edges = projection["edges"]
    parents: dict[str, str | None] = {}
    relations: dict[str, dict[str, str]] = {}
    expected_edges: set[str] = set()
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
            parent = definition["parent"]
            parents[kind_name] = parent
            if parent is not None:
                eid = f"ontology:parent:{kind_name}"
                expected_edges.add(eid)
                link = proj_edges.get(eid)
                check(
                    isinstance(link, dict)
                    and link.get("source") == nid
                    and link.get("target") == kind_id(parent, version, ontology)
                    and link.get("relation") == "depends_on",
                    f"{eid}: parent link does not match definition",
                )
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
            for side in ("source", "target"):
                eid = f"ontology:{side}:{rel_name}"
                expected_edges.add(eid)
                link = proj_edges.get(eid)
                check(
                    isinstance(link, dict)
                    and link.get("source") == nid
                    and link.get("target") == kind_id(endpoints[side], version, ontology)
                    and link.get("relation") == "depends_on",
                    f"{eid}: {side} endpoint link does not match definition",
                )
        else:
            raise ValueError(f"{nid}: unexpected registry node kind {node.get('kind')}")
    check(set(proj_edges) == expected_edges, "unexpected or missing registry edges")
    return {
        "ontology": ontology,
        "version": version,
        "parents": {k: parents[k] for k in sorted(parents)},
        "relations": {k: relations[k] for k in sorted(relations)},
    }


def registry_nodes(graph: t.Record) -> t.Records:
    reg = graph.get("registry")
    if isinstance(reg, dict) and isinstance(reg.get("nodes"), dict):
        return dict(reg["nodes"])
    return {}


def view(graph: t.Record, *, include_schema: bool = False) -> tuple[t.Records, t.Records]:
    """Return a shared read-only graph view, optionally deriving schema dependency links."""
    reg = graph.get("registry")
    reg_nodes = registry_nodes(graph)
    reg_edges: t.Records = (
        dict(reg["edges"])
        if isinstance(reg, dict) and isinstance(reg.get("edges"), dict)
        else {}
    )
    nodes: t.Records = {**reg_nodes, **graph["nodes"]}
    edges: t.Records = {**reg_edges, **graph["edges"]}
    if not include_schema or not isinstance(reg, dict) or not reg_nodes:
        return nodes, edges
    ontology = reg["ontology"]
    version = reg["version"]
    rev = reg.get("digest", "")
    parents_map: dict[str, str | None] = {}
    for rnode in reg_nodes.values():
        if rnode.get("kind") == "EntityKind":
            rdef = rnode.get("properties", {}).get("definition@1")
            if isinstance(rdef, dict) and isinstance(rdef.get("name"), str):
                parent_val = rdef.get("parent")
                parents_map[rdef["name"]] = parent_val if isinstance(parent_val, str) else None
    for nid, node in graph["nodes"].items():
        if node.get("resolution") == "retired":
            continue
        kid = kind_id(node["kind"], version, ontology)
        if kid in reg_nodes:
            eid = f"ontology:instance:{nid}"
            edges[eid] = {
                "id": eid,
                "source": nid,
                "target": kid,
                "relation": "depends_on",
                "property": "definition@1",
                "context": {},
                "origin": "inferred",
                "standing": "accepted",
                "basis": {
                    "provider": "vocabulary",
                    "version": version,
                    "revision": rev,
                    "locator": node.get("location", {"path": "metadata/semantic.json"}),
                },
            }
    for aid, assertion in graph["edges"].items():
        rid = relation_id(assertion["relation"], version, ontology)
        if rid not in reg_nodes:
            continue
        vid = assertion_id(aid)
        nodes[vid] = {
            "kind": "Assertion",
            "title": aid,
            "properties": {
                "edge@1": aid,
                "relation@1": assertion["relation"],
                "source@1": assertion["source"],
                "target@1": assertion["target"],
            },
        }
        basis = {
            "provider": "vocabulary",
            "version": version,
            "revision": rev,
            "locator": reg_nodes[rid].get("location", {"path": "ontology/semantic-index.json"}),
        }
        context = assertion.get("context", {})
        standing = assertion.get("standing", "accepted")
        rel_eid = f"ontology:assertion:{aid}"
        edges[rel_eid] = {
            "id": rel_eid,
            "source": vid,
            "target": rid,
            "relation": "depends_on",
            "property": "definition@1",
            "context": context,
            "origin": "inferred",
            "standing": standing,
            "basis": basis,
        }
        for side in ("source", "target"):
            ep_node = nodes.get(assertion[side])
            if isinstance(ep_node, dict) and isinstance(ep_node.get("kind"), str):
                ep_kid = kind_id(ep_node["kind"], version, ontology)
                if ep_kid in reg_nodes:
                    ep_eid = f"ontology:assertion_{side}_kind:{aid}"
                    edges[ep_eid] = {
                        "id": ep_eid,
                        "source": vid,
                        "target": ep_kid,
                        "relation": "depends_on",
                        "property": "definition@1",
                        "context": context,
                        "origin": "inferred",
                        "standing": standing,
                        "basis": basis,
                    }
        src_basis = dict(basis, origin_edge=aid)
        src_eid = f"ontology:assertion_source:{aid}"
        edges[src_eid] = {
            "id": src_eid,
            "source": assertion["source"],
            "target": vid,
            "relation": "depends_on",
            "property": "whole@1",
            "context": context,
            "origin": "inferred",
            "standing": standing,
            "basis": src_basis,
        }
        rel_role = reg_nodes[rid].get("properties", {}).get("role@1")
        if isinstance(rel_role, str) and ROLES.get(rel_role) == "both":
            tgt_eid = f"ontology:assertion_target:{aid}"
            edges[tgt_eid] = {
                "id": tgt_eid,
                "source": assertion["target"],
                "target": vid,
                "relation": "depends_on",
                "property": "whole@1",
                "context": context,
                "origin": "inferred",
                "standing": standing,
                "basis": src_basis,
            }
    raw_reads = graph.get("reads")
    if isinstance(raw_reads, dict):
        for qname, qrec in sorted(raw_reads.items()):
            if not isinstance(qrec, dict) or not isinstance(qrec.get("definition"), dict):
                continue
            qdef = qrec["definition"]
            consumer = qdef.get("consumer")
            qtarget = qdef.get("target", "*")
            if not isinstance(consumer, str) or not isinstance(qtarget, str):
                continue
            ctx = {} if qtarget == "*" else {"target": qtarget}
            qid = read_id(qname)
            qout = qrec.get("output")
            qprops: t.Record = {
                "query@1": qname,
                "consumer@1": consumer,
                "target@1": qtarget,
                "version@1": qdef.get("version", "1"),
            }
            if isinstance(qout, dict) and qout.get("state") != "known":
                qreason = qout.get("reason")
                detail = qreason if isinstance(qreason, str) and qreason else "unknown"
                qprops["unknown_reason@1"] = f"unresolved read {qname} ({detail})"
            nodes[qid] = {
                "kind": "Observation",
                "title": qname,
                "properties": qprops,
            }
            qbasis = {
                "provider": "vocabulary",
                "version": version,
                "revision": rev,
                "locator": {"path": "metadata/semantic.json", "pointer": f"/reads/{qname}"},
                "query": qname,
            }
            cons_eid = f"ontology:read_consumer:{qname}"
            edges[cons_eid] = {
                "id": cons_eid,
                "source": consumer,
                "target": qid,
                "relation": "depends_on",
                "property": "whole@1",
                "context": ctx,
                "origin": "inferred",
                "standing": "accepted",
                "basis": qbasis,
            }
            for idx, item in enumerate(qrec.get("active", [])):
                if not isinstance(item, dict) or not isinstance(item.get("selector"), dict):
                    continue
                sel = item["selector"]
                obs = item.get("observation")
                obs_known = isinstance(obs, dict) and obs.get("state") == "known"
                if "node" in sel or "exists" in sel:
                    target_node = sel.get("node", sel.get("exists"))
                    prop = sel.get("property", "whole@1")
                    if isinstance(target_node, str) and isinstance(prop, str):
                        if "node" in sel or target_node in nodes or not obs_known:
                            aeid = f"ontology:read_active:{qname}:{idx}"
                            edges[aeid] = {
                                "id": aeid,
                                "source": qid,
                                "target": target_node,
                                "relation": "depends_on",
                                "property": prop,
                                "context": ctx,
                                "origin": "inferred",
                                "standing": "accepted",
                                "basis": qbasis,
                            }
                elif "query" in sel and isinstance(sel["query"], str):
                    qeid = f"ontology:read_query:{qname}:{idx}"
                    edges[qeid] = {
                        "id": qeid,
                        "source": qid,
                        "target": read_id(sel["query"]),
                        "relation": "depends_on",
                        "property": "whole@1",
                        "context": ctx,
                        "origin": "inferred",
                        "standing": "accepted",
                        "basis": qbasis,
                    }
                elif "members" in sel and isinstance(sel["members"], dict):
                    mkind = sel["members"].get("kind")
                    if isinstance(mkind, str):
                        mkid = kind_id(mkind, version, ontology)
                        if mkid in reg_nodes:
                            meid = f"ontology:read_members:{qname}:{idx}"
                            edges[meid] = {
                                "id": meid,
                                "source": qid,
                                "target": mkid,
                                "relation": "depends_on",
                                "property": "definition@1",
                                "context": ctx,
                                "origin": "inferred",
                                "standing": "accepted",
                                "basis": qbasis,
                            }
                        extra_targets: set[str] = set()
                        for cand_kind in parents_map:
                            cur: str | None = cand_kind
                            seen_kinds: set[str] = set()
                            while cur is not None and cur not in seen_kinds:
                                if cur == mkind:
                                    sub_kid = kind_id(cand_kind, version, ontology)
                                    if sub_kid in reg_nodes and sub_kid != mkid:
                                        extra_targets.add(sub_kid)
                                    break
                                seen_kinds.add(cur)
                                cur = parents_map.get(cur)
                        if isinstance(obs, dict):
                            obs_val = obs.get("value")
                            if isinstance(obs_val, list):
                                for member_id in obs_val:
                                    if (
                                        isinstance(member_id, str)
                                        and member_id in nodes
                                        and member_id != mkid
                                    ):
                                        extra_targets.add(member_id)
                        for dep_id in sorted(extra_targets):
                            dep_prop = "definition@1" if dep_id in reg_nodes else "whole@1"
                            deid = f"ontology:read_members:{len(qname)}:{qname}:{idx}:{dep_id}"
                            edges[deid] = {
                                "id": deid,
                                "source": qid,
                                "target": dep_id,
                                "relation": "depends_on",
                                "property": dep_prop,
                                "context": ctx,
                                "origin": "inferred",
                                "standing": "accepted",
                                "basis": qbasis,
                            }
    return nodes, edges


def incomplete_edges(graph: t.Record, nodes: t.Records, edges: t.Records) -> dict[str, str]:
    """Map incomplete original and derived edges to explicit diagnostic reasons."""
    result: dict[str, str] = {}
    gap_by_edge: dict[tuple[str, str], str] = {}
    for gap in graph.get("gaps", []):
        eid = gap["edge"]
        result[eid] = f"unresolved edge {eid}"
        gap_by_edge[(eid, gap["endpoint"])] = gap["reason"]
    for eid, edge in edges.items():
        if eid in result or not eid.startswith("ontology:"):
            continue
        basis = edge.get("basis")
        origin_edge = basis.get("origin_edge") if isinstance(basis, dict) else None
        if isinstance(origin_edge, str):
            ep = edge["source"]
            reason = gap_by_edge.get((origin_edge, ep))
            if reason is not None:
                result[eid] = f"unresolved assertion {origin_edge} endpoint {ep} ({reason})"
                continue
            if edge["source"] in nodes and edge["target"] in nodes:
                continue
        read_query = basis.get("query") if isinstance(basis, dict) else None
        for side in (edge["source"], edge["target"]):
            if side not in nodes:
                if isinstance(read_query, str):
                    result[eid] = f"unresolved read {read_query} endpoint {side} (missing)"
                else:
                    result[eid] = f"unresolved edge {eid} (missing {side})"
                break
            side_res = nodes[side].get("resolution", "resolved")
            if side_res != "resolved":
                if isinstance(read_query, str):
                    result[eid] = f"unresolved read {read_query} endpoint {side} ({side_res})"
                else:
                    result[eid] = f"unresolved edge {eid} ({side} {side_res})"
                break
    return result


def schema_dependents(graph: t.Record, seeds: set[str]) -> set[str]:
    """Find all definitions, instances and assertion IDs reachable via schema links from seeds."""
    if not seeds:
        return set()
    _, edges = view(graph, include_schema=True)
    reverse_adj: dict[str, list[str]] = defaultdict(list)
    for eid, e in edges.items():
        if not eid.startswith("ontology:") or e.get("standing") in (
            "rejected",
            "superseded",
            "deferred",
        ):
            continue
        reverse_adj[e["target"]].append(e["source"])
    reached = set(seeds)
    queue = deque(sorted(seeds))
    while queue:
        current = queue.popleft()
        for dependent in reverse_adj.get(current, ()):
            if dependent not in reached:
                reached.add(dependent)
                queue.append(dependent)
    return reached
