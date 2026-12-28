# Evidence for property checks

## ADR-26 Revalidate declared observations with independent boundary cases

Use an executable Python predicate for the first ledger contract. Over positive integer totals in cents, accept exactly when the absolute difference is at most the approved tolerance. Compare both the predicate and candidate against AC-01's literal outcomes at debit 100 and credits 98 through 102. Agreement between two programs alone misses shared mistakes. Keep the amount domain separate.

Bind each checker to one claim, requirement, target, version, assumptions, files, subject closure and named query definitions. Recompute the queries and compare their outputs. Replace active reads even after an equal result. Reuse execution only on a matching complete basis with grounded support. A conflict, missing input, timeout or unsupported cycle cannot establish eligibility. A changed checker invalidates the approval even when it reports success. Review the adequacy of the tests independently.

This covers finite tests under declared inputs. It cannot certify every integer pair, discover undeclared inputs or guarantee that a modified checker is honest. For a required universal guarantee, use a separately reviewed proof procedure. Keep existing whole-scope validators and avoid imposing a common implementation language.

## ADR-45 Separate canonical syntax, target runtime policy and owned review assets

Hashing raw `ast.dump` strings and host `sys.version` compiler timestamps caused false-positive obsolete relevance findings across Python minor versions, marked `validators.core` and `FR-26`'s contract review stale on any non-CI interpreter build, and forced non-Python or `.html` component assets into every requirement's review manifest.

Canonicalize Python function signatures and syntax over `ast.iter_fields` in `python_facts.py` by omitting positions and empty optional AST fields (`None` and `[]`) while tagging constants by exact scalar type, under a host-independent provider version (`ast-5`). Separate static claim digests for `FR-12` review manifests from execution receipt runtime descriptors in `revalidation.py`. Default Python claim validators to `runtime = "compatible"` (`python>=3.10`) with exact interpreter details stored in `recorded_runtime` provenance, retain `minor` and `exact` options with explicit runtime-mismatch diagnostics, and never bind SpecMake's host `sys.version` to non-Python target adapters. In `development.py`, scope non-bootstrap files by declared component ownership or accepted bindings across all file extensions while keeping bootstrap configuration and unowned inputs global.

Rejected alternatives: committed multi-runtime receipt maps create chicken-and-egg staleness for single-interpreter contributors and non-deterministic status reports; `ast.dump(..., show_empty=True)` still drifts across Python 3.10 versus 3.12 (`type_params`); stdlib `tokenize` drifts across PEP 701 f-strings; third-party parsers (`gast`, `LibCST`, `tree-sitter`) add runtime or binary dependencies disallowed by FR-27. Revisit optional `tree-sitter` adapters under ADR-11 only when non-Python handwritten targets need comment-insensitive syntax digests beyond FR-17 region anchors.
