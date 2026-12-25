# M0 review guide · Semantic dependencies

**Current priority.** Use [agent-assisted exploration](../USING.md#ask-questions-about-a-project) for questions. The expanded M8 interface is deferred under [ADR-25](../architecture/decisions/agent-exploration.md). The existing filtered trace remains available. [M9](../documentation/revalidation.md) works independently of the interface. See [ADR-26](../architecture/decisions/revalidation.md) for the scope of its checks.

**Scope reviewed in [ADR-17](../architecture/decisions/semantic-release.md).** See the [0.12 guide](../documentation/semantic-graph.md) for executable commands. The [live development report](../documentation/status.md) carries the current gates. This guide describes proposed work. The [handbook](https://habbler.github.io/SpecMake/#PLAN-00) provides a searchable projection with links in both directions.

## Start with one change

A debit of 100 against a credit of 99 fails under exact balance. Suppose a reviewer proposes allowing a one-cent difference. Which claims need another look? Which tests still protect the intended rule? Can the independent positivity check remain current?

Read [EX-01 to EX-04](../tests/abstract/worked-examples.md), then follow UC-01 through FR-19, FM-07 and INV-08 to AC-17. For a structural edit, follow UC-06 to FR-17, FM-06, INV-03 and AC-15. Trace links in the current repository point from consumer to prerequisite.

The 0.5 bootstrap already indexes headings and mapped files, follows generic dependencies, runs configured checks, records separate contract reviews and generates reports. It does not interpret the proposed vocabulary or compute semantic equivalence. The new AC entries describe experiments to implement. No existing approval or passing test counts as acceptance of these new claims.

## Reading map

| Topic | What to review | Primary sources | Gate |
|---|---|---|---|
| 1. Ontology | Which distinctions affect a decision? | [Requirements](../specifications/functional/ontology.md), [terms](../specifications/functional/vocabulary.md), [profile data](../ontology/semantic-index.json) | M1, M2 |
| 2. Identity | Can an unchanged region move or split? | [Existing anchors](../architecture/constraints/anchors.md), [resolution](../specifications/formal/identity.md) | M3 |
| 3. Properties | What does each consumer actually read? | [Change requirements](../specifications/functional/change-management.md), [observations](../specifications/formal/validity.md) | M5 |
| 4. Authority | What survives deleting SQLite? | [Accepted decisions](../architecture/decisions/authority.md), [proposed components](../architecture/semantic-index.md) | M2, M6 |
| 5. Queries | What would a complete negative answer mean? | [Questions and use cases](../specifications/business/semantic-dependencies.md), [graph](../specifications/formal/graph.md) | M4 |
| 6. Changes | What changed between two revisions? | [Observation semantics](../specifications/formal/validity.md), [quality](../specifications/nonfunctional/quality.md) | M5, M6 |
| 7. Revalidation | Where can propagation stop? | [Existing model](../specifications/formal/model.md), [new predicates](../specifications/formal/validity.md) | M9, [M10](../documentation/controlled-repair.md) |
| 8. Extraction | Which relationships need review? | [Index requirements](../specifications/functional/semantic-index.md), [provider study](../documentation/ledger-comparison.md) | M7 |
| 9. Exploration | Can a reader reproduce the explanation offline? | [Explorer](../specifications/functional/exploration.md), [publication criteria](../specifications/nonfunctional/quality.md) | M8 |
| 10. Correctness | What observation would disprove each claim? | [Invariants](../specifications/formal/invariants.md), [scenarios](../tests/abstract/semantic-index.md) | Every milestone |

## Delivery and decisions

Read the [sequenced plan](../architecture/semantic-roadmap.md) alongside the [twelve proposed decisions](../architecture/decisions/semantic-index.md). The [development map](../metadata/development.json) tracks milestone exit evidence. The sequence expresses design prerequisites. The current CLI counts local milestone gates and does not enforce the entire sequence. M7 and M8 can proceed independently after their prerequisites. Multi-implementation comparison and self-hosting retain their own existing gates.

The new sequence incorporates the previous Fragment identity (M3), Incremental computation (M4–M6) and Safe generation (M9–M10) milestones. OBL-01 through OBL-09 retain their IDs and histories. Existing work can be investigated independently of the unapproved proposals. The [obligation records](../metadata/obligations/) include the remaining choices of anchor policy, scheduler, contract language, vocabulary extension, migration, provider and publication scope. No issue needs to be opened to review them.

## Review checklist

1. Walk the fifteen questions. For each, identify a user, an observable answer, a failure boundary and a distinguishing example. Reject a type or rule with no useful decision to support.
2. Check the direction of each relation and the treatment of absence, incomplete coverage, conflicting evidence and cycles. Review the [version 1 profile](../ontology/semantic-index.json) against ONT-01 to ONT-03. The packaged profile defines the registry. The indexed Markdown clauses explain its meaning.
3. Challenge the examples. A changed implementation with the same signature is insufficient to establish equal behavior. A passing test that encodes old intent is insufficient to renew review. Check that the conservative fallback is affordable.
4. Examine reuse before adopting a provider. The [comparative study](../documentation/ledger-comparison.md) distinguishes source review from measured trials. Do not select a universal code generator, database replacement or inference language as a prerequisite to M1.
5. Record the disposition of each contested proposal in a separate indexed decision with rationale and references. Review that decision in Git. Resolve OBL-10 only with independent evidence under the [obligation workflow](../ISSUES.md). Keep deferred items open.

## Preliminary consistency review

| Check | Finding and disposition |
|---|---|
| Completeness | Each use case has a consumer requirement and a path to an acceptance scenario. The review scope includes both terminal plans, M8 and M10, so neither the explorer nor repair is omitted. |
| Consistency | The generic trace is consumer first. A proof may support a claim, but that support edge alone cannot authorize skipping a check. Structural cycles and circular justifications have different outcomes. |
| Complexity | M1 needs only a profile reader and a validator. Defer a general rule language, automatic equivalence inference and any database migration until a worked case needs them. |
| Reuse | Compare a direct Python syntax provider with SpecD on the same edits. Consider StrictDoc for a staged export and Drasil for an appropriate executable model. No library is selected by this proposal. |
| Open risks | Version and inheritance rules, the cost of conservative checks, provider completeness and safe public fields remain open. No performance limit has been measured or approved. |

The initial review checks the structure of the proposal. It provides no evidence that the planned algorithms work. A team needing only file-level dependencies may reasonably stop at the current bootstrap.

## Inspect with the existing CLI

Run these read-only commands in a checkout with SpecMake installed. The original trace commands and typed graph commands can be compared on the same checkout.

```sh
specmake graph explain AC-17 --audit
specmake explain AC-17
specmake impact UC-01
specmake explain PLAN-10
specmake unresolved
specmake roadmap
```

[Back to README](../README.md)
