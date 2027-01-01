# Proposed acceptance scenarios for typed synthesis

These are independent expectations for future implementations. They are not execution results.

## AC-49 Map meaning without collapsing identities

Map CustomerId and SupplierId to distinct types over integers. Round-trip customer 17 and reject supplier 17 at a customer parameter. Represent an absent optional tax code separately from an unknown one. Supply two applicable currency mappings with different scales and require an ambiguity identifying both sources. Pin one version and recover a unique mapping. A missing unrelated label must leave the result unchanged.

## AC-50 Derive types with shared indices

Derive Amount(EUR) for the sum of EUR 7 and EUR 5 and show both currency substitutions. Reject EUR plus USD without conversion. With an applicable USD-to-EUR rate, accept conversion before addition. Reject an inverted rate and leave an unknown validity date unresolved. Add a conflicting result rule and report both identities. A circular premise must never establish its own truth.

## AC-51 Preserve program meaning through exchange

Round-trip a program that validates a draft and calls post only on success. Preserve links to the original operations and the two outcomes. A failed validation produces an error and zero posting effects. A successful validation followed by a successful post produces one posting effect. Rename a local variable without capturing an outer binding. Replace the success branch with a hole and require its expected type and environment while refusing executable output.

## AC-52 Challenge a producer’s typing claims

Independently check a valid program using a validation result for the same document revision. Retain its claimed result annotation but substitute a draft, a different revision or a forged balanced constructor. Reject each at the offending term. Reject a missing error branch and a posting call under a read-only bound. Withhold an imported signature and require an incomplete result. A sentinel attached to the posting operation must remain untouched throughout checking.

## AC-53 Distinguish balance, proof and live policy

Require per-currency zero sums. Accept EUR +100 and EUR −100. Refute the same numeric total formed from EUR +100 and USD −100 and retain both lines. A check over amounts from −100 to 100 cannot justify a claim over all integers. Contradictory assumptions and a timed-out prover must not yield a verified balance. Close the posting period after validation and require the transaction guard to reject posting without a write.

## AC-54 Compose a typed candidate within a budget

Supply a draft, a validator returning either a balanced document or an error, and a posting operation requiring a balanced document. Require a candidate that handles failure and sequences the successful calls. Remove posting permission and require an explicit gap with no execution. Offer two equally admissible validators and expose the ranking or ambiguity. Exhaust a tiny budget before exploring the known solution and require an inconclusive result. Exhaust an explicitly empty grammar and report absence only in that grammar.

## AC-55 Retain a distinguishing counterexample

Start with a candidate that checks only the grand total. An independent per-currency oracle must expose offsetting amounts in different currencies. Replay a reduced two-line witness. A successor that rejects every document fixes that witness but fails a previously valid balanced document. Retain both examples. A correct bounded successor must pass both and disclose the bound. Repeat a failed attempt until the budget stops it. A proposed edit to the oracle must be rejected.

## AC-56 Compare source and target observations

For a target with signed 32-bit cents and a source contract requiring an explicit range error, compare 2147483646 plus 1 and 2147483647 plus 1. Require the exact maximum in the first case and the specified failure without a write in the second. Detect silent wraparound, a dropped guard and a duplicate posting even if the returned ID matches. Reject a backend unable to preserve the required transaction boundary. Identify the source term and target rule for each discrepancy.

## AC-57 Regenerate only what needs repair

Keep a valid handwritten implementation and a generated sibling. Tighten a limit from 100 to 80. The first already consults configuration and the second hard-codes 100. At 90 both must now reject. Recheck both, preserve the first byte for byte and propose a change only to the second. Add a competing mapping after a previously empty lookup and require reconsideration. Compare decisions with fresh evaluation. A concurrent edit must invalidate the plan without overwriting it. After authorized repair, repeat planning and require zero writes.

## AC-85 Inspect target-neutral ontology mappings with exact ambiguity and gap controls

Given a pinned ontology composition and a versioned mapping catalog with one accepted binding for an amount at scale 2 and its currency, `specmake types <catalog> --use <name>` prints deterministic JSON with exit 0, selects roles ordered by name, reports the indexed amount shape, finite currency members, preserved properties, residual obligations, excluded witnesses, effective context, candidate-set digest, source and binding basis and composition provenance, and writes no files. Adding a second accepted amount binding at scale 3 makes the same unpinned use fail with exit 1 and an ambiguity diagnostic naming both binding identities, origins, sources, versions and scales, with no selection; pinning either binding selects that exact binding and its actual scale, and reversing declaration order preserves the selection and ambiguity facts.

Require exit 1 with no selection and the corresponding diagnostic for unknown and mismatched context, stale or missing review basis, an unaccepted standing even with a current basis, a source version mismatch, a pin naming an absent binding, a required shape role or unit that is not selected, a cyclic shape reference, two selected roles colliding on one symbol across distinct meanings, a lossy relation with policy, an unsupported partial predicate, and a cross-namespace reference without a reviewed bridge. Permit a supported `unitEquals` partial relation with declared member and `WrongCurrency` failure while preserving its relation and obligations. Reject malformed catalogs, duplicate JSON keys, unknown fields, booleans as integers and out-of-range or unbounded scales with exit 2 and no selection. Supply a second renamed ontology namespace and confirm the same behavior without hardcoded accounting names. Removing an unused label mapping or changing an unrelated descriptive label may change whole-input provenance but must not change selected shapes, binding identities, symbols, obligations or ambiguity visibility. A first-match selector that accepts the ambiguous amount, a selector that accepts a stale basis and a selector that ignores shape cycles must each be rejected by these independent controls.
