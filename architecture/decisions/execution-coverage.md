# Decisions for runtime execution coverage

## ADR-48 Portable per-test execution evidence with adapter semantics

Traceability links alone cannot distinguish a declared test from an observed branch outcome. Runtime coverage therefore uses a versioned, language-independent JSON receipt carrying source revision and digests, source spans, the measurable universe, tool and environment provenance, run scope, per-test observations and explicit exclusions, unknowns and unmeasured execution. Branch semantics are adapter metadata rather than core logic. Receipts validate offline and become stale when source digests or revision change.

Rejected alternatives: storing only aggregate percentages loses per-test attribution and hides zero-hit versus unmeasured distinctions; storing native coverage.py SQLite or gcov text couples every decision to one toolchain; implicit mapping updates on source edits would credit stale line numbers. Keep language-specific payloads in adapter fields and document extension points for Haskell HPC, C/C++ gcov or LLVM, JavaScript V8 and ABAP SCOV.

## ADR-49 Separate per-test attribution, reconciliation and conservative incremental admission

Attribution keeps test → function, statement and branch-outcome observations plus reverse queries, while setup, teardown and unattributed activity stay separate. Combining observations preserves the test-to-outcome map so opposite branches remain distinguishable. Reconciliation reports declared paths without exercise, incidental helper execution and uncovered subjects, but never promotes an observation into an accepted `implements` or `verifies` edge. Partial, focused or stale runs report unknown rather than global absence. Baseline comparison separates newly uncovered branches, lost coverage, gained coverage, pre-existing gaps and moved code; the default is report-only and reviewed policy controls exclusions, changed-code rules, stale evidence and optional thresholds without a universal 100% rule.

Rejected alternatives: treating helper execution as verification would silently broaden claims; using one global threshold lets aggregate improvement hide a lost branch; automatically rebinding moved lines risks attributing coverage to a different function.

## ADR-50 Derive mutation obligations independently and prioritize tests from evidence

Required fault families come from changed semantic subjects and reviewed policy independently of observed hits. Per-test evidence prioritizes tests for each mutant; stale, partial, focused or unmapped evidence widens execution and confirms apparent survivors with a wider replay. Uncovered runnable mutants remain in the survivor denominator, while ungenerated obligations, unknowns and invalid mutants are distinct. Mutant → `mutates` → subject and test → `detects` → mutant are recorded as observed relations with distinguishing witnesses. Optimized campaigns are compared with full replay on reference fixtures, and non-executable artifact checks stay independent of runtime instrumentation.

Rejected alternatives: selecting tests only from changed-file globs misses branch-specific relevance; dropping uncovered mutants from the denominator inflates the score; making runtime coverage mandatory for requirements-only mutations would prevent non-code checks from running without an adapter.
