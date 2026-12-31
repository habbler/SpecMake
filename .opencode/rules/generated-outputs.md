---
name: generated-outputs
globs:
  - 'docs/**/*.html'
  - 'documentation/status.md'
  - 'documentation/system-views.md'
  - 'documentation/inventory.json'
  - 'documentation/catalog.md'
  - 'metadata/provenance/*.json'
---

# Generated reports and receipts

If you are only reading these files or planning, continue without pausing.

- Do not edit generated reports, receipts or review manifests by hand. Git owns accepted state; `.build` is disposable.
- Inspect `specmake plan` before `specmake build`. The build refuses unexpected edits.
- Refresh evidence in order: `verify --affected`, `plan`, `build`, `tools/record_checks.py`, `build`, `check`, `status`. Run `review FR-XX` for missing or stale contract reviews and rebuild.
- Regenerate views with `specmake relevance --views` into a temporary file after inspecting existing edits, then copy it into place.
- Commit changed receipts alongside their outputs. Review source and generated diffs together, including the test record and reports.
- Never bulk-renew digests or change an expected result solely to advance a status.

See `CONTRIBUTING.md`, `USING.md`, and `documentation/relevance.md`.
