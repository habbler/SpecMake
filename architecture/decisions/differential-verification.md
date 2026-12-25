# Specification-driven differential verification

## ADR-29 Compare each target against an executable contract

Use a versioned executable specification and one required implementation as the minimum configuration. The oracle consumes declared property reads and independently generates named inputs and nonempty sets of allowed results. Review a small literal sample separately. Reject a missing or contradicted sample as inconclusive. Keep the executable oracle and its declared files separate from the implementation. A passing run establishes conformance for these cases under the recorded assumptions. It supplies neither a universal proof nor an approval.

Adapters translate a single abstract input to native operations and return one observation. Compare normalized JSON values with type sensitivity. Distinguish shared violations, permitted differences and historical deviations. Only explicitly marked references can disagree without failing the candidate. A missing result from any configured participant is inconclusive. Require an independent review when policy, version, assumptions, source, normalization or participating targets change.

Save individual divergent cases by digest with the old allowed outcomes, normalized observations and validation fingerprint. Replay a frozen case against current adapters without invoking the current oracle or promoting evidence. Run the full suite separately before accepting a new version. Restrict this interface to independent cases. A stateful history must be encoded as one input including setup and operations. A single event taken from the middle of a transaction can give a misleading result.

Use JSON and explicit local commands so that neither a second implementation nor a particular programming language is mandatory. The tradeoff is process startup cost. The runner trusts the project, commands and declarations. Reviews must still check shared logic, hidden dependencies and the adequacy of the examples.
