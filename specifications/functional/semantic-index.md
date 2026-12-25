# Identity, queries and extraction

M0 proposal for review. The examples describe expected behavior.

## FR-17 Bind external identities to regions

Proposed. Attach a stable ID to one or more ordered regions without changing the source. Record each role and ordinal. Resolve against a named revision using ARCH-04 and ARCH-05. Expose candidate spans and reasons. Require explicit lineage for split or merge. Preserve a tombstone for a retired ID. An incomplete required region prevents resolution of the whole subject.

## FR-18 Query a bounded graph

Proposed. Answer scoped trace, gap, contradiction and revision queries with witnesses. Accept revision, target, edge types, standing, direction and depth. Return stable IDs, paths, observations and completeness. Distinguish an empty complete answer from an unavailable, limited or partial answer. Explain any filter that hid relevant results. Keep accepted facts queryable without a provider.

## FR-21 Extract Python observations

Proposed. Discover Python definitions, signatures, assertions, imports and statically resolvable calls without executing the program. Emit candidates with source revision and extraction method. Preserve ambiguity in aliases and dynamic dispatch. A syntax error invalidates any cached claim of completeness for that file. Keep manually reviewed links intact and flag inconsistent observations.
