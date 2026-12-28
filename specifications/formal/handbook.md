# Public handbook

## FM-30 Requirement navigation

Let F be the set of indexed functional requirement IDs. Let G contain IDs with a matching usage section in the selected trusted template under RULE-04. Emit exactly one usage link in the article for each member of F ∩ G, targeting that member's section. Emit none for F minus G. Clause bodies cannot supply trusted sections.

For the framework handbook, G must equal the requirements with working features (in progress, implemented, verified or released). Each destination must be unique across all emitted handbook pages, contain an example and link back to its own requirement using a relative path when on another page. Mark partial coverage explicitly. Navigation is independent of test success and confers no acceptance.
