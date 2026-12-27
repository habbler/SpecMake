# Relevancy adoption contracts

## FM-16 Framework coverage and projections

Let A be the IDs indexed from framework FR, NFR, FM, INV and AC sections, independent of semantic declarations and development stage. Each member must have an explicit properties.relevancy selector list in metadata/semantic.json denoting a nonempty subset of the framework universe in metadata/relevance.json under FM-14. An explicit universal selector requires a recorded justification. Absence means unknown.

For a given revision and selection, use the same context IDs for the brief and both views. Project component containment and directed flows with protocol and payload type into the block view. Project process containment, transitions, guards and participating components into the process view. Preserve identity and direction. Keep accepted evidence and prerequisite edges separate from containment.

## FM-17 Workflow obligations

For each workflow that selects, changes or verifies scope, declare the applicable inputs, outputs and checks in its contract and instructions. Repository and installed copies must agree. Record the revision, selectors, throughout and partial matches, prerequisites, evidence locations and unknowns in the change brief. If scope or model inputs change, recompute before relying on the brief. If selection is unavailable, disclose the gap and retain broader review.

An authoring workflow must account for added, changed and retired IDs and refresh affected views. A read-only inquiry reports gaps without repairing them. Preview tests without executing project code. Apply FM-15 to authorized focused runs and keep full-suite receipts and acceptance decisions independent.

## FM-18 Candidate validity and incremental adoption

Evaluate the candidate tree without unstaged files. Validate the complete model under FM-14, including unique identities, acyclic hierarchies, feasible triples, nonempty selector results, resolved endpoints, typed directed flows and process participants. Reject malformed declarations, dangling references and projections inconsistent with FM-16. Report stable diagnostics ordered by artifact and location.

Let M(T) be the set of IDs in A(T) missing a classification. SpecMake requires M(candidate) empty. In incremental mode require M(candidate) to be a subset of M(base), using the trusted comparison revision. A move retains identity. A count alone would allow a new gap to replace a repaired one. Missing baseline evidence cannot excuse a gap. Invalid declarations never qualify as missing. Apply the same predicate to staged and CI inputs, independently of the Python change filter in FM-12.
