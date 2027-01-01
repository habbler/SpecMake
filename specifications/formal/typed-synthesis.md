# Proposed contracts for typed synthesis

## FM-34 Representation and identity

For source identity s, version v and context c, select a declared representation T and relation R(x,t) between domain values x and representations t. Each required use must select one compatible meaning or report a gap or conflict. For a lossless encoding, decoding an encoded admissible x must yield x up to the declared domain equality. Partial conversions must expose their domain and failure result. A lossy conversion needs an explicit policy and cannot serve as evidence of lossless equivalence. Equal carriers do not establish equal identities. Trace every selection to its premises, including the absence of competing mappings.

## FM-35 Rule application

A rule has a stable identity, typed variables, premises, side conditions and a conclusion of the form “under environment G, expression e has type T and effects E”. An application uses one consistent substitution throughout. Every premise must have admissible evidence or remain an explicit goal. The union of the effects of evaluated subterms and the operation must fit the permitted bound. Incompatible applicable conclusions require an explicit resolution. Reject unbound conclusion variables and unsupported recursion. Missing evidence, cyclic justification and budget exhaustion cannot establish a premise.

## FM-36 Program structure and observation

A program consists of a versioned signature, uniquely scoped declarations, an entry expression and source links. For a supported closed term and a fixed input and environment, specify the allowed observations as a value or failure, final visible state and ordered effect trace. Evaluate required arguments in declared order and only the selected branch. A failed prerequisite prevents subsequent dependent effects. Encoding then decoding preserves binding identity, source links, types and allowed observations up to declared renaming. A hole carries its local environment, goal and effect bound and has no executable semantics.

## FM-37 Independent judgment

The checker accepts a closed term as well typed only if it can reconstruct a finite valid derivation under the exact signature, rule set and effect bound. Every reachable branch must establish the declared result or an allowed failure. Check all alternatives unless unreachability is independently established. Only authorized introduction rules may construct a protected type. Report invalid derivations with a witness and incomplete decisions with unmet goals. Structural success returns residual obligations separately. Changing a relied-on declaration invalidates the judgment until rechecked. Candidate execution is forbidden during checking.

## FM-38 Discharging obligations

For a call with path condition P and invariant I, require P and I to imply its precondition. Under those assumptions, each permitted outcome must establish its own postcondition and preserve the required invariant or specified failure state. Record non-vacuity and termination assumptions separately. A verified guard may discharge a runtime condition only on its success path while the checked state remains valid. Evidence binds the predicate, assumptions, program, context and method. A bounded result applies only to its bounds. A concrete admissible counterexample refutes the claim within scope. Inconsistent or unverified assumptions, timeout and missing evidence leave the relevant guarantee unresolved.

## FM-39 Search contract

A search request fixes environment, goal type, behavioural contract, permitted effects, available operations, grammar and resource bounds. A complete candidate must fill every hole, pass independent typing and disclose all outstanding obligations. Classify it as satisfying the requested contract only when its required evidence is present. Rank only within the admissible set using declared criteria. Record the explored scope. Report absence only relative to a demonstrably exhausted finite space. Otherwise report an incomplete search. Constructing a term cannot execute it.

## FM-40 Witness preservation

Let W be the applicable witnesses at the start of an attempt. A mismatch adds a reproducible witness to W. Reduction is valid only if replay reproduces the same violated property. A successor cannot qualify until it meets the independent expectations for every witness in W and the original acceptance standard. Bind witness retirement to a separately reviewed change of scope. An inconsistent oracle blocks selection. Bound attempts and resource use. Record all terminal outcomes, including inconclusive ones, without modifying the trusted reference.

## FM-41 Observable refinement

For each admissible input and corresponding initial state, every normalized observable target outcome must belong to the allowed source outcomes under the declared environment. The target must also satisfy the specified progress and termination conditions. Normalization may hide only explicitly unobservable details. It must preserve failures, required guards, externally visible state and effect multiplicity and order. Record representation assumptions and target-specific obligations. Distinguish a general argument from comparison over a finite fixture set. Unsupported translations produce a diagnostic and no publishable result.

## FM-42 Safe incremental regeneration

Compute the affected closure from old and new dependencies, including negative reads, version changes and ownership. If completeness is uncertain, revalidate a conservative superset. On a fixed snapshot the incremental decisions must agree with fresh evaluation of the same existing implementations under the same contracts. Invalidate stale evidence independently of code edits. Preserve valid source bytes outside explicitly authorized changes. Application requires matching input and output identities, independent checks and current authorization. A stale plan cannot write. After successful application, planning again on unchanged inputs yields an empty patch.

## FM-73 Scoped mapping selection, reviewed basis and deterministic gaps

Let `C` be a mapping catalog, `D` a valid FR-43 composition document and `U` a named use with profile `p`, context `c` and roles `R`. Structural validation covers the entire catalog before selection: exact allowed fields, schema integer 1 (not boolean), unique JSON keys, valid binding keys `<id>@<version>`, profiles, source and shape references, closed tagged shape grammar, integer bounds and scales in 0..9, nonempty unique finite members, shape-specific preservation claims, relation fields and residual strings. Invalid structure yields malformed input with exit 2 and no Selection.

Semantic selection considers only roles of `U` and definitions referenced by them. For each role, candidates are catalog bindings with matching source and profile. A candidate is eligible when standing is accepted, its reviewed basis equals the expected basis over canonical row semantic fields excluding standing and basis, exact source and referenced concept definitions, versioned import pins and relevant registry kind premises, and every required `when` key is present in `c` with equal value; missing context is unknown, mismatched context is excluded. Enumerate all eligible candidates, never choose latest, newest or first. Without a pin, exactly one eligible candidate selects; zero yields missing, stale, unaccepted, context, version or reference gap as applicable; two or more yield `ambiguous_mapping` naming every candidate identity and premise. With a pin, only that exact eligible binding may select; an absent or incompatible pin yields a gap and never falls back. Shape references must resolve to one selected compatible role; role/reference cycles, cross-namespace references without an explicit reviewed bridge, and duplicate output symbols across distinct meanings yield gaps. Lossy relations are ineligible for lossless use; only a fixed supported partial predicate such as `unitEquals` with a declared finite member and `WrongCurrency` failure is accepted and retains its domain and failure.

A complete Selection orders roles by role name and reports binding identity, source identity, symbol, shape, relation, sorted preserved properties, sorted residuals, origin, source basis and binding basis, plus reverse symbol lookup, sorted unique obligations, excluded witnesses, candidate-set digest including absence and separate composition revision and catalog provenance. Diagnostics are sorted by use, role, source, mapping and code with candidate identities and premises in stable order. Gaps return no selected roles, symbols or obligations. Output contains no timestamps or machine paths; selection writes no files and its declared declaration content excludes unrelated labels and unused bindings.
