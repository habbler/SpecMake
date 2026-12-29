# Runtime execution coverage

FR-58 through FR-64 add portable per-test execution evidence, Python collection, reconciliation with traceability, incremental comparison and mutation prioritisation. Runtime coverage is separate from declared links and from mutation results. A passing suite or a complete declared link does not establish branch exercise or fault detection.

## Collect a receipt

The Python adapter uses `unittest` with a deterministic stdlib tracer by default and supports an optional `coverage.py` backend. Install the development dependency with:

```sh
python3 -m pip install -r requirements-coverage.txt
```

Ordinary indexing, planning, building, checking and reporting never import or execute the collector. Collection is an explicit trusted command. Add a `[coverage]` section to `specmake.toml` or pass source patterns on the command line:

```toml
[coverage]
source = ["src/**/*.py"]
tests = "tests"
pattern = "test*.py"
```

```sh
specmake execution collect --source 'src/**/*.py' --output metadata/provenance/execution.json
specmake execution validate metadata/provenance/execution.json
```

`collect` runs the trusted test suite with a tracer and writes a versioned receipt containing target, stable subject, source revision and digests, source spans, the measurable universe, functions, statements, branch outcomes, test IDs, run scope, tool/version, configuration and environment. Use `--test TEST_ID` for a focused run; focused receipts stay focused and cannot establish global absence. Use `--backend trace` to force the stdlib fallback or `--backend coverage` to use coverage.py for per-test line and arc collection. Subprocess and dynamically loaded execution outside the traced interpreter is disclosed in `run.unmeasured` unless a supported backend measures it.

The adapter's branch semantics are declared in `tool.branch_semantics`: `if` and conditional-expression branches have `true`/`false` outcomes, and loops have `enter`/`exit` outcomes. Every observed destination is retained for a test, including both destinations when one test calls a function with boundary values; observed transitions and exits are used rather than stopping at the first hit. A condition that raises before reaching a destination, and a same-line conditional whose destinations cannot be distinguished by line events, are reported under `unknown_branches` rather than guessed. Importing a function definition records the definition statement in the importing phase, never a function call entry. The measurable universe distinguishes complete, partial and unavailable data, and lists exclusions and unavailable files explicitly so zero hits are distinguishable from unmeasured code.

Suite scope is proved against configured complete discovery (`tests` and `pattern` in `[coverage]` or the default test directory). Selecting tests with `--test`, a narrower `--pattern`, or a restricted `--tests-dir` produces a focused receipt and records configured/used discovery, selected, omitted and complete status. Focused or discovery-incomplete runs leave global absence unknown.

Receipts distinguish `selected`, `started` and `completed` test IDs, explicit per-test outcomes and runner totals. A missing outcome is never defaulted to passed. Fixture errors (`setUpClass`/`setUpModule` failures) remain visible in `run.fixture_errors`; selected tests that never started are `not-started`, and an incomplete run cannot claim complete coverage or confirm survival. Subtest failures retain the parent test ID and failing subtest witness, and a later successful subtest cannot erase the failure.

### Consumer fixture

`examples/coverage` contains an inclusive age boundary and two tests. From the example directory:

```sh
python3 ../../implementations/python/specmake.py --project . execution collect \
  --source 'src/**/*.py' --tests-dir tests --output metadata/provenance/execution.json
```

The first test takes only the true branch. Add a test for age 17 to exercise the false branch. Adding an assertion for age 18 does not change branch coverage, but it changes whether the inclusive-boundary mutant is detected. This is why branch coverage and mutation detection are reported separately.

## Per-test attribution and reverse queries

```sh
specmake execution attribute metadata/provenance/execution.json
specmake execution attribute metadata/provenance/execution.json test_age.AgeTests.test_adult
specmake execution attribute metadata/provenance/execution.json src.age.adult --reverse
specmake execution attribute metadata/provenance/execution.json --branch 'py:src/age.py:2:5:branch'
```

Each test maps to functions, statements and branch outcomes, and each subject maps back to tests. Setup, teardown and activity outside an active test are recorded separately under `observations.shared` and `observations.unattributed`. Combining compatible receipts preserves per-test outcomes; two tests taking opposite branches remain distinguishable.

## Reconcile declared links and observations

```sh
specmake execution reconcile metadata/provenance/execution.json
```

Reconciliation compares accepted `implements` and `verifies` links with observations named `executes` (test → function) and `exercises` (test → branch outcome). It reports:

- declared paths with no observed exercise, with subject, span and tests;
- undeclared execution of functions or helpers, marked incidental and never promoted to an accepted verification link;
- uncovered functions, statements and branch outcomes when the receipt is current, complete and full-suite;
- unknown subjects when the receipt is partial, focused or stale.

A partial run cannot establish global absence. A stale receipt is rejected for selection and can only report uncertainty.

## Incremental comparison and admission

```sh
specmake execution compare baseline.json candidate.json --baseline-root SNAPSHOT_A --candidate-root SNAPSHOT_B --policy coverage-policy.json
specmake execution report metadata/provenance/execution.json --baseline baseline.json --text
```

Each receipt is validated against its own pinned snapshot root when `--baseline-root` and `--candidate-root` are supplied; a valid baseline at commit A stays current when compared from commit B. Comparison reports newly uncovered branches, newly added uncovered branches, lost coverage, gained coverage, pre-existing gaps and conservatively moved code separately. A higher aggregate percentage does not hide a lost branch. Moved functions are reported conservatively rather than credited as lost or retained coverage.

The default is report-only. A reviewed policy version 1 can declare `mode: "admit"`, exclusions, changed-code rules, missing or stale evidence handling and optional thresholds. There is no universal 100% threshold. The same deterministic predicate is used locally and in CI:

