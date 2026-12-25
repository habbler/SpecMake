---
name: verify
description: Audit a SpecMake claim or patch and report what evidence actually establishes.
---

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Identify the exact subject, revision, assumptions and expected observable. Run check before any rebuild so drift remains visible. Run relevant tests and inspect changes to assertions, oracles and dependencies. For recovery claims repeat with an isolated cache in a temporary copy.

Classify each obligation as pass, fail or unknown. A checker timeout, missing tool or skipped target remains unknown. Matching reports alone cannot validate a repair algorithm.

Return claim ID, subject, commands, results, limitations and a minimal reproducer for failures. Do not repair a review subject or manufacture a passing receipt.

For projects with trusted validator commands, use specmake verify ID or specmake verify --affected when a receipt update is intended. In a read-only review use check and inspect the receipts instead.

Inspect pending contract reviews with specmake review FR-ID. Compare the intended behavior, boundary cases and test assertions. A passing run cannot renew a contract decision. Leave acceptance to a separate review.
