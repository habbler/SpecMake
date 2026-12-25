---
name: manage-target
description: Add, clone, change or retire SpecMake targets and assess shared output ownership.
---

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Inspect targets, documentation and metadata/provenance/reports.json. Distinguish an executable report target from a proposed language adapter. For a report choose an unused stem, markdown or json format and a unique flat output name under documentation. For a clone change the destination before building.

For changes compare old and new paths and affected consumers. For retirement list live owners and changed bytes before removal. Removing a definition does not authorize deleting a modified output. Preserve orphans for review.

Run plan, inspect destinations, then build for an authorized change. Check unaffected reports and run the suite. Report retained outputs and unsupported dimensions.
