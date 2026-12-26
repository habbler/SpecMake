# Systematic self-hosting

## ADR-30 Exercise the current engine before considering replacement

Use SpecMake's ordinary semantic links, differential validator, ownership policy and repair plan on this repository. An audit records direct requirement coverage at function granularity and identifies gaps for human review. Coverage of a declaration alone cannot certify all its behavior. Use the independent FM-10 contracts for three core decisions. Restrict the initial repair boundary to review_state. An unchanged controller tests the candidate in a separate tree. A repaired engine must still pass the full framework suite before adoption.

This supersedes the replacement criterion for issue 9. Preserve BR-04 and ADR-02 as long-term constraints. Defer replacement under OBL-15 until a concrete need justifies a second engine. A future migration must replay both sample projects and document discrepancies and fallback. If the current implementation itself is suspect, an independently trusted controller and external review are needed. Self-checks cannot establish the trustworthiness of their own execution environment.

Use the accepted verifies edges in metadata/semantic.json to assign unittest methods to requirements. Keep acceptance scenarios and lifecycle decisions in metadata/development.json. Derive runner IDs from the anchored declarations. A second hand-maintained list could disagree with the graph. Tests of internal mechanics can remain unlinked. Do not infer direct requirement coverage from the call graph. Other projects may keep explicit runner IDs when static unittest discovery would miss dynamically generated tests.
