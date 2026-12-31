# Using SpecMake

Install from a checkout in a virtual environment with Python 3.11 or newer. Python 3.10 needs tomli, declared in the package metadata. From the framework root run `python -m pip install .`. For an uninstalled checkout, substitute `python /path/to/SpecMake/implementations/python/specmake.py` for `specmake`. Commands default to the current directory. Use `specmake --project PATH check` to select another root.

## Start from a rule

In an empty directory run `specmake init`. Create specmake-data/specifications/posting.md with these contents.

```markdown
## BR-01 Balance
Debit and credit totals must match exactly.
```

Run `specmake plan`, inspect the destinations, then run `specmake build` and `specmake check`. Commit the configuration and specmake-data directory. Its SQLite cache is ignored. A clean checkout can rebuild the cache. To add implementation links, follow the next section.

## Test one change

See [change context and focused tests](documentation/relevance.md) for scope files, verification links and fallback behavior. Preview with `specmake test FR-01 --list` or `specmake test --change change.json --list`. Remove `--list` only in a trusted checkout.

See [staged relevance coverage](documentation/relevance.md#enable-staged-coverage-checks-in-another-project) for optional incremental or complete coverage.

[Review relevance](documentation/relevance.md#review-possible-omissions) with `specmake relevance-review --pending` in projects configured with independent evidence.

## Git hooks

At a Git root, `specmake init` and `init --existing` install an executable local pre-commit launcher in an unused default hook slot. Projects outside Git continue to work. A clone needs its own setup. Use the same SpecMake environment for installation and checks.

```sh
specmake hooks install
specmake hooks status
```

The consumer hook runs `specmake check` against a temporary copy of staged files, including on the first commit. Stage the generated reports and receipts too. Only regular files are supported in the snapshot. Checks do not install or run existing hooks. Missing or disabled integration fails `check` and causes a warning during `build`. Restore execute permission on a reviewed hook if necessary. Installation never overwrites an existing file or changes the configured hook directory.

### Existing hook managers

Run `git rev-parse --git-path hooks/pre-commit` to locate the effective entry point. Keep the manager and its other checks. For a shell entry point, integrate this standalone line on the executed path before any successful exit. Ensure the installed CLI is on Git's PATH.

```sh
specmake hooks run || exit $?
```

Review the script and test it with a staged, deliberately stale report in a disposable copy. Then run `specmake hooks register` and `specmake hooks status`. Registration records a local digest of the entry point and path. Changes require renewed review. A final `exec specmake hooks run` is also supported. Registration recognizes these shell forms only. It cannot prove the path runs, validate downstream scripts or prevent bypass. For the framework itself see [CONTRIBUTING.md](CONTRIBUTING.md).

## Adopt part of an existing project

Run `specmake init --existing`, then `specmake discover`. This suggests paths only. Keep the existing layout. Under [files] in specmake.toml add a mapping for each chosen file, for example `SRC-01 = "src/ledger.py"`. Paths and section globs are relative to the project root. Add existing requirements directories to sources.sections. The heading form above gives a stable ID. A whole-file ID survives a rename if the mapping is updated.

When the implementation is known to satisfy the requirement or is intended to implement it, record the dependency in specmake-data/metadata/dependencies/trace.json as `{"SRC-01":["BR-01"]}`. A trace edge alone makes no correctness claim. For an unknown legacy rule, start with an OBS heading and evidence instead of declaring the behaviour correct.

| Command | Result |
|---|---|
| specmake index | Rebuild disposable SQLite tables |
| specmake discover | List unmapped candidate files by extension, including possible untracked files |
| specmake impact BR-01 | Show one shortest declared path to each reachable consumer |
| specmake explain SRC-01 | Follow prerequisites in the opposite direction |
| specmake plan | Preview changed report destinations. Add --diff to inspect the patch |
| specmake status | Show development counts, recorded test results and report drift |
| specmake progress | Show requirement stages, remaining scope and milestone gates |
| specmake roadmap | Show milestone criteria, outstanding and resolved obligations, decisions and delivered changes |
| specmake coverage | Show acceptance references, mapped test names and freshness by requirement |
| specmake review FR-01 | Inspect a claim and its current review digest |
| specmake build | Apply conflict-free report updates and the receipt |
| specmake check | Check reports, recorded validation and installed workflows without running commands. Exit 1 for drift or unsuccessful checks and 2 for input errors |

Run the project's own tests separately. Impact is conservative over recorded edges and cannot find missing dependencies. Keep output files outside input globs. Review file selections before publishing reports, especially for private projects. Initialization creates no Git commits and never copies agent instructions over a project's existing ones.

## Reproduce the two experiments

- [Greenfield](https://github.com/habbler/SpecMake_test_Greenfield) starts with acceptance cases, then implements the contract. Follow BR-01 to the implementation and tests.
- [Brownfield](https://github.com/habbler/SpecMake_test_Brownfield) preserves a synthetic legacy ledger. Compare observed behaviour with its original documentation and inspect unresolved decisions.

Both use the same installed framework. Each pins the tested revision in requirements-dev.txt. Run the commands in each README from its root.

See [engineering obligations](ISSUES.md) for issue intake, offline queries, optional GitHub access and resolution receipts.

## Runtime execution coverage

Measure per-test statement, function and branch exercise separately from declared traceability links. Install the optional coverage.py development dependency with `python3 -m pip install -r requirements-coverage.txt`; the adapter also has a deterministic stdlib tracer fallback. Collection is explicit and trusted; ordinary reports never import or execute the collector.

```sh
specmake execution collect --source 'src/**/*.py' --output metadata/provenance/execution.json
specmake execution validate metadata/provenance/execution.json
specmake execution attribute metadata/provenance/execution.json
specmake execution reconcile metadata/provenance/execution.json
specmake execution compare baseline.json metadata/provenance/execution.json --baseline-root SNAPSHOT_A --candidate-root SNAPSHOT_B --policy coverage-policy.json
specmake execution mutation-plan metadata/provenance/execution.json mutation-policy.json --changed-subject src.age.adult
specmake execution report metadata/provenance/execution.json --baseline baseline.json --mutation-policy mutation-policy.json --text
specmake execution report metadata/provenance/execution.json --public --html
```

Use `--test TEST_ID` for focused runs and keep them separate from full-suite evidence. Branch coverage and mutation detection are different observations: an assertion can be removed while branch coverage stays unchanged. See [runtime execution coverage](documentation/execution-coverage.md) for the receipt contract, branch semantics, reconciliation, incremental policy, mutation prioritisation and adapter extension points. A partial or stale run cannot establish global absence, incidental helper execution never creates an accepted verification link, and public reports preserve AC-27 disclosure limits.

## Ask questions about a project

Use [`$specmake-explore`](.agents/skills/specmake-explore/SKILL.md) with an agent that can read the checkout and run local commands. In this repository the procedure is already present. An agent that supports repository instructions can also use it for an ordinary question.

> $specmake-explore Which tests support FR-15? Show the evidence and any limitations.

> $specmake-explore What could be affected if BR-01 changed? Distinguish direct consumers from transitive ones.

> $specmake-explore Compare HEAD with the working files. Which validation results are stale?

The procedure uses the CLI to obtain facts. The agent explains them and cites the evidence. SpecMake does not require an API key, bundle a model or send the index to a model. Your chosen agent may transmit its context to its provider. Use only a project and agent authorized for that data. The instructions guide the agent, and tool permissions determine what it can do.

### Enable in another checkout

Install SpecMake 0.10 or later in the project's environment. From the directory containing specmake.toml run `specmake agents init` for the first installation. For an existing managed pack inspect `specmake agents check` and use `specmake agents sync` to install the new procedure. Review changes under .agents/skills and the workspace's metadata/provenance/agents.json. Do not copy the framework's own contract IDs into the project. Local edits to a managed procedure block replacement. Reload the agent's repository context if needed. If the agent does not discover skills automatically, ask it to follow .agents/skills/specmake-explore/SKILL.md.

These setup commands write files. Ordinary questions refresh only disposable local indexes. Use the same CLI directly without a model.

```sh
specmake graph find "vocabulary"
specmake graph brief FR-15 --depth 2 --limit 10
specmake graph brief FR-15 --target python --relation verifies --at HEAD
specmake graph why SUITE-01 FR-15 --at HEAD
```

The last two commands in SpecMake show the accepted profile-regression link from SUITE-01 to FR-15. The link identifies the test declaration. Inspect its actual assertions and recorded review before concluding which invalid profiles it covers.

### Interpret the evidence

- `find` matches a literal substring, ignoring case. It searches IDs, titles, paths and indexed project text. It returns matching IDs, matched fields and locations. A code symbol requires an indexed source or a configured provider.
- `brief` starts with accepted relationships, one hop and 20 paths per direction. Each path is a shortest sequence of edge IDs. The edges retain their stored consumer-to-prerequisite direction during reverse traversal. Use `--standing proposed` to inspect suggestions separately.
- A depth limit that hides paths or a result cap makes the answer partial. Increase depth, narrow the relation or follow a specific pair with `graph why`. A complete result is scoped to the index and selected filters.
- Validator subjects are the visible members of their recorded dependency scope. They need not be explicitly asserted by a test. Review status and unresolved obligations are independent of a passing run. `graph gaps` supplies the underlying questions and examples.

For example, in the Greenfield ledger, `specmake graph brief SRC-01 --depth 4` reaches BR-01 through FM-01 and shows the reviewed FR-01. In Brownfield the same question shows a passing unit receipt alongside three open decisions on balance, types and empty entries. A passing test does not decide the one-cent case. The trials used temporary copies of the example projects. Their pinned framework versions may predate these commands.

The [public trace](https://habbler.github.io/SpecMake/trace.html) is a separate, filtered publication. A local brief can contain private paths, titles, diagnostics and test names. Do not publish it as a public export.

## Agent-assisted development

Each installed guide includes its operational contract. Prepare the [change brief](documentation/relevance.md#work-on-specmake-itself) before design or implementation. Refresh it after source or selector edits and include unknowns and the static test preview in review. Use the existing inputs for read-only work.

In a new or adopted project, add the following sections to specmake.toml. This example assumes that TEST-01 maps to a test file and links to the implementation and requirement through the trace graph. Omit subjects to include every indexed artifact. Omit guidance if there is no local guide.

```toml
[agents]
language = "python"
guidance = "AGENTS.md"

[validators.unit]
kind = "test"
command = ["{python}", "-m", "unittest", "discover", "-s", "tests"]
subjects = ["TEST-01"]
inputs = ["src/**/*.py", "tests/**/*.py"]
timeout = 60
version = "1"
```

```sh
specmake agents init
specmake agents check
specmake verify
specmake plan --diff
specmake build
specmake check
```

### Maintaining agent guidance

After installation use `specmake-ontology-maintenance` for schema changes, evidence review and cross-version mappings. Use `specmake-ontology-reasoning` to explain a conclusion and challenge its assumptions. See the [worked ontology examples](docs/handbook/usage.html).

In the framework, add the FR to the owning contract’s `requires` and map it in `guidance` to an exact operation, for example `"FR-41": "specmake rules program.json --cold"`. Increment the contract version. End the corresponding SKILL.md with a `## Feature guidance` section. Add a bullet containing the operation in backticks and at least five words explaining when to use it and how to interpret it. Keep this section portable. Register new workflows in workflows.json and include their files in the distribution.

Run `specmake agents coverage` at the framework root. This read-only check also runs at staged and CI admission. It checks delivered requirements and declared bindings. It cannot determine whether the instructions are correct. Verify examples independently and test a clean installation and an upgrade. Consumer projects continue to use `specmake agents check` to detect drift.

Commit the generated skills under .agents/skills/specmake-*, reports and provenance files. Existing AGENTS.md and unrelated skills stay untouched. Profiles generic, python, haskell and abap supply language-specific guidance. They do not install compilers. After changing profiles or upgrading the framework, inspect `specmake agents check` and run `specmake agents sync` to update unmodified procedures. Move local customizations into the project guide before reconciling modified managed skills.

Try this request in the Greenfield project with an agent that supports repository skills.

> Use $specmake-impact-analysis to trace BR-01. Use $specmake-generate-tests to show whether splitting a positive debit into two positive lines of the same total preserves acceptance. Keep the existing contract and run the affected validators.

### Designing and checking a system

The following procedures use the same instructions here and in consumer projects. In the SpecMake repository omit the `specmake-` prefix for these five names. Start with the procedure that fits the question. A documentation fix rarely needs all five.

| Ask the agent to use | Expected result |
|---|---|
| `$specmake-design` | Owners of decisions and state, typed operations, a success trace and a failure or recovery trace |
| `$specmake-formalize` | A justified choice of types, predicate, relation, decision table, invariant, transition, temporal property or refinement with witnesses |
| `$specmake-generate-tests` | Independent examples, properties, reproducible histories and a fault that challenges the checks |
| `$specmake-verify` | A scoped evidence report with costs, assumptions, unsupported claims and remaining risks |
| `$specmake-architecture-review` | Read-only findings about coupling, duplicated decisions, type mismatches and interactions |

For example, try these prompts against a project that accepts a request ID and supports retries.

> Use $specmake-design to trace a payment that commits but loses its reply. Show the owner of the duplicate check, the types crossing each boundary and what the caller may safely do. Keep this a proposal.

> Use $specmake-formalize to specify the retry rule. Distinguish a repeated ID with the same payload from a repeated ID with a changed amount. Leave any unapproved outcome open.

> Use $specmake-generate-tests to challenge the approved rule. Show a short failing history for a version that commits twice and a control with two distinct IDs. Use a disposable fixture.

> Use $specmake-verify to explain exactly which checks would fail for that fault. Use $specmake-architecture-review to look for other paths that bypass the decision owner.

If deduplication is promised, repeating the original command must preserve the effect count. A new request for the same amount can legitimately add a second effect. A test that bans equal payments would enforce the wrong rule. A type checker can distinguish account and request IDs. Detecting the duplicate effect requires a behavioral check.

Use the existing language profile or `generic` for another stack. A Python project can start with type annotations, runtime input validation, `unittest` and small enumerations. In ABAP, use typed methods and table-driven ABAP Unit cases. In Haskell, use algebraic data types and existing property tests. Document the equivalent local conventions in the project guide. A checker, Hypothesis, CrossHair or a proof tool is an optional project choice. Installing these workflows adds no such dependency.

### Verification boundary

- Review validator commands before running them. They run as your user in the project root without a sandbox. Prefer argument arrays. A string is split with POSIX quoting and no shell expansion. The exact argument {python} selects the active interpreter. Never put secrets in command arguments. The command definition is recorded in Git.
- `specmake verify` runs all configured commands. `specmake verify FR-01` runs those whose declared closure contains the ID. `specmake verify --affected` retries missing, changed, failed or unknown results. These commands require a configured validator. Exit zero means the command succeeded. Timeouts and launch failures are unknown.
- A stored pass requires integer exit code 0. Missing codes, Booleans and contradictory verdicts give unknown for current inputs. Run `specmake verify --affected` to replace that evidence, including older receipts without a code. A normal command may fail with any nonzero integer. Semantic disagreements require exit 1 and a witness.
- The receipt in metadata/provenance/validators.json binds each verdict to the validator definition, subjects, upstream file paths, digests, graph edges and matching file sets. Include every relevant input. Bump version when changing an external tool or environment that is not represented by files. Global validators are preferable if dependency links are incomplete.
- Only a successful explicit verification establishes new passing evidence. Build never runs a validator. Check also detects stale configured evidence and managed skill drift. A passing command cannot establish that its tests cover every requirement. Brownfield intentionally demonstrates that distinction.

### Ownership and review

Set ownership in each target JSON. Generated is the default. Existing generated reports must match the last owned digest before replacement. An unrecognized destination with different bytes is a conflict. Authored and external destinations are comparison-only. Mixed Markdown or HTML reports need an existing empty region on first use, with the following markers on separate lines using LF.

```html
<!-- specmake:start -->
<!-- specmake:end -->
```

The renderer owns only the bytes between the markers. Keep handwritten content outside. To resolve a conflict, save your edits, reconcile them into an authoritative source or an unowned section, and restore the previously generated bytes before rebuilding. Review the Git diff after building. There is no force overwrite option. The batch checks for changed destinations, replaces each file atomically and attempts rollback on failure. Use a single writer per checkout. A process crash or simultaneous writer can still leave a partial update.

## Project documentation on GitHub Pages

Create a target such as specmake-data/targets/github-pages.json in the selected workspace.

```json
{
  "format": "github-pages",
  "repository": "owner/project",
  "output": "docs/index.html",
  "template": "guide/handbook.html",
  "example": "guide/example.md"
}
```

Template and example paths are relative to the project root. With a custom template the example is optional. Omitting both keeps SpecMake's original handbook. Use a trusted UTF-8 HTML template with Python string.Template placeholders. The renderer supplies $repo, $topics, $articles, $count, $example, $statuslink and $development. Write $$ for a literal dollar sign. Include $articles if linking to indexed IDs. This publishes full mapped source files, so review the diff before publishing.

Run specmake plan --diff, build and check. Commit docs/index.html, an empty docs/.nojekyll and the report receipt. Configure GitHub Pages to serve /docs on main. See [Greenfield](https://github.com/habbler/SpecMake_test_Greenfield) for a working target.

## Contract review

Since 0.5, requirements declared verified or released in metadata/development.json need two records. Test evidence says what ran. A separate review records why those checks still represent the intended rule. Existing projects must review these claims once on upgrade. Projects without such claims need no migration.

1. Inspect the rule, formal predicate, acceptance cases and linked tests. For example, changing exact balance to a tolerance of one cent should flip the result for 99 against 100. Show that the revised case fails on the old implementation before correcting it. For a wording clarification, explain why the same boundary cases still apply.
2. Run the relevant validators and inspect the claim with `specmake review FR-01`. This preview writes no review. If the requirements disagree, leave the review pending.
3. After review, substitute the displayed digest and your own explanation in `specmake review FR-01 --accept DIGEST --reason "EXPLANATION"`. Never automate acceptance as part of a build. Commit the workspace's `metadata/provenance/reviews.json` with the reviewed change. Git history records who committed the decision.
4. Run `specmake plan --diff`, `specmake build` and `specmake check`. A successful `verify` reports command success. A pending review still fails `check`, even with current reports. Use `specmake coverage` to see both states.

For semantic projects with named suite tests, the first review after upgrading requires fresh inspection. Earlier decisions have no comparable input manifest. Later previews show added, removed and changed entries since acceptance, with old and new digest prefixes. Use the checklist for every affected category. Compare behaviour against the last accepted inputs, which may predate the previous commit. If the baseline cannot be recovered, review the entire claim. Inspect missing bindings, changed dependency paths and removed assertions before deciding.

Include one listed acceptance ID and one exact mapped check name as separate words in the reason. For example, `AC-10 test_adoption.Adoption.test_one_cent rejects the obsolete digest after the tolerance changes and accepts the revised boundary only after verification.` The reference check establishes traceability. The reviewer must assess the explanation. Keep decisions pending if evidence is incomplete. Never use a loop to approve every stale claim.

The review covers the requirement mapping, clause and prerequisite closure, mapped validator configurations and inputs, and whole files selected by accepted implementation and test links, transitive calls and imports, and declared component membership. This is a declared dependency boundary. Record cross-component dependencies explicitly. Unassigned files and bootstrap configuration stay shared. Missing links or unresolved bindings trigger a wider check. A validator covering the whole engine can still invalidate several reviews. A new suite receipt is required after any change to the full execution boundary even if a scoped review stays current. Explicit test lists and validator-only projects retain their previous digest format. Repository permissions govern reviewer independence.

### Shared preservation review

Run `specmake shared-review --summary` to list groups of exact changed manifest entries, or omit `--summary` for the JSON plan. `--requirement FR-01` drills into one consumer while retaining the complete plan token. Inspect the old approval, mapped independent checks, all affected paths and residual differences. A group can cover part of a claim. Acceptance remains pending until a single reviewed group covers its complete difference, including interacting shared changes. Changed contracts, mappings, components, test assertions, validator oracles (including paths declared via optional `oracles = [...]` on `[validators.<name>]`) and removed or edited dependency declarations need individual review. Whole implementation files can be reviewed as explicit shared transitions with independent preservation evidence. Use `specmake shared-review --baseline REV` (repeatable for bifurcated baseline cohorts) to recover an additive binding group's original payload from each pinned accepted Git revision independently without merging revisions. The original manifest digest must match exactly, and every original node and edge must survive unchanged. Unknown bindings and missing baselines require wider review.

After independent review, use `specmake shared-review --group GROUP --accept TOKEN --authority REVIEWER --reason EXPLANATION --evidence REFERENCE` with the exact displayed group and token. Include the same `--baseline REV` flag(s) if used for planning. The `version: 2` preservation store deduplicates authenticated binding payloads by `(entry, before_digest)` so staged assessment can verify them without Git. The evidence reference identifies the independently reviewed comparison and its observed results. Reviewers must have authority under the repository's existing review policy, especially for changes to verification or admission code. The resulting `metadata/provenance/preservation.json` records the transition and affected consumer witnesses separately from original approvals. Previewing a retained claim with `specmake review FR-XX` displays the manifest differences from `reviews.json` and reports retained status rather than direct current approval. Revoke a decision with `specmake shared-review --revoke DECISION --accept TOKEN`. Compact superseded or revoked replay payloads with `specmake shared-review --compact --accept TOKEN` to prune unreferenced `bindings` blobs and replace dead legacy inline payloads with digest summaries while preserving lightweight decision provenance. Refresh the plan first. Staged and ordinary assessment both recompute support. A retained review can still have stale execution evidence; rerunning checks alone cannot repair missing preservation support.

### Behavioural evidence claims, next actions and renewal inspection

Projects that want stronger assurance than unit-test link presence can declare opt-in behavioural claims in `metadata/claims.json` (`version: 1`) paired with recorded observations in `metadata/provenance/claims.json` and an independent producer ledger (default `.build/trusted-claims.json` or `--ledger PATH`). Projects without `metadata/claims.json` keep their existing assessment and report behaviour unchanged.

```sh
specmake next FR-01
specmake next FR-01 --json
specmake next --renewals --baseline HEAD~1
```

- `specmake next FR-ID [--json] [--target TARGET] [--ledger PATH]` performs a pure read-only evaluation without importing project or test modules, running tests, touching the network or modifying review manifests. It keeps passing mapped unit checks visible while reporting which specific behavioural claims (`classifier_check`, `mutation_execution`, `cli_invocation`, `public_render` or pipeline stages) remain `pending`, `stale`, `unverifiable`, `disputed` or `blocked`, ordered prerequisites-first with a concrete runnable next action and declared effects.
- Exit codes for `specmake next FR-ID`: `0` when the requirement is `complete` or `unconfigured`, `1` when configured claims or human review remain `pending` or `disputed`, and `2` when the requirement ID is `unknown` or the configuration is malformed.
- Supply a controller-owned ledger outside the checkout via `--ledger PATH` for inspection or an absolute `SPECMAKE_TRUSTED_LEDGER` for the development gate. Keep it inaccessible to untrusted runners. The reference campaign requires an explicit ledger path. A bundled ledger never authenticates the candidate by default.
- Offline Git checkouts verify all structural, source, test-assertion, case, evaluator, configuration, static-inventory and completion/subtest invariants, while reporting when independent producer ledger authentication requires a trusted controller witness or replay. Unresolved opted-in claims hold `verified`/`released` projection at `review required`; supported claims still require ordinary human `specmake review`.
- `specmake next --renewals [--baseline REV] [--json]` compares current review decisions against a pinned prior snapshot, displaying changed manifest inputs, mapped checks, shared-preservation witnesses, missing claim witnesses and strictly advisory similarity groups (citation-substituted templates and shared post-citation suffixes) without inferring misconduct or altering `reviews.json`.
- `specmake next --readiness --baseline BASE [--candidate REV|--candidate-tree TREE] [--json]` compares a pinned accepted Git revision with the staged snapshot by default (or an explicit CI candidate tree), requires explicit current behavioural claims with frozen observable expectations and independently verified good/faulty control observations for newly delivered framework FRs, new ACs on implemented FRs and enrolled obligations, reports independent-review-required status, advisory repeated-review additions and growth by category, and exits `0` ready, `1` blocked or `2` invalid comparison. A mapped test name or classifier test alone is insufficient for a faulty control; claims bind their governing acceptance clause (`case_path`/`case_id`), scoped implementation/command-surface fingerprints (`subject`/`inputs`) and producer evaluator, and fail closed when bindings are missing. Control observations bind result payload, intended failure, check, digests and independent producer authority, and remain pending without it. The trusted controller runs from the accepted revision with its evaluator, policy, claim scope and frozen expectations; ordinary local repositories need no remote, network, account, hosting CLI, approval file or secret. Framework trust policy, protected paths, ledger location and verifier identity come from the trusted base or external controller; a candidate that edits the protected-path list or trust inputs cannot narrow that boundary. Changes to base-protected verifier, evaluator, hook or trust inputs are reported in a versioned `review_required` object with structured reasons and changed paths; an evidence-ready verifier-only change still exits `0` while explicitly requiring independent review before integration, never automatic authorization. The introducing change skips bootstrap enforcement when the base lacks `readiness.py`; every subsequent change is enforced. If a changed or new evaluator or expectation is unsupported by the accepted baseline, the affected claim is named and automated evidence remains incomplete; integrate a separately reviewed evaluator change first, then evaluate features against the new accepted base. Trial advisory growth thresholds are 1,000 added implementation lines per change or 500 per file; they never justify deleting tests. Use `--public` to omit private rationale and machine paths.
- Only run the producer locally on code you trust. It uses ordinary Python subprocesses with a clean environment. This is not a filesystem sandbox. Use a disposable worker without credentials for unfamiliar code. With a trusted producer, run `python3 tools/readiness_evidence.py --project . --candidate-tree TREE --output metadata/provenance/claims.json`, stage the receipt and observe the final tree again. A local run does not grant independent approval. CI runs `--observe` on a separate hosted runner with no controller files. The verifier treats the resulting JSON as untrusted data. It runs `--validate` against independent frozen good and faulty results before issuing a ledger. Split observations bind the exact materialized candidate tree, executing producer bytes, integer version and exact scenario set; mismatches fail before any records or ledger are written, and local receipts must be reobserved on the final staged tree. The producer freezes reviewed acceptance-clause revisions and exact expected good/faulty outcomes and reasons; changed clauses, wrong results/reasons or unknown scenarios fail closed naming the unsupported claim, and the recorded evaluator digest binds the actually executing trusted producer bytes. The selection and both runners use the producer from the accepted base revision, never promoting a candidate producer by SHA. To introduce a scenario or evaluator change, integrate the separately reviewed producer-only change first; the next feature can add a matching claim with fresh evidence using the newly accepted producer. Review changes to CI definitions as trusted infrastructure. The trusted step copies the controller ledger to `$RUNNER_TEMP/specmake-readiness-ledger.json`; the staged hook consumes only that external ledger via `SPECMAKE_TRUSTED_LEDGER` and recomputes admission from the base-owned decision. A self-written JSON decision file, old authorization environment variable or candidate-provided ledger cannot grant authority or replace normal verification. Missing external ledger authority stays pending; recover by obtaining a controller-produced ledger for the exact candidate tree, never by adding a candidate ledger or bypass flag.
- See [examples/evidence-guidance](examples/evidence-guidance/README.md) for a small runnable project demonstrating a green classifier unit test alongside an open mutation-execution claim.

## Semantic graph

Use [property validators](documentation/revalidation.md) in 0.11 to plan checks and distinguish counterexamples from inconclusive results.

Use [controlled repair](documentation/controlled-repair.md) in 0.12 for trusted implementation candidates. After syncing the managed procedures, ask `$specmake-repair` to prepare a preview for an approved rule.

Use [specification-driven comparison](documentation/comparison.md) in 0.13 to generate abstract cases from a contract, check current or replacement implementations and replay individual disagreements.

See [SpecMake checking its own engine](documentation/self-hosting.md) for a complete in-repository example of auditing, executable contracts and staged repair.

See the [0.14 graph guide](documentation/semantic-graph.md) for typed links, region anchors, snapshot comparisons, the optional Python provider, public traces and trusted repair trials.

## Stable identity reservations

Use the optional offline identity workflow before adding new global IDs on parallel branches. `specmake identities collisions BASE HEAD` reports cross-branch declarations and reviewed historical proposals; `specmake identities reserve` previews a ledger-only change without writing files or refs; `specmake identities check` preflights candidate additions against an unchanged authority ledger. See [identity reservations](documentation/identity-reservations.md) for the coordinator workflow, Git compare-and-swap discipline, ledger transition check and legacy advisory behaviour. No new hook or index gate is enabled.

## Project mutation evidence

Register project-owned mutation and evaluation commands with a reviewed policy to configure optional campaigns. Use `specmake mutation run --base BASE --execution-receipt PATH` to prioritize tests from validated runtime evidence (`--full-tests` for a complete test-discovery reference replay), and supply independent pinned approval material outside the candidate tree for policy transitions. See [mutation campaigns](documentation/mutation-testing.md) for the version 2 protocol, changed-subject families and functions, fault-history migrations, staged execution and explicit receipt validation. Mutation receipts are optional and ordinary hooks and CI do not evaluate them.
