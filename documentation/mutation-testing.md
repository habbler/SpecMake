# Project mutation campaigns

FR-57 / FM-47 / AC-58 define the mutation campaign, changed-subject adequacy, fault history and optional staged campaign contract. The design reuses FR-63 execution-coverage planning, prioritisation, execution and classification and FR-64 integrated reporting. Issue #32 retains additional operator families, trend reporting and independent policy review as open work.

## Configure a consumer

Add to `specmake.toml` to configure the optional campaign:

```toml
[mutation]
policy = "mutation-policy.json"
```

Mutation campaigns are optional for every project, including SpecMake. The configuration may be removed or disabled without affecting ordinary commit and CI checks. The command needs a valid mutation policy when a campaign is requested.

The reviewed policy is version 2 (version 1 policies migrate through the same validation path). It contains:

- `families`: reviewed required fault families selected by `subjects`, `paths` or `selectors`, with `operators`, optional `generator`, and family defaults for checks, tests and expected observations. A wildcard case selector may schedule historical regressions, but only a reviewed family obligation or exact disposition discharges changed-subject adequacy.
- `cases`: stable fault IDs with `subject`, `kind`, `target`, `family`, `operator`, `path`, exact UTF-8 `old`/`new` substitution, `covers`, distinguishing `input`, `property`, `check` or `tests`, `control` and independent `expected` observation. Python executable cases name their focused `tests` and `source_patterns`; project-owned and non-code cases provide a JSON evaluator command.
- `families` may declare `required_operators` (each operator is a distinct mandatory obligation) or `operators` (allowed alternatives); obligations keep target, kind, subject, family and operator distinct. Broad exclusions are not used for SpecMake's tests, metadata, ontology, rules, architecture or documentation: those paths map through reviewed families to real non-code cases (test-quality, traceability, relevance, ontology, architecture, formal, validator configuration and documentation).
- `migrations`, `retirements`, `transitions`, `exclusions`, `dispositions` and `environment`: reviewed policy evolution and explicit boundaries. Changed meaning, relocation, exemption, disposition, equivalence, retirement, family/selector change, reviewer change, plugin replacement and other policy-field change require an independently reviewed pinned transition supplied outside the candidate tree (for example through `SPECMAKE_MUTATION_APPROVALS` pointing to a JSON file with `version: 1` and approved transition records). Each record binds kind, key, scope, old/new payload digests, rationale, reviewer, base input digest and reviewed input digest. Policy `reviewers` names are informational and never authority; candidate-authored or copied names fail. Approval material inside the candidate tree is rejected. With no prior policy (bootstrap), a candidate cannot self-authorize exemptions, dispositions, equivalence, migrations or retirements; keep review pending until an external approval is supplied. Unchanged policy needs no transition approval.
- `function_subjects`: paths whose changed Python functions are semantic subjects rather than path-level subjects, such as `tools/workflow_effort.py`. For existing Python implementation files, changed functions and module-level regions are derived from the AST; adding a new function inside a mapped file creates a new obligation rather than being hidden by the file's existing case. Missing ownership or no applicable family remains visible.

Stable fault identity is separate from realization and reviewed expectation. `meaning` binds subject, kind, target, family, operator, selectors (`covers`), distinguishing input, property, check, control and expected observation. `realization` binds path and old/new text. Plugin, evaluator, configuration, source, test and runtime digests are recorded separately. A relocation preserving meaning keeps history only with a reviewed relocation entry.

## Protocol and execution

The mutator receives one JSON document on stdin with version 2, selected cases and required obligations, and prints only one JSON document on stdout; diagnostics belong on stderr. It emits full mutant descriptors (`id`, `path`, `old`, `new`, `subject`, `family`, `operator`). Historical cases retain exact UTF-8 substitutions; families may use a generative operator such as `inclusive-boundary`, implemented by the project plugin (`tools/mutation_catalogue.py` scans actual source bytes for inclusive comparisons). Reject duplicate IDs, duplicate mutations, no-ops, ambiguous matches, omitted required cases, unexpected output and wrong subject/family/operator. Generated descriptors must match the required path and actual changed region of the required function subject, and must realize the reviewed operator before execution; legitimate reviewed relocations remain possible through explicit policy transitions.

Each trial runs in a fresh disposable tree with controller, evaluator, expectations and complete discovery frozen outside trial copies. Python executable trials delegate to `execution_coverage.run_mutant`; project-owned and compiled cases use the same observation envelope and `execution_coverage.classify_mutation`, `mutation_summary` and `mutation_report` paths. A kill requires a clean control and a matching failure witness including test, failure type and expected line/message or structured property/input/observed difference. Wrong assertions in the same test, failed controls, missing tests, timeouts, malformed output, crashes and syntax errors earn no credit. Apparent survivors are confirmed against complete trusted discovery; focused or stale evidence widens.

Dynamic score is kills divided by kills plus confirmed runnable non-equivalent survivors including uncovered runnable cases counted once; an empty denominator is unavailable. Static, formal, propagation, preserved, equivalent, invalid, unknown and ungenerated outcomes remain separate. Every required obligation must match independently; a perfect historical score does not hide a missing family.

