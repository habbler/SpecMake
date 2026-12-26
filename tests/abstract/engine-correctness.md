# Acceptance for the Python engine

## AC-28 Demonstrate practical fault detection

Planned acceptance cases for FR-27. Record revision, tools, target, commands, declared bounds, baseline results and assumptions. Run the existing suite and both core validators before and after the change. Use disposable fixtures for mutations and replay. No production fault or changed expected result may remain in the checkout.

| Case | Action and distinguishing control | Required evidence |
|---|---|---|
| Typed boundaries | Run the selected strict checker on migrated interfaces. In a negative fixture swap incompatible ID roles or omit an outcome. Pass a malformed external record separately. | Clean positive check, intended diagnostic and explicit runtime rejection. List unchecked exceptions. |
| Pure decisions | Repeat a decision with equal snapshots, including a shared nested value. Deny external I/O during the decision. Exercise the real adapter separately. | Same result, unchanged inputs and no attempted external effects. Identify the owner of the actual write and the failure path. |
| Propagation | Start with A and B equal to 7, read A, switch to B, then change B to 8. Also try removing B and a failed lookup. | Observe the new read set at the switch and 8 at the next step. Distinguish absence from unknown. Kill the stale-read mutant. |
| Removed link | Delete an accepted dependency without changing either endpoint. Compare the selected target with an unrelated one. | Report the orphan and recheck the former consumer only for the affected target. |
| Membership | Retire the only function in a complete collection, then delete its retired declaration. | The set becomes known empty on retirement. Deletion causes no second membership change. |
| Negative read | Ask whether an absent node exists, introduce an unmatched provider pattern, then restore coverage. | The answer changes from false to unknown and back. Recheck the consumer on both transitions and request a wider check while incomplete. |
| Evidence | Approve a passing claim, change a reviewed input and rerun successfully. Compare with unchanged inputs and with a separate fresh review. | Prior review is stale only in the changed case. Rerunning cannot renew it. Kill the obsolete-approval mutant. |
| Repair | Preview a write, edit the base, then attempt the stale preview. In a clean control apply a valid preview and plan again. | No stale write, a successful control and an empty second plan. Kill the missing-base-check mutant. |

Generate bounded variations of the histories, including empty sequences and repeated actions. Compare each prefix with the independent model. Shrink a detected failure by removing actions and simplifying data while preserving the same discrepancy and valid preconditions. Save the initial state, actions, first divergent observation, expected and actual results and replay command. Replay in a clean checkout without the generator or original seed. Confirm that the fixture passes on the correct version and detects the isolated defect.

Publish a fault-by-check table for the three behavioral mutants. Require detection of all three by an intended check. Show which were already caught by the baseline suite and which required additional checks. Simulate an unavailable checker and confirm it earns no detection credit. Record the time and added dependencies alongside the results. Keep surviving or unexplained faults visible for review.
