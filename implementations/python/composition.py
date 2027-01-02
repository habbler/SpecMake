"""FM-27. Validate a finite import DAG and answer direct, scoped concept queries."""
from __future__ import annotations

import re
from graphlib import TopologicalSorter
from itertools import combinations

if __package__:
    from . import contracts as t, vocabulary
    from .incremental import canonical, checksum
    from .vocabulary import check, name
else:
    import contracts as t
    import vocabulary
    from incremental import canonical, checksum
    from vocabulary import check, name


def version(value: object) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", value))


def labels(value: object) -> bool:
    return isinstance(value, dict) and all(name(k) and isinstance(v, str) and v.strip()
                                           for k, v in value.items())


def resolve(modules: t.Records, schema: t.Record) -> tuple[t.Records, t.Strings]:
    check(isinstance(modules, dict) and modules, "expected named ontologies")
    imports: dict[str, set[str]] = {}
    concepts: t.Records = {}
    for ns, module in modules.items():
        check(name(ns) and isinstance(module, dict)
              and set(module) == {"version", "owner", "origin", "imports", "concepts"}
              and version(module["version"]) and labels(module["imports"])
              and labels({k: module[k] for k in ("owner", "origin")})
              and isinstance(module["concepts"], dict), f"invalid ontology {ns}")
        imports[ns] = set(module["imports"])
        for local, item in module["concepts"].items():
            check(name(local) and labels(item) and set(item) == {"type", "meaning"}
                  and item["type"] in schema["parents"], f"invalid concept {ns}/{local}")
            ref = f"{ns}@{module['version']}/{local}"
            concepts[ref] = dict(item, namespace=ns, version=module["version"], local=local,
                                 origin=module["origin"], owner=module["owner"])
    for ns, module in modules.items():
        for dep, pin in module["imports"].items():
            check(dep in modules and modules[dep]["version"] == pin,
                  f"{ns}: missing or incompatible import {dep}@{pin}")
    revisions: t.Strings = {}
    for ns in TopologicalSorter(imports).static_order():
        dependencies = {dep: revisions[dep] for dep in imports[ns]}
        revisions[ns] = checksum("ontology@1", canonical([ns, modules[ns], dependencies]))
    return concepts, revisions


def endpoint(ref: str, modules: t.Records, concepts: t.Records) -> str:
    ns, _, suffix = ref.partition("@")
    pin, _, local = suffix.partition("/")
    check(ns in modules and version(pin) and name(local), f"invalid endpoint {ref}")
    if pin == modules[ns]["version"]:
        check(ref in concepts, f"undefined concept {ref}")
    return ns


def bridges(mappings: t.Records, modules: t.Records, concepts: t.Records,
            revisions: t.Strings, schema: t.Record) -> t.Records:
    check(isinstance(mappings, dict), "expected named mappings")
    result: t.Records = {}
    groups: dict[tuple[str, str], list[str]] = {}
    fields = {"source", "target", "relation", "version", "origin", "standing", "when"}
    for key, row in sorted(mappings.items()):
        check(name(key) and isinstance(row, dict) and fields <= row.keys() <= fields | {"basis"}
              and labels({k: v for k, v in row.items() if k != "when"})
              and version(row["version"]) and labels(row["when"])
              and row["standing"] in ("proposed", "accepted", "rejected", "retired")
              and row["relation"] in ("equivalent", "narrower"), f"invalid mapping {key}")
        source, target = row["source"], row["target"]
        left = endpoint(source, modules, concepts)
        right = endpoint(target, modules, concepts)
        check(left != right, f"{key}: expected different namespaces")
        info = result[key] = dict(row, destination=right, current=False)
        if source not in concepts or target not in concepts:
            info["reason"] = "version changed"
            continue
        domain, bounds = concepts[source]["type"], concepts[target]["type"]
        check(domain == bounds or (row["relation"] == "narrower"
                                  and vocabulary.subtype(schema, domain, bounds)),
              f"{key}: incompatible endpoint types {domain}, {bounds}")
        declaration = {k: row[k] for k in fields - {"standing"}}
        basis = checksum("mapping@1", canonical([key, declaration, revisions[left], revisions[right],
                                                 schema["parents"]]))
        info.update(expected_basis=basis, domain=domain, range=bounds)
        if row["standing"] != "accepted":
            info["reason"] = row["standing"]
        elif row.get("basis") != basis:
            info["reason"] = "unreviewed or changed basis"
        else:
            info["current"] = True
            groups.setdefault((source, right), []).append(key)
    for keys in groups.values():
        for first, second in combinations(keys, 2):
            a, b = result[first]["when"], result[second]["when"]
            check(any(a[k] != b[k] for k in a.keys() & b.keys()),
                  f"ambiguous mappings {first} and {second}")
    return result


def compose(document: t.Record, *, schema: t.Record | None = None, find: str | None = None,
            source: str | None = None, destination: str | None = None,
            context: t.Strings | None = None) -> t.Record:
    check(set(document) == {"ontologies", "mappings"}, "expected ontologies and mappings")
    modules = document["ontologies"]
    resolved_schema = vocabulary.registry(base_spec=schema) if schema is not None else vocabulary.registry()
    concepts, revisions = resolve(modules, resolved_schema)
    mappings = bridges(document["mappings"], modules, concepts, revisions, resolved_schema)
    if source is None and destination is None:
        check(context is None, "context requires --from and --to")
        if find is not None:
            check(name(find), "expected a local concept name")
            return dict(concepts={k: v for k, v in concepts.items() if v["local"] == find})
        return dict(ontologies=modules, revisions=revisions, concepts=concepts, mappings=mappings)
    if source is None or destination is None or find is not None:
        raise ValueError("use --from and --to together without --find")
    endpoint(source, modules, concepts)
    check(destination in modules, f"unknown destination {destination}")
    check(context is None or labels(context), "expected string context fields")
    facts = context if context is not None else {}
    gaps: t.Records = {}
    for key, item in mappings.items():
        if item["source"] != source or item["destination"] != destination:
            continue
        if not item["current"]:
            gaps[key] = item
            continue
        unmet = {k: v for k, v in item["when"].items() if facts.get(k) != v}
        if unmet:
            gaps[key] = dict(item, unmet=unmet)
            continue
        return dict(status="mapped", source=source, target=item["target"], mapping=key,
                    witness=item, definitions={k: concepts[k] for k in (source, item["target"])})
    return dict(status="unknown", source=source, destination=destination, gaps=gaps,
                reason="no satisfied mapping" if source in concepts else "source version changed")
