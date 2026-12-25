# SpecMake catalog

Generated from identified sections. Edit the sources.

| ID | Section | Depends on |
|---|---|---|
| AC-01 | [Recovery and resolution](../tests/abstract/acceptance.md) | FR-02, FR-07 |
| AC-02 | [Dependency precision](../tests/abstract/acceptance.md) | FR-03 |
| AC-03 | [Safe repair](../tests/abstract/acceptance.md) | FR-04, FR-06 |
| AC-04 | [Target isolation](../tests/abstract/acceptance.md) | FR-05, FR-06 |
| AC-05 | [Bootstrap reports](../tests/abstract/acceptance.md) | BR-04, FR-08 |
| ADR-01 | [Git owns accepted state](../architecture/decisions/authority.md) | FR-07 |
| ADR-02 | [Keep the bootstrap replaceable](../architecture/decisions/authority.md) | BR-04 |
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
| RULE-01 | [Independent evidence](../rules/validators/evidence.md) | FR-06 |
| RULE-02 | [From intent to patches](../rules/transformations/refinement.md) | FR-04 |
