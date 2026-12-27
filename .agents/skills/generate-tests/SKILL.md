---
name: generate-tests
description: Derive independent examples, property tests, stateful simulations and mutation checks from a contract. Use to find, shrink and explain reproducible counterexamples.
---

Classify new acceptance cases and link tests to the subjects they actually verify. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

# Find the smallest observable failure

Read project instructions, any adjacent contract and the accepted rule before examining implementation details. Use the project's runner and existing dependencies first. Record the test budget and target. Work only in a trusted environment. Keep real external effects out of generated runs.

## Select the least expensive useful check

1. Write a stable control, the smallest distinguishing boundary and an invalid or unknown case. Derive expected results from the clause. Preserve existing assertions and expose changes to oracle values for review.
2. Choose a property that rules out a plausible fault. Try conservation, idempotence, a round trip, monotonicity, an input transformation or agreement with an independent reference. Check for vacuity. A constant function can be idempotent and wrong.
3. Enumerate small finite domains first. For larger domains generate structurally valid cases, biased toward boundaries, duplicates, empty collections and aliases. Generate malformed inputs separately. Count rejected cases and check that important branches actually run.
4. Where history matters, model initial state, actions, preconditions and observable results. Advance both model and implementation after every action. Compare at each step, including failed actions. Reset mutable state between sequences. Control clocks, randomness and I/O. Use a fresh full recomputation when checking an incremental algorithm.
5. On failure remove actions, shrink values and simplify structures while preserving valid preconditions and the same discrepancy. Reproduce in a clean fixture. Save the minimal case in the project's ordinary regression suite with the requirement ID. Preserve the seed and tool versions as secondary aids.

## Challenge the test

Run the unchanged baseline first. In a disposable copy introduce one plausible fault such as changing an inclusive bound, skipping an invalidation or allowing a second commit. Keep tests, oracle and approval records unchanged. Prefer an existing faulty revision when available. Run the same check. Count detection only if the expected assertion fails for the intended reason. Separate survived, equivalent, invalid and inconclusive mutations. Do not edit the live implementation to demonstrate a fault.

For a conditional read, set A and B to 7, read A, switch to B, then change B to 8. A cache that keeps A because the value stayed 7 must fail. Check the read set immediately after the switch if observable. Otherwise check the next result. A test that examines only the value before B changes cannot detect this defect.

## Adapt to the project

Python can start with `unittest` and `itertools.product`. If already available or approved, use Hypothesis strategies and `@given` for shrinking or a rule-based state machine for histories. Try CrossHair with an SMT solver only for deterministic, constraint-heavy code where ordinary generation misses a branch. Replay solver witnesses concretely. Keep optional tools out of runtime dependencies.

Haskell projects can use existing QuickCheck generators and shrinkers. ABAP Unit can replay a table of inputs and expected observations with test doubles. In other stacks use the native test runner and a simple loop over cases before adding libraries. For nondeterministic outcomes check an allowed relation. Comparing one exact output can reject valid alternatives.

Return a clause-to-case map, the property in plain words, commands, explored bounds, first divergent observation, expected and actual results, minimized reproducer, mutation outcomes and remaining gaps. Label thought experiments as unexecuted. Store approved test links once using the project's trace convention. A successful search establishes only the cases exercised.
