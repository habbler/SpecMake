# SpecMake development status

24 requirements · 1 accepted, 14 in progress, 9 verified

7 open · 2 blocked · 0 stale · 5 resolved obligations

Test record passed · 66 passing tests on current inputs

23 of 24 requirements have mapped tests. Coverage counts links to tests, not lines of code or proof of completeness.

Gates count resolved obligations or verified requirements. States come from Git. GitHub discussions may change independently.
[Open issues](https://github.com/habbler/SpecMake/issues?q=is%3Aissue+is%3Aopen) · [Closed issues](https://github.com/habbler/SpecMake/issues?q=is%3Aissue+is%3Aclosed)

## Milestones

| Milestone | State | Gates | Exit criterion | Work |
|---|---|---|---|---|
| Bootstrap and adoption | complete | 3/3 | Rebuild reports and inspect independent projects, decisions and status. | [FR-09](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) [FR-10](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) [FR-11](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) |
| 0.4 · Reusable agent-assisted development | complete | 3/3 | Check affected inputs, protect authored work and install portable skills. | [FR-12](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) [FR-13](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) [FR-14](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) |
| M0 · Design review | complete | 1/1 | Record a disposition for every disputed decision and accept the minimum M1 scope. | OBL-10 |
| M1 · Vocabulary | complete | 2/2 | Accept the valid extension and reject all malformed variants in AC-13. | OBL-11 [FR-15](https://github.com/habbler/SpecMake/blob/main/specifications/functional/ontology.md) |
| M2 · Typed graph | complete | 2/2 | Preserve every old pair and pass endpoint, provenance and parallel-edge cases. | OBL-12 [FR-16](https://github.com/habbler/SpecMake/blob/main/specifications/functional/ontology.md) |
| M3 · External identity | complete | 2/2 | Preserve moved identities and refuse ambiguous or incomplete bindings. | [OBL-01](https://github.com/habbler/SpecMake/issues/1) [FR-17](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) |
| M4 · Graph queries | in progress | 0/2 | Match scoped witnesses and distinguish partial, unknown and empty results. | [OBL-04](https://github.com/habbler/SpecMake/issues/4) [FR-18](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) |
| M5 · Property reads | in progress | 0/2 | Demonstrate selective invalidation and replacement of reads with equal results. | [OBL-02](https://github.com/habbler/SpecMake/issues/2) [FR-19](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) |
| M6 · Incremental index | in progress | 0/2 | Zero cold versus warm discrepancies on [EX-04](https://github.com/habbler/SpecMake/blob/main/tests/abstract/worked-examples.md) including branch and merge trials. | [OBL-03](https://github.com/habbler/SpecMake/issues/3) [FR-20](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) |
| M7 · Python facts | in progress | 1/2 | Pass [AC-19](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) with no source edits or execution. Compare with a provider adapter. | OBL-13 [FR-21](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) |
| M8 · Trace explorer | in progress | 0/2 | All visible paths agree with snapshot queries and [AC-20](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) exposes no private data. | OBL-14 [FR-22](https://github.com/habbler/SpecMake/blob/main/specifications/functional/exploration.md) |
| M9 · Semantic revalidation | in progress | 0/2 | Demonstrate safe cutoff, unknown handling and rejection of circular support. | [OBL-06](https://github.com/habbler/SpecMake/issues/6) [FR-23](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) |
| M10 · Controlled repair | in progress | 0/3 | Preserve protected work and obtain a clean second plan after AC-22. | [OBL-05](https://github.com/habbler/SpecMake/issues/5) [OBL-07](https://github.com/habbler/SpecMake/issues/7) [FR-24](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) |
| Multiple implementations | blocked | 0/2 | Share compatible results and compare independent executable targets. | [OBL-07](https://github.com/habbler/SpecMake/issues/7) [OBL-08](https://github.com/habbler/SpecMake/issues/8) |
| Self-hosting | blocked | 0/1 | Reproduce the bootstrap&#x27;s conclusions with an independent engine. | [OBL-09](https://github.com/habbler/SpecMake/issues/9) |

## Requirements

| Requirement | Stage | Implemented scope and gaps | Work |
|---|---|---|---|
| [FR-01](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Identify fragments | in progress | Explicit headings and mapped files work. Multiple regions and scope changes remain. | [OBL-01](https://github.com/habbler/SpecMake/issues/1) |
| [FR-02](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Relocate safely | in progress | The index records byte spans and text anchors. Anonymous matching is pending. | [OBL-01](https://github.com/habbler/SpecMake/issues/1) |
| [FR-03](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Track the actual inputs | in progress | Declared inputs invalidate transitively. Dynamic reads and early cutoff remain. | [OBL-02](https://github.com/habbler/SpecMake/issues/2) [OBL-04](https://github.com/habbler/SpecMake/issues/4) |
| [FR-04](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Validate before editing | accepted | Read-only planning exists. General validation and repair are planned. | [OBL-05](https://github.com/habbler/SpecMake/issues/5) |
| [FR-05](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Manage target lifetimes | in progress | Report targets support collision checks and retirement previews. Implementation adapters are pending. | [OBL-07](https://github.com/habbler/SpecMake/issues/7) |
| [FR-06](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Verify claims | in progress | Resolution receipts track digests. Formal checks and independent target comparisons are pending. | [OBL-06](https://github.com/habbler/SpecMake/issues/6) [OBL-08](https://github.com/habbler/SpecMake/issues/8) |
| [FR-07](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Recover across revisions | in progress | Cold reconstruction works. Branch and merge conflicts still need explicit handling. | [OBL-03](https://github.com/habbler/SpecMake/issues/3) |
| [FR-08](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Report and review | in progress | Plan shows destinations and optional diffs. Review history and per-artifact explanations remain. | [OBL-04](https://github.com/habbler/SpecMake/issues/4) |
| [FR-09](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Adopt a project without moving its sources | verified | Initialization, discovery and in-place adoption work across independent roots. | — |
| [FR-10](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Track unresolved engineering obligations | verified | Offline groups, tracker previews, reconciliation and guarded publication work. Live CLI authentication is outside the automated suite. | — |
| [FR-11](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Report development status | verified | The CLI, Markdown and handbook use one development model. | — |
| [FR-12](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Verify changes across declared dependencies | verified | Passing evidence and a separate versioned review gate verified and released claims. | — |
| [FR-13](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Preserve authored content during generation | verified | Protected report writes with mixed sections and best-effort rollback. | — |
| [FR-14](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) Install project agent workflows | verified | Portable agent procedures with configurable language and local guidance. | — |
| [FR-15](https://github.com/habbler/SpecMake/blob/main/specifications/functional/ontology.md) Validate a versioned vocabulary | verified | Validate schema 1, additive kinds, signatures and invalid candidates before graph publication. | OBL-11 |
| [FR-16](https://github.com/habbler/SpecMake/blob/main/specifications/functional/ontology.md) Keep typed assertions distinct | verified | Preserve legacy pairs, distinct typed edges, provenance and standing with explicit gaps. | OBL-12 |
| [FR-17](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) Bind external identities to regions | verified | Resolve UTF-8 region sets by quotation and context. Ambiguity blocks binding. Record explicit split lineage. | — |
| [FR-18](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) Query a bounded graph | in progress | Queries return scoped paths and incompleteness. Revision comparisons use explicit snapshots. Integrated historical queries remain open. | — |
| [FR-19](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) Declare what a dependency consumes | in progress | Compare named observations, selectors and declared membership. Automatic discovery of negative and conditional reads remains open. | — |
| [FR-20](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) Maintain an equivalent incremental index | in progress | SQLite reuses Python parses and updates changed rows. Full graph comparison still scans all declarations. Branch and merge scheduling remains open. | — |
| [FR-21](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) Extract Python observations | in progress | Opt-in Python AST suggestions include spans and static calls. Relative imports and dynamic dispatch remain incomplete. | OBL-13 |
| [FR-22](https://github.com/habbler/SpecMake/blob/main/specifications/functional/exploration.md) Inspect one revision offline | in progress | Offline allowlisted trace with search and bidirectional links. Interactive revision filtering and evidence drill-down remain open. | OBL-14 |
| [FR-23](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) Revalidate and justify each cutoff | in progress | Advisory support assessment detects cycles and disputes. No semantic cutoff may skip mandatory validation. | — |
| [FR-24](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) Bound a repair by affected claims | in progress | Preview one trusted replacement in a temporary copy. Multi-file generation, independent oracle analysis and general repair remain open. | — |

## Outstanding work

| ID | Obligation | State | Blocked by | Issue |
|---|---|---|---|---|
| [OBL-02](https://github.com/habbler/SpecMake/issues/2) | Track dynamic reads and stop propagation at unchanged projections | open | — | [#2](https://github.com/habbler/SpecMake/issues/2) |
| [OBL-03](https://github.com/habbler/SpecMake/issues/3) | Recover validation state across branch switches and merges | open | — | [#3](https://github.com/habbler/SpecMake/issues/3) |
| [OBL-04](https://github.com/habbler/SpecMake/issues/4) | Explain planned changes and review outcomes per artifact | open | — | [#4](https://github.com/habbler/SpecMake/issues/4) |
| [OBL-05](https://github.com/habbler/SpecMake/issues/5) | Build an isolated generation and repair pipeline | open | — | [#5](https://github.com/habbler/SpecMake/issues/5) |
| [OBL-06](https://github.com/habbler/SpecMake/issues/6) | Define a formal contract language and independent evidence checks | open | — | [#6](https://github.com/habbler/SpecMake/issues/6) |
| [OBL-07](https://github.com/habbler/SpecMake/issues/7) | Compose implementation targets and track shared ownership | open | — | [#7](https://github.com/habbler/SpecMake/issues/7) |
| [OBL-08](https://github.com/habbler/SpecMake/issues/8) | Compare independent implementations on shared abstract cases | blocked | [OBL-06](https://github.com/habbler/SpecMake/issues/6) [OBL-07](https://github.com/habbler/SpecMake/issues/7) | [#8](https://github.com/habbler/SpecMake/issues/8) |
| [OBL-09](https://github.com/habbler/SpecMake/issues/9) | Replace the bootstrap after independent engine comparison | blocked | [OBL-02](https://github.com/habbler/SpecMake/issues/2) [OBL-05](https://github.com/habbler/SpecMake/issues/5) [OBL-08](https://github.com/habbler/SpecMake/issues/8) | [#9](https://github.com/habbler/SpecMake/issues/9) |
| OBL-14 | Choose a safe explorer export | open | OBL-12 | internal |

## Resolved work

| ID | Obligation | State | Blocked by | Issue |
|---|---|---|---|---|
| [OBL-01](https://github.com/habbler/SpecMake/issues/1) | Resolve anonymous and multi-region artifacts across edits | resolved | — | [#1](https://github.com/habbler/SpecMake/issues/1) |
| OBL-10 | Review M0 and authorize only the agreed scope | resolved | — | internal |
| OBL-11 | Bound vocabulary extension | resolved | OBL-10 | internal |
| OBL-12 | Migrate existing prerequisite edges | resolved | OBL-11 | internal |
| OBL-13 | Select a Python fact provider | resolved | OBL-12 | internal |

## Decisions needed

| Work | Question |
|---|---|
| OBL-14 | Which fields may be public and can a staged StrictDoc export preserve the same filtered paths? |
| [OBL-02](https://github.com/habbler/SpecMake/issues/2) | Which scheduler and representation should track collection membership? |
| [OBL-06](https://github.com/habbler/SpecMake/issues/6) | Which formal language and checker should express the first business predicate? |

## Test coverage

| ID | Scenarios | Evidence | Contract review | Mapped checks |
|---|---|---|---|---|
| [FR-01](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-01](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | — | [test_move](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) [test_duplicate](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) |
| [FR-02](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-01](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | — | [test_move](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) |
| [FR-03](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-02](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | — | [test_existing](https://github.com/habbler/SpecMake/blob/main/tests/python/test_projects.py) |
| [FR-04](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-03](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | unmapped | — | — |
| [FR-05](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-04](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | — | [test_targets](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) [test_conflict](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) |
| [FR-06](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-04](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) [AC-08](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | — | [test_receipt](https://github.com/habbler/SpecMake/blob/main/tests/python/test_obligations.py) |
| [FR-07](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-01](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) [AC-08](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | — | [test_recover](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) [test_group_recovery](https://github.com/habbler/SpecMake/blob/main/tests/python/test_obligations.py) |
| [FR-08](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-05](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) [AC-06](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | — | [test_body](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) [test_handbook](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) [test_project_handbook](https://github.com/habbler/SpecMake/blob/main/tests/python/test_bootstrap.py) |
| [FR-09](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-07](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | current | [test_new](https://github.com/habbler/SpecMake/blob/main/tests/python/test_projects.py) [test_existing](https://github.com/habbler/SpecMake/blob/main/tests/python/test_projects.py) [test_escape](https://github.com/habbler/SpecMake/blob/main/tests/python/test_projects.py) |
| [FR-10](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-08](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | current | [test_tracker_round_trip](https://github.com/habbler/SpecMake/blob/main/tests/python/test_projects.py) [test_blockers](https://github.com/habbler/SpecMake/blob/main/tests/python/test_obligations.py) [test_publish_once](https://github.com/habbler/SpecMake/blob/main/tests/python/test_obligations.py) [test_reconciliation](https://github.com/habbler/SpecMake/blob/main/tests/python/test_obligations.py) |
| [FR-11](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-09](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | current | [test_record_refresh_cannot_approve](https://github.com/habbler/SpecMake/blob/main/tests/python/test_development.py) [test_acceptance_and_mapping](https://github.com/habbler/SpecMake/blob/main/tests/python/test_development.py) [test_released_needs_review](https://github.com/habbler/SpecMake/blob/main/tests/python/test_development.py) [test_views](https://github.com/habbler/SpecMake/blob/main/tests/python/test_development.py) [test_stale](https://github.com/habbler/SpecMake/blob/main/tests/python/test_development.py) [test_blocker](https://github.com/habbler/SpecMake/blob/main/tests/python/test_development.py) [test_missing](https://github.com/habbler/SpecMake/blob/main/tests/python/test_development.py) |
| [FR-12](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-10](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | current | [test_one_cent](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_review_boundary](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_validate](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_upstream](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_obligation](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_unknown](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_input_race](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) |
| [FR-13](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-11](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | current | [test_edited_and_concurrent](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_mixed](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_protected](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) [test_rollback](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) |
| [FR-14](https://github.com/habbler/SpecMake/blob/main/specifications/functional/system.md) | [AC-12](https://github.com/habbler/SpecMake/blob/main/tests/abstract/acceptance.md) | passed | current | [test_agent_pack](https://github.com/habbler/SpecMake/blob/main/tests/python/test_adoption.py) |
| [FR-15](https://github.com/habbler/SpecMake/blob/main/specifications/functional/ontology.md) | [AC-13](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | current | [test_profile](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-16](https://github.com/habbler/SpecMake/blob/main/specifications/functional/ontology.md) | [AC-14](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | current | [test_import](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_roundtrip](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_provider_relink](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_scope_and_version](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-17](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) | [AC-15](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | current | [test_external](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_lineage](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_multi_region_recovery](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-18](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) | [AC-16](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | — | [test_queries](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_locations](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_scope_and_version](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-19](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) | [AC-17](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | — | [test_property_reads](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_locations](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_scope_and_version](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-20](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) | [AC-18](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | — | [test_warm_cold](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_provider_relink](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-21](https://github.com/habbler/SpecMake/blob/main/specifications/functional/semantic-index.md) | [AC-19](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | — | [test_static](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_provider_relink](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-22](https://github.com/habbler/SpecMake/blob/main/specifications/functional/exploration.md) | [AC-20](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | — | [test_public](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-23](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) | [AC-21](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | — | [test_assurance](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) [test_property_reads](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |
| [FR-24](https://github.com/habbler/SpecMake/blob/main/specifications/functional/change-management.md) | [AC-22](https://github.com/habbler/SpecMake/blob/main/tests/abstract/semantic-index.md) | passed | — | [test_trial](https://github.com/habbler/SpecMake/blob/main/tests/python/test_semantic.py) |

## Delivered changes

| Commit | Capability |
|---|---|
| [cb831bf8](https://github.com/habbler/SpecMake/commit/cb831bf8f9384f8fc1cd95e72ced3546cd12f4ac) | Development status and evidence reporting |
| [adb3dbcf](https://github.com/habbler/SpecMake/commit/adb3dbcff5607a915e4042d687e54e3970f6f5b7) | Searchable handbook |
| [97c076b8](https://github.com/habbler/SpecMake/commit/97c076b87cac386b82b6bad579841875966d0e38) | Reusable CLI and adoption |
| [8e595a07](https://github.com/habbler/SpecMake/commit/8e595a07e44d7164da0d1d21e01bb668c1973c59) | Obligations and GitHub reconciliation |
