"""FR-83. Resolve versioned ontology mappings into a target-neutral selection."""
from __future__ import annotations

from collections.abc import Mapping as MappingABC
from dataclasses import dataclass
import json
from pathlib import Path
import re
import sys
from typing import Literal, Mapping, Sequence, cast

if __package__:
    from . import composition, contracts as t, incremental, project, records, vocabulary
else:
    import composition
    import contracts as t
    import incremental
    import project
    import records
    import vocabulary

_DEFAULT_SCHEMA: t.Record = vocabulary.registry()

@dataclass(frozen=True)
class NominalShape:
    kind: Literal["nominal"]
    carrier: Literal["int"]


@dataclass(frozen=True)
class FiniteShape:
    kind: Literal["finite"]
    members: tuple[str, ...]


@dataclass(frozen=True)
class IndexedShape:
    kind: Literal["indexed"]
    unit: str
    scale: int


@dataclass(frozen=True)
class PresenceShape:
    kind: Literal["presence"]
    item: str
    supports_unknown: bool


@dataclass(frozen=True)
class SequenceShape:
    kind: Literal["sequence"]
    item: str
    min: int
    max: int | None


@dataclass(frozen=True)
class ExactRelation:
    kind: Literal["exact"]


@dataclass(frozen=True)
class PartialRelation:
    kind: Literal["partial"]
    predicate: Literal["unitEquals"]
    member: str
    failure: Literal["WrongCurrency"]


@dataclass(frozen=True)
class LossyRelation:
    kind: Literal["lossy"]
    policy: str
    lost: tuple[str, ...]


Shape = NominalShape | FiniteShape | IndexedShape | PresenceShape | SequenceShape
Relation = ExactRelation | PartialRelation | LossyRelation


@dataclass(frozen=True)
class CandidateIdentity:
    binding: str
    source: str
    origin: str
    version: str
    scale: int | None
    standing: str


@dataclass(frozen=True)
class ExcludedWitness:
    role: str
    binding: str
    source: str
    origin: str
    version: str
    scale: int | None
    standing: str
    reason: str


@dataclass(frozen=True)
class SelectedRole:
    role: str
    binding: str
    source: str
    symbol: str
    shape: Shape
    relation: Relation
    preserves: tuple[str, ...]
    residuals: tuple[str, ...]
    origin: str
    binding_basis: str
    source_basis: str


@dataclass(frozen=True)
class GapDiagnostic:
    code: str
    use: str
    role: str | None
    source: str | None
    candidates: tuple[CandidateIdentity, ...]
    premises: tuple[str, ...]


@dataclass(frozen=True)
class Provenance:
    revisions: Mapping[str, str]
    catalog: str


@dataclass(frozen=True)
class Selection:
    use: str
    profile: str
    context: Mapping[str, str]
    roles: tuple[SelectedRole, ...]
    symbols: Mapping[str, str]
    obligations: tuple[str, ...]
    excluded: tuple[ExcludedWitness, ...]
    candidate_set_digest: str
    provenance: Provenance


@dataclass(frozen=True)
class Gaps:
    use: str
    profile: str
    context: Mapping[str, str]
    gaps: tuple[GapDiagnostic, ...]
    excluded: tuple[ExcludedWitness, ...]
    candidate_set_digest: str
    provenance: Provenance


