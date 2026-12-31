---
name: evidence-review-commands
keywords:
  - 'record checks'
  - 'record_checks.py'
  - 'build reports'
  - 'rebuild reports'
  - 'regenerate reports'
  - 'accept the review'
  - 'accept review'
  - 'renew review'
  - 'bulk-renew'
  - 'mutation run'
  - 'mutation campaign'
  - 'run a mutation campaign'
hooks:
  - type: PreToolUse
    tool: bash
    match: '(specmake(\.py)?\b.*\s(build|review|mutation)\b|tools/record_checks\.py)'
  - type: PreToolUse
    tool: shell
    match: '(specmake(\.py)?\b.*\s(build|review|mutation)\b|tools/record_checks\.py)'
---

# High-stakes evidence and review commands

If you are only reading reports or planning, continue without pausing.

Before running these commands, remember:

- Inspect `specmake plan` before `build`; the build refuses unexpected edits.
- Run `specmake check` before rebuilding so drift remains visible.
- `tools/record_checks.py` records the full suite. Keep focused runs and partial universes separate from full-suite receipts.
- `specmake review FR-XX`: read the prior reason, changed inputs and checklist. Never bulk-renew digests or edit review manifests by hand. Cite a listed AC ID and exact mapped check name when accepting a semantic suite decision; leave disagreements, failing checks and incomplete evidence pending. Explicit acceptance follows `USING.md`, then rebuild and check.
- `specmake mutation run` is an explicit optional campaign: stage reviewed inputs, use a trusted checkout, and review `metadata/provenance/mutation.json` before retaining it. Ordinary reporting, check, hooks and CI never run mutation plugins.

See `CONTRIBUTING.md`, `USING.md` and `documentation/mutation-testing.md`.
