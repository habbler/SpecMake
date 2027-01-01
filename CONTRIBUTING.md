# Developing SpecMake

Start with a change to intent or a failing example. Preserve IDs when moving clauses. Add prerequisites in metadata/dependencies/trace.json. Update the abstract cases, implementation and executable tests together where applicable. Run plan, inspect proposed destinations, build, check and run the test suite as described in the README. Review source and generated diffs together. Commit changed receipts alongside outputs. Exclude .build, credentials and model conversations.

For a new report target copy targets/catalog.json to a new name and choose a unique output. Change its format and destination together. To retire it, remove the definition, build and review any remaining output before deleting it. A new implementation language needs an adapter and shared acceptance cases. Merely declaring a report does not supply an implementation.

FR-35 through FR-37 require independent [ownership evidence and relevance review](documentation/relevance.md#review-possible-omissions). Include new modules and tests in the owners map before recording the suite.

## Check staged engine changes

FR-34 and FM-18 check complete framework relevancy on every staged tree, including metadata-only edits. Follow [the framework example](documentation/relevance.md#work-on-specmake-itself) to classify clauses and regenerate the published views. FR-28 separately checks Python changes.

In a trusted checkout inspect `git config --get core.hooksPath` and any existing local pre-commit hook. If there is no competing hook, enable the versioned hook once per clone. For an existing hook manager use [explicit integration and registration](USING.md#existing-hook-managers). The framework dispatches `specmake hooks run` to the versioned FR-28 gate.

```sh
git config --local core.hooksPath .githooks
python3 implementations/python/specmake.py hooks status
git diff --cached --stat
sh .githooks/pre-commit
```

Alternatively, run `python3 implementations/python/specmake.py hooks install` for an unused default slot. Check the digest in specmake.toml when reviewing a change to the versioned hook. Active Git checkouts must pass hook detection. Temporary staged copies have no Git directory.

Python claim validators default to `runtime = "compatible"` (`python >= 3.10`) and record the active interpreter build in `recorded_runtime` provenance, so contributors on any supported Python 3.10+ interpreter or platform can run `check`, hooks, and verification without downloading a pinned Linux x86-64 tarball. Validators that require tighter build parity can configure `runtime = "minor"` or `runtime = "exact"` (which report an explicit runtime mismatch when the active interpreter differs), while CI exercises the supported Python minor-version matrix in [.github/workflows/traceability.yml](.github/workflows/traceability.yml).

FR-57 provides optional mutation campaigns for the framework and consumer projects. To investigate tests against reviewed faults, stage the reviewed inputs, optionally supply validated runtime evidence with `--execution-receipt PATH`, and run `python3 implementations/python/specmake.py mutation run --base BASE`. Inspect the resulting `metadata/provenance/mutation.json` before deciding whether to retain it. Use `--full` for all cases and `--full-tests` for a complete test-discovery reference replay. Policy transitions require an independent pinned approval record supplied outside the candidate tree via `SPECMAKE_MUTATION_APPROVALS`; candidate execution does not receive that environment variable. Mutation campaigns and receipt validation are explicit operations, independent of Git hooks and CI. See [the campaign policy](documentation/mutation-testing.md).

The check runs before a local commit. It uses the staged engine and evidence, so stage the complete reviewed change including generated files. It does not rerun or approve the suite. Follow the evidence refresh sequence below first. Only use the hook on code you trust. Git clones do not enable hooks automatically. CI compares the merge result with the PR base or the main push with its previous tip. A push check cannot undo a direct push. For API writes run the hook locally on the exact candidate first.

[FR-28](specifications/functional/commit-check.md) and [FM-12](specifications/formal/commit-check.md) apply to Python engine sources. Link function declarations with accepted Python implements edges and tests with verifies edges. Map each requirement to an AC that depends on its governing FM, which depends on that FR. New FRs need an obligation. For a deletion or a module-only syntax change without changed functions, map the relative file path to its governing FR in metadata/module-requirements.json. Review mixed module and function edits manually too. Reuse an existing contract for a repair when it covers the behavior. A structural match cannot establish that the chosen rule is the right one.

## Check runtime execution evidence

For changes touching coverage evidence, run the focused adapter checks without making collection part of ordinary reporting:

```sh
python3 -m unittest tests.python.test_execution_coverage -v
```

Collect receipts only explicitly in a trusted checkout. Install `requirements-coverage.txt` when exercising the optional coverage.py backend; the stdlib tracer remains the portable fallback. Never treat focused runs or partial universes as global absence, and keep declared links, observed execution and mutation results separate.

## Check Python types

Run the explicit development launcher from the repository root with any supported Python 3.10+ interpreter:

```sh
python3 tools/typecheck.py
python3 tools/typecheck.py --offline
python3 tools/typecheck.py --python /path/to/python3.12
```

The launcher validates an actual Python 3.12 host, prepares or reuses an isolated `.build/typing` environment with the pinned dependencies in [requirements-typing.txt](requirements-typing.txt), verifies the installed distributions through that interpreter, and then always runs `tools/check_types.py`. That unchanged checker remains the sole authority for strict mypy over every module in `implementations/python` at analysis targets 3.10 and 3.12 plus the exact negative fixture in [tests/typing/invalid.py](tests/typing/invalid.py). A missing checker, wrong installed version, missing `tomli`, changed pin, new engine error or missing expected diagnostic fails with a nonzero status; setup blocked and typecheck failed are reported separately with unrun targets.

Explicit `--python PATH` takes precedence. Otherwise the launcher reuses a healthy owned `.build/typing` environment, the current interpreter when it is 3.12, a standard PATH or platform 3.12 launcher, or a verified existing uv-managed installation. It never scans arbitrary environments, changes user-owned environments or installs Python automatically. If no 3.12 host exists, install one explicitly when authorized (for example `uv python install 3.12`) or pass its path. `--offline` performs no downloads; a healthy environment is reused and still checked, while a cold offline setup fails promptly unless a local wheelhouse is explicitly configured. Keep new engine modules in scope. Run the ordinary test and evidence sequence separately.

The type checker is a development dependency. Installed packages publish annotations through `py.typed`. See [the boundary review](documentation/engine-audit.md#engine-wide-type-checking) for what the checks establish.

## Check engine properties

Run `python3 tools/property_checks.py --replay` for the three saved counterexamples. See [property testing](documentation/property-testing.md) for generation, shrinking and scope.

## Milestones and exit criteria

Read the [generated development report](documentation/status.md) for milestones, requirements, verification and outstanding decisions. The [live issue list](https://github.com/habbler/SpecMake/issues) tracks discussions separately. Work predating the issue tracker appears under delivered changes.

## Updating the development report

1. Edit [development.json](metadata/development.json) when scope changes. Its requirement entries contain a reviewed lifecycle stage, scope note and acceptance IDs. The framework uses "test_links": "semantic". Assign tests once with accepted verifies links in [semantic.json](metadata/semantic.json), as described in [self-hosting](documentation/self-hosting.md#inspect-unit-tests-and-requirements). Projects without this option retain their fourth field of explicit test IDs. Add open work under metadata/obligations and maintain [reviewed issue bindings](metadata/github.json). Each milestone declares a name, exit criterion, obligation IDs and requirement IDs.
2. Run the following sequence from the framework root. Inspect the plan before overwriting generated outputs. Inspect the [self-hosting audit and repair drill](documentation/self-hosting.md). The first build lets recovery tests run against up-to-date files. The explicit recorder runs this framework’s tests and writes the test record. The second build projects that evidence into the reports.

```sh
python3 implementations/python/specmake.py verify --affected
python3 implementations/python/specmake.py plan
python3 implementations/python/specmake.py build
python3 tools/record_checks.py
python3 implementations/python/specmake.py build
python3 implementations/python/specmake.py check
python3 implementations/python/specmake.py status
```

3. Run `python3 implementations/python/specmake.py review FR-XX` for each missing or stale contract review. Follow the [review procedure](USING.md#contract-review) using the same Python entry point. Inspect the mapped checks and record a reason only when satisfied. Rebuild and repeat check. The initial check above is expected to fail while decisions are pending.
4. Review the diff, including the test record, reports and receipts. Check that the selected tests address the claimed scope. Never change an expected result solely to advance a status. Commit these files together.

The lifecycle is proposed, accepted, in progress, implemented, verified and released. Reviewers choose the intended stage. An accepted item is planned. In progress means partial capability, regardless of who is currently working on it. Verified and released require acceptance references, current passing mapped checks, a current review and no unresolved directly linked obligation. Otherwise the view displays review required. New FR entries with no mapping remain visible. Release publication is a separate human assertion.

The recorder fingerprints the FR and AC fragments, their transitive prerequisites and edges, the development map and files selected by evidence_inputs. It does not certify external dependencies, live GitHub authentication or behaviour outside that boundary. The mapping is test traceability, not source-line coverage. A test failure or missing check cannot promote a requirement. The CLI and generated reports use offline engineering state. Use github reconcile for current tracker differences.

For another project add a development target like [status.json](targets/status.json) and a workspace metadata/development.json. Without a mapping the CLI still reports unclassified requirements and obligations. The test recorder is specific to this repository's Python tests. For other runners configure project validators as described in USING.md.

[Abstract acceptance cases](tests/abstract/acceptance.md) describe future tests as well as today's subset. Measure unnecessary writes, missed invalidations, ambiguous relocations, validator outcomes and elapsed work against a full rebuild. An optimization that misses one required check fails the comparison.

Open choices include additional formal languages, general scheduling, confidence thresholds for anonymous anchors, and how to represent repository-wide constraints efficiently. Record decisions with alternatives and a counterexample where the choice would be inappropriate.
