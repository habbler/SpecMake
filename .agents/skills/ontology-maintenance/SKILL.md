---
name: ontology-maintenance
description: Maintain ontology definitions, review proposed facts and map independent vocabularies.
---

Use `specmake relevance change.json` when available. Otherwise broaden review and state gaps. Compare affected identities and independent witnesses before and after the change.

Pin the revision, namespace, version and intended context. Use the change brief to find readers. Compare declared definitions with projected facts and their origins. Edit the authoritative source only after authorization. A display-name match across versions is insufficient to merge identities.

For a proposed term, inspect each supporting observation and its provenance. Discount repeated observations from the same origin. Record counterexamples, contradictions and missing evidence separately. A proposal cannot approve itself. Keep disputed changes pending.

For migration, enumerate affected consumers, test an intended mapping and a context where it must fail. Recheck old paths, rerun affected tests and compare competency answers with a frozen controller. Report the delta and any rollback needed before publishing.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- Use `specmake graph show ontology:specmake:1:kind:Requirement` to inspect a reflected kind and compare its identity with the authoritative schema.
- Use `specmake learn observations.json --at HEAD` in a pinned checkout and review independent sources and conflicts. The output proposes changes without applying them.
- Adapt `specmake compose manifest.json --from sales@2/Order --to plant --context '{"mode":"direct"}'` to the declared endpoints. Check a mismatched context too. Do not assume reverse or transitive mappings.
- Inspect a target-neutral mapping selection with `specmake types examples/typed-accounting/types.json --use invoice` and review ambiguity, gap diagnostics, basis and excluded witnesses without generating code.
