# Execution evidence contracts

## FM-48 Portable execution receipt

A receipt v1 binds target T, stable subject S, source revision R, source digest D, tool and adapter provenance, configuration, environment E, run scope Q, measurable universe U and per-test observations O. Every source span identifies a path and bounded interval with a digest; every observation references a subject in U. Universe status is complete, partial or unavailable; excluded and unavailable members remain explicit so zero hits never conflate with unmeasured data. Validation is offline and deterministic. A receipt is stale when a recorded source file digest or pinned source revision differs from the current snapshot. Core decisions consume only normalized fields; adapter-specific data stays in an adapter namespace.

## FM-49 Python collection semantics

For Python unittest, a test observation records statement lines executed, function entries reached and branch outcomes whose destinations were reached. Importing a function definition records the definition statement in the importing phase, never a function entry or body hit. An `if` or conditional expression has true and false outcomes; loops have enter and exit outcomes. A branch outcome is observed only from an executed condition to its destination, and adapter branch semantics are declared in tool provenance. Subprocess or dynamically loaded execution outside the traced interpreter is disclosed as unmeasured unless a supported backend measures it. Ordinary indexing, reporting and validation never import or execute the collector.

## FM-50 Per-test attribution and combination

Attribution maps each test ID to its function, statement and branch-outcome subjects and reverses the map from each subject to tests. Activity during setup, teardown or outside an active test is recorded separately as shared or unattributed rather than attributed to a test body. Combining observations preserves the individual test-to-outcome mapping; two tests reaching opposite outcomes remain distinguishable. Focused runs retain focused scope and never silently merge into a full-suite receipt; compatible combination requires an explicit operation and preserves each run's scope provenance.

## FM-51 Reconciliation with declared links

Reconciliation compares accepted `implements` and `verifies` links with observed `executes` and `exercises` relations. For each declared implementation path it reports exercised, shared-only, unexercised or unknown with witnesses and tests. For each declared verification it distinguishes exercised, incidental, no-execution or unknown. Undeclared observed execution is reported as an observation and never creates an accepted verification or implementation link. Uncovered functions, statements and branch outcomes are established only when the receipt is current, complete, full-suite and the universe is complete; otherwise absence is unknown. Partial runs and stale mappings cannot establish global absence.

## FM-52 Incremental comparison and admission

Compare pinned baseline and candidate receipts using their universes and observations. Report lost coverage, newly uncovered branches, newly added uncovered branches, gained coverage, pre-existing gaps and conservative moved-code differences separately. Coverage ratios never erase a lost branch when the aggregate improves. The default mode is reporting. Reviewed project policy version 1 may declare exclusions, rules for changed code or missing and stale evidence, and optional thresholds; no universal 100% threshold exists. The same deterministic admission predicate evaluates findings and waivers locally and in CI.

## FM-53 Mutation selection and detection

Required fault families are derived from changed semantic subjects and reviewed project policy independently of observed hits. For each mutant, per-test evidence selects tests that exercised the mutant's subject; stale, partial, focused or unmapped evidence widens execution, and an apparent survivor is confirmed by a wider replay before classification. Uncovered runnable mutants remain in the survivor denominator. Classifications distinguish killed, survived, uncovered, equivalent with reviewed rationale, invalid, unknown and ungenerated obligations. Observed relations record mutant → `mutates` → subject and a distinguishing test → `detects` → mutant with its witness. Optimized selection must agree with full replay on reference fixtures; non-executable requirement, ontology, traceability and artifact checks remain independent.

## FM-54 Integrated execution reporting

Reports keep declared links, observed execution and mutation obligations and detection in separate views. Counts include raw numerators, denominators, exclusions, unknowns and provenance. Drill-down is available by requirement, target, function, branch, test and fault family; baseline comparison supplies trends. Public views preserve AC-27 disclosure limits and never publish code excerpts, private diagnostics or unreviewed sensitive context.