_REF = re.compile(r"([A-Za-z][A-Za-z0-9_.:-]*)@([A-Za-z0-9][A-Za-z0-9._-]*)/([A-Za-z][A-Za-z0-9_.:-]*)")
_BINDING = re.compile(r"([A-Za-z][A-Za-z0-9_.:-]*)@([A-Za-z0-9][A-Za-z0-9._-]*)")
_PROFILE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9._-]*")
_STANDING = {"proposed", "accepted", "rejected", "retired"}
_ROW_FIELDS = {
    "source", "profile", "origin", "when", "standing", "symbol",
    "shape", "relation", "preserves", "residual",
}


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _nonempty(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _plain(value: object) -> object:
    if isinstance(value, MappingABC):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _string_map(value: object) -> bool:
    return isinstance(value, dict) and all(
        isinstance(key, str) and bool(key) and isinstance(item, str) and bool(item)
        for key, item in value.items()
    )


def _parse_ref(ref: object) -> tuple[str, str, str] | None:
    if not isinstance(ref, str):
        return None
    match = _REF.fullmatch(ref)
    return (match.group(1), match.group(2), match.group(3)) if match else None


def _valid_ref(ref: object) -> bool:
    return _parse_ref(ref) is not None


def _parse_binding(key: object) -> tuple[str, str] | None:
    if not isinstance(key, str):
        return None
    match = _BINDING.fullmatch(key)
    return (match.group(1), match.group(2)) if match else None


def _validate_shape(shape: object) -> set[str]:
    _require(isinstance(shape, dict), "shape must be an object")
    assert isinstance(shape, dict)
    kind = shape.get("kind")
    if kind == "nominal":
        _require(set(shape) == {"kind", "carrier"} and shape.get("carrier") == "int",
                 "invalid nominal shape")
        return {"identity"}
    if kind == "finite":
        members = shape.get("members")
        _require(set(shape) == {"kind", "members"} and isinstance(members, list)
                 and bool(members)
                 and all(isinstance(item, str) and bool(item) for item in members)
                 and len(set(members)) == len(members), "invalid finite shape")
        return {"member-identity"}
    if kind == "indexed":
        _require(set(shape) == {"kind", "unit", "scale"} and _valid_ref(shape.get("unit"))
                 and type(shape.get("scale")) is int and 0 <= shape["scale"] <= 9,
                 "invalid indexed shape")
        return {"unit", "minor-units", "scale"}
    if kind == "presence":
        _require(set(shape) == {"kind", "item", "supports_unknown"}
                 and _valid_ref(shape.get("item"))
                 and type(shape.get("supports_unknown")) is bool,
                 "invalid presence shape")
        claims = {"presence-tag", "payload"}
        if shape["supports_unknown"]:
            claims.add("unknown")
        return claims
    if kind == "sequence":
        minimum, maximum = shape.get("min"), shape.get("max")
        _require(set(shape) == {"kind", "item", "min", "max"}
                 and _valid_ref(shape.get("item"))
                 and type(minimum) is int and minimum >= 0
                 and (maximum is None or (type(maximum) is int and maximum >= minimum)),
                 "invalid sequence shape")
        return {"element-identity", "order", "bounds"}
    raise ValueError(f"unknown shape kind {kind!r}")


def _validate_relation(relation: object) -> set[str]:
    _require(isinstance(relation, dict), "relation must be an object")
    assert isinstance(relation, dict)
    kind = relation.get("kind")
    if kind == "exact":
        _require(set(relation) == {"kind"}, "invalid exact relation")
        return set()
    if kind == "partial":
        _require(set(relation) == {"kind", "predicate", "member", "failure"}
                 and all(_nonempty(relation.get(field))
                         for field in ("predicate", "member", "failure")),
                 "invalid partial relation")
        return set()
    if kind == "lossy":
        lost = relation.get("lost")
        _require(set(relation) == {"kind", "policy", "lost"}
                 and _nonempty(relation.get("policy"))
                 and isinstance(lost, list) and bool(lost)
                 and all(isinstance(item, str) and bool(item) for item in lost)
                 and len(set(lost)) == len(lost), "invalid lossy relation")
        return set(cast(list[str], lost))
    raise ValueError(f"unknown relation kind {kind!r}")


def _validate_binding(key: object, row: object) -> None:
    _require(_parse_binding(key) is not None, f"invalid binding key {key!r}")
    _require(isinstance(row, dict), f"binding {key}: expected an object")
    assert isinstance(row, dict)
    _require(_ROW_FIELDS <= row.keys() <= _ROW_FIELDS | {"basis"},
             f"binding {key}: invalid fields")
    _require(_valid_ref(row["source"]), f"binding {key}: invalid source reference")
    _require(isinstance(row["profile"], str) and bool(_PROFILE.fullmatch(row["profile"])),
             f"binding {key}: invalid profile")
    _require(_nonempty(row["origin"]), f"binding {key}: invalid origin")
    _require(_string_map(row["when"]), f"binding {key}: invalid context requirements")
    _require(row["standing"] in _STANDING, f"binding {key}: invalid standing")
    if "basis" in row:
        _require(_nonempty(row["basis"]), f"binding {key}: invalid basis")
    _require(_nonempty(row["symbol"]), f"binding {key}: invalid symbol")
    claims = _validate_shape(row["shape"])
    lost = _validate_relation(row["relation"])
    preserves = row["preserves"]
    _require(isinstance(preserves, list)
             and all(isinstance(item, str) and bool(item) for item in preserves)
             and len(set(preserves)) == len(preserves)
             and set(preserves) <= claims,
             f"binding {key}: invalid preservation claims")
    _require(not (set(preserves) & lost), f"binding {key}: conflicting preserved and lost properties")
    residual = row["residual"]
    _require(isinstance(residual, list)
             and all(isinstance(item, str) and bool(item) for item in residual)
             and len(set(residual)) == len(residual),
             f"binding {key}: invalid residuals")


def _validate_catalog(catalog: object) -> t.Record:
    _require(isinstance(catalog, MappingABC), "expected mapping catalog object")
    record = cast(t.Record, _plain(catalog))
    assert isinstance(record, dict)
    _require(set(record) == {"schema", "ontology", "uses", "bindings"},
             "mapping catalog has invalid fields")
    _require(type(record["schema"]) is int and record["schema"] == 1,
             "mapping catalog requires schema 1")
    ontology = record["ontology"]
    _require(_nonempty(ontology) and not Path(ontology).is_absolute()
             and ".." not in Path(ontology).parts,
             "invalid ontology path")
    uses = record["uses"]
    _require(isinstance(uses, dict) and bool(uses), "expected named uses")
    for use_name, use in uses.items():
        _require(_nonempty(use_name), "invalid use name")
        _require(isinstance(use, dict) and set(use) == {"profile", "context", "roles"},
                 f"use {use_name}: invalid fields")
        _require(isinstance(use["profile"], str) and bool(_PROFILE.fullmatch(use["profile"])),
                 f"use {use_name}: invalid profile")
        _require(_string_map(use["context"]), f"use {use_name}: invalid context")
        roles = use["roles"]
        _require(isinstance(roles, dict) and bool(roles), f"use {use_name}: expected roles")
        for role_name, role in roles.items():
            _require(_nonempty(role_name), f"use {use_name}: invalid role name")
            _require(isinstance(role, dict)
                     and (set(role) == {"source"} or set(role) == {"source", "pin"}),
                     f"use {use_name} role {role_name}: invalid fields")
            _require(_valid_ref(role["source"]),
                     f"use {use_name} role {role_name}: invalid source reference")
            if "pin" in role:
                _require(_parse_binding(role["pin"]) is not None,
                         f"use {use_name} role {role_name}: invalid pin")
    bindings = record["bindings"]
    _require(isinstance(bindings, dict), "expected named bindings")
    for key, row in bindings.items():
        _validate_binding(key, row)
    return record


def _validate_composed(composed: object) -> t.Record:
    _require(isinstance(composed, MappingABC), "expected composed ontology result")
    record = cast(t.Record, _plain(composed))
    assert isinstance(record, dict)
    for field in ("ontologies", "concepts", "revisions"):
        _require(isinstance(record.get(field), dict), f"composed result lacks {field}")
    return record


def _import_pins(ontologies: t.Record, refs: Sequence[str]) -> list[object]:
    seen: set[str] = set()
    pending = [ref.split("@", 1)[0] for ref in refs]
    while pending:
        namespace = pending.pop()
        if namespace in seen:
            continue
        seen.add(namespace)
        module = ontologies.get(namespace)
        _require(isinstance(module, dict) and isinstance(module.get("imports"), dict),
                 f"missing ontology module {namespace}")
        assert isinstance(module, dict)
        pending.extend(dep for dep in module["imports"] if dep not in seen)
    return [
        [namespace, ontologies[namespace]["version"],
         sorted(ontologies[namespace]["imports"].items())]
        for namespace in sorted(seen)
    ]


def _registry_kinds(concepts: t.Record, refs: Sequence[str], schema: t.Record) -> list[object]:
    parents = schema.get("parents")
    _require(isinstance(parents, dict), "invalid vocabulary registry")
    assert isinstance(parents, dict)
    kinds: set[str] = set()
    for ref in refs:
        concept = concepts.get(ref)
        _require(isinstance(concept, dict), f"missing concept {ref}")
        assert isinstance(concept, dict)
        kind = concept.get("type")
        while kind is not None and kind not in kinds:
            _require(isinstance(kind, str), f"invalid concept kind for {ref}")
            assert isinstance(kind, str)
            kinds.add(kind)
            kind = parents.get(kind)
    return [[kind, parents.get(kind)] for kind in sorted(kinds)]


def _binding_refs(row: t.Record) -> list[str]:
    refs = {cast(str, row["source"])}
    shape = row["shape"]
    assert isinstance(shape, dict)
    for field in ("unit", "item"):
        if field in shape:
            refs.add(cast(str, shape[field]))
    return sorted(refs)


def _when_satisfied(when: object, context: Mapping[str, str]) -> bool:
    return isinstance(when, dict) and all(
        key in context and context[key] == value for key, value in when.items()
    )


def _explicit_bridges(ref: str, source_ns: str, mappings: t.Record,
                      context: Mapping[str, str]) -> list[tuple[str, t.Record]]:
    candidates: list[tuple[str, t.Record]] = []
    for key, mapping in sorted(mappings.items()):
        if not isinstance(mapping, dict):
            continue
        if mapping.get("source") != ref or mapping.get("relation") != "equivalent":
            continue
        target = mapping.get("target")
        parsed = _parse_ref(target)
        if parsed is None or parsed[0] != source_ns:
            continue
        if not _when_satisfied(mapping.get("when"), context):
            continue
        candidates.append((key, mapping))
    return candidates


def _bridge_lookup(ref: str, source_ns: str, mappings: t.Record,
                   context: Mapping[str, str]) -> tuple[t.Record | None, str | None, list[str]]:
    candidates = _explicit_bridges(ref, source_ns, mappings, context)
    if not candidates:
        return None, "absent", []
    if len(candidates) > 1:
        return None, "ambiguous", [key for key, _mapping in candidates]
    key, mapping = candidates[0]
    if mapping.get("current") is not True:
        return None, "stale", [key]
    return mapping, None, [key]


def _required_bridge_issue(row: t.Record, mappings: t.Record,
                           context: Mapping[str, str]) -> tuple[str, str, tuple[str, ...]] | None:
    source = cast(str, row["source"])
    parsed_source = _parse_ref(source)
    assert parsed_source is not None
    source_ns = parsed_source[0]
    for ref in _binding_refs(row):
        if ref == source:
            continue
        parsed_ref = _parse_ref(ref)
        assert parsed_ref is not None
        if parsed_ref[0] == source_ns:
            continue
        bridge, issue, keys = _bridge_lookup(ref, source_ns, mappings, context)
        if bridge is None:
            return ref, issue or "absent", tuple(keys)
    return None


def _bridge_gap(use: str, role: str, role_source: str, ref: str,
                issue: str | None, keys: Sequence[str]) -> GapDiagnostic:
    if issue == "ambiguous":
        premise = (
            f"cross-namespace reference {ref} from {role_source} has "
            f"ambiguous reviewed bridges {' '.join(keys)}"
        )
    elif issue == "stale":
        premise = (
            f"cross-namespace reference {ref} from {role_source} requires "
            "a current reviewed bridge"
        )
    else:
        premise = (
            f"cross-namespace reference {ref} from {role_source} has no "
            "reviewed bridge"
        )
    return GapDiagnostic(
        code="cross_namespace_conversion",
        use=use,
        role=role,
        source=ref,
        candidates=(),
        premises=(premise,),
    )


def _bridge_witnesses(row: t.Record, mappings: t.Record,
                      context: Mapping[str, str]) -> list[list[object]]:
    source = cast(str, row["source"])
    parsed_source = _parse_ref(source)
    assert parsed_source is not None
    source_ns = parsed_source[0]
    witnesses: list[list[object]] = []
    for ref in _binding_refs(row):
        if ref == source:
            continue
        parsed_ref = _parse_ref(ref)
        assert parsed_ref is not None
        if parsed_ref[0] == source_ns:
            continue
        bridge, _issue, keys = _bridge_lookup(ref, source_ns, mappings, context)
        if bridge is None:
            continue
        expected = bridge.get("expected_basis")
        if isinstance(expected, str) and keys:
            witnesses.append([
                ref, keys[0], bridge["source"], bridge["target"], bridge["version"],
                bridge["relation"], expected, bridge["when"],
            ])
    witnesses.sort(key=lambda item: (cast(str, item[0]), cast(str, item[1])))
    return witnesses


def _semantic_fields(row: t.Record) -> t.Record:
    return {
        field: row[field]
        for field in (
            "source", "profile", "origin", "when", "symbol", "shape",
            "relation", "preserves", "residual",
        )
    }


def _source_basis(concepts: t.Record, ontologies: t.Record, schema: t.Record,
                  source: str) -> str:
    _require(source in concepts, f"missing concept {source}")
    return incremental.checksum(
        "type-source@1",
        incremental.canonical([
            "type-source@1", source, concepts[source],
            _import_pins(ontologies, [source]),
            _registry_kinds(concepts, [source], schema),
        ]),
    )


def _binding_basis(concepts: t.Record, ontologies: t.Record, schema: t.Record,
                   key: str, row: t.Record, *, mappings: t.Record | None = None,
                   context: Mapping[str, str] | None = None) -> str:
    refs = _binding_refs(row)
    definitions = []
    for ref in refs:
        _require(ref in concepts, f"missing concept {ref}")
        definitions.append([ref, concepts[ref]])
    parts: list[object] = [
        "type-mapping@1", key, _semantic_fields(row), row["source"],
        definitions, _import_pins(ontologies, refs),
        _registry_kinds(concepts, refs, schema),
    ]
    if mappings is not None and context is not None:
        witnesses = _bridge_witnesses(row, mappings, context)
        if witnesses:
            parts.append(witnesses)
    return incremental.checksum("type-mapping@1", incremental.canonical(parts))


def _candidate_set_digest(use_name: str, use: t.Record, bindings: t.Record) -> str:
    roles: list[object] = []
    use_roles = use["roles"]
    assert isinstance(use_roles, dict)
    for role_name in sorted(use_roles):
        source = use_roles[role_name]["source"]
        rows: list[t.Record] = []
        for key, row in bindings.items():
            if row.get("source") != source or row.get("profile") != use["profile"]:
                continue
            shape = row.get("shape")
            rows.append({
                "binding": key,
                "source": row["source"],
                "origin": row["origin"],
                "version": key.split("@", 1)[1] if "@" in key else "",
                "scale": (shape.get("scale")
                          if isinstance(shape, dict) and shape.get("kind") == "indexed"
                          else None),
                "standing": row["standing"],
                "when": row["when"],
            })
        rows.sort(key=incremental.canonical)
        roles.append([role_name, rows])
    return incremental.checksum(
        "type-candidates@1",
        incremental.canonical(["type-candidates@1", use_name, roles]),
    )


def _candidate_identity(key: str, row: t.Record) -> CandidateIdentity:
    shape = row["shape"]
    assert isinstance(shape, dict)
    version = key.split("@", 1)[1] if "@" in key else ""
    scale = cast(int, shape["scale"]) if shape.get("kind") == "indexed" else None
    return CandidateIdentity(
        binding=key,
        source=cast(str, row["source"]),
        origin=cast(str, row["origin"]),
        version=version,
        scale=scale,
        standing=cast(str, row["standing"]),
    )


def _candidate_payload(candidate: CandidateIdentity) -> t.Record:
    return {
        "binding": candidate.binding,
        "source": candidate.source,
        "origin": candidate.origin,
        "version": candidate.version,
        "scale": candidate.scale,
        "standing": candidate.standing,
    }


def _excluded_payload(witness: ExcludedWitness) -> t.Record:
    return {
        "role": witness.role,
        "binding": witness.binding,
        "source": witness.source,
        "origin": witness.origin,
        "version": witness.version,
        "scale": witness.scale,
        "standing": witness.standing,
        "reason": witness.reason,
    }


def _shape_object(shape: t.Record) -> Shape:
    kind = shape["kind"]
    if kind == "nominal":
        return NominalShape(kind="nominal", carrier="int")
    if kind == "finite":
        return FiniteShape(kind="finite", members=tuple(cast(list[str], shape["members"])))
    if kind == "indexed":
        return IndexedShape(kind="indexed", unit=cast(str, shape["unit"]),
                            scale=cast(int, shape["scale"]))
    if kind == "presence":
        return PresenceShape(kind="presence", item=cast(str, shape["item"]),
                             supports_unknown=cast(bool, shape["supports_unknown"]))
    if kind == "sequence":
        return SequenceShape(kind="sequence", item=cast(str, shape["item"]),
                             min=cast(int, shape["min"]),
                             max=cast(int | None, shape["max"]))
    raise ValueError(f"unknown shape kind {kind!r}")


def _relation_object(relation: t.Record) -> Relation | None:
    kind = relation["kind"]
    if kind == "exact":
        return ExactRelation(kind="exact")
    if kind == "partial":
        if relation["predicate"] != "unitEquals" or relation["failure"] != "WrongCurrency":
            return None
        return PartialRelation(
            kind="partial",
            predicate="unitEquals",
            member=cast(str, relation["member"]),
            failure="WrongCurrency",
        )
    if kind == "lossy":
        return LossyRelation(kind="lossy", policy=cast(str, relation["policy"]),
                             lost=tuple(cast(list[str], relation["lost"])))
    raise ValueError(f"unknown relation kind {kind!r}")


@dataclass(frozen=True)
class _Selected:
    role: str
    binding: str
    source: str
    symbol: str
    shape: Shape
    relation: Relation | None
    relation_raw: t.Record
    preserves: tuple[str, ...]
    residuals: tuple[str, ...]
    origin: str
    binding_basis: str
    source_basis: str


def _selected_entry(role_name: str, chosen: t.Record) -> _Selected:
    row = cast(t.Record, chosen["row"])
    relation = cast(t.Record, row["relation"])
    return _Selected(
        role=role_name,
        binding=cast(str, chosen["key"]),
        source=cast(str, row["source"]),
        symbol=cast(str, row["symbol"]),
        shape=_shape_object(cast(t.Record, row["shape"])),
        relation=_relation_object(relation),
        relation_raw=relation,
        preserves=tuple(sorted(set(cast(list[str], row["preserves"])))),
        residuals=tuple(sorted(set(cast(list[str], row["residual"])))),
        origin=cast(str, row["origin"]),
        binding_basis=cast(str, chosen["basis"]),
        source_basis=cast(str, chosen["source_basis"]),
    )


def _ref_issue(ref: str, ontologies: t.Record, concepts: t.Record) -> str | None:
    parsed = _parse_ref(ref)
    _require(parsed is not None, f"invalid reference {ref}")
    assert parsed is not None
    namespace, version, _local = parsed
    module = ontologies.get(namespace)
    if not isinstance(module, dict):
        return "unresolved_reference"
    if module.get("version") != version:
        return "version_mismatch"
    if ref not in concepts:
        return "unresolved_reference"
    return None


def _context_state(when: object, context: Mapping[str, str]) -> str:
    assert isinstance(when, dict)
    if any(key in context and context[key] != value for key, value in when.items()):
        return "context_mismatch"
    if any(key not in context for key in when):
        return "unknown_context"
    return "applicable"


def _reason_code(reason: str | None) -> str:
    return {
        "unaccepted_standing": "unaccepted_mapping",
        "stale_basis": "stale_basis",
        "unknown_context": "unknown_context",
        "context_mismatch": "context_mismatch",
    }.get(reason or "", "unaccepted_mapping")


def _shape_refs(shape: Shape) -> list[str]:
    if isinstance(shape, IndexedShape):
        return [shape.unit]
    if isinstance(shape, PresenceShape):
        return [shape.item]
    if isinstance(shape, SequenceShape):
        return [shape.item]
    return []


def _find_cycles(graph: Mapping[str, set[str]]) -> list[list[str]]:
    state: dict[str, int] = {}
    stack: list[str] = []
    cycles: list[list[str]] = []

    def visit(node: str) -> None:
        state[node] = 1
        stack.append(node)
        for target in sorted(graph.get(node, set())):
            if state.get(target, 0) == 0:
                visit(target)
            elif state.get(target) == 1:
                start = stack.index(target)
                cycles.append(stack[start:] + [target])
        stack.pop()
        state[node] = 2

    for node in sorted(graph):
        if state.get(node, 0) == 0:
            visit(node)
    return cycles


def _shape_payload(shape: Shape) -> t.Record:
    if isinstance(shape, NominalShape):
        return {"kind": "nominal", "carrier": shape.carrier}
    if isinstance(shape, FiniteShape):
        return {"kind": "finite", "members": list(shape.members)}
    if isinstance(shape, IndexedShape):
        return {"kind": "indexed", "unit": shape.unit, "scale": shape.scale}
    if isinstance(shape, PresenceShape):
        return {"kind": "presence", "item": shape.item,
                "supports_unknown": shape.supports_unknown}
    return {"kind": "sequence", "item": shape.item, "min": shape.min, "max": shape.max}


def _relation_payload(relation: Relation) -> t.Record:
    if isinstance(relation, ExactRelation):
        return {"kind": "exact"}
    if isinstance(relation, PartialRelation):
        return {"kind": "partial", "predicate": relation.predicate,
                "member": relation.member, "failure": relation.failure}
    return {"kind": "lossy", "policy": relation.policy, "lost": list(relation.lost)}


def _role_payload(role: SelectedRole) -> t.Record:
    return {
        "role": role.role,
        "binding": role.binding,
        "source": role.source,
        "symbol": role.symbol,
        "shape": _shape_payload(role.shape),
        "relation": _relation_payload(role.relation),
        "preserves": list(role.preserves),
        "residuals": list(role.residuals),
        "origin": role.origin,
        "binding_basis": role.binding_basis,
        "source_basis": role.source_basis,
    }


def _gap_payload(gap: GapDiagnostic) -> t.Record:
    return {
        "code": gap.code,
        "use": gap.use,
        "role": gap.role,
        "source": gap.source,
        "candidates": [_candidate_payload(item) for item in gap.candidates],
        "premises": list(gap.premises),
    }


def payload(result: Selection | Gaps) -> t.Record:
    provenance = {"revisions": dict(result.provenance.revisions),
                  "catalog": result.provenance.catalog}
    common = {
        "schema": 1,
        "use": result.use,
        "profile": result.profile,
        "context": dict(result.context),
        "excluded": [_excluded_payload(item) for item in result.excluded],
        "candidate_set_digest": result.candidate_set_digest,
        "provenance": provenance,
    }
    if isinstance(result, Selection):
        return {
            **common,
            "status": "complete",
            "roles": [_role_payload(item) for item in result.roles],
            "symbols": dict(result.symbols),
            "obligations": list(result.obligations),
            "gaps": [],
        }
    return {
        **common,
        "status": "gaps",
        "roles": [],
        "symbols": {},
        "obligations": [],
        "gaps": [_gap_payload(item) for item in result.gaps],
    }


def select(catalog: Mapping[str, object], composed: Mapping[str, object], use: str, *,
           schema: Mapping[str, object] | None = None) -> Selection | Gaps:
    validated = _validate_catalog(catalog)
    composed_record = _validate_composed(composed)
    uses = validated["uses"]
    assert isinstance(uses, dict)
    if use not in uses:
        raise ValueError(f"unknown use {use!r}")
    use_spec = uses[use]
    assert isinstance(use_spec, dict)
    profile = cast(str, use_spec["profile"])
    context_raw = use_spec["context"]
    assert isinstance(context_raw, dict)
    context = {str(key): str(value) for key, value in context_raw.items()}
    roles_spec = use_spec["roles"]
    assert isinstance(roles_spec, dict)
    bindings = validated["bindings"]
    assert isinstance(bindings, dict)
    ontologies = cast(t.Record, composed_record["ontologies"])
    concepts = cast(t.Record, composed_record["concepts"])
    mappings_raw = composed_record.get("mappings", {})
    _require(isinstance(mappings_raw, dict), "composed result lacks mappings")
    mappings = cast(t.Record, mappings_raw)
    revisions_raw = composed_record["revisions"]
    assert isinstance(revisions_raw, dict)
    revisions = {str(key): str(value) for key, value in revisions_raw.items()}
    if schema is None:
        schema_record = _DEFAULT_SCHEMA
    else:
        schema_record = vocabulary.registry(base_spec=cast(t.Record, _plain(schema)))
    catalog_digest = incremental.checksum(
        "type-catalog@1", incremental.canonical(validated)
    )
    candidates_digest = _candidate_set_digest(use, use_spec, bindings)
    provenance = Provenance(revisions=revisions, catalog=catalog_digest)
    excluded: list[ExcludedWitness] = []
    gaps: list[GapDiagnostic] = []
    selected: list[_Selected] = []

    for role_name in sorted(roles_spec):
        role_spec = roles_spec[role_name]
        assert isinstance(role_spec, dict)
        source = cast(str, role_spec["source"])
        pin = cast(str | None, role_spec.get("pin"))
        matching = [
            (key, row) for key, row in bindings.items()
            if row.get("source") == source and row.get("profile") == profile
        ]
        source_issue = _ref_issue(source, ontologies, concepts)
        if source_issue is not None:
            identities = sorted(
                (_candidate_identity(key, row) for key, row in matching),
                key=lambda item: incremental.canonical(_candidate_payload(item)),
            )
            gaps.append(GapDiagnostic(
                code=source_issue,
                use=use,
                role=role_name,
                source=source,
                candidates=tuple(identities),
                premises=(f"source {source} does not match a current concept version",),
            ))
            continue
        if not matching:
            gaps.append(GapDiagnostic(
                code="missing_mapping",
                use=use,
                role=role_name,
                source=source,
                candidates=(),
                premises=(f"no {profile} binding for {source}",),
            ))
            continue
        infos: list[t.Record] = []
        for key, row in matching:
            identity = _candidate_identity(key, row)
            reason: str | None = None
            eligible = False
            basis = ""
            source_basis = ""
            ref_issue: str | None = None
            bridge_failure: tuple[str, str, tuple[str, ...]] | None = None
            if row["standing"] != "accepted":
                reason = "unaccepted_standing"
            else:
                context_state = _context_state(row["when"], context)
                if context_state != "applicable":
                    reason = context_state
                else:
                    refs = _binding_refs(row)
                    for ref in refs:
                        ref_issue = _ref_issue(ref, ontologies, concepts)
                        if ref_issue is not None:
                            break
                    if ref_issue is not None:
                        reason = "not_pinned" if pin is not None and key != pin else None
                    else:
                        bridge_failure = _required_bridge_issue(row, mappings, context)
                        basis = _binding_basis(
                            concepts, ontologies, schema_record, key, row,
                            mappings=mappings, context=context,
                        )
                        source_basis = _source_basis(
                            concepts, ontologies, schema_record, cast(str, row["source"])
                        )
                        if row.get("basis") != basis:
                            reason = "stale_basis"
                        elif pin is not None and key != pin:
                            reason = "not_pinned"
                        else:
                            eligible = True
            infos.append({
                "key": key, "row": row, "identity": identity,
                "reason": reason, "eligible": eligible,
                "basis": basis, "source_basis": source_basis,
                "ref_issue": ref_issue, "bridge_failure": bridge_failure,
            })
            if reason is not None:
                excluded.append(ExcludedWitness(
                    role=role_name,
                    binding=identity.binding,
                    source=identity.source,
                    origin=identity.origin,
                    version=identity.version,
                    scale=identity.scale,
                    standing=identity.standing,
                    reason=reason,
                ))
        identities = sorted(
            (info["identity"] for info in infos),
            key=lambda item: incremental.canonical(_candidate_payload(item)),
        )
        eligible_infos = [info for info in infos if info["eligible"]]
        if pin is not None:
            pinned = [info for info in infos if info["key"] == pin]
            if not pinned:
                gaps.append(GapDiagnostic(
                    code="unmet_pin",
                    use=use,
                    role=role_name,
                    source=source,
                    candidates=tuple(identities),
                    premises=(f"pin {pin} does not name a matching binding",),
                ))
                continue
            chosen = pinned[0]
            if not chosen["eligible"]:
                failure = cast(
                    tuple[str, str, tuple[str, ...]] | None,
                    chosen["bridge_failure"],
                )
                if failure is not None:
                    failure_ref, failure_issue, failure_keys = failure
                    gaps.append(_bridge_gap(
                        use, role_name, source, failure_ref, failure_issue, failure_keys,
                    ))
                    continue
                if chosen["ref_issue"] is not None:
                    code = cast(str, chosen["ref_issue"])
                else:
                    code = _reason_code(chosen["reason"])
                gaps.append(GapDiagnostic(
                    code=code,
                    use=use,
                    role=role_name,
                    source=source,
                    candidates=tuple(identities),
                    premises=(f"pinned binding {pin} is not eligible ({code})",),
                ))
                continue
            selected.append(_selected_entry(role_name, chosen))
            continue
        if len(eligible_infos) == 1:
            selected.append(_selected_entry(role_name, eligible_infos[0]))
            continue
        if len(eligible_infos) > 1:
            ambiguity = sorted(
                (info["identity"] for info in eligible_infos),
                key=lambda item: incremental.canonical(_candidate_payload(item)),
            )
            premises = tuple(sorted(
                f"{item.binding} origin {item.origin} version {item.version} scale {item.scale}"
                for item in ambiguity
            ))
            gaps.append(GapDiagnostic(
                code="ambiguous_mapping",
                use=use,
                role=role_name,
                source=source,
                candidates=tuple(ambiguity),
                premises=premises,
            ))
            continue
        accepted_infos = [
            info for info in infos
            if cast(t.Record, info["row"])["standing"] == "accepted"
        ]
        ref_issues = sorted({
            cast(str, info["ref_issue"]) for info in accepted_infos
            if info["ref_issue"] is not None
        })
        bridge_issues = sorted({
            cast(tuple[str, str, tuple[str, ...]], info["bridge_failure"])
            for info in accepted_infos
            if info["bridge_failure"] is not None
        })
        accepted_reasons = [cast(str | None, info["reason"]) for info in accepted_infos]
        if ref_issues:
            code = ref_issues[0]
        elif bridge_issues:
            for issue_ref, issue_kind, issue_keys in bridge_issues:
                gaps.append(_bridge_gap(
                    use, role_name, source, issue_ref, issue_kind, issue_keys,
                ))
            continue
        elif "stale_basis" in accepted_reasons:
            code = "stale_basis"
        elif "unknown_context" in accepted_reasons:
            code = "unknown_context"
        elif "context_mismatch" in accepted_reasons:
            code = "context_mismatch"
        elif accepted_infos:
            code = "unresolved_reference"
        else:
            code = "unaccepted_mapping"
        gaps.append(GapDiagnostic(
            code=code,
            use=use,
            role=role_name,
            source=source,
            candidates=tuple(identities),
            premises=(f"no eligible binding for {source} in use {use}",),
        ))

    selected_by_source: dict[str, list[_Selected]] = {}
    for role in selected:
        selected_by_source.setdefault(role.source, []).append(role)
    graph: dict[str, set[str]] = {}
    for role in selected:
        targets: set[str] = set()
        parsed_source = _parse_ref(role.source)
        assert parsed_source is not None
        for ref in _shape_refs(role.shape):
            parsed_ref = _parse_ref(ref)
            assert parsed_ref is not None
            resolved_ref = ref
            if parsed_source[0] != parsed_ref[0]:
                bridge, _issue, _keys = _bridge_lookup(
                    ref, parsed_source[0], mappings, context
                )
                if bridge is not None:
                    resolved_ref = cast(str, bridge["target"])
            matches = selected_by_source.get(resolved_ref, [])
            if len(matches) == 1:
                targets.add(matches[0].role)
        graph[role.role] = targets
    cycles = _find_cycles(graph)
    cyclic_roles: set[str] = set()
    if cycles:
        for cycle in cycles:
            cyclic_roles.update(cycle[:-1])
            first = cycle[0]
            role = next(item for item in selected if item.role == first)
            gaps.append(GapDiagnostic(
                code="cyclic_shape",
                use=use,
                role=first,
                source=role.source,
                candidates=(),
                premises=(f"cyclic shape reference {' -> '.join(cycle)}",),
            ))
    for role in selected:
        parsed_source = _parse_ref(role.source)
        assert parsed_source is not None
        source_ns = parsed_source[0]
        for ref in _shape_refs(role.shape):
            parsed_ref = _parse_ref(ref)
            assert parsed_ref is not None
            ref_ns = parsed_ref[0]
            resolved_ref = ref
            if source_ns != ref_ns:
                bridge, bridge_issue, bridge_keys = _bridge_lookup(
                    ref, source_ns, mappings, context,
                )
                if bridge is None:
                    gaps.append(_bridge_gap(
                        use, role.role, role.source, ref, bridge_issue, bridge_keys,
                    ))
                    continue
                resolved_ref = cast(str, bridge["target"])
            if role.role in cyclic_roles:
                continue
            matches = selected_by_source.get(resolved_ref, [])
            if len(matches) != 1:
                gaps.append(GapDiagnostic(
                    code="unresolved_reference",
                    use=use,
                    role=role.role,
                    source=ref,
                    candidates=(),
                    premises=(f"shape reference {ref} does not resolve to one selected role",),
                ))
                continue
            target = matches[0]
            if isinstance(role.shape, IndexedShape) and not isinstance(target.shape, FiniteShape):
                gaps.append(GapDiagnostic(
                    code="unsupported_conversion",
                    use=use,
                    role=role.role,
                    source=ref,
                    candidates=(),
                    premises=(f"indexed unit role {target.role} is not finite",),
                ))
    for role in selected:
        relation = role.relation_raw
        kind = relation["kind"]
        if kind == "lossy":
            gaps.append(GapDiagnostic(
                code="lossy_conversion",
                use=use,
                role=role.role,
                source=role.source,
                candidates=(),
                premises=(f"lossy policy {relation['policy']} cannot serve a lossless use",),
            ))
        elif kind == "partial":
            predicate = relation["predicate"]
            failure = relation["failure"]
            issues = []
            if predicate != "unitEquals":
                issues.append(f"unsupported partial predicate {predicate}")
            if failure != "WrongCurrency":
                issues.append(f"unsupported partial failure {failure}")
            if issues:
                gaps.append(GapDiagnostic(
                    code="unsupported_conversion",
                    use=use,
                    role=role.role,
                    source=role.source,
                    candidates=(),
                    premises=tuple(sorted(issues)),
                ))
            elif not isinstance(role.shape, IndexedShape):
                gaps.append(GapDiagnostic(
                    code="unsupported_conversion",
                    use=use,
                    role=role.role,
                    source=role.source,
                    candidates=(),
                    premises=("partial unitEquals requires an indexed finite member reference",),
                ))
            else:
                unit_ref = role.shape.unit
                parsed_source = _parse_ref(role.source)
                parsed_unit = _parse_ref(unit_ref)
                assert parsed_source is not None and parsed_unit is not None
                resolved_ref = unit_ref
                if parsed_source[0] != parsed_unit[0]:
                    bridge, _issue, _keys = _bridge_lookup(
                        unit_ref, parsed_source[0], mappings, context
                    )
                    if bridge is None:
                        continue
                    resolved_ref = cast(str, bridge["target"])
                matches = selected_by_source.get(resolved_ref, [])
                unit_target = matches[0] if len(matches) == 1 else None
                if (unit_target is None or not isinstance(unit_target.shape, FiniteShape)
                        or relation["member"] not in unit_target.shape.members):
                    gaps.append(GapDiagnostic(
                        code="unsupported_conversion",
                        use=use,
                        role=role.role,
                        source=role.source,
                        candidates=(),
                        premises=(
                            f"partial member {relation['member']} is not a declared finite member",
                        ),
                    ))
    by_symbol: dict[str, list[_Selected]] = {}
    for role in selected:
        by_symbol.setdefault(role.symbol, []).append(role)
    for symbol, roles in sorted(by_symbol.items()):
        if len(roles) > 1:
            roles_sorted = sorted(roles, key=lambda item: item.role)
            gaps.append(GapDiagnostic(
                code="symbol_collision",
                use=use,
                role=roles_sorted[0].role,
                source=roles_sorted[0].source,
                candidates=(),
                premises=(f"symbol {symbol} collides across {', '.join(item.role for item in roles_sorted)}",),
            ))

    excluded_tuple = tuple(sorted(
        excluded, key=lambda item: incremental.canonical(_excluded_payload(item))
    ))
    if gaps:
        unique_gaps = {
            incremental.canonical(_gap_payload(gap)): gap for gap in gaps
        }
        ordered_gaps = sorted(
            unique_gaps.values(),
            key=lambda gap: (
                gap.use,
                gap.role or "",
                gap.source or "",
                tuple(item.binding for item in gap.candidates),
                gap.code,
                gap.premises,
            ),
        )
        return Gaps(
            use=use,
            profile=profile,
            context=context,
            gaps=tuple(ordered_gaps),
            excluded=excluded_tuple,
            candidate_set_digest=candidates_digest,
            provenance=provenance,
        )
    ordered_entries = tuple(sorted(selected, key=lambda item: item.role))
    roles_list: list[SelectedRole] = []
    for entry in ordered_entries:
        if entry.relation is None:
            raise ValueError("unresolved relation")
        roles_list.append(SelectedRole(
            role=entry.role,
            binding=entry.binding,
            source=entry.source,
            symbol=entry.symbol,
            shape=entry.shape,
            relation=entry.relation,
            preserves=entry.preserves,
            residuals=entry.residuals,
            origin=entry.origin,
            binding_basis=entry.binding_basis,
            source_basis=entry.source_basis,
        ))
    ordered_roles = tuple(roles_list)
    symbols = {role.symbol: role.role for role in ordered_roles}
    obligations = tuple(sorted({item for role in ordered_roles for item in role.residuals}))
    return Selection(
        use=use,
        profile=profile,
        context=context,
        roles=ordered_roles,
        symbols=symbols,
        obligations=obligations,
        excluded=excluded_tuple,
        candidate_set_digest=candidates_digest,
        provenance=provenance,
    )


def _scrub_paths(message: str, root: Path) -> str:
    root_text = str(root)
    return message.replace(root_text + "/", "").replace(root_text, ".")


def run(root: Path, catalog_name: str, use_name: str) -> int:
    try:
        catalog = records.load(project.local(root, catalog_name))
        validated = _validate_catalog(catalog)
        ontology_name = cast(str, validated["ontology"])
        document = records.load(project.local(root, ontology_name))
        profile, _meta = vocabulary.resolve_profile(root)
        schema = vocabulary.registry(base_spec=profile)
        composed = composition.compose(document, schema=schema)
        result = select(validated, composed, use_name, schema=schema)
    except Exception as exc:
        print(f"invalid mapping input: {_scrub_paths(str(exc), root)}", file=sys.stderr)
        return 2
    print(json.dumps(payload(result), indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if isinstance(result, Selection) else 1
