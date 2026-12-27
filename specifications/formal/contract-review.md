# Review decisions

## FM-29 Contract review inputs

For a semantic suite claim, retain a sorted manifest of the requirement mapping, clause closure including acceptance and prerequisite edges, mapped validator fingerprints, shared inputs, and relevant declarations and files. Select accepted implementation and verification sources for the claim and reachable requirements. Close over accepted calls and imports and declared component membership to a fixed point. A source file is indivisible. Retain unassigned inputs globally. If bindings are incomplete or a dependency is unresolved, use the whole evidence boundary and explain why. Include bootstrap and verification configuration regardless of ownership. A change to an unrelated mapped file alone preserves the scoped review. The suite receipt still observes the full declared boundary.

Hash the manifest with its format version. Compare to the last accepted manifest by entry, including additions and removals. A missing or inconsistent baseline requires fresh review. For semantic suite decisions validate the manifest and require a rationale citing a mapped acceptance case and check. These references establish traceability only. Preview and verification cannot record a decision.
