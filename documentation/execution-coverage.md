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

Required fault families are derived from changed semantic subjects and reviewed policy independently of observed hits, and obligation matching requires both subject and family when both are declared. Per-test evidence prioritises tests that exercised a mutant's subject, using current complete discovery so omitted or newly appeared tests are included when widening. Stale, partial, focused, unmapped or discovery-unavailable evidence widens execution or leaves confirmation pending; an apparent survivor is confirmed by a full replay before classification. Uncovered runnable mutants remain in the survivor denominator, while ungenerated obligations, unknowns and invalid mutants stay separate. The module exposes `run_mutant`, `run_mutation_campaign`, `prioritize_tests`, `classify_mutation`, `mutation_report` and `mutation_relations`; `run_mutant` applies the exact substitution in an isolated copy and derives outcomes and witnesses from actual control and mutant test results without accepting an expected outcome. Observed relations are mutant → `mutates` → subject and test → `detects` → mutant with a distinguishing witness. Non-executable requirement, ontology, traceability and artifact checks remain independent of runtime adapters.

## Public reporting and disclosure limits

`specmake execution report --public` emits a JSON view with the same counts, denominators, drill-down, trends and uncertainty categories as the local report, while redacting failure messages, raw diagnostics, code excerpts, substitution text and source configuration paths. `--public --text` and `--public --html` render the same redacted view. Public views preserve AC-27 limits and never publish private diagnostic text.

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
