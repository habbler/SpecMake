# Type mapping selection decisions

## ADR-65 Read-only target-neutral mapping selector and frozen Selection interface

Deliver issue #78 as one narrow selector over the existing FR-43 composition result, with no Python renderer and no change to FR-48/FM-34/AC-49/OBL-39 completion. Add a sibling versioned catalog format and one pure `select(catalog, composed, use) -> Selection | Gaps`; never extend the FR-43 ontology manifest with target-specific fields, guess cross-namespace bridges, coerce subclasses or treat equal carriers as equal meanings. Structural validation covers the whole catalog, semantic selection considers only the requested use and its referenced roles, and a complete selection never falls back from an absent or incompatible pin, a stale basis or a first/latest match. Keep partial and lossy relations visible; only `unitEquals` with a declared finite member and `WrongCurrency` failure is supported as a partial conversion, and lossy rows cannot serve a lossless use.

The catalog has exact keys `schema` (integer 1), `ontology` (root-relative path), `uses` and `bindings`. Each use has `profile`, string `context`, and nonempty `roles` mapping role names to `{source, pin?}`. Each binding key is `<id>@<version>`; row fields are `source`, `profile`, `origin`, `when` (string map), `standing` in `proposed|accepted|rejected|retired`, optional `basis`, `symbol`, `shape`, `relation`, `preserves`, and `residual`. Unknown fields, duplicate JSON keys, malformed version tokens, booleans as integers, unbounded or out-of-range scales and inconsistent property claims are malformed input (exit 2). Shapes are the closed tagged grammar nominal(`carrier: "int"`), finite(nonempty unique `members`), indexed(`unit`, integer `scale` 0..9), presence(`item`, boolean `supports_unknown`), and sequence(`item`, integer `min >= 0`, `max >= min` or null). Relations are exact, partial(`predicate: "unitEquals"`, `member`, `failure: "WrongCurrency"`; other predicates/failures are semantic unsupported-conversion gaps naming the failing field), and lossy(nonempty `policy`, nonempty unique `lost`; ineligible for lossless use). Shape preservation claims are nominal `identity`; finite `member-identity`; indexed `unit`, `minor-units`, `scale`; presence `presence-tag`, `payload`, and `unknown` only when `supports_unknown` is true; sequence `element-identity`, `order`, `bounds`. `preserves` and `lost` must be disjoint and residual strings are nonempty.

Diagnostic codes are exactly `missing_mapping`, `ambiguous_mapping`, `stale_basis`, `unaccepted_mapping`, `unknown_context`, `context_mismatch`, `version_mismatch`, `unmet_pin`, `unresolved_reference`, `cyclic_shape`, `symbol_collision`, `lossy_conversion`, `unsupported_conversion` and `cross_namespace_conversion`. Excluded-witness reasons are `unaccepted_standing`, `stale_basis`, `unknown_context`, `context_mismatch` and `not_pinned`. For a conjunctive `when` map, a definite mismatched key excludes the binding before a missing key is treated as unknown; context-matching stale or reference failures outrank unrelated context mismatches for zero eligible candidates.

Use existing `incremental.canonical` and `incremental.checksum`. For a row key and composed concepts/ontologies, let `semantic_fields` be the exact validated values of `source`, `profile`, `origin`, `when`, `symbol`, `shape`, `relation`, `preserves` and `residual` (excluding standing and basis), and let `refs` be the sorted unique set of the row source plus any shape `unit`/`item` reference. Let `import_pins(refs)` be `[[ns, version, sorted(imports)]]` over the transitive import closure of namespaces of `refs`, and `registry_kinds(refs)` be sorted `[[kind, parent]]` for each concept type of `refs` and its ancestor chain in the vocabulary registry. Then `source_basis = checksum("type-source@1", canonical(["type-source@1", source, concepts[source], import_pins([source]), registry_kinds([source])]))`, `binding_basis = checksum("type-mapping@1", canonical(["type-mapping@1", key, semantic_fields, source, [[ref, concepts[ref]] for ref in refs], import_pins(refs), registry_kinds(refs)]))`, `catalog_digest = checksum("type-catalog@1", canonical(catalog))`, and `candidate_set_digest = checksum("type-candidates@1", canonical(["type-candidates@1", use, [[role, sorted matching rows represented as {binding, source, origin, version, scale, standing, when}]]]))` over roles sorted by name, including empty lists for absence. Composition `revisions` come unchanged from `composition.compose(document)`.

For a cross-namespace shape reference, consume only one unique explicit current context-satisfied equivalent FR-43 bridge from the referenced concept to a target concept in the source namespace; never guess reverse, transitive or equal-carrier mappings. When such a bridge is consumed, append its sorted exact witness list `[[ref, mapping_key, mapping_source, mapping_target, mapping_version, mapping_relation, mapping_expected_basis, mapping_when]]` to the `binding_basis` canonical input only for that row, preserving the no-bridge basis and outcomes unchanged. Absent, stale, ambiguous, narrower, reversed or context-mismatched bridges fail closed as `cross_namespace_conversion`; report cross-namespace failures and local shape cycles independently. Check required bridge eligibility independently of binding basis freshness so an ineligible required bridge reports `cross_namespace_conversion` before `stale_basis`, while a current bridge with a changed witness remains `stale_basis`. Resolve the vocabulary profile once at the CLI I/O boundary and pass the in-memory schema to pure selection; existing three-argument callers use the in-memory default schema without disk reads inside `select`.

The CLI `specmake types <catalog> --use <name>` reads both paths with `records.load` and `project.local`, writes nothing, prints deterministic sorted JSON and exits 0 complete, 1 semantic gaps and 2 malformed input. Complete and gap JSON both contain exact top-level keys `schema`, `status`, `use`, `profile`, `context`, `roles`, `symbols`, `obligations`, `excluded`, `candidate_set_digest`, `gaps`, `provenance`; `provenance` has exact keys `revisions` and `catalog`. Complete has `status: "complete"`, sorted `roles`, reverse `symbols`, sorted unique `obligations`, sorted `excluded`, `gaps: []`; gaps has `status: "gaps"`, empty `roles`, `symbols` and `obligations`, nonempty sorted `gaps`. Each role has exact keys `role`, `binding`, `source`, `symbol`, `shape`, `relation`, `preserves`, `residuals`, `origin`, `binding_basis`, `source_basis` with sorted preserves/residuals. Each gap has exact keys `code`, `use`, `role`, `source`, `candidates`, `premises`, with sorted candidate identities `{binding, source, origin, version, scale, standing}` and sorted premise strings. Each excluded witness has exact keys `role`, `binding`, `source`, `origin`, `version`, `scale`, `standing`, `reason`. Output contains no timestamps or machine paths.

Frozen Python declarations for B:

```python
from dataclasses import dataclass
from typing import Literal, Mapping, Sequence

Shape = NominalShape | FiniteShape | IndexedShape | PresenceShape | SequenceShape
Relation = ExactRelation | PartialRelation | LossyRelation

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

def select(catalog: Mapping[str, object], composed: Mapping[str, object], use: str) -> Selection | Gaps: ...
```

Rejected alternatives: extending the FR-43 manifest with target syntax would couple composition to one backend; resolving in the renderer would duplicate selection policy; choosing the newest/first row or refreshing basis automatically would hide ambiguity and grant review authority; adding a plugin/predicate language or a general intermediate IR exceeds the first read-only slice.
