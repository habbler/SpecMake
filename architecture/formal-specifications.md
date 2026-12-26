# Formal specifications, claims and simulation

## ARCH-11 Formal specifications and their representations

Proposal for review. A formal specification defines what observations are permitted. An oracle evaluates that definition for a particular input. A simulator produces a history of inputs and states. A test checks an example or property. These roles can share a file, but each independently reviewed definition needs its own identity.

SpecMake already has a small example. FM-10 defines closure, review freshness and issue reconciliation. The independent Python oracle in `tools/core_contract.py` generates 17 cases. The policy in `metadata/core.json` connects it to `tools/core_adapter.py`. Run `specmake compare core` to compare observations. These cases cover three decisions. The general stateful simulator in ARCH-14 remains proposed.

Choose a representation that fits the rule. The examples below are options. A project can retain a mathematical specification without an executable adapter.

| Form | SpecMake example | Possible representation |
|---|---|---|
| Data model | Revisions, targets and observations in FM-01 | Algebraic data types or immutable records |
| Predicate | Is a receipt current under its assumptions? | Python, Shen or Lean |
| Function | Least prerequisite closure in FM-10 | Haskell or pure Python |
| Relation | Which repairs satisfy FM-02? | Logic program or SMT constraints |
| Invariant | Warm and cold indexes agree in FM-03 | Quantified predicate |
| Transition | An edit changes a graph and its pending work | Executable state model |
| Temporal property | Pending checks eventually run under a fair scheduler | TLA+ or Quint |
| Algebraic law | Reapplying an accepted plan produces no writes | Property-based check |
| Refinement | Every observable engine step is allowed by the model | Simulation relation or proof |

Keep the definition in its native file. Index its stable ID, role, typed signature, version, assumptions and source region. Use a quoted declaration with distinguishing context and a span for navigation. If relocation is ambiguous, report the binding as unresolved. Keep the definition out of the index except for the anchor and derived observations. Git versions the files and reviewed links. The local index is rebuildable.

A possible repository layout keeps mathematical clauses in the existing formal directory. The model and simulation directories below are illustrative.

    specifications/formal/   mathematical clauses and invariants
    models/python/           state, predicates and reference transitions
    simulation/              scenarios, generators and engine adapters
    metadata/semantic.json   identities, anchors and reviewed relations
    metadata/provenance/     evidence and review records

## ARCH-12 Arity and traceability

Proposal for review. Arity counts argument positions in one definition. Cardinality describes how many artifacts may participate across links. A binary graph edge can connect a four-argument predicate to a requirement.

    closure       : Graph × Set Node → Set Node
    current       : Evidence × State × Target → Bool
    validRepair   : State × Change × State × Policy → Bool

Closure takes two inputs. As a relation over inputs and result, its graph has three positions. The predicate current has three positions. The four positions of validRepair are old state, requested change, candidate state and policy. Preserve role names and order even when two positions have the same type. A general relation is a subset of D₁ × … × Dₙ. A repair relation can admit several candidates. Requiring equality with one oracle patch would reject other valid repairs.

Use the existing vocabulary in `ontology/semantic-index.json` for direct links. Each row permits zero or more links in either direction. A particular policy can require at least one within a specified scope.

| Source | Relation | Destination | What the link says |
|---|---|---|---|
| Formal specification | formalizes | Requirement or business rule | Gives precise meaning to a stated part of the intent |
| More specific specification | refines | Broader specification | Narrows or elaborates a contract |
| Implementation function | implements | Specification or requirement | Identifies the intended behavior |
| Oracle function | implements | Formal specification | Evaluates the contract independently |
| Test or proof | verifies | Specification, requirement or implementation | Identifies the subject checked |
| Evidence | justifies | Claim | Supplies support for a particular assertion |

For example, a proposed invariant for FR-20 could formalize incremental equivalence. A Python oracle could implement the invariant check while a production indexer implements the indexing behavior required by FR-20. A property test could verify the invariant and separately check the indexer. Keep the existing direct test-to-requirement links where warranted. A path through an invariant does not establish a reviewed direct link.

Record the covered clause, target and assumptions when a link is partial. A requirement may need several predicates, and one invariant may constrain multiple requirements. Report a missing formalization when policy requires one. A test of an internal helper may legitimately have no such obligation. Ordinary tests remain checks unless their expected behavior is explicitly adopted as a specification.

