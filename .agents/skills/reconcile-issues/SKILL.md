---
name: reconcile-issues
description: Compare GitHub issues with SpecMake obligations and detect conflicts, missing links or premature closures.
---

Report gaps in the linked scope separately from tracker state. Keep reconciliation read-only. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

Read the adjacent [contract](contract.json), AGENTS.md and ISSUES.md. Use the command forms documented there.

Run github reconcile on a complete open and closed issue snapshot or use the live read. Inspect marker candidates against the actual content, repository and durable links. A copied marker or conflicting binding needs human inspection. Do not assign new numbers by title similarity.

Report missing and unmatched issues, blocked work, stale evidence and closure mismatches. Reproduce the result after reindexing. Keep GitHub status separate from engineering state. Never close or reopen a thread as a side effect of reconciliation.
