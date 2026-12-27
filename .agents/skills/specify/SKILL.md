---
name: specify
description: Turn a proposed change into business intent and testable functional clauses for SpecMake.
---

Classify each new requirement and distinguish an unknown scope from a justified universal rule. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Read specifications/business/intent.md and specifications/functional/system.md. Identify the actor, triggering event and observable result. Separate motivation from mechanism. Locate an existing clause before allocating a new ID.

Write the smallest change that distinguishes desired behaviour from current behaviour. Give one positive example, one boundary and one case outside scope. If two readings predict different outcomes, present the distinguishing case for a decision. A proposed implementation technique alone does not establish a business requirement.

Return the clause diff, affected prerequisites and acceptance scenarios. Flag assumptions separately.
