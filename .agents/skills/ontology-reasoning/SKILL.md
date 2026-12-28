---
name: ontology-reasoning
description: Explain scoped claims with witnesses, rule evaluation and independent assessment.
---

Use `specmake relevance change.json` when available. Otherwise broaden review and state gaps. Reproduce the conclusion from pinned premises and challenge one assumption.

Write the question as a relation over typed identities. Pin the snapshot, context, applicable definitions and rule inputs. Inspect each path and report its origin and standing. Separate asserted facts from derived conclusions. An absent edge in a partial model leaves the question open.

For example, to check coverage of a requirement, compare a known test witness with a missing test under an incomplete inventory. Report unknown unless the relevant inventory is explicitly complete. Repeat after withdrawing a premise and compare the witnesses. Report contradictions and limits alongside the answer. Never promote a conclusion into an accepted fact during investigation.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- In the relevance example run `specmake graph why model:component:Ledger FM-01 --model --text` to trace a model path and check process scope.
- Use `specmake capabilities` to discover read operations and check effects before choosing one.
- Run `specmake rules program.json --cold` on the same facts to challenge a cached result. Trace witnesses and check completeness before negation.
- In a trusted SpecMake checkout use `specmake assess --baseline HEAD --candidate HEAD` as a control, then substitute pinned revisions. Treat unanswered questions as gaps. Never run candidate code as the controller.
