# Proposed delivery sequence

M0 proposal for review. The examples describe expected behavior.

## PLAN-00 M0 Design review

Proposed. This is the starting milestone. Deliverable — Review this proposal, examples and migration risks. Exit — Record a disposition for every disputed decision and accept the minimum M1 scope. Track OBL-10.

## PLAN-01 M1 Vocabulary

Proposed. Requires M0. Deliverable — Versioned registry and validation diagnostics. Exit — Accept the valid extension and reject all malformed variants in AC-13. Track OBL-11.

## PLAN-02 M2 Typed graph

Proposed. Requires M1. Deliverable — Import and compatibility projection. Exit — Preserve every old pair and pass endpoint, provenance and parallel-edge cases. Track OBL-12.

## PLAN-03 M3 External identity

Proposed. Requires M2. Deliverable — Region anchors and resolution decisions. Exit — Preserve moved identities and refuse ambiguous or incomplete bindings. Track OBL-01.

## PLAN-04 M4 Graph queries

Proposed. Requires M2, M3. Deliverable — Machine-readable queries and explanation paths. Exit — Match scoped witnesses and distinguish partial, unknown and empty results. Track OBL-04.

## PLAN-05 M5 Property reads

Proposed. Requires M4. Deliverable — Versioned observation records and change classes. Exit — Demonstrate selective invalidation and replacement of reads with equal results. Track OBL-02.

## PLAN-06 M6 Incremental index

Proposed. Requires M5. Deliverable — Clean reference comparison and fallback. Exit — Zero cold versus warm discrepancies on EX-04 including branch and merge trials. Track OBL-03.

## PLAN-07 M7 Python facts

Proposed. Requires M3, M6. Deliverable — Optional Python extractor and provider diagnostics. Exit — Pass AC-19 with no source edits or execution. Compare with a provider adapter. Track OBL-13.

## PLAN-08 M8 Trace explorer

Proposed. Requires M4, M6. Deliverable — Filtered offline export and text navigation. Exit — All visible paths agree with snapshot queries and AC-20 exposes no private data. Track OBL-14.

## PLAN-09 M9 Semantic revalidation

Proposed. Requires M5, M6, M7. Deliverable — Property evidence and independent review integration. Exit — Demonstrate safe cutoff, unknown handling and rejection of circular support. Track OBL-06.

## PLAN-10 M10 Controlled repair

Proposed. Requires M9. Deliverable — Staging, target ownership and recovery. Exit — Preserve protected work and obtain a clean second plan after AC-22. Track OBL-05, OBL-07.
