# Engine correctness contract

## FM-11 Decisions, observations and fault detection

Proposed contract for FR-27. Fix the contract version, target and explicit environment. Let S be an immutable domain snapshot, A a typed action, and D(S,A) a decision containing the next logical state, observations and proposed effects, or a tagged rejection or unknown outcome with a reason. Effects describe intentions. A separate executor validates write preconditions and performs authorized effects.

    S_before = value(S) before D
    value(S) after D = S_before
    D(S,A) = D(copy(S),A) under the same explicit inputs
    external_writes(D) = ∅

An alias to a mutable child is part of the input. Freezing only the outer record does not establish preservation. Internal work lists are permissible when they cannot escape or change the caller's state. Rejected, unresolved or stale proposals must authorize no writes.

For each declared finite history h, apply the same external actions to an engine and an independent model, each starting from its own copy of the initial fixture. Let E(p) denote the warm engine observation after prefix p. Let M(p) be the allowed observations computed from the rules and independent model state. Include the empty prefix.

    for every p in prefixes(h), normalize(E(p)) ∈ M(p)

Compare actual reads including negative reads, values, evidence applicability, review eligibility, planned writes and rejection reasons as relevant to the action. Preserve observable order and distinguish known absence from failed lookup. Normalize only declared incidental differences. A missing model answer makes the comparison inconclusive. The model must not call the production selector, validity predicate or planner to compute its expected answer. A cold run of the same algorithm is a useful additional check.

| Domain | Required observation | Fault that must be distinguishable |
|---|---|---|
| Propagation | Replace the read set after recomputation even if the value is equal | Retain the former branch on equal output |
| Evidence | A changed review input invalidates the old decision, even after a passing rerun | Accept any nonblank previous approval |
| Repair | A changed base invalidates a preview. Reapplying an already satisfied plan proposes no further edits | Ignore the base check or repeat a completed write |

For each check c and isolated, single-change mutant m, require c to pass on the unmodified baseline under the same conditions. Count a detection only when the mutant violates the intended assertion or produces the targeted static diagnostic. Record a concrete witness. A timeout, broken fixture, missing checker or unrelated crash is inconclusive. A surviving applicable mutant is a gap until independently explained. Require justification for equivalence within the stated domain.

    detected(c,m) = baseline_pass(c) AND intended_failure(c,m)
    detected_any(m) = exists c with detected(c,m)

Report per-check results and the number of distinct detected faults. For comparable non-equivalent mutants with conclusive results, report detected and surviving counts with their denominator. Report invalid, equivalent and inconclusive cases separately. An empty denominator has no score. A passing run over a finite set is evidence only for that set.
