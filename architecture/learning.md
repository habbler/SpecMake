# Ontology revision

## ADR-41 Separate proposals from the accepted Git snapshot

FR-42 uses the existing historical projection and validators. Read accepted files into a temporary directory, generate owner observations from actual implementation and test links, and compare them alongside external observations. A candidate is tested against the original state in isolation. Chaining unreviewed candidates would let one suggestion validate another. Registry, mapping, classification, rule and capability checks supply structural evidence only.

Bind each disposition to the exact canonical observation set and the content of the accepted snapshot, excluding its decision ledger. Pin the interpreter profile and installed operation versions as well. This conservative policy can reopen review after an unrelated edit. A changed premise must never silently reuse the old approval.

The selected Git history is the trust boundary. The project must authenticate maintainers and protect its review files outside SpecMake. The reader checks first-parent append history, prior reviewer authorization and separation from providers. A reviewer label alone cannot authenticate a person. A positive result is eligibility for a separate admission step. The reader never applies a proposal, runs project code or replaces the accepted graph.
