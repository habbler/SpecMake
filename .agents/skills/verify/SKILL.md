---
name: verify
description: Assess practical correctness and evidence for a requirement or patch. Choose proportionate type checks, independent tests and stronger verification, and explain what remains unknown.
---

Compare the static test preview with the brief and explain unlinked tests and fallback before any authorized run. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

# Assess correctness for a specific claim

Read project instructions and any adjacent contract. Identify the clause, revision, target, assumptions, key failure and acceptable cost. Inspect the diff, changed tests and expected values. In read-only mode inspect existing evidence and run only permitted non-writing checks. Do not repair the subject or approve a claim during assessment.

## Choose checks by failure mode

| Risk | Start with | Escalate when justified |
|---|---|---|
| Swapped IDs, missing fields, impossible states | Typed interfaces, tagged outcomes, exhaustive matches, runtime validation at ingress | Stronger domain types or checked schemas for repeated errors |
| Wrong rule or boundary | Independent examples on both sides | Generated properties or a small reference calculation |
| Stale cache, ordering, retries | Replay an edit or event history against a fresh model | Stateful generation and shrinking |
| Weak test suite | Challenge one assertion with an isolated realistic mutation | Broader mutation runs if survivors expose gaps |
| Rare arithmetic branch | Small bounded enumeration | Optional SMT-assisted search on a deterministic predicate |
| Critical invariant over unbounded inputs | State the quantifiers and assumptions | Independent proof or model checking with explicit bounds |

Use the least costly combination that addresses the actual risk. Prefer simple modules, explicit effects and the existing toolchain. Justify any new dependency with a missed fault or assurance requirement, maintenance cost and fallback. An ordinary unit test may settle a fixed regression. An unbounded safety claim can require substantially stronger evidence.

For Python start at public interfaces with typed signatures and the configured Pyright or mypy checks. Prefer frozen records for immutable values, distinct ID types and exhaustive variants where useful. Annotations alone do not validate JSON. In Haskell use compiler warnings, domain types and exhaustive patterns. In ABAP use typed signatures, syntax checks, ATC and ABAP Unit where available. In other languages use equivalent compiler, schema and test facilities. Record missing access. Keep development tools optional unless the project already requires them.

## Check and explain the evidence

Run `specmake check` before rebuilding so drift remains visible. Inspect validator scope and commands first. Use `specmake next FR-ID` (or `--json`) to inspect opt-in behavioural claims, separate a passing mapped unit test from missing or unauthenticated end-to-end execution, and identify the next prerequisite step without importing or executing candidate code. Authorize execution separately in an isolated trusted checkout and leave ambiguous, disputed or unverified claims pending. In a trusted checkout, when receipt updates are intended, use `specmake verify ID` or `specmake verify --affected`. Repeat recovery checks with an isolated cache in a temporary copy. Check applicability after input, target, dependency or tool changes. Use `specmake review FR-ID` with the actual requirement ID to inspect pending reviews. Keep acceptance separate from reruns.

For each claim give the observation, command or existing receipt, scope, outcome and limitation. Separate a type check, sampled test, bounded exhaustive check and proof. Include expected versus actual values and the shortest replay for failures. A missing tool, timeout or skipped target remains unknown. A passing alternative does not discharge a required missing check. Explain what new evidence would change the verdict.

## Review a changed digest

Read the previous decision and follow every applicable item in the review preview. Identify the changed inputs and inspect their impact on the expected outcome. Without a comparable baseline, review the whole claim. Check changed mappings for lost coverage and compare boundary behaviour before and after the edit. For a wider check, inspect shared inputs and run the complete verification procedure. A passing rerun alone cannot renew a review. Leave unresolved claims pending. When authorised to accept a semantic suite decision, cite a listed acceptance ID and exact check name and explain the observation. Never bulk-accept stale decisions. Use `specmake review FR-XX` to inspect baseline differences even on `retained` claims (which are distinguished from direct `current` approvals). Use `specmake shared-review --summary` to inspect proposed shared transitions. Record a named group only after independent evidence review and leave every consumer with residual changes or unresolved evidence pending. Use joint review for interacting transitions. When a shared CLI binding group has changed, preview with `specmake shared-review --baseline REV` (repeatable for bifurcated cohorts) using pinned original accepted declaration snapshots. Authenticate every original entry and leave removed or modified dependencies pending. Use `specmake shared-review --compact --accept TOKEN` to prune unreferenced replay payloads while keeping lightweight decision metadata.

