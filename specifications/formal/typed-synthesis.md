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
