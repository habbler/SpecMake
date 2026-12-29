# Runtime execution coverage

These requirements extend traceability from declared links to observed per-test execution. The evidence contract is language independent; adapters supply target-specific collection and branch semantics.

## FR-58 Portable execution evidence

Define a versioned exchange format for target, stable subject, source revision and digest, source spans, executable statements, functions, branch outcomes, test IDs, run scope, tool and version, configuration and relevant environment. Include the measurable universe so zero hits are distinguishable from unavailable, excluded or incomplete data. Document branch semantics per adapter. Validate receipts offline and invalidate stale mappings. Keep language-specific fields outside core decision logic.

## FR-59 Python adapter

Use coverage.py as a development dependency with unittest. Measure statement execution, function entry and branch destinations. Merely importing a function definition must not count as calling it. Cover subprocesses where supported and disclose unmeasured execution. Demonstrate use on SpecMake and a consumer fixture. Preserve ordinary reporting without importing or executing the collector. Document adapter extension points for Haskell HPC, C/C++ gcov or LLVM, JavaScript V8 and ABAP SCOV without requiring those implementations here.

## FR-60 Per-test attribution

Map test IDs to functions, statements and branch outcomes and support reverse queries. Distinguish shared setup, teardown and unattributed activity. Verify that two tests taking opposite branches remain distinguishable, including when observations are combined. Keep focused runs separate from full-suite evidence.

## FR-61 Reconciliation and ontology

Compare declared `implements` and `verifies` links with versioned observations such as test → `executes` → function and test → `exercises` → branch outcome. Reuse existing relations where compatible. Identify declared paths with no observed exercise, undeclared execution and uncovered subjects. Show witnesses and uncertainty. Incidental execution of a helper must never automatically create an accepted verification link. A partial run cannot establish global absence.

## FR-62 Incremental checks and admission

Compare a pinned baseline with the candidate. Report newly uncovered branches, lost coverage and pre-existing gaps separately, including when the overall percentage improves. Handle moved code conservatively. Start with reporting, then allow reviewed project rules for changed code, exclusions and missing or stale evidence. Avoid a universal 100% threshold. Use the same evidence predicate locally and in CI.

## FR-63 Mutation integration with #32 and #34

Derive required fault families from changed semantic subjects and reviewed policy independently of observed hits. Use per-test evidence to prioritize relevant tests for each mutant. Widen execution when mappings are stale, incomplete or inconclusive and confirm apparent survivors before classification. Keep uncovered runnable mutants in the survivor accounting per #32. Distinguish ungenerated obligations, unknowns and invalid mutants. Record mutant → `mutates` → subject and test → `detects` → mutant with a distinguishing witness. Compare optimized selection with full replay on reference fixtures. Retain independent checks for requirements, ontology, traceability and other non-executable artifacts.

## FR-64 Integrated reporting

Extend CLI, machine-readable evidence and public reports with separate views of declared links, observed execution, mutation obligations and detection. Show raw counts, denominators, exclusions, unknowns, provenance, trends and drill-down by requirement, target, function, branch, test and fault family. Preserve AC-27 and public disclosure limits. Update agent guidance and examples.
