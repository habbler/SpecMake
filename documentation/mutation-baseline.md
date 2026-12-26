# Which engine faults do existing checks catch?

[Issue #11](https://github.com/habbler/SpecMake/issues/11) · [Decision audit](engine-audit.md) · [Acceptance criteria](../tests/abstract/engine-correctness.md) · [Replay tool](../tools/mutation_baseline.py)

## Follow-up · all 19 selected faults detected

At [c0bcd8d](https://github.com/habbler/SpecMake/commit/c0bcd8dbeae5550f24ff0153b4522e47aab84607) the propagation tests detected **7 of 7** faults, up from 4. The engine already handled all three newly exercised cases. The new tests check explicit results as well as agreement between incremental and clean snapshots.

| Fault | New test | Observation when the fault is present |
|---|---|---|
| P2 | test_removed_edge | Removing an accepted edge without deleting its endpoints loses the orphan. The control also checks the former consumer and an unrelated target. |
| P6 | test_retired_member | Retiring the last function produces unknown instead of a known empty collection. Removing the retired declaration should cause no further membership change. |
| P7 | test_incomplete_absence | A missing provider reports known absence. The control checks false, unknown, then false after recovery, with rechecks on both changes. |

The same tree was tested against the complete fault list. Each fault received the same 18 focused tests in one copy and both validators in a separate copy. Both unmodified controls passed. The full 129-test suite passed separately on the clean engine.

| Domain | Original detections | Focused tests | Core validator | Distinct detections now |
|---|---:|---|---|---:|
| Propagation | 4/7 | P1–P7 | None | 7/7 |
| Evidence | 4/7 | E1, E3–E7 | E1, E2 | 7/7 |
| Repair | 2/5 | R1–R5 | None | 5/5 |
| Total | 10/19 | 18 | 2 | 19/19 |

E1 was detected twice and counted once. Only the core validator distinguished E2, returning current instead of the expected stale for a blank reason. The bindings check passed throughout. No timeouts, missing cases or incidental failures earned credit. E6 now targets the shared receipt predicate. R5 now affects every staged copy. The result measures this hand-selected set, not general defect detection. Generated histories and independent models remain open under [AC-28](../tests/abstract/engine-correctness.md).

### Replay the follow-up

Run both commands from a checkout containing this revision. The focused list uses tests added after the original baseline. Keep the default full-suite mode for that older revision.

```sh
rev=c0bcd8dbeae5550f24ff0153b4522e47aab84607
python3 tools/mutation_baseline.py --ref "$rev" --checks focused --jobs 5 > ../focused.jsonl
python3 tools/mutation_baseline.py --ref "$rev" --checks validators --jobs 2 > ../validators.jsonl
```

With Python 3.12.16, summed trial times including controls were 207 seconds for focused tests and 81 seconds for validators. Parallel trials overlap. Inspect the reported test IDs, assertion messages and validator witnesses before crediting a detection.

## Original baseline

**10 of 19 faults detected, 9 survived.** The unit suite detected 9. The core validator detected 2, one shared with the suite. All three required fault examples were caught (P1, E1, R1). No invalid, equivalent or inconclusive variants were counted. The extra diagnostic signal for R2 is discussed below.

| Domain | Detected | Survived |
|---|---|---|
| Propagation | 4 of 7 | P2, P6, P7 |
| Evidence | 4 of 7 | E4, E6, E7 |
| Repair | 2 of 5 | R2, R4, R5 |

On Python 3.12.16 the unmodified control passed all 118 tests in 81 seconds and both validators in about 5 seconds. Each variant ran all 118 tests. Summed elapsed times including controls were about 29 minutes for the suite runs and 104 seconds for the separate validator runs. Parallel runs overlap. These are local measurements, not CI time guarantees.

## How to repeat the measurement

Use a trusted checkout containing the tool and the [baseline commit](https://github.com/habbler/SpecMake/commit/5b046e3dcd91f771f2c831bb35aec263f4d5eff5). Run from the repository root with Git and Python. The measured tree was `22f934e3d436ff76ecbd28672deb7c9e6cceb018`. The two invocations use separate copies so running validators cannot refresh the evidence seen by unit tests.

```sh
base=5b046e3dcd91f771f2c831bb35aec263f4d5eff5
python3 tools/mutation_baseline.py --ref "$base" --jobs 6 > ../tests.jsonl
python3 tools/mutation_baseline.py --ref "$base" --checks validators --jobs 2 > ../validators.jsonl
```

Append case IDs such as `P1 E1 R1` before redirection for a subset. Default concurrency is one. Each run exports the committed tree with Git, runs an unmodified control first, then makes one literal edit in a fresh temporary copy per case. It requires a unique match and compilable Python. The copies execute trusted project code and have access to the host. No product dependency or mutation framework is required.

The first JSON line identifies the environment. Later lines give outcomes, test IDs and diagnostics or validator results and a witness. Exit zero means the collection completed. Read every `review` entry. A failed control, changed test count, invalid substitution or timeout makes the run incomplete. The timeout is 300 seconds per check invocation. Revisit the literal substitutions when code moves. Never silently drop a case whose anchor no longer matches.

## Interpretation

Count a fault once if at least one check that passed on the control failed for the intended reason. A dash means no credited detection. The unit column uses test module and method names with the common `test_` prefixes omitted. The validator columns refer to separate runs of `specmake verify FR-26`. The bindings validator checks trace links. It passed for every variant. The core validator compares finite FM-10 examples.

| ID | Isolated change | Unit detection | Core | Distinguishing observation |
|---|---|---|---|---|
| P1 | Keep old active reads on equal output | revalidation.switch | — | After switching and editing the inactive source, active_changed remains true. |
| P2 | Compare only edges present after an edit | — | — | Delete the accepted contract edge outright. It vanishes from orphaned_links. Changing standing still works. |
| P3 | Ignore unchanged unknown query outputs | queries.collection | — | Comparing the incomplete snapshot to itself no longer requests wider checking. |
| P4 | Stop rechecks at immediate consumers | incremental.diamond, semantic.property_reads | — | D is missing from the transitive recheck set. |
| P5 | Compare branch values with Python equality | queries.switch | — | Integer 1 selects A instead of B when the condition expects Boolean true. |
| P6 | Include retired members | — | — | One retired Function turns a known empty collection into unknown. |
| P7 | Treat missing nodes as absent despite diagnostics | — | — | Existence of X becomes known false on an incomplete graph. |
| E1 | Accept a nonblank review for another token | Eight tests listed below | old-review | Old approval remains current after a contract edit and successful rerun. |
| E2 | Accept a whitespace-only reason | — | blank | A current token with two spaces earns current instead of stale. |
| E3 | Ignore open obligations in readiness | development.blocker | — | A blocked requirement stays verified. |
| E4 | Exclude validator version from the file fingerprint | — | — | Bump an ordinary validator from version 1 to 2. Its previous pass remains current. |
| E5 | Convert a timeout or launch error to success | adoption.unknown, controlled.unavailable, revalidation.unknown | — | A timed-out checker returns success and unavailable checks can authorize repair. |
| E6 | Allow a Boolean exit code in semantic receipts | — | — | False is accepted as integer zero and unknown becomes passed. |
| E7 | Accept a witness with equal expected and actual values | — | — | Exit 1 and a reported disagreement of 1 versus 1 turn unknown into failed. |
| R1 | Ignore stale preview token | controlled.obsolete | — | A base edit after preview no longer raises the stale rejection. |
| R2 | Skip workspace snapshot comparison after validation | Diagnostic only | — | A concurrent unrelated file creation allows the original patch to be applied. |
| R3 | Skip evidence that each replacement is necessary | controlled.posting, controlled.unnecessary | — | An unnecessary change no longer raises the preservation error. |
| R4 | Skip rereading the candidate | — | — | Edit the proposed limit from 5 to 6 inside the permitted region during validation. The earlier patch is applied. |
| R5 | Ignore staged side effects | — | — | Creating an extra file in the final staging copy no longer stops application. |

E1 was caught by adoption.one_cent, adoption.review_boundary, development.acceptance_and_mapping, development.record_refresh_cannot_approve, development.released_needs_review, development.stale, revalidation.boundary and revalidation.oracle.

### Why failing runs alone would mislead

* Six Bootstrap tests (body, edited_report, handbook_only, recover, targets and title) noticed generated report drift when source changed. They cannot distinguish a correct source edit from a behavioral defect. No credit.
* selfhost.drill injects its own old-review fault. E1 breaks its text anchor. With E2 it fails to obtain its expected witness. Neither error counts. The separate core validator returned the intended counterexamples for both.
* R2 changed the rejection message in controlled.during_checks. The fixture overwrites a protected file, so a second guard still rejected the operation because the markers disappeared. This detects a change in diagnosis but does not demonstrate acceptance of stale work. The table uses the stricter behavioral criterion.

### How to distinguish the survivors

I separately compared original and changed functions in disposable fixtures after selecting the fault set. These probes establish observable differences and earn no baseline credit. Use them as starting points for independent regression tests.

* In the Queries fixture, remove the first edge between snapshots (P2). For P6 use a membership read with a single retired Function. For P7 use an existence read of an absent node with a nonempty diagnostics list. Check the returned state as well as the value.
* In Adoption, verify with an explicit unit validator version, then change only that version (E4). At the semantic predicate boundary use a matching receipt with Boolean false as exit status (E6). For E7 give verdict a completed process with exit 1 and a disagreement whose input, expected and actual are all 1.
* In the Controlled posting fixture obtain a valid preview. Wrap run_checks so it calls the real checks, then edits only the indicated location during the after stage. Create an unrelated workspace file (R2), change the external candidate (R4), or create an unrelated staged file (R5). The original rejects each. The corresponding mutant reports applied. Check the destination bytes as well as the rejection on future runs.

## What to do next

First pin down the [inconsistent receipt on the original engine](engine-audit.md#first-finding-worth-reproducing). Pair that case with E4, E6 and E7 when defining the evidence interface. Add the three repair guards as separate histories so one guard cannot hide another. Keep the impact cases separate from evidence reuse. Compare the same fault IDs before and after each change. Retain the original controls and explain any retired or replaced cases.

This is the 11.2 baseline. It covers selected faults in Python only. It does not estimate the probability of real bugs. It does not implement strict typing, independent generated histories, shrinking or the remaining AC-28 acceptance work. FR-27 remains proposed.

## Repair follow-up for issue #11

The original baseline above remains unchanged. In a separate focused run, the 15 tests in [test_controlled.py](../tests/python/test_controlled.py) passed on the updated engine and detected **all five repair faults** in separate copies. The baseline detected two. This comparison covers the repair subset only.

| Fault | Behavioral detection after the change |
|---|---|
| R1 | test_obsolete still rejects a changed preview base. |
| R2 | test_workspace_addition creates notes.txt during final validation. Without the workspace check, application succeeds. No destination marker changes. |
| R3 | test_posting and test_unnecessary still reject unjustified replacements. |
| R4 | test_candidate_edit changes the external proposal from 5 to 6 inside the permitted region. Without the reread, the old proposal is applied. |
| R5 | test_staged_writes runs a real checker that leaves an extra file. Removing the shared guard permits application in each of four trials, including the original final-stage case. |

The new R5 test also revealed a defect in the unmodified engine at [da204fe](https://github.com/habbler/SpecMake/commit/da204fec96248199a022604962b13ce8e64d4414). It accepted side effects in the base and both omission copies while rejecting them in the complete candidate. The same check now protects all stages. Each trial starts from a fresh project with a clean preview. Rejection must preserve the workspace including any concurrent edit. The valid posting case still checks for an empty second plan.

To repeat the checks from a checkout containing this change, run the focused control or use the existing replay tool for full-suite trials. The latter also reports incidental generated-report failures, which receive no detection credit.

```sh
python3 -m unittest discover -s tests/python -p test_controlled.py
python3 tools/mutation_baseline.py R1 R2 R3 R4 R5 > ../repair-trials.jsonl
```
