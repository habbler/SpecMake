# Change, evidence and repair

M0 proposal for review. The examples describe expected behavior.

## FR-19 Declare what a dependency consumes

Proposed. Associate each consuming edge with versioned observations and target scope. Represent value, membership, absence, location, interface, behavioral claim and environmental reads. Observe the selector definition as well as the result. Unspecified reads require a whole-artifact fallback and an explicit uncertainty marker where scope is incomplete.

## FR-20 Maintain an equivalent incremental index

Proposed. Update changed facts while preserving incoming links from unchanged consumers. Classify additions, deletions, location, syntax, interface, behavior and evidence changes separately. Invalidate negative queries as well as positive matches. Fall back to a clean index when provider identity or cache compatibility is uncertain. Reject a partial generation as a complete replacement.

## FR-23 Revalidate and justify each cutoff

Proposed. Propagate uncertainty until every consumed observation has an adequate current justification. Return retain, recheck, repair or request decision with the deciding edge and old and new premises. Refresh the read set even if the answer is unchanged. Record a disagreement separately from an unavailable check. Preserve the independent review gate for verified and released requirements.

## FR-24 Bound a repair by affected claims

Proposed. Plan a minimal reviewable repair across affected targets with independent validation. Show changed claims, protected regions, dependencies, target owners, acceptance examples and write preconditions. Stage candidates outside the accepted tree. Refuse an obsolete base, a weakened oracle or an unverified required result. Preserve accepted decisions outside the authorized change.
