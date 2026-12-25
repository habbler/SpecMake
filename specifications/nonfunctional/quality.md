# Quality requirements

M0 proposal for review. The examples describe expected behavior.

## NFR-01 Reproducibility

Proposed. Under fixed inputs, versions and environment, demand zero differences in normalized graph, observations, obligations and plan between cold and warm runs after every edit in EX-04. Ignore cache internals only. Exercise AC-18.

## NFR-02 Non-invasive adoption

Proposed. During indexing, querying and planning, require zero changes to tracked inputs and no execution of project code. Rebuild offline with only the declared dependencies. Verify by tree comparison and a sentinel import. Exercise AC-19.

## NFR-03 Explainability

Proposed. Every emitted invalidation and inferred link must have a retrievable witness or an explicit unresolved diagnostic. Check all records in the four worked examples. Never hide a traversal limit. Exercise AC-16.

## NFR-04 Performance accounting

Proposed. Measure elapsed time, peak memory, bytes read, recomputed nodes and executed checks for cold, warm and one-leaf edits at 100, 1,000 and 10,000 nodes. Report median and p95 over 30 measured runs with machine and cache conditions. Require zero executed validators on unchanged current inputs in affected-only mode. Latency budgets await measurements. Exercise AC-18.

## NFR-05 Portability and extension

Proposed. A project can disable one optional provider and still inspect accepted facts. A new vocabulary extension must not require edits to core source. Test with two profiles and a missing provider. Exercise AC-13.

## NFR-06 Safe publication

Proposed. Public projections include only explicitly publishable fields. Escape untrusted text. Search, navigation and serialized data must expose zero occurrences of a private sentinel. Every visible internal link resolves offline. Exercise AC-20.
