# Review relevance against independent evidence

## FR-35 Detect possible relevance omissions

A maintainer can inspect deterministic, explainable candidates before trusting a scoped brief. Compare declared scope with mapped implementation and test ownership, disjoint requirement dependencies, process participants, named interfaces and their endpoints, textual references and repeated historical co-changes. Show unclassified governed items, including business rules, and missing ownership. Maintain a versioned source-to-component map independent of selectors. Never add applicability merely because of a signal.

## FR-36 Review and invalidate relevance decisions

Expose a stable identity, supporting observations, fingerprint and disposition for each finding. Allow a reviewer to confirm a missing relationship or justify an intentional exclusion. Preserve the reason, detect changed or vanished evidence and require reconsideration. Recomputing a report must not approve or repair anything.

## FR-37 Enforce relevance review before commit

Apply the same review policy to the staged snapshot and CI candidate, including metadata-only edits. Reject unreviewed new discrepancies, unresolved confirmed omissions and obsolete justifications. Permit unchanged unreviewed debt only in incremental adoption against a trusted base. Keep structural checks independent. Apply complete classification and review to SpecMake itself.
