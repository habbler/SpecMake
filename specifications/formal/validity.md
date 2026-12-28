# Validity and propagation

M0 proposal for review. The examples describe expected behavior.

## FM-07 Classify observations conservatively

Proposed. For observation q in FM-01, define obs(q,s) as value with type and version, explicit absence, or unknown with cause. Compare old and new results only under matching query semantics, target and assumptions. Two comparable values with the same canonical representation are equal for q. Two known absences are equal for q. A member appearing after absence is a change. Unknown compared with anything is unknown, even another timeout.

For a property requiring semantic equivalence, equality means equality under the declared assurance policy. Unchanged signatures do not establish equal behavior. In the exact ledger a formatting-only move can preserve the predicate while changing its locator. A tolerance of one cent changes the outcome for 99 against 100. At 100 against 100 both predicates agree, making that witness insufficient.

## FM-08 Recompute to a safe stopping point

Proposed. Start from changed, unknown or removed observations and changed edge sets. Use the union of old and candidate reverse reads so a removed dependency is visible. Mark a consumer pending if any required read is changed or unknown. If a scope is incomplete, include the broader enclosing check. Process affected components in dependency order. A recomputation replaces its full read set, including negative reads.

    stop(e) = equal(consumed projection on e)
              and adequate current evidence for that projection
              and no unresolved premise needed by e

Stop only along that edge. Another incoming change may still require work. A diamond with one unchanged arm and one changed arm must reconsider its join. For recursive structural components, accumulate a finite set of pending IDs until stable. For non-monotone execution cycles without a declared evaluator, return unknown and an obligation. A justification cycle cannot establish a claim. Use a configured retry bound for unstable providers. On exhaustion preserve the prior accepted tree and return unknown.

## FM-09 Separate applicability from acceptance

Proposed. For a claim c at snapshot s, let R be the required evidence set under its assurance policy. Let B be its blocking obligations. An acceptance decision refers to the current review boundary defined by FR-12. For a verified or released claim require:

    eligible(c,s) = resolved(c,s) and R is nonempty
                    and every e in R is current under FM-01
                    and every blocker in B is resolved
                    and a reasoned decision matches the review boundary
                    and no unresolved contradictory witness applies

A failing distinguishing case refutes the scoped claim. Missing proof, a validator timeout or an out-of-date review leaves eligibility unestablished. A fresh pass on an old exact-balance test cannot approve a different tolerance. This predicate governs promotion. It does not purport to decide equivalence of arbitrary programs.

## FM-44 Target runtime compatibility and provenance

For a claim validator targeting environment E under FM-01, separate the static claim basis (protocol, validator definition and inputs, claim, subject, target, vocabulary, links, query definitions, observations and static prerequisite claim digests) from the execution runtime descriptor. Bind contract review manifests under FM-29 to the static claim basis so switching compatible execution interpreters does not invalidate human review of unchanged rules and sources.

Select the execution runtime descriptor from the validator's declared `runtime` policy (`compatible`, `minor` or `exact`) and target toolchain rather than unconditionally hashing SpecMake's host Python build string:

1. When the validator targets Python or invokes `{python}`, `compatible` requires an active Python interpreter meeting the project's supported floor (`>= 3.10`) and binds that declared floor in the receipt basis while recording `[cache_tag, version, platform]` as non-key provenance (`recorded_runtime`); `minor` binds `[implementation, major.minor]`; `exact` binds `[cache_tag, version, platform]`.
2. When the validator targets a non-Python toolchain without `{python}`, bind the target identifier and declared validator/adapter versions rather than SpecMake's host Python runtime, keeping per-target receipts independent across host Python upgrades.
3. Malformed provenance or an active runtime outside the declared policy yields `unknown` or blocked problems. When a receipt is `stale` solely because the execution runtime descriptor changed while all static claim basis fields match, report an explicit runtime mismatch naming the recorded and active runtimes.
