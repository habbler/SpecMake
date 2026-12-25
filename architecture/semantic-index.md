# Subsystems and ownership

M0 proposal for review. The examples describe expected behavior.

## ARCH-06 Separate storage from authority

Proposed. The project loader reads versioned files, bindings, vocabulary, accepted edge assertions and reviews into a candidate snapshot. A resolver supplies region identities. A validator checks identities, inheritance and signatures before publication. Git retains accepted decisions. SQLite holds a replaceable projection keyed by worktree, revision, target, provider and ontology versions. A failed scan keeps the previous generation distinguishable from the requested one. Readers must see one coherent generation or an explicit failure.

## ARCH-07 Provider boundary

Proposed. A provider receives declared files, encoding, grammar version, target and configuration. It returns observations with source spans, candidate relationships, diagnostics and a coverage boundary. It has no authority to write accepted links. The Python provider identifies definitions and calls without importing code. A second provider may consume a proof checker's exported declarations. Missing tools, dynamic calls and partial parses return reasons. A failed provider cannot turn stale output into a fresh empty set.

## ARCH-08 Query and plan boundary

Proposed. One snapshot interface supplies entity lookup, forward and reverse edges, observation comparison and completeness. The planner consumes those results and emits ordered reasons and proposed work. Compare every incremental plan with an independent clean reconstruction in fixtures. Rebuild on cache mismatch. Expose both plans and block unsafe omissions if a mismatch persists. The explorer reads the same snapshot with publication filters applied before serialization.

## ARCH-09 Evidence and publication

Proposed. An explicit runner stages outputs and invokes authorized checks. A separate assessor applies policy to each claim. Publication rechecks input and destination fingerprints and refuses conflicts. Keep a recoverable accepted version on failure. For a handbook, observe text and navigation. For an executable predicate, observe domain semantics and interface. Only the observations required by both may be shared. No adapter may rewrite the independent oracle in order to pass.

## ARCH-10 Migration without loss

Proposed. Start with a read-only import of metadata/dependencies/trace.json and workflow prerequisites. For each existing consumer and prerequisite retain a generic whole-subject read and source locator. Compare forward and reverse reachability, including cycles, against the old CLI. Add precise relations as proposals. Retire a generic read only after reviewed replacement and a clean comparison. Keep one authority per fact. During rollback retain typed metadata in Git and fall back to conservative generic edges. Refuse a downgrade that would silently discard a constraint.
