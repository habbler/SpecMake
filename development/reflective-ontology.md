# Towards a self-describing ontology system

Design assessment and proposed incremental development path. Baseline: SpecMake main at 2a96eb6791b0c06a4a2aa2f54a943405ae1bb6ee (FR-35–FR-37). The goal is a minimal reflective knowledge-engineering environment: ontologies describe each other, tools and rules are first-class, knowledge can be learned and revised using evidence, and the system is its own first substantial application. The proposal is deliberately separate from claims about delivered behavior.

## Baseline and gap analysis

| Capability | Current foundation | Gap to reflective system |
|---|---|---|
| Identity and persistence | FR-17 stable anchors, Git authority, SQLite disposable index | General definition identity and ontology lineage |
| Typed ontology | FR-15/16, active version 1 profile: 37 kinds, 15 relations; namespaced additive extensions | Definition records queryable with ordinary facts, richer signatures when justified |
| Typed assertions | Identity, source/target, property, context, origin, standing, basis | Unified representation of architectural facts, capabilities, rules and scoped derivations |
| Queries and incremental updates | FR-18–21, scoped witnesses, depth/standing filters, tracked reads, cold/warm comparisons | General inference and cross-ontology query semantics |
| Evidence and review | FR-12/23/24, independently checked contracts, revalidation, guarded repair | Rule and ontology evolution evidence; independent admission |
| Relevance | FR-30/31/32–37, finite requirement/process/component contexts, omission witnesses | Domain-declared dimensions, common semantic representation |
| Self-description | FR-26 self-hosting, function/test links, coverage, three independent core decisions, frozen-controller repair drill | Competency-question coverage; complete capability and model descriptions |
| Tool descriptions | FR-14, seventeen versioned agent workflow contracts | Typed composition, explicit effects and trusted execution bindings |
| Learning | FR-35–37 candidate findings and reviewed dispositions | General concept, relation, rule and mapping proposal lifecycle |
| Multiple ontologies | Extension vocabulary supports one profile with namespaced additions | Versioned imports, scoped mappings and independent domains |
| Reasoning and actions | Specialized graph traversal, executable contracts and controlled repair | Finite typed declarative rule evaluation and capability planning |

The profile includes EntityKind and RelationKind (ONT-01) already, but registry data is interpreted by vocabulary.py; the current graph does not automatically project every schema definition as a queryable entity. The profile uses a single-parent hierarchy and binary signatures. An inspectable type declaration is not by itself a proof or a self-interpreter. Current semantics deliberately defer general inference (ADR-17). The existing evidence and review results cover their stated finite scope, not arbitrary correctness.

The separate sources of knowledge today are ontology/semantic-index.json, metadata/semantic.json, metadata/relevance.json, metadata/relevance-evidence.json and decisions, agent workflow contracts, requirements and formal rules, obligations, targets, TOML configuration and implementation. Unify their *semantic projection*, not necessarily all storage formats. Generate views from authoritative sources; avoid parallel hand-maintained models.

## Target levels

1. Self-documenting: requirements, design, tests and source describe the system.
2. Self-modeling: one typed queryable model joins those descriptions with scope, evidence and architecture.
3. Reflective: the system can discover and reason about its own types, rules, actions, completeness and evolution.
4. Reusable: independent domains reuse the kernel and selected shared ontologies without importing SpecMake-specific facts.

A full ontology means sufficient explicitly scoped coverage of competency questions. It is not complete knowledge of arbitrary program behavior.

## Logical layering

```mermaid
flowchart TD
    SM[SpecMake ontology] --> SE[Software engineering]
    AB[ABAP analysis] --> SE
    FI[Finance domain] --> Shared[Evidence, relevance, capabilities]
    SE --> Shared
    Shared --> Meta[Meta-ontology: ontology, kind, relation, statement, rule, constraint, evidence]
    Meta --> Kernel[Kernel: identity, query, type checking, inference, revision]
    Kernel --> Storage[Git and SQLite]
    Kernel --> Logic[Finite rule engine and optional SMT adapter]
    Trusted[Independent baseline and admission] --> Kernel
```

See [ARCH-17 and ADR-36](../architecture/reflective-ontology.md) for boundaries, interfaces and alternatives. A possible future implementation might use Shen-JIT and Z3 through FFI, but the first vertical slices stay in the current workflow. The trusted kernel is small and explicit; ontology-defined rules are data, not unrestricted code.

## Incremental path and exit gates

