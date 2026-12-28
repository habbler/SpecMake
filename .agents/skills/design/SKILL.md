---
name: design
description: Decompose a system or feature into responsibilities, typed interfaces and interactions. Use when deciding boundaries, state ownership or how a change crosses modules.
---

Compare the brief with both diagrams before choosing boundaries. Identify typed flows and process guards affected by the design. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

# Design from a change and a failure

Respect project instructions and any adjacent skill contract. Read the relevant requirements, existing decisions and one real caller. State the target, assumptions and proposed change. Keep proposals separate from accepted decisions. For design-only requests leave implementation files untouched.

## Find the boundaries

1. Walk one successful request and one failure from input to visible effects. Name the business decisions, state, external calls and people or systems affected.
2. Assign one owner to each invariant and mutable fact. Group decisions that change together. Hide storage, wire encoding and vendor details behind the smallest useful interface. Prefer pure domain decisions, immutable inputs and explicit effects where they simplify recovery.
3. Compare two plausible decompositions against the same rule change, adapter replacement and failure. Count callers that would change, dependencies added, and places that could disagree. Try a second target or client. A function inside one module is a legitimate boundary. A separately deployed service needs a reason such as independent scaling or authority.
4. Draw the dependency directions and the order of calls separately. Flag cycles, callbacks that bypass the owner, and callers that must reconstruct a private decision. Keep a single owner of production policy while preserving independent test expectations.

## Specify each crossing

Use a typed signature in the local language or a checked schema at a process boundary. In a dynamic language pair annotations or tagged records with validation at entry. Make implicit inputs such as clock, policy version, permissions and transaction context visible. For each crossing fill in only the applicable fields.

| Contract | Record |
|---|---|
| Identity | Requirement ID, provider, consumers, operation and version |
| Inputs | Named roles in order, distinct ID types, units, ranges, cardinality, missing versus null and preconditions |
| Outcomes | Success data, rejection reasons, unavailable or indeterminate outcomes, guarantees and invariants |
| Effects | State read or written, transaction owner, ordering, concurrency, retries, deduplication and recovery |
| Compatibility | Valid old and new messages, migration owner and a breaking example |

A type describes shape and permitted variants. Put rules such as conservation of value and exactly when a retry is safe in explicit predicates or transition laws. Show each participant's view of a timeout after commit.

## Example and handoff

For a payment request, separate deciding whether a transfer is allowed from committing it. A possible interface is `post(RequestId, AccountId, AccountId, Money) -> Posted(Receipt) | Rejected(Reason) | OutcomeUnknown(RequestId)`. Name the two account roles debit and credit. If reversal of positions would be dangerous, use named fields or distinct wrappers. If the agreed policy guarantees deduplication, a lost reply permits lookup or retry with the same ID and payload. Without that guarantee, require reconciliation before retry. Never invent the policy.

In Python use keyword-only parameters, distinct `NewType` IDs, frozen records and a tagged union where useful. Check external data at runtime. In Haskell use newtypes and sum types. In ABAP use typed method parameters, DDIC domains and explicit result or exception contracts. For other stacks use their idioms and existing checkers. Avoid extra wrappers that convey no enforceable distinction.

Return the boundary map, typed contracts, a short numbered interaction trace for success and recovery, and a decision with the rejected alternative and a condition for revisiting it. Identify one test per risky interaction. Link decisions to their governing clauses and preserve superseded history. Send ambiguous behavior to a decision with two distinguishing outcomes.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- Before sharing identities across boundaries run `specmake compose manifest.json` and inspect mapping direction, version and context. Never infer equivalence from similar names.
