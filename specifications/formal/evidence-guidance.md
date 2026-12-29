# Evidence guidance and review inspection

## FM-55 Opt-in claim lattice and provenance evaluation

Let a workspace optionally supply `metadata/claims.json` with integer `version = 1`, declared `producers` and finite `claims`. Each claim key `(fr, ac, target, cid)` shall reference an indexed `FR-*` and `AC-*`, have unique `cid` and `(fr, ac, target, cid)`, and form a strict partial order under `prerequisites` (deterministic rejection on unknown IDs, duplicate keys, cycles or incompatible versions).

Separate four domains:
1. `Decl`: configured claims, prerequisite edges and required observation schemas (`classifier_check`, `mutation_execution`, `cli_invocation`, `public_render` and general typed provenance observations).
2. `Obs`: serialized observation records in `metadata/provenance/claims.json`.
3. `Auth`: independent producer authentication mapping `(producer_id, run_id)` to `sha256(canonical(core_observation))` in an out-of-band trusted ledger distinct from candidate-editable provenance records.
4. `Accept`: human contract review decisions in `metadata/provenance/reviews.json` and `metadata/provenance/preservation.json`.

The pure evaluator `Eval(Decl, Obs, Auth, Assess)` ignores caller-supplied verdict strings (`result = "killed"`, `success = true`, `full_replay = true`, `authenticated = true`) as proof and assigns each claim a deterministic status in `{"supported", "pending", "stale", "disputed", "unverifiable", "blocked"}`:
- `blocked` when any prerequisite claim is not `supported` (while still reporting missing own observations);
- `pending` when no matching observation is recorded;
- `stale` when subject source, test file contents, case specification, evaluator, configuration or target digests differ from the current workspace;
- `unverifiable` when offline digests match structurally but independent producer ledger authentication is absent or mismatched, highlighting what was checked offline versus what requires trusted replay;
- `disputed` when two observations for the same immutable claim inputs yield incompatible outcomes or mismatched witnesses, retaining all conflicting references;
- `supported` only when every required observation passes all structural, digest, scope, completion and producer-authentication predicates.

When `metadata/claims.json` is absent, project assessment is identical to `FM-09` and `FM-29`. When `metadata/claims.json` declares claims for `fr`, any non-`supported` claim sets `ready(fr) = false` and holds `verified` or `released` projection at `review required` while preserving mapped unit-test `evidence` and stored review records. When all claims for `fr` are `supported`, promotion still requires ordinary human review acceptance.

## FM-56 Observation continuity, completion accounting and public redaction

For every `mutation_execution` observation:
1. **Obligation and generation partitioning**: Match obligations strictly by the triple `(subject, family, operator)`. Partition declared obligations into `generated`, `ungenerated` and `invalid`, and generated mutants into `executed` and `unexecuted`. Ungenerated obligations record zero observed mutations; unexecuted or invalid mutants record zero detections and zero confirmed survivors. Every mutant record binds `source_sha256`, `mutant_sha256` (`mutant_sha256 != source_sha256`), concrete `operation`, `test_digests`, `case_sha256`, `evaluator_sha256`, `config_sha256` and `target`.
2. **Inventory completeness and completion accounting**: Cross-check claimed discovered and executed test IDs against static AST extraction of the bound test files (and configured suite directories when `scope = "full"`). Omitting a test present in an unchanged test file or filtering a second test file while claiming `scope = "full"` invalidates completeness even if claimed inventory and executed lists match each other. Require explicit `selected_ids`, `started_ids`, `completed` map, `fixture_errors` and `totals`. Never default an omitted status to `passed`. A run with `fixture_errors != []`, `|started_ids| = 0`, `|completed| = 0`, any uncompleted selected test, any failing `subtests` entry (even without parent `addFailure`) or inconsistent totals fails control validation and cannot validate a baseline or confirm mutant survival.
3. **Detection, per-mutant confirmation and multi-attempt replay**: A mutant is `killed` only if at least one witness test `w` in the verified inventory completed `passed` with zero failing subtests in the same attempt's `baseline_run` and completed `failed` (or had an explicit failing subtest assertion) in that attempt's `mutant_run`. Replacing `w` with a test that passed both runs, removing mutant outcomes, altering the concrete substitution or omitting any required digest loses support. Derive confirmation per mutant from completed full-inventory replay; if confirmation discovery fails between phases, affected mutants and aggregate projections retain `confirmation_pending` with zero confirmed survivors. When a later wider attempt discovers a new failing witness, retain all attempts with their own inputs, inventories, controls and witnesses and validate the witness against the wider attempt's own `baseline_run`.
4. **CLI continuity and public redaction**: `cli_invocation` observations bind fresh-process exit status, input artifact digest and expected output counts/values. `public_render` projections construct JSON, text and HTML solely from an explicit key allowlist (omitting nested discovery errors, directory paths, witness extensions and unseen keys by default) and apply value-level redaction to permitted identifiers, stripping subtest parameter payloads such as `(...)` or `[...]` to preserve only the verified parent test identifier and safe aggregate counts.

## FM-57 Pure dependency-ordered guidance projection

Let `next(root, index, fr, target)` compute `V = Eval(...)` once without mutating workspace files, caches, review manifests or test receipts, and without importing project or test Python modules or spawning test runners. Order claims for `(fr, target)` by topological sort over `prerequisites` with lexicographic tie-breaking on `(ac, cid)`.

Project both human-readable text and `--json` from `V`, emitting `version`, `revision`, `dirty`, `target`, `requirement`, `status`, `mapped_tests`, `acceptance`, `claims` (each carrying `requirement`, `ac`, `claim`, `title`, `target`, `status`, `reason`, `missing`, `unmet_prerequisites`, `evidence_references`, `next_action`) and top-level `next_action` (including runnable command and declared `effects` when available). Report revision-specific counts (`discovered`, `selected`, `started`, `completed`, `skipped`, `passed`) without inferring execution from selection.Cold and warm invocations over identical inputs shall return byte-identical text and JSON. Exit codes are `0` for `complete` or `unconfigured`, `1` for `pending` or `disputed`, and `2` for `unknown` requirement IDs or invalid configuration.

## FM-58 Renewal comparison and normalized rationale grouping

Given current assessment state, current `reviews.json`, shared preservation state and an optional pinned prior `reviews.json` snapshot (exposing `missing_prior_snapshot` or `no_prior_review` when unavailable):
1. Compute per-requirement manifest diffs (`added`, `removed`, `changed`), previous versus current reason text, mapped checks, affected configured claim statuses, valid `shared-review` preservation witnesses and any missing required witnesses.
2. Normalize each review reason by replacing indexed or mapped `AC-*` identifiers with `<AC>`, mapped check and validator names with `<CHECK>`, and contiguous whitespace with a single space. Form advisory groups of size `>= 2` over (a) identical full normalized templates (`substituted_template`) and (b) identical normalized suffixes of at least five tokens following the final `<CHECK>` or `<AC>` citation (`shared_suffix`). For each group report the common intersection of changed manifest entries alongside each member's individual inputs, citations and preservation witnesses.
3. Grouping is strictly advisory (`advisory = true`): it neither invalidates stored approvals nor infers misconduct, a unique reason with missing execution or preservation witnesses still reports its gap, and inspection performs zero writes to `reviews.json` or `preservation.json`.
