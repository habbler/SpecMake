# Project mutation campaigns

FR-57 / FM-47 / AC-58 define the mutation campaign, changed-subject adequacy, fault history and staged admission contract. The design reuses FR-63 execution-coverage planning, prioritisation, execution and classification and FR-64 integrated reporting. Issue #32 remains open for broad compulsory consumer adoption, additional operator families, trend reporting and independent policy review.

## Configure a consumer

Add to `specmake.toml` to enroll a project explicitly:

```toml
[mutation]
policy = "mutation-policy.json"
```

Ordinary projects without a `[mutation]` section are not enrolled and keep their previous checks, including first commits. Removing or disabling an existing enrollment fails against trusted history. An explicitly enrolled first commit requires fresh evidence.

The reviewed policy is version 2 (version 1 policies migrate through the same validation path). It contains:

- `families`: reviewed required fault families selected by `subjects`, `paths` or `selectors`, with `operators`, optional `generator`, and family defaults for checks, tests and expected observations. A wildcard case selector may schedule historical regressions, but only a reviewed family obligation or exact disposition discharges changed-subject adequacy.
- `cases`: stable fault IDs with `subject`, `kind`, `target`, `family`, `operator`, `path`, exact UTF-8 `old`/`new` substitution, `covers`, distinguishing `input`, `property`, `check` or `tests`, `control` and independent `expected` observation. Python executable cases name their focused `tests` and `source_patterns`; project-owned and non-code cases provide a JSON evaluator command.
- `reviewers`, `migrations`, `retirements`, `transitions`, `exclusions`, `dispositions` and `environment`: reviewed policy evolution and explicit boundaries. Changed meaning, relocation, exemption, equivalence and retirement require old/new digests, rationale and an authority named by the pinned trusted policy. Candidate-authored authority is rejected.
- `function_subjects`: paths whose changed Python functions are semantic subjects rather than path-level subjects, such as `tools/workflow_effort.py`.

Stable fault identity is separate from realization and reviewed expectation. `meaning` binds subject, kind, target, family, operator, distinguishing input, property, check and expected observation. `realization` binds path and old/new text. Plugin, evaluator, configuration, source, test and runtime digests are recorded separately. A relocation preserving meaning keeps history only with a reviewed relocation entry.

## Protocol and execution

The mutator receives one JSON document on stdin with version 2, selected cases and required obligations, and prints only one JSON document on stdout; diagnostics belong on stderr. It emits full mutant descriptors (`id`, `path`, `old`, `new`, `subject`, `family`, `operator`). Historical cases retain exact UTF-8 substitutions; families may use a generative operator such as `inclusive-boundary`, implemented by the project plugin (`tools/mutation_catalogue.py` scans actual source bytes for inclusive comparisons). Reject duplicate IDs, duplicate mutations, no-ops, ambiguous matches, omitted required cases, unexpected output and wrong subject/family/operator.

Each trial runs in a fresh disposable tree with controller, evaluator, expectations and complete discovery frozen outside trial copies. Python executable trials delegate to `execution_coverage.run_mutant`; project-owned and compiled cases use the same observation envelope and `execution_coverage.classify_mutation`, `mutation_summary` and `mutation_report` paths. A kill requires a clean control and a matching failure witness including test, failure type and expected line/message or structured property/input/observed difference. Wrong assertions in the same test, failed controls, missing tests, timeouts, malformed output, crashes and syntax errors earn no credit. Apparent survivors are confirmed against complete trusted discovery; focused or stale evidence widens.

Dynamic score is kills divided by kills plus confirmed runnable non-equivalent survivors including uncovered runnable cases counted once; an empty denominator is unavailable. Static, formal, propagation, preserved, equivalent, invalid, unknown and ungenerated outcomes remain separate. Every required obligation must match independently; a perfect historical score does not hide a missing family.

## Run and admit

Complete the ordinary evidence refresh and report build first, then stage the complete input candidate before execution. Use trusted executable inputs only.

```sh
git add <reviewed-inputs>
specmake mutation run --base BASE
# Review metadata/provenance/mutation.json and the printed summary.
git add metadata/provenance/mutation.json
specmake hooks run --base BASE
```

`--full` replays every configured case. Ordinary reporting, indexing and `check` never execute plugins. Admission validates receipts offline on pristine staged inputs before disposable indexes or validators run. It binds base and candidate input digests, policy, plugin, evaluator, configuration, expectations, source/test digests, outcomes, discovery inventory and toolchain versions. The receipt exclusion is limited to `metadata/provenance/mutation.json`. Receipt-only edits require a full refresh; deletion, stale inputs, cross-tree reuse, weaker or tampered summaries, index changes during execution and unsupported configuration fail. The same predicate evaluates locally and in CI against the actual merge tree. Python major version and a recorded compiler toolchain are invalidating; Python minor, implementation and platform are recorded as informational.

`environment_fields` in the receipt documents those choices. CI runs the affected campaign on the pinned merge snapshot and the nightly workflow retains a measured full reference campaign. CI executes no untrusted plugin with secrets; independent controller authorization for protected policy/evaluator inputs remains a review requirement.

## Framework policy, migration and measurements

`metadata/mutation-policy.json` registers `tools/mutation_catalogue.py` and keeps the historical 30 cases plus seven framework implementation-path cases (`F1`–`F7`) and the real default-discovery regression (`G1`, `tools.workflow_effort._unittest_discover`). The original 30 identities are preserved: 19 historical implementation faults (`P1`–`P7`, `E1`–`E7`, `R1`–`R5`), three self-admission faults (`M1`–`M3`) and eight independent non-code checks (`N1`–`N8`). Python test cases delegate to `execution_coverage` with focused witnesses; `E2` and `R5` keep their independent command evaluator. `M1` now realizes missing-evidence enforcement in the enrolled admission predicate with the same `test_missing_policy` witness; `M2` keeps receipt-only bypass detection and `M3` keeps snapshot-before-index verification. `N1`–`N8` keep their original paths, witnesses and static/formal/propagation outcomes. No original identity was silently retired; the two contract/acceptance subjects `FM-47` and `AC-58` have exact reviewed dispositions backed by the admission and non-code cases.

On the updated branch the full framework campaign receipt in `metadata/provenance/mutation.json` records the measured elapsed time and matched 38 required cases: 30 dynamic kills (19 historical, three self-admission, seven framework implementation cases and the discovery regression), three static rejections, one formal observation, four propagation observations and zero survivors, invalid, unknown or ungenerated results. Dynamic score was 1.0 with denominator 30; static, formal and propagation observations do not inflate it. Two contract/acceptance dispositions were recorded separately. The default-discovery regression compares complete discovery inventories rather than hard-coding a test count, and with only the historical cases the changed `tools.workflow_effort._unittest_discover` obligation is visibly ungenerated.

## Historical replay evidence

The historic 19-fault baseline in `tools/mutation_baseline.py` and its focused checks remain available. The original catalogue diagnostic at commit `08fc7db94bbfd500aa10956d152265b61649eb32` detected 19 of 19 cases in 27.159 seconds; the earlier full campaign matched 28 cases in 35.348 seconds before changed-subject adequacy and the seven framework cases were added. The current full campaign above supersedes those timings while preserving every original identity and witness.
