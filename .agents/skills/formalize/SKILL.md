---
name: formalize
description: Turn requirements into precise domains, executable predicates, allowed outcomes, transition systems, invariants or refinement laws. Use when selecting a formalism or defining an independent oracle.
---

Check the formal clause against feasible triples and show a case outside its scope. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

# Choose the simplest checkable statement

Read project instructions, any adjacent contract, the governing clause and its examples. State the disputed question in ordinary language. If two readings predict different results, give the smallest distinguishing input and leave the choice open. Never promote current implementation behavior to a requirement by default.

## Match the representation to the question

| Question | Form | Example check |
|---|---|---|
| What values can cross an interface? | Types, schemas and predicates | Amount is a whole number of cents in a named currency |
| Which result is required? | Mathematical function or decision table | Each permitted input has one result, including boundary ties |
| Can several answers be right? | Relation or precondition and postcondition | A chosen route is valid and has minimum cost, even with ties |
| What must always hold? | Invariant over reachable states | Total posted debit equals total posted credit |
| What can happen next? | Initial states, guarded transitions and effects | Repeating a committed request leaves balances unchanged |
| How do two executions relate? | Algebraic or metamorphic law | Normalizing twice gives the same value as once |
| What must eventually happen? | Temporal property with progress assumptions | Under fair scheduling every pending item eventually receives a decision |
| Does a target implement the model? | Refinement through an observation function | Every observable implementation step is permitted by the model |

Use a small table, equation or pure function when sufficient. Choose a state model for history-dependent behavior. Use a solver, model checker or proof assistant only when the extra assurance justifies its dependencies. A finite history alone cannot establish unbounded progress.

## Write and challenge the contract

1. Give each definition an identity. Name and type each argument position, bind quantified variables, specify units, range, assumptions, initial state and environment. Distinguish the arity of one definition from the number of requirements it supports.
2. Define permitted observations, errors, absent data and unknowns. State which ordering, precision and effects are observable. For a relation check membership in the allowed set. For deterministic results compare canonical observations. Explain any information discarded by normalization.
3. Derive a passing example, a violation and a boundary independently of production code. Challenge a plausible wrong rule that passes the first example. Check that the assumptions admit a witness and that the contract constrains the result.
4. For an executable oracle prefer a small independent calculation, exhaustive enumeration on tiny inputs or a full recomputation. Keep production optimizations and decision helpers out of the oracle. If both paths share a parser or predicate, report the common failure risk.

For a proposed inclusive tolerance, `accept(d, c, t) ⇔ |d − c| ≤ t` has three integer arguments in cents, with nonnegative t and equal currencies assumed. At t = 1, (100,100) passes, (100,101) distinguishes inclusive from strict, and (100,102) fails. A Python oracle can use `abs(d - c) <= t` on validated integers. A fixed-width target must also define overflow behavior. A truth table may be easier than code for a handful of discrete cases.

## Deliver the result

Return the original clause ID, precise definition, assumptions, witnesses, unresolved cases and evidence level. Separate reasoning, observed examples, bounded search and machine-checked proof. Name any unproved premises. Keep ordinary tests as checks unless explicitly adopted as specifications.

When editing, store definitions once in native files. Use the project's IDs, stable source anchors and consumer-to-prerequisite trace links. Where typed relations are supported, a specification formalizes intent, an implementation implements a contract and a test verifies its subject. Allow multiple links in both directions. State the covered portion, target and version. Keep proposed links separate from reviewed ones. Do not configure a new backend just to write a clause.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- Run `specmake rules program.json --cold` on a bounded rule example and remove a premise. Require declared completeness before interpreting absence as false.