## Cost and reproducibility

Use the unique changed function body to prioritize tests when fresh source digests and complete execution evidence support that match. Keep the full priority list in the receipt. For an independently specified witness, run all required tests and the first additional attributed test in stable order. A confirmed kill needs no further replay. If attribution is uncertain, report unresolved selection and run the required witnesses, or widen to full discovery when there is no witness. Always confirm apparent survivors against complete discovery. Use `--full-tests` for the reference run.

For a disposable execution receipt, supply its absolute path through `SPECMAKE_MUTATION_EXECUTION_RECEIPT` when explicitly validating an optimized campaign receipt if the staged snapshot does not contain it. Receipt validation recomputes optimization from matching evidence. Missing evidence cannot justify a claimed optimization.

## Run an optional campaign

Stage the complete input candidate before execution. Use trusted executable inputs only.

```sh
git add <reviewed-inputs>
specmake mutation run --base BASE --execution-receipt metadata/provenance/execution.json
# Review metadata/provenance/mutation.json and the printed summary.
git add metadata/provenance/mutation.json  # Optional, to retain the observed evidence.
```

`--execution-receipt PATH` supplies validated runtime execution evidence (the default locations are `metadata/provenance/execution.json`, `.build/execution.json` and `.build/receipt.json` when present). The receipt is checked against the pristine source digests, declared source/test configuration, Python target and current complete discovery inventory. Fresh complete full-suite evidence prioritizes relevant tests while preserving each case's required independent witness tests. Missing, stale, focused, partial, unmeasured, changed-configuration or changed-discovery receipts widen or use a reported unresolved witness fallback, and apparent survivors are confirmed against complete trusted discovery. Selection mode, receipt identity/status, fallback/replay reason, required/prioritized/selected/executed test IDs, launch count, elapsed case time and any confirmation replay are stored per result and in the campaign receipt. `--full` selects all configured cases; `--full-tests` replays complete test discovery for every Python case and is intended for measured reference fixtures, not every commit. Ordinary reporting, indexing, `check`, Git hooks and CI never execute mutation plugins or require a mutation receipt.

Explicit receipt validation evaluates evidence offline on pristine staged inputs. It derives required scope and expected facts from the reviewed policy and staged inputs, rechecks clean control, trial, exact intended witness, selection and discovery evidence for named and generated cases, never trusts stored matched/passed/confirmed flags, and recomputes classifications, relations and the full summary through `execution_coverage`; missing or contradictory projections fail. It binds base and candidate input digests, policy, plugin, evaluator, configuration, expectations, source/test digests, selection, outcomes, discovery inventory and toolchain versions. The receipt exclusion is limited to `metadata/provenance/mutation.json`. Receipt-only edits require a full refresh; deletion, stale inputs, cross-tree reuse, weaker or tampered evidence, index changes during execution and unsupported configuration fail. The predicate evaluates evidence against the exact comparison snapshot. It also verifies the current policy digest, selection receipt status/identity consistency, and approval records outside the candidate tree. Python major version is invalidating, and a recorded compiler toolchain is invalidating for c/c++ targets and informational otherwise; Python minor, implementation and platform are recorded as informational. Candidate mutator/evaluator processes run with approval and common secret environment variables removed. Independent approval material for policy transitions comes from an external trusted controller: the exact missing input is a version 1 JSON transition record at an external path named by `SPECMAKE_MUTATION_APPROVALS`, containing `kind`, `key`, `scope`, old/new digests, rationale, reviewer, decision `approved`, base input digest and reviewed input digest. Policy transitions remain blocked until an external trusted controller supplies it.

`environment_fields` in the receipt documents those choices. Users may explicitly request an affected or full reference campaign. Independent controller authorization for protected policy/evaluator inputs remains a review requirement.

## Framework policy, migration and measurements

`metadata/mutation-policy.json` registers `tools/mutation_catalogue.py`. Historical cases include 19 implementation faults (`P1`–`P7`, `E1`–`E7`, `R1`–`R5`), three former admission faults (`M1`–`M3`) and eight independent non-code checks (`N1`–`N8`). The catalogue also exercises framework implementation paths (`F1`–`F22`), the default-discovery regression (`G1`, `tools.workflow_effort._unittest_discover`) and the mutation contract and documentation (`FM1`, `AC1`, `N9`). Historical fault identities and reviewed transitions preserve fault history. Inspect the optional campaign receipt for the exact cases, measured elapsed time, outcomes and remaining review decisions on the selected snapshot.

## Historical replay evidence

The historic 19-fault baseline in `tools/mutation_baseline.py` and its focused checks remain available. The original catalogue diagnostic at commit `08fc7db94bbfd500aa10956d152265b61649eb32` detected 19 of 19 cases in 27.159 seconds; the earlier full campaign matched 28 cases in 35.348 seconds before changed-subject adequacy and the seven framework cases were added. These are historical measurements; a current optional campaign records its own results against the selected snapshot.
