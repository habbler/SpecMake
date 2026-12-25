# Correctness obligations

M0 proposal for review. The examples describe expected behavior.

## INV-01 Rebuild equivalence

Proposed. Compare normalized node and edge identities, properties, evidence states, diagnostics, obligations and planned actions after every edit. Rebuilding must preserve incoming edges even for unchanged consumers. Exercise AC-18.

## INV-02 Endpoint integrity

Proposed. Every active accepted edge has two resolvable endpoints of legal kinds. Preserve a diagnostic for each rejected or incomplete edge. Exercise AC-14.

## INV-03 No silent rebinding

Proposed. A weak or ambiguous match cannot become resolved solely because of source order, proximity or a score. Exercise AC-15.

## INV-04 Attributable inference

Proposed. Each inferred fact identifies its provider, revision, inputs and rule. Reproduce its basis or mark it unknown. Exercise AC-19.

## INV-05 Authority separation

Proposed. A scan, query or report cannot promote a suggestion, resolve a conflict or alter accepted metadata. Exercise AC-14.

## INV-06 Fresh premises

Proposed. Changing a required premise makes dependent evidence inapplicable until applicability is established again. Exercise AC-21.

## INV-07 Independent support

Proposed. Remove external support from a mutually dependent proof pair. Neither claim can justify the other. Exercise AC-21.

## INV-08 Local cutoff

Proposed. An unchanged adequate observation stops work on that edge. Replace its read set and continue along other affected edges. Exercise AC-17.

## INV-09 Cache disposability

Proposed. Deleting every derived table preserves accepted identity, decisions and obligations. Missing optional observations remain explicit. Exercise AC-18.

## INV-10 Idempotent application

Proposed. Replan after applying a valid change once. No further writes are necessary under unchanged inputs. Exercise AC-22.

## INV-11 Preserve accepted work

Proposed. A failed validation or stale write precondition cannot authorize a proposed repair. Report any incomplete recovery explicitly. Exercise AC-22.

## INV-12 Explain every action

Proposed. Every retain, invalidate or defer decision has an input observation, witness path and rule or a specific scope gap. Exercise AC-16.

## INV-13 Review independence

Proposed. Running a validator changes execution evidence only. A changed contract still requires its own applicable review. Exercise AC-21.
