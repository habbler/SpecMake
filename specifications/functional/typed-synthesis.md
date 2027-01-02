# Type-directed implementation generation

All nine requirements are proposed. Examples use an illustrative notation. They do not select a language or declare a working generator.

## FR-48 Formal ontology-to-type mappings

Given a pinned domain ontology and an intended use, a model author can declare how entities, attributes, relations and constraints are represented by program types. A reviewer can inspect each source identity, mapping version, scope, representation, preserved property and remaining obligation in either direction. Report missing, ambiguous, lossy and conflicting mappings at the use site.

Support distinct identifiers over the same carrier, indexed quantities with units, finite variants, optional values and cardinality. A subclass relation alone does not justify substitutability. Require an explicit conversion and its preconditions when meanings differ. Keep an unknown value distinct from an explicitly absent one where the domain distinguishes them.

For example, a customer and a supplier may share an integer key without being interchangeable. An amount whose currency arrives at runtime needs checked evidence before use at a statically fixed currency. An unmapped descriptive label outside the selected operation must not block it.

## FR-49 Declarative domain-specific typing rules

A domain author can specify how an operation combines typed inputs, which facts it requires and what type, state and permitted effects a successful application establishes. Identify each rule by version and source. Show the instantiated variables, premises, side conditions and conclusion so a reviewer can challenge the derivation.

Allow shared type parameters, constrained results and state transitions. Adding amounts requires a common currency. A conversion requires an explicit rate with the correct direction and applicable date. A successful balance check can produce evidence for a particular document revision. A failed check must leave the original document unpromoted.

Define the supported rule fragment and its termination policy. Report overlapping incompatible conclusions, unsatisfied premises and unresolved information separately. Extension rules cannot grant authority, manufacture evidence, override mandatory checks or silently reinterpret an existing rule.

## FR-50 Typed intermediate representation

A developer can inspect, exchange and compare a candidate as a target-independent typed program before committing to a backend. Preserve source identities for declarations, terms and obligations, including the versions of imported operations. Represent parameters, literals, bindings, calls, construction, exhaustive alternatives, explicit failure and effect sequencing. Represent incomplete work with typed holes that describe the environment and required result.

Give the supported constructs precise observable semantics, including evaluation order, failure propagation and whether an effect occurred. A failed validation branch must be expressible without executing a posting. Separate opaque operations with reviewed contracts from arbitrary host-language code.

Require a stable round trip and diagnostics for unsupported constructs, unresolved imports and accidental variable capture. Preserve holes for exploration but exclude incomplete programs from executable output. Unrestricted recursion and arbitrary target-language escape hatches are outside the initial fragment.

## FR-51 Independent type checker

A reviewer can submit a program from any source, including a hand-written or model-generated candidate, to a checker independent of its producer. Reconstruct the judgment from the pinned environment and program. Check binding scope, argument order, type indices, branch coverage, permitted effects, state transitions and access to protected constructors. Treat inferred annotations and supplied derivations as claims to check.

For each failure identify the term, source clause, expected and actual judgment and failing premise. For incomplete work return the remaining goals. Separate a typing error from an unavailable dependency or exhausted checking budget. Report outstanding semantic obligations even after successful structural checking.

Checking must never invoke the candidate or its effectful operations. A checked program alone provides neither execution permission nor assurance about properties outside the declared rules.

## FR-52 Refinement predicates and proof obligations

A specification author can attach predicates to values, operation boundaries and state transitions. For each candidate expose the conditions needed for preconditions, postconditions, invariant preservation and safe failure. Show which derive from checked rules, which require additional evidence and which depend on live state.

Keep assumptions, quantifier domains, arithmetic semantics, trusted tools, scope and evidence visible per obligation. Distinguish machine-checked proofs, trusted solver judgments, bounded checks, observations, refutations and unknowns. A proof under inconsistent assumptions must not silently discharge a business claim. Preserve reproducible counterexamples.

For a posting, establish zero net balance separately for each currency. A mutable period policy may instead require an explicit runtime guard that fails safely within the same transaction. Record exactly what that guard checks and when evidence expires. An unavailable solver or unchecked assertion must never count as a proof.

## FR-53 Type-directed synthesis and function composition

Given a required result, available inputs, contracts, permitted effects and search limits, a developer can request candidate expressions for a hole. Prefer compatible existing operations. Explain the chosen composition, rejected alternatives, unsolved goals and assumptions. Return distinct alternatives when approved rules do not determine a unique answer.

