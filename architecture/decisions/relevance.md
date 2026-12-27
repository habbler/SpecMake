# Context and verification

## ADR-33 Share a finite model across briefs, views and focused checks

Represent feasible contexts explicitly to avoid a Cartesian product that includes impossible combinations. Resolve per-axis membership once and use set operations for both clauses and changes. This approach costs model maintenance and would be unsuitable for an unbounded dimension such as all transaction amounts. Scope inference from prose remains a separate decision.

Keep execution separate from relevance compilation. Reuse the static unittest inventory and the semantic links used for development reports. Allow additional artifact targets only in the focused projection. A disposable runner checks selected IDs without replacing the evidence recorder. A global fingerprint cannot justify reusing an unchanged test's last result across arbitrary edits. Use the complete suite for certification.
