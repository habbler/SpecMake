# Runtime execution coverage acceptance

## AC-59 Validate portable receipts

Build a receipt with a complete measurable universe, source spans, tool and environment provenance, explicit exclusions and zero-hit subjects. Validate it offline. Remove or corrupt a required field, reference an unknown subject, make the universe unavailable or partial, and change a source file or revision: reject invalid data and report stale mappings. Keep adapter-specific fields out of core decisions and show branch semantics in provenance.

## AC-60 Measure Python execution per test

In a consumer fixture with an inclusive age boundary, run a test that calls age 19 and one that imports a function without calling it. Record statement execution, function entry and branch destinations; the import-only test must not count as a function call. Add a test taking age 17 and verify true and false outcomes. Disclose subprocess execution when unmeasured. Run the adapter on SpecMake itself and confirm ordinary planning or reporting neither imports nor executes the collector. Verify documented extension points for HPC, gcov or LLVM, V8 and SCOV without requiring those implementations.

## AC-61 Attribute and reverse-query observations

Run two tests that take opposite branches of one condition. Query test → subjects and subject → tests, keeping both branch outcomes distinct. Combine compatible observations without merging the two tests' outcomes. Record shared setup, teardown and unattributed import activity separately. Keep a focused run separate from full-suite evidence and reject duplicate or incompatible combination.

## AC-62 Reconcile links and uncertainty

Compare a declared `implements` path and `verifies` link with a receipt where a test exercises one branch and a helper is executed incidentally. Report the missing branch outcome with its witness, undeclared helper execution without creating an accepted link, and unexercised declarations. Repeat with a focused or partial receipt and report unknown rather than global absence. Verify a stale receipt cannot establish coverage.

## AC-63 Compare baseline and candidate conservatively

Start from a baseline with an uncovered branch. Add covered code and lose a previously covered branch so the overall percentage improves; report the newly uncovered branch, lost coverage and pre-existing gap separately. Move a function between files and mark it conservatively rather than as a regression. Evaluate report-only defaults and a reviewed policy with exclusions, changed-code rules and stale-evidence handling. Confirm the same predicate blocks in local and CI-style checks and that no universal 100% threshold is imposed.

## AC-64 Prioritize mutation tests and confirm survivors

Derive required fault families from changed subjects and reviewed policy without consulting observed hits. Use per-test evidence to prioritize the test reaching an inclusive boundary for a mutant. With age 19 only, show full branch coverage missing and the boundary mutant surviving; add age 17 and still show a survivor; add age 18 and attribute the kill to that test and boundary observation. Remove the boundary assertion while still executing the branch: coverage stays unchanged and detection regresses. Change source without refreshing evidence: reject attribution for selection and widen. Show full and optimized campaigns agree, uncovered runnable mutants remain survivors, ungenerated obligations and invalid or unknown mutants stay distinct, and requirements-only mutation still checks without a runtime adapter.

## AC-65 Report declared, observed and mutation views

Compare CLI, machine-readable and public report views. Show separate declared, observed and mutation sections with raw counts, denominators, exclusions, unknowns, provenance, baseline trends and drill-down by requirement, target, function, branch, test and fault family. Confirm AC-27 public disclosure limits are preserved: no code excerpts, private diagnostics or unreviewed context.
