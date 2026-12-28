# Finite rules

## ADR-40 Evaluate scoped rules separately from verification

For FR-41 use the finite reference semantics of FM-25. Compile typed ground instances, then saturate each stratum before evaluating higher negations. A negative cycle would let absence justify itself, so reject it. A negative premise requires a complete relation in the same scope and no remaining possible support for that tuple.

Track definite and possible support separately. A timed-out observation can prevent a negative inference even when the relation otherwise claims completeness. Retain the first definite witness per head independently of authored support. An explicit denial conflicting with a supported atom invalidates the scope for decisions. Results remain diagnostic, including a constraint that is clear within one scope.

Reuse compiled structure only. Recompute conclusions on every evaluation to retract deleted supports and avoid caching stale verdicts. This trades speed for a small implementation and direct comparison with cold evaluation. Reject more than 100,000 ground instances instead of emitting a truncated answer. Large recursive joins may warrant a separate indexed evaluator.

Keep graph ingestion, solver execution and mandatory checks outside this evaluator. The input describes one accepted snapshot. Callers must establish its provenance and completeness, and must represent unresolved observations explicitly. No rule is allowed to supply a validator receipt or update the graph.

Accept FR-41 for the Python target at 61060ca under FM-25 and AC-42. All eight linked tests passed. Independent search agreed on reachability for all 512 three-vertex directed graphs, including self-loops. Successive graphs differed by one edge. Warm and cold results matched, and every positive witness referenced a supported tuple. The ownership case distinguished incomplete classification, witnessed violation, timeout, scoped clearance and contradiction. Removing the completeness guard in a disposable copy made the test fail. A derived dependency left the balance validator mandatory and it identified the faulty candidate.
