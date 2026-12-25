# Agent workflows

## RULE-03 Versioned skill contracts

A repository skill pairs Codex instructions in SKILL.md with a SpecMake contract in contract.json. These are development procedures. The bootstrap indexes them and checks their structure. It does not execute natural-language rules, enforce a sandbox or certify their conclusions.

The directory name, frontmatter name and contract name agree. Each contract declares a stable SK ID and positive integer version. The corresponding procedure has the same numeric suffix with prefix PROC. Increment version when the procedure's obligations or behaviour change. Git records exact revisions, including editorial edits.

The requires list names existing specification or design IDs. Inputs and outputs describe logical artifacts. Validators name checks the operator must perform or explicitly mark unverified. Preserves lists invariants. These lists are declarative and grant no filesystem permissions. The bootstrap derives SK → requirements and PROC → SK edges. Keep those edges out of the manual trace map. A future scheduler must observe both file digests, actual reads and applicable target dimensions before reusing a result.

For example, invoke `$impact-analysis` on a proposed change to FR-02. Expect a read-only account of affected anchors and AC-01, with any uncertain code links identified. Then use `$generate-tests` for the ambiguous-copy case. Use `$verify` to distinguish a designed scenario from an executable test.

When adding a skill, choose unused IDs, provide a concrete trigger, define its exit evidence and include a case where automatic action would be wrong. Build both reports and run the test suite. For behavioural evaluation, give the workflow a positive fixture and a confusable negative fixture, then inspect its result against the contract. Structural validation alone cannot measure agent performance.
