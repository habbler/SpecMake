# Reflective knowledge architecture

## ARCH-17 A minimal, domain-independent knowledge kernel

Proposed layered logical subsystem, not a new service or mandatory runtime. Separate immutable accepted knowledge, disposable projections, pure decisions and controlled effects. The kernel provides identity, typed facts and signatures, query, bounded inference, revision and validation primitives. A bootstrap registry and trusted admission controller remain outside candidate authority. Software-engineering concepts belong to reusable ontology modules; SpecMake-specific facts and its architecture belong to the SpecMake ontology. A second domain (e.g. accounting or ABAP analysis) motivates extraction of reusable primitives, not a speculative universal API.

The interfaces below are logical contracts; the initial Python implementation can reuse existing modules and files.

| Boundary | Typed input → observable outcome | State and effects |
|---|---|---|
| Registry | Manifest, definition records → ValidRegistry or Invalid(diagnostics) | Reads versioned input; publishes only through admission |
| Fact provider | Snapshot, typed scope → Observations or Partial(diagnostics) | No source execution; provenance required |
| Projection/query | Registry, facts, scope, question → Answers(witnesses, completeness) | Disposable index; no accepted writes |
| Rule evaluation | Snapshot, typed rule set → Derivations/violations/unknown | Pure finite evaluation; optional trusted adapters |
| Capability planner | Goal, environment, capability contracts → Plan or Gaps | Read-only; no execution authority |
| Revision/admission | Candidate delta, trusted base, independent checks, decision → Accepted(new revision) or Rejected/Unknown | Explicit reviewed Git change, preserves prior snapshot |
| Capability executor | Authorized plan, current evidence, allowlisted binding → Outcome/Failure/Unknown | Declared effects only; reconcile uncertain outcomes |

A successful request reads an accepted snapshot, resolves registry and facts, queries or evaluates a rule, returns witnesses, proposes a delta, validates in isolation and publishes only on separate admission. A failed parse, incomplete scope, failed test, unavailable solver or concurrent base change returns diagnostics and preserves the last usable accepted state. Do not equate the current schema-valid projection with an independently verified claim.

## ADR-36 Bootstrap by vertical slices rather than a replacement engine

Proposed decision. Keep Python, Git and SQLite initially; extend the existing project by projecting authoritative definitions into the graph, then composing small, independently checkable features. Reuse FR-15 through FR-26 and FR-30 through FR-37 rather than replacing their accepted semantics. Retain the single-parent profile initially and named binary relations; represent typed multi-role statements by reification when a worked case needs it. Make schema, rules, capabilities and evidence inspectable while retaining a finite trusted bootstrap and explicit authorization. Use a finite Datalog-like reference model before considering general rule execution. A general ontology language, unrestricted self-interpreter and automatic synthesis are not prerequisites.

Alternatives: a parallel ontology database duplicates identity, provenance and migration; a universal interpreter first delays useful evidence; a wholesale Shen-JIT rewrite risks changing current engineering semantics. If the primary need becomes high-performance general reasoning with no software engineering workflow, a separate existing reasoner may be the better owner. Revisit language/provider choice after measured vertical slices, including a second ontology, and compare with the current trusted controller. Consider Shen-JIT for programmable types or a small kernel, and Z3 through a constrained FFI for SMT obligations; neither is selected by this proposal.

## PLAN-12 Incremental reflective ontology roadmap

Proceed through FR-38 to FR-44 in order, as detailed in [the roadmap](../development/reflective-ontology.md). FR-44 is also a cross-cutting gate from the first increment. Build a minimal independent reference fixture and review the competency questions before any implementation. Keep the existing graph, scope, evidence and commit controls authoritative until comparison establishes a safe migration. Stop at any independently useful increment; do not make integration of unrelated domains a prerequisite for improving SpecMake itself.
