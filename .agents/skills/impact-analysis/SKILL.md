---
name: impact-analysis
description: Trace a proposed change through SpecMake dependencies and target projections before editing.
---

Compare scope with reverse impact paths. Report unknown classifications without edits. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Work read-only. Identify changed IDs and old and new projected values. Run the bootstrap plan for worktree changes. For hypothetical edits reason from the supplied delta. Use the complete inventory or freshly indexed SQLite trace table. Follow producer to consumer with a visited set. Check collection membership, missing inputs and target components outside declared links.

Classify each path as unchanged, revalidate, regenerate or unresolved. Explain where equality stops propagation. A body-only edit may spare a title consumer while affecting the inventory. Missing graph edges are not evidence of safety.

Return a table of target, path of IDs, reason, action and confidence. Separate observed report drift from predictions.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- For a named decision try `specmake graph reads profileBinding` with the local binding and follow branch-specific reads.
- Use `specmake graph reads NAME` to check absence and collection reads before ruling out an impact.
- Use `specmake relevance change.json` to separate partial matches from throughout matches and list missing classifications.
- Use `specmake graph why COMPONENT CLAUSE --model --text` with a model identity such as `model:component:Ledger` and a clause. Check the process pairing before broadening scope.
