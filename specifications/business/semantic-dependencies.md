# Why index engineering relationships?

M0 proposal for review. The examples describe expected behavior.

## BR-05 Explain the effect of a change

Proposed. A maintainer deciding whether to merge a change needs to know which claims could be wrong, what evidence remains useful and what to do next. For a ledger tolerance edit, distinguish the balance oracle from the rule that amounts must be positive. If the boundary is unknown, show the uncertainty and the broader checks required. Minimizing work comes after avoiding missed effects.

## BR-06 Keep existing artifacts independently usable

Proposed. A team adopting SpecMake should be able to trace a line of existing code to intent without editing that file or committing a second copy of its contents. A project may use its own specification language, compiler and documentation tools. Existing inline IDs remain valid. A disconnected clone should still explain accepted decisions even when an optional provider is unavailable.

## UC-01 What changes with a rule?

Proposed. A product owner edits an exact-balance rule in a reviewed checkout. The index should list the predicate, examples, implementation, checks and handbook paths that need attention. At the boundary, an unresolved link expands the review set. Excludes committing repairs. Exercise AC-21.

## UC-02 Why does this line exist?

Proposed. A maintainer selects the equality expression at a revision. The index should trace the comparison through the predicate to the balance rule with source spans. At the boundary, if only a caller is known, label intent unknown. Excludes inferring motives from call frequency. Exercise AC-16.

## UC-03 Which requirements lack an implementation?

Proposed. A reviewer selects accepted contracts for one target. The index should list required properties lacking a current implementation link. At the boundary, separate an unavailable adapter from a confirmed gap. Excludes counting a documentation link as code. Exercise AC-16.

## UC-04 Which behavior lacks a specification?

Proposed. An adopter inventories public functions in a legacy module. The index should list functions without a reviewed path to intent. At the boundary, mark excluded modules outside scope. Excludes deleting unlinked code. Exercise AC-19.

## UC-05 What does a test establish?

Proposed. A reviewer asks which checks cover equality. The index should return the specific assertion, observed inputs, oracle origin and current result. At the boundary, flag expectations derived only from the implementation. Excludes equating a link with proof. Exercise AC-21.

## UC-06 Did a move preserve identity?

Proposed. An editor moves a function and renames its module. The index should compare content, context and location separately. At the boundary, surface equally plausible copies for resolution. Excludes binding to the nearest line. Exercise AC-15.

## UC-07 Can we adopt this tree unchanged?

Proposed. A team imports a legacy repository with conflicting documentation. The index should attach external IDs and observations with a source diff of zero. At the boundary, leave disputed behavior open. Excludes editing legacy files to insert IDs. Exercise AC-19.

## UC-08 Does this refactoring preserve the contract?

Proposed. A developer replaces the sum implementation. The index should report the supported verdict for each observed property and target. At the boundary, keep equivalence unknown if only sample tests pass. Excludes proving arbitrary program equivalence. Exercise AC-21.

## UC-09 Can we reuse this result?

Proposed. A release reviewer selects a prior pass after a checker upgrade. The index should show the mismatched observation or the matching premises. At the boundary, mark an unsupported receipt unknown. Excludes refreshing approval by rerunning tests. Exercise AC-21.

## UC-10 Can we recover without the cache?

Proposed. An operator deletes SQLite after checking out a tag. The index should rebuild accepted facts, pending questions and explanations. At the boundary, show unavailable provider facts as unknown. Excludes redownloading untracked evidence. Exercise AC-18.

## UC-11 Which statements disagree?

Proposed. A reviewer compares the legacy README with observed acceptance of empty sides. The index should show both sources and a distinguishing input. At the boundary, defer the policy choice to the owner. Excludes resolving intent by majority vote. Exercise AC-16.

## UC-12 Where can propagation stop?

Proposed. A builder sees a new implementation with unchanged signature. The index should reuse signature-only consumers and reconsider behavior consumers. At the boundary, expand conservatively on missing reads. Excludes claiming global optimality. Exercise AC-17.

## UC-13 Can a project extend the vocabulary?

Proposed. A domain owner adds a currency policy and uses the existing constrains relation. The index should validate version, kind inheritance and legal endpoints. At the boundary, reject redefinition of an existing kind. Excludes requiring a new built-in language. Exercise AC-13.

## UC-14 Why was this edge suggested?

Proposed. A reviewer opens an inferred Python call. The index should display provider, version, source range and resolution basis. At the boundary, list alternatives for dynamic dispatch. Excludes promotion from a confidence score. Exercise AC-19.

## UC-15 What differs between revisions?

Proposed. A maintainer compares two Git trees after a merge. The index should distinguish moved, modified, added, retired and conflicting identities. At the boundary, report incomplete history rather than guessing ancestry. Excludes modifying either tree. Exercise AC-18.
