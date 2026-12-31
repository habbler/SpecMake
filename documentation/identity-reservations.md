# Stable identity collisions and reservations

Identity reservation is an optional, offline, advisory workflow. It does not add an index or hook gate and projects without `metadata/identity-reservations.json` keep their existing behaviour.

## Inventory and collisions

`specmake identities collisions LEFT RIGHT` resolves both revisions to full commits, requires one merge base and validates matching project name and workspace scope. It reports sorted known collisions and unknown lineage with declaration anchors, locators, target contexts and incoming structured references. Reviewed historical proposals never rewrite references.

```sh
specmake identities collisions main HEAD
```

A declaration inherited from the common ancestor is reported as an inherited edit or move when its stable anchor remains identifiable; batched presence history over the relevant side commits detects delete/reintroduce even when endpoint signatures are unchanged. Independent introduction on both sides is a collision even when the declaration bytes are identical, including when the common ancestor has a valid empty inventory. Missing history, replacement/reintroduction, competing locators, duplicates, dangling links and incompatible scopes are explicit diagnostics.

## Preview a reservation

Preview resolves the named local ref, requires the exact full expected SHA, validates the authority inventory and ledger, rejects declared, active, retired and malformed identifiers, and rechecks the ref before emitting the complete proposed ledger. It writes no files and updates no refs.

```sh
specmake identities reserve --authority-ref refs/heads/main \
  --expect bb042a652c5158e64f35c3ad3ab3d53184953130 \
  --issue 50 --ids FR-76 FM-66 AC-77 ADR-57 OBL-60
```

The ledger schema is exact: version `1`, configured project name, and allocations with immutable issue, full base SHA, sorted global numeric identifiers and `active` or `retired` status. Identifiers keep their exact declared spelling; numeric aliases are distinct and never inferred equivalent, and no framework-specific zero-padding width is imposed on consumer projects. An identifier is reserved at most once across all rows; declared identifiers are grandfathered. Only active-to-retired transitions are allowed. Preview reports `consumed` as active allocated identifiers for the issue already declared on the pinned authority and `available` as active allocated identifiers not yet declared. An identifier that appeared in prior authority history without a ledger account is rejected or reported as explicit uncertainty rather than silently recycled; scope-aware history witnesses cover configured sections, whole-file mappings, workflow contracts, obligation filenames and semantic global nodes, and shallow or unavailable history is explicit uncertainty.

## Coordinator workflow

1. Resolve the current authority tip and check all active branches for identifier collisions. Choose distinct identifiers for the request.
2. Run the read-only preview against that exact expected tip and review the proposed ledger. Do not let a worker edit the ledger in the feature branch.
3. Land the reviewed ledger-only commit on main through the ordinary reviewed Git path, with the checked parent as the expected old tip. In a disposable fixture the compare-and-swap is `git update-ref REF NEW OLD`; a second same-base request then fails its stale expectation and retries with distinct identifiers. Disjoint additions compose to the same deterministically sorted ledger in either order. Production commands never update refs.
4. Build the candidate from the authority tip with the ledger unchanged and its new declarations. Run the read-only preflight against the pinned authority and requested issue:

```sh
specmake identities check --authority main --candidate HEAD --issue 50
```

The preflight requires the candidate to descend from the authority, rejects any ledger change, compares candidate inventory additions against active allocations for the issue and reports `consumed` as active allocated identifiers declared in the candidate inventory and `remaining` as those not yet declared. Missing, wrong-owner, exhausted, retired, stale, tampered and malformed cases exit nonzero with the specific identifier. Legacy projects without a ledger return explicit advisory unavailability.

The coordinator transition check is also available directly as a reusable read-only function and CLI. New rows require a pinned full authority revision via `--authority`; each new row's `base` must equal that checked revision, and arbitrary formatted SHAs or absent authority are rejected. Disjoint proposals are appended only after re-preview at the current authority tip; pure union of disjoint same-base rows remains order-independent. The check accepts appended active rows and one-way retirements and rejects deleted, mutated, duplicated, overlapping or retired-reused rows and authority-declared additions:

```sh
specmake identities ledger --old old-ledger.json --new new-ledger.json --authority main
```

Ordinary branch merges cannot bypass semantic ledger validation: preflight compares the authority and candidate ledger and validates additions against active allocations. CI runs the collision report and ledger transition check as a nonblocking advisory step against existing checkout refs; an unknown comparison or missing ledger is reported explicitly rather than treated as clean.

## Historical reviewed mapping (2026-12-31)

The PR #34 mutation branch (`eb7d754`) and main (`125d3bb`) introduced the same identifiers at common base `f1fc5e2`. On merged main (`3bc17eb`) the mutation declarations were manually remapped while main's inherited meanings stayed in place. Production collision reports leave independent additions pending; this reviewed table is dated documentation and fixture data only (`tests/fixtures/issue50/historical-remaps.json`). Historical suggestions are obsolete.

| Old mutation ID | Merged main ID | Note |
|---|---|---|
| ADR-47 | ADR-55 | Keep main's shared-review ADR-47 meaning; remap mutation ADR |
| OBL-50 | OBL-57 | Keep main's shared-review OBL-50; remap mutation obligation |
| TEST-228 | TEST-361 | `test_boundary_and_freshness` |
| TEST-229 | TEST-362 | `test_omission_and_unrelated_failure` |
| TEST-230 | TEST-335 | `test_noop_and_ambiguous` |
| TEST-231 | TEST-336 | `test_staged_campaign` |
| TEST-232 | TEST-337 | `test_compiled_target` |
| TEST-233 | TEST-338 | `test_missing_policy` |
| TEST-234 | TEST-339 | `test_policy_removal_and_retirement` |
| TEST-235 | TEST-340 | `test_receipt_adequacy` |
| TEST-236 | TEST-341 | `test_requirements_only_staged` |
| TEST-237 | unresolved | Original mutation test absent; preserve unresolved coverage and provenance |

`FR-57`, `AC-58` and `FM-47` kept their main identity. Incoming structured references were audited against independent expected witnesses; removing or rebinding a reference fails verification.
