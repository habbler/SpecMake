---
name: manage-target
description: Add, clone, change or retire SpecMake targets and assess shared output ownership.
---

Check published views against the model and inspect ownership before replacing any output. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Inspect targets, documentation and metadata/provenance/reports.json. Distinguish an executable report target from a proposed language adapter. The singleton github-pages format owns docs/index.html. Check the worked example, template, public content and trace links before publishing. For a flat report choose an unused stem, markdown, json or development format and a unique flat output name under documentation. A development target uses a Markdown destination and the project's reviewed evidence map. For a clone change the destination before building.

For changes compare old and new paths and affected consumers. For retirement list live owners and changed bytes before removal. Removing a definition does not authorize deleting a modified output. Preserve orphans for review.

Run plan, inspect destinations, then build for an authorized change. Check unaffected reports and run the suite. Report retained outputs and unsupported dimensions.

Review ownership and specmake plan --diff. Protect authored and external destinations. For mixed reports keep manual edits outside the single marked region. Never discard local edits to force a build.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- Check ownership with `specmake plan --diff` and stop on hand edits.
- Run `specmake plan` before building and identify affected targets.
- Review `specmake plan --diff` for preserved handwritten regions and refuse destructive regeneration.