Use type and effect constraints to prune impossible compositions. Check proposed terms independently and expose remaining behavioural requirements. Ranking must be inspectable and must never weaken a hard constraint. A generator may use deterministic search, an agent or both. Preserve the actual proposed terms so a reviewer need not reproduce a model response.

For example, producing a posted document from a draft requires validation and an explicit failure branch. With read-only permissions the search may propose a validation-only subgoal but must not claim it fulfils the posting request. A search budget expiring does not establish that the goal is impossible.

## FR-54 Counterexample-guided implementation generation

A developer can iteratively challenge a candidate against an independent specification, reference implementation or approved property. Record each attempt, the candidate identity, the conflicting observation, environment, applicable contract and replayable witness. Where feasible reduce a witness while preserving the original failure.

Require each successor to address the observed mismatch and replay all still-applicable witnesses. Detect repeated failures and equivalent attempts within a declared comparison scope. Stop on success within the specified evidence standard, an unresolved specification conflict, an exhausted budget or unavailable evidence. Explain the stopping condition and remaining uncertainty.

A model may propose a repair but must not rewrite the oracle, weaken the goal or discard a failing case. Keep trials isolated from accepted artifacts and external effects. A passing finite sample alone cannot justify an unbounded claim.

## FR-55 Target-language generation and semantic preservation

Given a complete checked program and a versioned target profile, a maintainer can preview target sources, required runtime support, source mappings and evidence of preserved behaviour. State the supported subset and the semantics of data representation, numeric range, rounding, optional values, errors, evaluation order, effects and transaction boundaries.

For each lowering step expose the applicable rule and any new obligations. Reject unsupported semantics or require a separately reviewed adapter. Preserve runtime guards and protected construction at boundaries accessible to callers. Keep the independent reference observations separate from generated target expectations.

Demonstrate one target first. Compare successful results, failures and ordered observable effects with the source model using authorized isolated checks. Report the scope of comparison and residual trust in compilers and libraries. Source type checking or a successful build alone cannot certify target correctness.

## FR-56 Incremental regeneration preserving existing valid implementations

When a specification, mapping, rule, operation, checker or target changes, a maintainer can preview affected implementations and evidence with a reason for each selection. Include changed or removed inputs, newly applicable rules and previously empty lookups. Broaden the scope if dependencies are incomplete. Revalidate before deciding whether any edit is necessary.

Preserve valid implementations, including handwritten alternatives, even if a generator now prefers a different expression. Reuse evidence only within its recorded assumptions and versions. Generate missing pieces and propose minimal repairs to demonstrated violations. Flag ambiguous ownership, stale snapshots and conflicting edits for review.

Show the proposed diff, preserved decisions, invalidated evidence and unresolved risks. Apply only a separately authorized, still-current proposal. A failed check, cancellation or concurrent edit must not silently overwrite accepted work. Repeating an unchanged successful regeneration must produce no further writes.

## FR-83 Inspect versioned ontology-to-type mappings with explicit ambiguity and gap diagnostics

A developer can supply a pinned ontology composition and a sibling versioned mapping catalog, select one named use, and inspect a target-neutral selection or explicit gaps without generating code. Reuse FR-43 composition for validated concepts and module revisions, refer to concepts by exact `namespace@version/local` identities, and reject unknown fields, duplicate keys, malformed versions, booleans as integers, unbounded scales and unsupported shapes. Support nominal integer, finite members, indexed minor-unit amounts with a selected unit, explicit presence with optional unknown support, and bounded ordered sequences; references must resolve to selected compatible roles in the same use without guessed cross-namespace bridges, subclass coercion or automatic equivalence.

Enumerate every eligible current accepted binding for each requested role, require exact context matching and a matching reviewed basis, and honor an optional exact pin without fallback. Report missing, ambiguous, stale, unaccepted, conflicting, cyclic, colliding and unsupported mappings with stable diagnostics naming candidates and premises; a lossy relation remains visible but cannot serve a lossless use, and a partial relation exposes its declared domain and failure. Return stable sorted selection records with source and binding basis, preserved properties, residuals, excluded witnesses, candidate-set digest and separate composition provenance, with no timestamp, machine path or side effect. The read-only CLI prints deterministic JSON and exits 0 for a complete selection, 1 for semantic gaps and 2 for malformed input. Keep FR-48, FM-34, AC-49 and OBL-39 incomplete until the separate Python backend supplies the remaining AC-49 evidence.