## Feature guidance


Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- Use `specmake compare NAME` with a trusted differential validator and report any counterexample.
- Preview shared preservation with `specmake shared-review --baseline REV`; inspect original approvals, exact roles and consumer witnesses before a decision.
- Use `specmake revalidate` to identify stale evidence. Inspect changed inputs and rerun checks before a review decision.
- Consult `specmake revalidate --help` for scoped revalidation options and report conservative fallback separately.
- In a trusted framework checkout run `python3 tools/property_checks.py --replay` and keep failing examples for regression.
- Inspect `specmake test --change change.json --list` before executing selected tests. Distinguish full discovery from a focused run.
- From a trusted framework controller run `specmake assess --baseline BASE --candidate TIP` on pinned commits and investigate regressions or unknowns before acceptance. Never let a candidate certify itself.
- Run `specmake next FR-ID` in read-only mode to separate green mapped unit tests from unproven opt-in behavioural claims, inspect missing or disputed premises, and authorize any execution step separately.
- Use `specmake next FR-ID --target TARGET` to verify end-to-end behavioural provenance, completion accounting, per-mutant confirmation and public redaction for a specific target dimension while leaving ambiguous evidence pending.
- Query `specmake next FR-ID --json` for dependency-ordered machine-readable claim verdicts, evidence references and runnable next-action commands without importing candidate tests or modifying workspace state.
- Inspect `specmake next --renewals --baseline REV` against a pinned prior commit to review changed manifest inputs, preservation witnesses and advisory substituted-template or shared-suffix rationale groups without bulk-renewing digests.
- Open a bounded local effort session with `python3 tools/workflow_effort.py start --session demo --scenario current-review --base BASE`, then use `run`, `finish`, `summary`, `export` or explicit `remove` in a trusted checkout; recording never approves work or writes outside ignored `.build/workflow-effort/<session>/`.
- Inspect a short pure projection with `python3 tools/workflow_effort.py summary --session demo`; repeated full plans and per-consumer eligible shared transitions warn with the triggering stage and point to the existing shared-review preview without suppressing work.
- Replay frozen shared, guidance, typing or collision fixtures with `python3 tools/workflow_effort.py replay --scenario shared --size 10 --variant repeated --record on` and compare the identical `--record off` control; expected failures remain visible and unknown coverage cannot support a claimed improvement.
- Compare pinned replay observations with `python3 tools/workflow_effort.py compare --base BASE --candidate TIP --reference REF --json`; inspect deterministic rows, coverage, stable findings and obligation previews without automatic acceptance or persistence.
- Use `specmake next --readiness --baseline BASE --json` to inspect trusted behavioural coverage, frozen expectations, rejected faulty controls and versioned `review_required` protected-input reasons for new framework delivery before opening a PR, including advisory repeated-review groups and growth; run from the accepted Git revision without an authorization secret and rely on independent integration review, not candidate self-authorization.
- Use `specmake next --renewals --baseline BASE --json` to inspect added or replacement review-reason passages grouped advisably across individual and shared decisions without rewriting or bulk-renewing reasons.
- Run `python3 tools/record_checks.py` to record the full suite and write disposable per-test timings to `.build/test-timings.json`, and inspect the slowest-tests footer or focused `specmake test` output without treating timings as tracked receipts.
- In a SpecMake framework checkout only, run `python3 tools/typecheck.py` early and again on the final candidate; consumer projects keep their own configured checkers.
- Use `python3 tools/record_checks.py --ordered --plan` to preview deterministic fixture-group ordering before an explicit complete ordered run or diagnostic fail-fast while keeping reference discovery as fallback and receipts unchanged.
