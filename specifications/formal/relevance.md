# Finite scope and evidence

## FM-14 Applicability lattice

Let U be a finite nonempty set of named feasible triples. Each axis is a finite rooted forest. A label denotes the rows assigned to itself or any descendant. The lattice is P(U) ordered by inclusion, with intersection, union, empty bottom and top U. Disjoint process branches may communicate. Neither a message nor a prerequisite adds an ancestor.

Intersect the labels of each selector, treating missing axes as U. Union these results across a nonempty list. Reject any empty selector result and unknown axis or label. For change C and relevance S, mark throughout if C is contained in S, partial if the intersection is nonempty but smaller than C, otherwise omit. Missing classification is unknown. Follow accepted depends_on links to a fixed point, keeping each item once. A prerequisite can be unknown or disjoint without becoming applicable. Preserve edge identity for related accepted evidence.

## FM-15 Focused execution

For explicit IDs use exactly those subjects. For a change use the FM-14 entries including prerequisites and conservatively include unclassified requirements and formal clauses. Select a test once if a resolved declaration or semantic Test node has an accepted verifies edge with an active target or wildcard scope to a subject. Include direct verification of specifications. Report unlinked inventory entries separately. A focused result is relative to declared links, never a proof of independence.

When a requested ID, a scoped requirement or a formal clause lacks a mapped test, or graph diagnostics leave coverage uncertain, explain and use full discovery. Reject unknown IDs, broken declarations and a zero-test run. Listing is static across all target languages. Running executes either a configured `[test]` command in `specmake.toml` or the project's trusted Python unittest environment when `tests/python` exists. Preserve the original receipts and reviews in all cases.

## FM-46 Language-agnostic semantic test inventory and validator-backed evidence

Build the semantic test inventory from static Python `unittest.TestCase` declarations under `tests/python/test*.py` together with resolved `Test` nodes declared in `metadata/semantic.json` via FR-17 `regions` or `[files]` locations outside Python `unittest` methods. Keep anchor validation strict for `tests/python/test*.py` declarations. Accept `verifies` edges scoped to `*` or to any target active in the project (`python` when `tests/python` exists, declared `[validators.*.target]`, `[test].target`, `[agents].language`, `metadata/implementations.json` targets, or non-Python test paths).

Under `"test_links": "semantic"` in FR-12 and FM-29, consider an inventoried test covered when either a current `metadata/provenance/tests.json` receipt lists it as passed or a current passing mapped validator covers the test's resolved file in `input_files` or the test's identity in `scope`. Require all mapped tests and mapped validators of a requirement to pass before marking its execution evidence `passed`, and preserve FM-29 scoped contract review manifests across Haskell, Shen, C, JavaScript and custom-format projects without requiring a Python `unittest` suite.
