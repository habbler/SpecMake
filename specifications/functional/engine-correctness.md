# Practical correctness of the Python engine

## FR-27 Make engine decisions independently checkable

Implement incrementally in the existing Python engine. A developer must be able to identify who owns a decision, what inputs it used, why it produced a result and how to reproduce a disagreement. Start with dependency propagation, evidence validity and repair planning. Preserve the public CLI, existing project formats and supported Python versions. Keep ordinary use and replay of saved cases free of new runtime dependencies.

1. Give each decision one production owner and a typed interface. Name the roles, units, preconditions, returned alternatives, errors and permitted effects. Validate external records on entry. Represent distinct identities and mutually exclusive states explicitly. Check the handling of each alternative. Check types strictly in the migrated modules and document any remaining unchecked boundaries.
2. Keep domain values immutable across those boundaries. Compute decisions as pure functions of explicit inputs. Confine necessary mutation to a local calculation or an adapter with a named owner. Keep file access, SQLite, clocks, Git, subprocesses and publication outside the decision itself. Describe how adapters interact on success, failure and retry.
3. Derive a small executable reference model from the governing rules. Check production observations against independent expectations after each action. Exercise boundary properties and generated stateful histories. Shrink failures into deterministic, readable regression cases.
4. Measure detection of realistic faults in isolated copies. Report which check detected each fault, why it failed and what escaped. Keep an unmodified control. Preserve the original checkout, accepted expectations, independent checkers, receipts and reviews.
5. Prefer existing infrastructure and the smallest check that distinguishes a fault. Record the benefit, maintenance cost and fallback for any new tool. Keep specialist type, generation and solver tools development-only. A missing required check remains unknown. Passing examples alone cannot establish general correctness.

Existing function links, the finite FM-10 oracle, AC-26 repair drill and reusable skills are starting points. Acceptance requires the engine-specific evidence in AC-28.
