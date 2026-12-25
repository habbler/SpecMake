---
name: formalize
description: Translate approved SpecMake requirements into predicates, invariants or state transitions with explicit assumptions.
---

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Read specifications/formal/model.md. Define the domain, units, preconditions, state and observable result. Bind each quantified variable. State what an absent value, failure and unknown result mean. Link the formal clause to the source ID.

Evaluate a satisfying witness, a violating witness and a boundary by hand or with an available checker. For a tolerance limit compare equality with strict inequality. If both fit the wording, request a decision before choosing one.

Return the predicate, assumptions, examples and proof status. Do not call mathematical prose a machine-checked proof.
