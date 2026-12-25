# Typed graph and query semantics

M0 proposal for review. The examples describe expected behavior.

## FM-04 Snapshot and well-formed edges

Proposed. For checkout S, environment E, target T and ontology version O, let G(S,E,T,O) be a finite directed multigraph. V maps persistent IDs to entity records. K maps each record to a kind in O. P maps (subject, property, version, T) to a typed observation. A maps assertion IDs to origin, standing and basis. Each edge has its own ID, also a key in A. Parallel edges may observe different properties.

    e = (id, u, r, v, p, context)
    typed(e) = u in V and v in V and r in O.relations
               and K(u) <= domain(r) and K(v) <= range(r)
               and p is defined for v or is an explicit whole-subject selector

Here <= is reflexive ancestor membership, with the subtype on the left. A context selects the target and environment. The active accepted graph contains only typed, resolved, accepted assertions in context. Keep unresolved records in a diagnostic set. A missing endpoint prevents a complete answer. A Function implementing a Predicate is well typed. A Predicate calling a Function violates the domain of calls. An unregistered relation is a schema error.

## FM-05 Scoped reachability and negative answers

Proposed. Fix a revision, target, standing filter and relation set. Let R contain the selected edges in query direction. For prerequisite queries follow reads as stored. For impact traverse them in reverse and include potentially affected candidates as uncertain. Keep context, support and history separately identifiable.

    Q(0) = {seed}
    Q(i+1) = Q(i) union {v where some u in Q(i) has (u,v) in R}

For a known seed, stop when the finite set stabilizes. Retain one shortest witness per reachable ID, breaking ties lexicographically by edge IDs. Retain distinct relevant property edges for planning. A cycle terminates without losing edges. An unknown seed is an error. Return members plus complete, partial or unknown and reasons. A depth bound with an unexplored frontier gives partial. An empty complete result establishes absence only inside the declared scope.
