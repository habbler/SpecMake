---
name: maintain-traceability
description: Resolve moved or changed SpecMake fragments and maintain their stable IDs, anchors and trace edges.
---

Audit selectors for moved, split and retired IDs. Check the refreshed component and process views. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Compare old and current IDs, bytes and scope. Consult the diff, exact quotation, prefix and suffix, then ordered opening and closing text. Prefer unique explicit IDs. For anonymous regions present weak candidates for review. A duplicated quote is insufficient to rebind an identity. Record splits and merges as proposed lineage.

Separate relocation from content change. Update metadata/dependencies/trace.json in consumer-to-prerequisite order for manual links. Edit the adjacent contract for skill dependencies. Never persist SQLite offsets as the sole binding.

Run plan and inspect the resulting trace. Return old and new locations, supporting evidence, changed links and unresolved cases. The bootstrap does not automatically resolve anonymous text.

Inspect specmake relevance-review --pending when configured. Recheck each witness before updating a decision. Keep unreviewed findings distinct from justified exclusions. Never infer applicability from test ownership alone.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- Use `specmake anchor PATH START END` on the original byte range and reject ambiguous relocations.
- After switching revisions run `specmake index` and investigate missing sources before accepting links.
- Inspect `specmake graph schema` for allowed endpoint kinds before adding a relation.
- Check cached facts with `specmake graph snapshot --audit --stats` and investigate divergence before reuse.
- Use `specmake graph python PATH` to inspect extracted declarations. Review observations before accepting them.
- Use `specmake identities collisions LEFT RIGHT` to inspect cross-branch declarations before reserving, then preview with `specmake identities reserve` and check a candidate with `specmake identities check`.
