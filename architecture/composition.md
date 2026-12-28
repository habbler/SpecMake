# Composing vocabularies

## ADR-42 Resolve explicit imports before answering scoped questions

For FR-43 and FM-27, use an optional, project-local JSON manifest. Each namespace selects one exact version per composition. Alternate releases can coexist in separate manifests. Validate the entire import DAG and all mapping signatures before returning a view. Keep the existing single-profile registry as the authority for endpoint types. No project code, remote imports, changes to the default graph or persistent merged identities are needed.

A concept reference is namespace@version/local. The manifest owns explicit directional bridges. Equivalence requires equal types and a narrower source may map to a supertype. Equality conditions are a conjunction over a finite context. Reject overlapping current accepted bridges for the same source and destination namespace, even if a particular query would miss the conflict. Disjoint possibilities with missing context yield unknown. No guessed reverse or transitive mappings.

Bind a decision to the mapping declaration and both dependency closures. The digest covers definitions, owners, origins and imported versions. An unrelated namespace cannot change this witness. A changed import within a closure can conservatively expire every dependent bridge. This is preferable to silently translating an old accepted identity. Approval relies on trusted manifest review in Git. A matching digest establishes freshness only. AC-44 challenges this boundary with independent domains and changed versions.
