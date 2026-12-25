# SpecMake catalog

Generated from identified sections. Edit the sources.

| ID | Section | Depends on |
|---|---|---|
| AC-01 | [Recovery and resolution](../tests/abstract/acceptance.md) | FR-02, FR-07 |
| AC-02 | [Dependency precision](../tests/abstract/acceptance.md) | FR-03 |
| AC-03 | [Safe repair](../tests/abstract/acceptance.md) | FR-04, FR-06 |
| AC-04 | [Target isolation](../tests/abstract/acceptance.md) | FR-05, FR-06 |
| AC-05 | [Bootstrap reports](../tests/abstract/acceptance.md) | BR-04, FR-08 |
| AC-06 | [Public handbook](../tests/abstract/acceptance.md) | RULE-04 |
| AC-07 | [Independent projects](../tests/abstract/acceptance.md) | FR-09 |
| AC-08 | [Issue reconciliation](../tests/abstract/acceptance.md) | ADR-04, FR-10 |
| AC-09 | [Development status](../tests/abstract/acceptance.md) | FR-11 |
| AC-10 | [Verification and safe adoption](../tests/abstract/acceptance.md) | FR-12 |
| AC-11 | [Protected writes](../tests/abstract/acceptance.md) | FR-13 |
| AC-12 | [Reusable workflows](../tests/abstract/acceptance.md) | FR-14 |
| ADR-01 | [Git owns accepted state](../architecture/decisions/authority.md) | FR-07 |
| ADR-02 | [Keep the bootstrap replaceable](../architecture/decisions/authority.md) | BR-04 |
| ADR-03 | [Project boundary](../architecture/decisions/authority.md) | FR-09 |
| ADR-04 | [Separate engineering state from tracker state](../architecture/decisions/authority.md) | FR-10 |
| ARCH-01 | [Boundaries](../architecture/patterns/pipeline.md) | FR-01, FR-08 |
| ARCH-02 | [Planning and execution](../architecture/patterns/pipeline.md) | FM-01, FM-02 |
| ARCH-03 | [Targets and sharing](../architecture/patterns/pipeline.md) | FM-03 |
| ARCH-04 | [Identity and evidence](../architecture/constraints/anchors.md) | FR-01 |
| ARCH-05 | [Resolution policy](../architecture/constraints/anchors.md) | FR-02 |
| BR-01 | [Preserve engineering decisions](../specifications/business/intent.md) |  |
| BR-02 | [Support several implementations](../specifications/business/intent.md) |  |
| BR-03 | [Keep the project recoverable](../specifications/business/intent.md) |  |
| BR-04 | [Apply the system to itself](../specifications/business/intent.md) |  |
| FM-01 | [State and observations](../specifications/formal/model.md) | FR-03, FR-06 |
| FM-02 | [Repair relation](../specifications/formal/model.md) | FR-04 |
| FM-03 | [Invariants](../specifications/formal/model.md) | FR-05, FR-07 |
| FR-01 | [Identify fragments](../specifications/functional/system.md) | BR-03 |
| FR-02 | [Relocate safely](../specifications/functional/system.md) | FR-01 |
| FR-03 | [Track the actual inputs](../specifications/functional/system.md) | BR-01 |
| FR-04 | [Validate before editing](../specifications/functional/system.md) | BR-01, FR-03 |
| FR-05 | [Manage target lifetimes](../specifications/functional/system.md) | BR-02 |
| FR-06 | [Verify claims](../specifications/functional/system.md) | BR-01, BR-02 |
| FR-07 | [Recover across revisions](../specifications/functional/system.md) | BR-03 |
| FR-08 | [Report and review](../specifications/functional/system.md) | BR-01, BR-04 |
| FR-09 | [Adopt a project without moving its sources](../specifications/functional/system.md) | BR-03, BR-04 |
| FR-10 | [Track unresolved engineering obligations](../specifications/functional/system.md) | FR-06, FR-07, FR-08 |
| FR-11 | [Report development status](../specifications/functional/system.md) | FR-08, FR-10 |
| FR-12 | [Verify changes across declared dependencies](../specifications/functional/system.md) | BR-01, BR-03 |
| FR-13 | [Preserve authored content during generation](../specifications/functional/system.md) | BR-01 |
| FR-14 | [Install project agent workflows](../specifications/functional/system.md) | BR-04 |
| PROC-01 | [specify](../.agents/skills/specify/SKILL.md) | SK-01 |
| PROC-02 | [formalize](../.agents/skills/formalize/SKILL.md) | SK-02 |
| PROC-03 | [impact-analysis](../.agents/skills/impact-analysis/SKILL.md) | SK-03 |
| PROC-04 | [design](../.agents/skills/design/SKILL.md) | SK-04 |
| PROC-05 | [implement](../.agents/skills/implement/SKILL.md) | SK-05 |
| PROC-06 | [generate-tests](../.agents/skills/generate-tests/SKILL.md) | SK-06 |
| PROC-07 | [verify](../.agents/skills/verify/SKILL.md) | SK-07 |
| PROC-08 | [manage-target](../.agents/skills/manage-target/SKILL.md) | SK-08 |
| PROC-09 | [architecture-review](../.agents/skills/architecture-review/SKILL.md) | SK-09 |
| PROC-10 | [maintain-traceability](../.agents/skills/maintain-traceability/SKILL.md) | SK-10 |
| PROC-11 | [triage-issue](../.agents/skills/triage-issue/SKILL.md) | SK-11 |
| PROC-12 | [resolve-issue](../.agents/skills/resolve-issue/SKILL.md) | SK-12 |
| PROC-13 | [request-decision](../.agents/skills/request-decision/SKILL.md) | SK-13 |
| PROC-14 | [reconcile-issues](../.agents/skills/reconcile-issues/SKILL.md) | SK-14 |
| PROC-15 | [prepare-pull-request](../.agents/skills/prepare-pull-request/SKILL.md) | SK-15 |
| RULE-01 | [Independent evidence](../rules/validators/evidence.md) | FR-06 |
| RULE-02 | [From intent to patches](../rules/transformations/refinement.md) | FR-04 |
| RULE-03 | [Versioned skill contracts](../rules/agent-workflows.md) | BR-04, FR-03, FR-06 |
| RULE-04 | [GitHub Pages handbook](../rules/generators/reports.md) | BR-04, FR-05, FR-08 |
| RULE-05 | [Development report](../rules/generators/reports.md) | FR-10, FR-11 |
| SK-01 | [specify contract](../.agents/skills/specify/contract.json) | BR-01, FR-08, RULE-03 |
| SK-02 | [formalize contract](../.agents/skills/formalize/contract.json) | FM-01, FM-02, FM-03, RULE-03 |
| SK-03 | [impact-analysis contract](../.agents/skills/impact-analysis/contract.json) | ARCH-02, ARCH-03, FR-03, RULE-03 |
| SK-04 | [design contract](../.agents/skills/design/contract.json) | ADR-01, ARCH-01, ARCH-03, RULE-03 |
| SK-05 | [implement contract](../.agents/skills/implement/contract.json) | ARCH-02, FM-02, FR-04, RULE-03 |
| SK-06 | [generate-tests contract](../.agents/skills/generate-tests/contract.json) | AC-03, FR-06, RULE-01, RULE-03 |
| SK-07 | [verify contract](../.agents/skills/verify/contract.json) | AC-10, FM-01, FR-07, FR-12, RULE-01, RULE-03 |
| SK-08 | [manage-target contract](../.agents/skills/manage-target/contract.json) | AC-04, AC-11, ARCH-03, FR-05, FR-13, RULE-03, RULE-04, RULE-05 |
| SK-09 | [architecture-review contract](../.agents/skills/architecture-review/contract.json) | ADR-01, ARCH-01, FM-03, RULE-03 |
| SK-10 | [maintain-traceability contract](../.agents/skills/maintain-traceability/contract.json) | ARCH-04, ARCH-05, FR-01, RULE-03 |
| SK-11 | [triage-issue contract](../.agents/skills/triage-issue/contract.json) | AC-08, ADR-04, FR-10, RULE-03 |
| SK-12 | [resolve-issue contract](../.agents/skills/resolve-issue/contract.json) | AC-08, ADR-04, FR-10, RULE-03 |
| SK-13 | [request-decision contract](../.agents/skills/request-decision/contract.json) | AC-08, ADR-04, FR-10, RULE-03 |
| SK-14 | [reconcile-issues contract](../.agents/skills/reconcile-issues/contract.json) | AC-08, ADR-04, FR-10, RULE-03 |
| SK-15 | [prepare-pull-request contract](../.agents/skills/prepare-pull-request/contract.json) | AC-08, ADR-04, FR-10, RULE-03 |