```json
{
  "version": 1,
  "mode": "admit",
  "changed_only": true,
  "exclusions": {"generated/*": "Generated code is excluded from runtime coverage"},
  "rules": [
    {"id": "historical", "finding": "pre_existing_gaps", "allow": true,
     "reason": "Historical gaps are tracked separately from changed code."}
  ],
  "thresholds": {"branches": 0.8}
}
```

## Mutation integration

```sh
specmake execution mutation-plan metadata/provenance/execution.json mutation-policy.json \
  --changed-subject src.age.adult
specmake execution report metadata/provenance/execution.json \
  --mutation-policy mutation-policy.json --changed-subject src.age.adult \
  --mutants mutants.json --mutation-observations observations.json --full-replay
```

Required fault families are derived from changed semantic subjects and reviewed policy independently of observed hits, and obligation matching requires both subject and family when both are declared. Per-test evidence prioritises tests that exercised a mutant's subject, using current complete discovery so omitted or newly appeared tests are included when widening. Stale, partial, focused, unmapped or discovery-unavailable evidence widens execution or leaves confirmation pending; an apparent survivor is confirmed only by a completed full replay whose inventory matches the trusted discovery and whose control and mutant records complete every selected test with consistent saved per-test results and matching source/test digests. A bare `--full-replay` flag, pending/incomplete/empty replay, missing `run_complete`, removed test, or inconsistent result cannot establish confirmation. Final replay records supersede the initial run while preserving the original focused records separately. A direct optimized kill proves that its selected tests belong to the independently established complete discovery inventory, that both control and mutant executions completed that selection, and that the witness passed on the clean control and failed on the mutant; unrelated tests are not forced into every kill. A widened immediate run is bound to its complete discovery inventory and fresh clean control; it must preserve the old receipt separately, preserve unchanged old test digests, and may add newly discovered tests, while editing an old assertion invalidates the evidence. Confirmation (full survivor replay) must include every test from the complete receipt discovery and may add explicitly discovered tests; removing a test consistently from replay lists or records, or missing independent discovery authority, cannot confirm survival. Invalid mutations stay invalid and inconclusive/failed controls stay unknown in both optimized and full modes; pending is reserved for genuine outstanding replay obligations. A kill is credited only when the concrete mutant descriptor, source/test digests and substitution bind to the receipt, the control is clean, execution record source/test digests agree at import and execution, and the witness test completed and passed on control and actually failed with a matching failure record on the mutant, including kills discovered during confirmation. Unverified kills create no `detects` edge. Uncovered runnable obligations remain visible and pending rather than inventing a completed run. Relations are derived from the same classification decision: ungenerated obligations have no `mutates` edge, generated mutants missing a run remain distinguishable from obligations with no mutant, and only confirmed kills emit `detects`. The module exposes `run_mutant`, `run_mutation_campaign`, `prioritize_tests`, `classify_mutation`, `mutation_report` and `mutation_relations`; `run_mutant` applies the exact substitution in an isolated copy and derives outcomes and witnesses from actual control and mutant test results without accepting an expected outcome. Mutation evidence supplied to the CLI is checked against the current receipt: stale test digests, absent witness IDs and mismatched source digests are marked unverified. Observed relations are mutant → `mutates` → subject and test → `detects` → mutant with a distinguishing witness. Non-executable requirement, ontology, traceability and artifact checks remain independent of runtime adapters.

`execution mutation-plan` and `execution report` are read-only inspection commands. They use recorded test inventory and attribution and never import project code; when freshness is unknown they report that fresh discovery is required in explicit trusted execution. Actual widening in `run_mutation_campaign` still performs trusted discovery and executes newly added tests.

## Public reporting and disclosure limits

`specmake execution report --public` emits an explicit allowlisted public projection with the same counts, denominators, drill-down, trends and uncertainty categories as the local report, while redacting failure messages, raw diagnostics, code excerpts, substitution text, discovery directories/errors, witness extensions, raw subtest parameter descriptions (retaining only a safe ordinal) and source configuration paths. Unknown fields are not passed through. `--public --text` and `--public --html` render the same redacted view. Public views preserve AC-27 limits and never publish private diagnostic text; useful diagnostics remain available in the private report.

## Adapter extension points

Adapters translate native measurements into the normalized receipt fields and declare their own branch semantics in `tool.branch_semantics`. Language-specific data belongs under adapter/tool metadata, never in core reconciliation or admission decisions.

| Adapter | Native source | Mapping notes |
|---|---|---|
| Python | coverage.py or stdlib tracer | Statements are start lines; functions are module-qualified declarations; `if`/conditional expressions and loops expose destination outcomes; imports are not calls. |
| Haskell | HPC `.tix` | Map module declarations and top-level bindings to stable subjects; use HPC branch/alternation counters as outcomes and record source spans from `.hs`/`.lhs`; disclose unticked modules. |
| C/C++ | gcov or LLVM coverage JSON | Map source lines and functions to stable subjects; record gcov branch counts or LLVM branch regions as outcomes; keep compiler flags and optimization level in tool configuration. |
| JavaScript | V8 coverage (`NODE_V8_COVERAGE` / inspector) | Normalize function ranges, block/statement ranges and branch ranges; record script URL/path and source map provenance; disclose ignored/unmapped functions. |
| ABAP | ABAP SCOV | Map package/class/method and statement/coverage nodes to stable subjects; record execution counts and branch/condition outcomes from SCOV exports; disclose unmeasured RFC or external execution. |

An adapter must validate source digests and spans, preserve per-test or shared attribution where the native tool provides it, disclose unmeasured execution and never turn unmeasured data into zero hits.
