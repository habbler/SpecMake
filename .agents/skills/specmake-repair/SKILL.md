---
name: specmake-repair
description: Prepare a minimal SpecMake implementation repair, validate it in isolation and apply only an authorized preview.
---

Compare the candidate with the selected scope and protected owners. Report classification changes separately from the authorized repair. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

# Prepare a controlled repair

Use the project root and its AGENTS.md. Inspect current edits. Run `specmake revalidate` and `specmake repair plan`. Identify the accepted rule, counterexample, owners, protected sections and reviewers. Stop for unresolved intent. If the project has no implementation manifest, propose the narrowest mapping separately. Never expand permissions to make a candidate pass.

Inspect the commands and code before executing anything. Temporary copies do not sandbox code. Only use trusted validators and candidates. Check independent examples on both sides of the boundary. If the test or specification needs changing, settle that independently before creating a repair. Keep accepted expectations, checkers, metadata and unrelated files out of the candidate.

Create a new temporary directory outside the checkout. Mirror only changed output paths, including unchanged text around editable regions. Prefer a data change when configuration already controls the behavior. Preserve passing code. Run `specmake repair plan DIR` and inspect the diff. Run `specmake repair preview DIR` once. On failure report the cause. Retry only with a new specific hypothesis within the authorized budget. Treat missing evidence or a timeout as inconclusive.

Show the diff, changed owners, omitted-file checks and digest. Apply only when authorized for that change using `specmake repair apply DIR --accept DIGEST`. A stale preview requires fresh review. Never substitute a newly computed digest without reviewing the new patch. Verify an empty writes list on a second `specmake repair plan DIR`. Run `specmake verify`, inspect review gates and report changes, then rebuild authorized reports and run `specmake check`. Do not grant approvals or publish as a side effect of repair.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- Use `specmake repair plan` with explicit candidate inputs to check the affected file boundary before any write.
