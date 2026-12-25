# Developing SpecMake

Start with a change to intent or a failing example. Preserve IDs when moving clauses. Add prerequisites in metadata/dependencies/trace.json. Update the abstract cases, implementation and executable tests together where applicable. Run plan, inspect proposed destinations, build, check and run the test suite as described in the README. Review source and generated diffs together. Commit changed receipts alongside outputs. Exclude .build, credentials and model conversations.

For a new report target copy targets/catalog.json to a new name and choose a unique output. Change its format and destination together. To retire it, remove the definition, build and review any remaining output before deleting it. A new implementation language needs an adapter and shared acceptance cases. Merely declaring a report does not supply an implementation.

## Milestones and exit criteria

| Stage | Deliverable | Exit criterion |
|---|---|---|
| 0 · present | Self-index and three reports | AC-05, AC-06 and the executable bootstrap tests pass from a fresh checkout |
| 1 | Persistent bindings for unmarked text, resolver and conflict UI | AC-01 including ambiguous copies and shallow history |
| 2 | Tracked projections, query membership, versioned receipts and explanation paths | AC-02 plus equality of warm and cold plans |
| 3 | Isolated generation, independent validation and bounded repair | AC-03 including concurrent edit rejection |
| 4 | Composable targets and differential testing | AC-04 with two independent executable implementations |
| 5 | Replace the bootstrap | Both engines agree on normalized plans and evidence for the same fixture history |

[Abstract acceptance cases](tests/abstract/acceptance.md) describe future tests as well as today's subset. Measure unnecessary writes, missed invalidations, ambiguous relocations, validator outcomes and elapsed work against a full rebuild. An optimization that misses one required check fails the comparison.

Open choices include the formal language, scheduler, confidence thresholds for anonymous anchors, and how to represent repository-wide constraints efficiently. Record decisions with alternatives and a counterexample where the choice would be inappropriate.
