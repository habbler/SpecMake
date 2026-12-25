# Worked change · BR-042

A fictional EUR posting rule changes from a maximum absolute imbalance of one cent to five cents. Use integer cents after a separately specified rounding step. Hold currency conversion fixed.

    accepted(delta, limit) = abs(delta) <= limit

| Delta in cents | Before | After |
|---:|:---:|:---:|
| -6 | reject | reject |
| -5 | reject | accept |
| -2 | reject | accept |
| 0 | accept | accept |
| 1 | accept | accept |
| 2 | reject | accept |
| 5 | reject | accept |
| 6 | reject | reject |

Change the formal parameter and user-facing tolerance. Revalidate the configuration and comparisons. A configurable implementation may need only a data edit. A hard-coded implementation needs repair. A signature-only caller remains current. A proof quantified over every nonnegative limit remains applicable if the new parameter meets its premise. Re-run boundary cases on each target, including the negative side to expose missing absolute value. A strict less-than mutant must fail at five. Keep unrelated currency conversion and architecture documents unchanged unless they also consume the limit.

If the rule changes only for one company, a global update is wrong. Add a scoped predicate, record its membership query and check unaffected companies explicitly.
