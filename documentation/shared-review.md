# Shared preservation review evidence

Issue [#35](https://github.com/habbler/SpecMake/issues/35) calls for preservation within FM-29's existing evidence boundary before region precision. The initial implementation retained original decisions and accepted only exact reviewed shared or validator transitions. The refinement below admits exact reviewed implementation transitions and authenticated additive bindings, while changed semantic obligations, components and tests remain residual. A cumulative group requires an explicit joint review. The stored review's Git history carries the project authority and the explicit evidence reference.

## Historical fixture

Read `metadata/provenance/reviews.json` from each pinned revision using `git show REV:metadata/provenance/reviews.json`. Compare entries by the union of keys, retaining both digests and absent values. The observed counts were:

| Baseline | Candidate | Changed claims | Distinct key sets | Distinct full entry sets |
| --- | --- | ---: | ---: | ---: |
| f1fc5e2 | 08fc7db | 39 | 15 | 38 |
| 08fc7db | 1abfbda | 20 | 4 | 4 |
| 1abfbda | eb7d754 | 39 | 16 | 18 |

For the middle comparison the bindings validator and its mutation.py input are the sole changes for 11 claims. Seven have direct implementation changes alone, one has both roles, and one additionally has the core validator role. A bindings group therefore has 13 consumers and at most 11 with no residual difference. FR-21 in the first comparison has separate CLI and handbook implementation entries and grouped bindings as well as shared workflow entries. A workflow decision leaves the other entries outstanding.

## Independent fixtures and scale

`test_development.ScopedReview.test_shared_preservation` exercises explicit acceptance, original bytes, stale tokens, semantic residuals, missing execution and revocation. `test_development.ScopedReview.test_shared_preservation_groups` supplies independently constructed 1, 10 and 100 claim manifests and checks exact group membership and residual differences.

A synthetic manifest-only planning measurement (Python 3, wall clock and tracemalloc) yielded one proposed group for 1,000 consumers in 0.16s with 1.54 MiB peak traced allocation and one group for 10,000 consumers in 1.63s with 15.22 MiB peak traced allocation. These are isolated planner measurements. They do not measure project assessment, indexing, execution, admission or a full project benchmark.

Issue [#35](https://github.com/habbler/SpecMake/issues/35) (`OBL-51`) is scoped to this whole-file shared-preservation milestone; sub-file region-level precision, representative 1,000/10,000-requirement full-project benchmarking and coverage-collector readiness are tracked in follow-up issue [#40](https://github.com/habbler/SpecMake/issues/40) (`OBL-52`). The staged framework must pass its existing independent admission rules before this candidate can be published or used for issue #36.

## Obligation receipt refresh

Compared each previously resolved obligation against accepted revision `f1fc5e2b9ab2e00c1b335957f4a54f3a4761ba35`. For all 29 changed receipts, the stored baseline evidence matched the independently indexed baseline. The obligation definition, blockers, questions, cases and evidence IDs were identical. The only changed leaves of the reachable closures were FR-12, FM-29 and AC-10. The shared-preservation additions preserve the former individual-review rules and existing boundary tests.

The refreshed receipts are OBL-01, OBL-02, OBL-03, OBL-05, OBL-06, OBL-08 through OBL-11, OBL-20 through OBL-27, OBL-29 through OBL-38, OBL-48 and OBL-49. OBL-12 and OBL-13 retained their existing receipts and resolved when their blockers cleared. The candidate receipts were previewed with `specmake resolution` in dependency order in a disposable staged-tree copy, where both configured validators and the independent self-hosting drill passed. After transferring the reviewed receipts, all 243 framework tests passed, including the drill, and the full-suite receipt was recorded. No obligation is stale. Contract review decisions remain pending for independent review.


## Refinement using the issue #35 candidate

The candidate itself exposed the original planner's conservative limit. Across 39 stale claims, 134 of 400 changed manifest entries were eligible for grouping and every claim still had a residual. Added explicit whole-file implementation transitions and additive binding proofs without changing the original manifest format. A prior declaration payload must match its original digest and be an exact subset of the new payload. A shared proof may be recovered with `specmake shared-review --baseline f1fc5e2` and is stored once per accepted group. Modified or removed old bindings and changed tests and contract clauses remain pending. A validator's changed subject is eligible in its validator role only when the claim's contract obligation did not itself change.

The refined plan for the candidate shows 271 of 400 entries eligible for grouping and 129 requiring individual consideration. Three explicit joint groups can fully account for nine claims: FR-04, FR-10 and FR-17, FR-05 and FR-13, and FR-15, FR-16, FR-18 and FR-21. The workflow and CLI implementation transitions are still reviewed, with explicit membership and independent evidence. FR-12 and the remaining claims require review of their residual differences. No decision for the actual candidate has been recorded by the planner.

The independent fixtures check authenticated baseline recovery, preservation after copying to a snapshot without Git, invalid proof rejection, modified and removed dependencies, protected non-Python tests, and distinct bindings, core and implementation roles. The new FM-29 and AC-10 additions also changed eight existing obligation receipt closures. Those receipts were previewed against the preceding verified staged snapshot, preserving all original questions, cases, links and evidence IDs.

On the refined candidate, all 245 framework tests and both configured validators passed. In a disposable local clone, three explicit fixture-authority group decisions retained the nine expected original reviews and left 30 pending. The third group also discharged the shared CLI and binding paths for FR-38 while leaving its component decision residual. The original review file was byte-identical after the trial. The trial approvals were confined to the clone.


## Authorized review and safeguards

During review, the original controlled repair region expanded from 11 lines to 210 lines because shared review helpers were placed between the existing markers. Moving those helpers outside the region restored the exact accepted bytes. The strengthened self-hosting drill independently checks that the writable region contains only `review_state`. Its ownership receipt was renewed through an ownership-only repair preview and apply, with both validators passing.

A deterministic simultaneous-writer fixture exposed two successful accept operations against the same plan and a lost decision. Review writes now use a workspace SQLite transaction lock and recheck execution inputs, obligation states and both decision stores immediately before publication. AC-10's new race fixture demonstrates that a source edit is refused and only the first of two writers succeeds.

The review compared the candidate against accepted revision `f1fc5e2b9ab2e00c1b335957f4a54f3a4761ba35`. All 241 baseline tests remain present. The original 240 test method bodies are identical, and the original self-hosting drill was strengthened with the writable-region assertion. All 246 tests pass, including the five added shared-review fixtures. Both core and bindings validators pass, the 241 linked functions have no audit errors, and no existing declared node or edge was removed or modified. The 14 new declaration nodes and 15 new edges carry authored FR-12 bindings. Existing relevance dispositions retain their reasons and standing, with reviewed fingerprint changes only.

The independent frozen controller positively assessed the baseline with 10 supported answers of 13, the same three declared residual questions and successful recovery. The disposable pinned full candidate `c12018a777815869a6f97f4a8eccb09aa91da54f` was rejected at the protected-input boundary of the controller's narrow assessment policy. The candidate changes specifications, tests, guidance, CLI and evidence outside that policy. No candidate competency answers or automatic approval are claimed from that assessment. The full diff and independent test observations are the evidence for the explicitly authorized manual contract review below. Region precision and full project-scale benchmarks remain open.

The explicitly authorized review recorded three complete shared decisions retaining nine original approvals and three partial group decisions discharging common transitions for the remaining consumers. Thirty individual decisions cite their own acceptance cases and exact independent checks and explain the residuals. The nine retained approval records were kept byte-identical. The actual checkout now has zero pending contract reviews and zero stale obligations.
