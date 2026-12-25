# Evidence for property checks

## ADR-26 Revalidate declared observations with independent boundary cases

Use an executable Python predicate for the first ledger contract. Over positive integer totals in cents, accept exactly when the absolute difference is at most the approved tolerance. Compare both the predicate and candidate against AC-01's literal outcomes at debit 100 and credits 98 through 102. Agreement between two programs alone misses shared mistakes. Keep the amount domain separate.

Bind each checker to one claim, requirement, target, version, assumptions, files, subject closure and named query definitions. Recompute the queries and compare their outputs. Replace active reads even after an equal result. Reuse execution only on a matching complete basis with grounded support. A conflict, missing input, timeout or unsupported cycle cannot establish eligibility. A changed checker invalidates the approval even when it reports success. Review the adequacy of the tests independently.

This covers finite tests under declared inputs. It cannot certify every integer pair, discover undeclared inputs or guarantee that a modified checker is honest. For a required universal guarantee, use a separately reviewed proof procedure. Keep existing whole-scope validators and avoid imposing a common implementation language.