| Increment | Requirement / formal contract / acceptance | Deliverable and exit criterion |
|---|---|---|
| R1 | FR-38 / FM-22 / AC-39 | Reflective registry; round-trip every kind, relation, version and source; reject invalid candidate and preserve old queries |
| R2 | FR-39 / FM-23 / AC-40 | Unified architecture/relevance projection; parity with current billing and framework scope/diagrams; second dimension example |
| R3 | FR-40 / FM-24 / AC-41 | Typed capabilities; discover and compose context compilation and focused test operations, without unauthorized effects |
| R4 | FR-41 / FM-25 / AC-42 | Finite rule and constraint mechanism; explain derivations and compare independent cold/warm results with existing specialized rules |
| R5 | FR-42 / FM-26 / AC-43 | Evidence-driven learning; propose a missing type or relation, reject a confusable witness, preserve revision and review history |
| R6 | FR-43 / FM-27 / AC-44 | Ontology imports and mappings; reuse generic machinery with a second domain, test name/version conflicts and legacy compatibility |
| R7 | FR-44 / FM-28 / AC-45 | Independently assess self-description, recover trusted state and reject candidate self-approval; this gate's principles apply from R1 |

For each increment: choose a distinguishing use case; compile SpecMake's own relevance brief; write independent expected outcomes; implement the narrowest slice; bind functions and tests; compare cold and incremental behavior; review scope and residual gaps; update the status report and commit only after the existing gates pass. Do not migrate authoritative data or relax legacy checks before independently demonstrated parity. No new runtime or external reasoner is required for R1–R3. Add a provider only where a specific new use case cannot be adequately handled by the existing mechanism.

## Competency questions and measures

| Question | Existing basis | Target increment |
|---|---|---|
| What rules govern a function, and what checks support them? | FR-18, FR-26 | R1, preserve witness parity |
| What kinds may implement a requirement; which relationships are legal? | FR-15 and schema CLI | R1, same semantic query interface |
| Which definitions are used by an assertion and what if one changes? | FR-19 | R1 |
| Which component participates in a process, with which interfaces and scope? | FR-30 and FR-32 | R2, typed graph projection |
| Which operations can turn a change scope into a change brief? | Skill contracts | R3 |
| Can compatible operations be composed, with which permissions and guarantees? | No general planner | R3 |
| Which rule derived a relationship; which missing premise or conflict defeats it? | FR-18 and FR-23 | R4 |
| What evidence suggests a missing concept or rule; what would falsify it? | FR-35–37 specialized relevance | R5 |
| Can another domain introduce its own vocabulary and reuse the mechanisms? | Namespaced extensions | R6 |
| What can SpecMake not answer about itself, within which scope? | Coverage and graph gaps | R7 |
| Can a changed interpreter falsely approve itself? | Frozen-controller drill | R7 (cross-cutting) |

For each question record revision, queried scope, answer status (supported, missing within declared complete scope, disputed, unknown), witnesses, independent expected results and residual gaps. Measure the supported count against the declared question inventory; report unknowns separately, not as negatives. Track incorrect positives, missed obligations, stale approvals after edits, cold/warm mismatches, duplication of authoritative declarations and work required to add the second domain. One missed mandatory check fails an optimization; do not claim universal completeness or assign an arbitrary percentage.

## Worked progression: context compilation

At R1 query the existing FR-30, concrete type and relationship definitions and their sources. At R2 query the Compiler component and Compile process, inputs and outputs, and reproduce the relevance selection. At R3 represent compilation as a typed capability: ChangeScope → ChangeBrief, valid source model required, disposable index effects, accepted specifications preserved, governed by FR-30 and AC-31. A second capability previews focused tests; a type-compatible path is a proposal, not permission to execute it. At R4 express a missing applicability candidate rule using implementation/ownership observations and a complete scoped classification, keeping unknownness and witness distinct. At R5 propose and review a missing relation without silently changing applicability. At R6 reuse scope predicates in a finance model with country, accounting principle and process axes; mapping to a SpecMake concept must be explicit, not inferred from spelling. At R7 challenge a candidate that changes its own approval oracle.

## What learning means

Observe → compare with accepted knowledge → identify a gap or contradiction → propose a typed delta with source and distinguishing case → validate independently → accept, reject or defer through a reviewed decision → revalidate dependents. Retain prior accepted state after invalid candidates. Learning is not indiscriminate extraction or automatic LLM assent. Record evidence about claims, assumptions, derivations, counterexamples, scope and completeness. Where evidence is missing, ask for a decision or wider inspection rather than fabricating a conclusion.

## Review and non-goals

The first target is a useful ontology about SpecMake itself, not a general-purpose theorem prover or universal graph database. Do not replace Git authority, duplicate the profile or lattice, conflate schema validity with behavioral validity, assume unrestricted negation, or let a capability description grant authorization. Keep public projections allowlisted. Use typed n-ary statement roles through reification only where a real example requires it. Evaluate a possible Shen/SMT kernel after reusable boundaries and reference fixtures exist; a high-performance standalone reasoning task might instead be better served by an existing engine. Preserve a frozen independent controller for self-evolution.

The roadmap records the original design. See the [development report](../documentation/status.md) for delivery and independent acceptance by milestone. Run the [competency assessment](../documentation/assessment.md) to compare a pinned revision with its versioned cases. The report distinguishes matching expected gaps from supported answers.
