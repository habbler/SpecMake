# Change review

## FR-28 Enforce engine change traceability before commit

A contributor must be able to check staged Python engine changes before creating a commit. Reject new or edited functions without a direct, accepted implementation binding to a mapped framework requirement with a formal contract, an abstract acceptance case and current linked Python test evidence. Example projects and unrelated passing tests confer no coverage. A repair can reuse a sufficient existing contract. Keep historical gaps outside the change visible without making them blockers.

Identify the offending declaration or file and the missing evidence. Read the index independently of unstaged edits and leave both intact. Require the same check in CI against the change base. Do not infer semantic adequacy, human approval or the order of authorship from structural evidence.
