---
name: traceability-metadata
globs:
  - 'metadata/semantic.json'
  - 'metadata/relevance*.json'
  - 'metadata/dependencies/trace.json'
  - 'metadata/development.json'
  - 'metadata/implementations.json'
  - 'metadata/obligations/*.json'
  - 'metadata/github.json'
  - 'metadata/module-requirements.json'
---

# Traceability and metadata

If you are only reading or analysing metadata or planning, continue without pausing; report discrepancies without editing metadata or approving findings.

- Preserve stable IDs and distinctive declaration anchors. Never silently rebind an ambiguous anchor; review it instead.
- Inspect bindings before editing. Follow `metadata/dependencies/trace.json` from consumer to prerequisite and reverse edges for impact; missing links do not establish independence.
- Map each requirement to an AC that depends on its governing FM, which depends on that FR. New FRs need an obligation. Map module-only changes in `metadata/module-requirements.json`.
- Run `specmake relevance-review --pending`. Review each discrepancy against its witnesses; fix real omissions, justify deliberate exclusions with the exact finding ID, current fingerprint and a specific reason. Never update fingerprints just to clear the gate, and never approve findings during report generation.
- Never bulk-renew review digests or edit review manifests by hand. Run `specmake review FR-XX`, read the prior reason, changed inputs and checklist; cite a listed AC ID and exact mapped check name when accepting a semantic suite decision.
- Resolutions need real evidence IDs distinct from the original subjects, with blockers resolved. A changed question or digest makes a resolution receipt stale.
- Ordinary report builds and reconciliation must stay free of tracker writes. Keep private discussions and snapshots out of Git.

See `AGENTS.md`, `CONTRIBUTING.md`, `ISSUES.md`, and `documentation/relevance.md`.
