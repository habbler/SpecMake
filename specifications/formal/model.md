# Abstract machine

## FM-01 State and observations

Let S be a finite map from stable IDs to revisions. A revision has kind, content, regions and role. A target T maps dimensions to versioned values. A query q is a deterministic function of S and T returning a canonical value or an explicit absence. Its observation is (query identity, query version, digest of value). Errors are distinct from absence. A membership query includes sorted member IDs and the projections actually consumed. Ordered queries retain order.

A receipt e records claim c, subject projection p, checker v, assumptions A, environment E, verdict and the set D of observations. Define

    current(e,S,T) =
      resolved(c,p,A) AND verdict(e) = pass
      AND fingerprint(c,p(S),v,A,E) = e.key
      AND for all d in D, observe(d.query,S,T) = d

All required prerequisite claims must also be current. Evaluate this recursively over an acyclic justification graph. Reject circular self-justification. Missing observations or an unsupported receipt version imply unknown. A current passing test proves only that test under its recorded conditions.

## FM-02 Repair relation

Let R(x,y) mean output y satisfies the required constraints for input x. For an edit to x', retain y if R(x',y) is established. Otherwise search for z satisfying R(x',z) minimizing a project-defined cost over interface breakage, lost decisions, edit size, complexity and performance. Hard constraints dominate cost. This is a specification of preference, with no promise of global optimization. If no candidate can be verified, return diagnostics and preserve y. A generator may be nondeterministic. Its accepted output is a new versioned input to subsequent checks.

## FM-03 Invariants

1. Reindex(checkout, empty cache) and reindex(checkout, warm cache) yield identical normalized identities, observations and outstanding obligations for the same environment.
2. If a recomputation leaves a consumed projection unchanged, that edge alone causes no downstream work. Update its read set even if its value stays equal.
3. For live target roots L and retired roots X, retirement candidates are Reach(X) minus Reach(L), restricted to owned outputs with unchanged recorded bytes. References outside the target graph count as live roots.
4. A relocation preserving bytes and logical context cannot invalidate a content-only consumer. A location consumer observes the new path and span.
5. For each abstract case a and target t in scope, normalize(t,run(t,a)) belongs to Allowed(a). Agreement alone is insufficient. Report divergence separately where Allowed permits multiple results.
6. Applying an accepted plan twice to unchanged inputs produces no second patch. Replaying a plan requires exact base observations and write preconditions.
