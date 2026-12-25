---
name: architecture-review
description: Review SpecMake for knowledge duplication, information leakage, bypassed boundaries and excessive coupling.
---

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Review without editing. Trace one representative change from specification through parser, scheduler, adapter and publisher where implemented. Identify which module owns each decision and which callers must know its representation.

Try a second change, such as a new target or moving a clause. Locate duplicated policy, special-case bypasses, hidden I/O, cache-only authority and leaking target assumptions. Similar-looking independent test oracles may be intentional. Avoid merging them into the implementation merely to reduce repetition.

For each finding give severity, file and line, violated obligation, concrete failure scenario and smallest corrective boundary. Separate missing future capabilities from current regressions.