## ARCH-13 Scoped conformance claims

Proposal for review. A direct edge is sufficient for a statement such as “test T verifies requirement R”. Use a claim ID when the truth of a statement depends on a particular combination of participants. Keep binary storage and attach each participant to that same claim by role.

Suppose two targets implement one contract. The Python CLI passes under a fixed provider version. The other target has never run. Joining separate implementation, target and evidence lists by contract alone would incorrectly give both targets the passing result.

| Role in one proposed conformance claim | Multiplicity | Example |
|---|---|---|
| Subject | Exactly one | Incremental indexer at a specific revision |
| Contract | Exactly one | Warm and cold equivalence under FM-03 |
| Target | Exactly one | Python CLI with SQLite |
| Assumptions | Zero or more | Same checkout, provider version and environment |
| Observation policy | Exactly one | Versioned normalization of identities, reads and obligations |
| Supporting evidence | Zero or more | A run receipt or independently checked proof |

For a claim with multiple subjects, such as equivalence of two engines, declare a distinct signature with named left and right roles. Do not mix participants across claims. Keep evidence separate from the proposition so that repeated runs can support the same claim. A claim can exist before any evidence does.

The current graph already has Claim, Evidence, assumes and justifies. A new role schema, validation of multiplicity and a general claim evaluator would be extensions. The following illustrates a possible instance, not accepted configuration syntax.

    C1.subject         = incremental-indexer@revision
    C1.contract        = warm-cold-equivalence@v1
    C1.target          = python-cli-sqlite
    C1.assumptions     = [provider-fixed, same-environment]
    C1.observation     = normalized-index@v1
    run-42 justifies C1

Keep authored links in `metadata/semantic.json` and execution receipts under `metadata/provenance/`. A separate claim file would require explicit loader support. Do not duplicate the same assertion in two manifests. Validate role types, bindings, context and evidence freshness before reusing a result. Changing the observation policy makes the earlier run insufficient for the new claim. Unknown evidence cannot establish a pass. Review remains a separate decision under FM-09.

## ARCH-14 Simulating incremental changes

Proposed first experiment for FR-20. Start with FM-01 state, the FM-03 equivalence invariant and the proposed observation and propagation rules in FM-07 and FM-08. Compare an independent full recomputation with the actual incremental engine after every change, including the initial state.

    observe(engine_step(index(S), edit, target))
      = observe(reference_rebuild(apply(S, edit), target))

Quantify over valid starting states, edits and targets in the experiment. Keep the engine's warm state between steps. Rebuild the reference from the current source snapshot each time. Compare stable identities, selected values and absences, dependency reads, diagnostics and pending obligations. Exclude incidental timestamps and cache order. Preserve order where a consumer observes it. For a nondeterministic contract, check membership in the allowed outcomes instead of equality.

A small falsifying history is more useful than a final success count. Consider a consumer that reads A when a flag is true and B otherwise.

| Step | Change | Expected observation |
|---|---|---|
| 0 | A and B both equal 7, flag true | Result 7, reads flag and A |
| 1 | Set flag false | Result still 7, reads flag and B |
| 2 | Change B to 8 | Result 8, reads flag and B |
| 3 | Remove B | Explicit absence if the lookup succeeds, unknown if it fails |

An implementation that stops at equal output and retains its old reads is already wrong at step 1. Comparing values alone first exposes the defect at step 2. A clean rebuild using the same faulty selector could miss it entirely. Write the reference selector independently and check its answers against reviewed examples.

1. Model a small graph with immutable Python values and a simple full scan. Avoid importing production resolution, invalidation or scheduling code into the oracle.
2. Replay the history above through a disposable project and the model. Reuse the comparison runner for finite histories by treating a history as one input and its observation sequence as the result.
3. Add generated sequences and shrinking with a state-machine tool such as Hypothesis. Cover moves, deletions, dependency switches, target retirement, review invalidation, cache loss and repeated repairs as their rules are modeled.
4. Save the smallest reproducible counterexample with the initial state, edits, target, versions, assumptions and first differing observation. Replay the saved history without relying on a random seed alone.

The first milestone succeeds when the reviewed history passes, a deliberately stale read set is detected at step 1, and its minimized history reproduces the failure. Report the explored bounds. For liveness properties over all schedules, finite sampled runs are insufficient. Consider bounded model checking or a separate proof with explicit fairness assumptions.
