# SpecMake catalog

Generated from identified sections. Edit the sources.

| ID | Section | Depends on |
|---|---|---|
| AC-01 | [Recovery and resolution](../tests/abstract/acceptance.md) | FM-45, FR-02, FR-07 |
| AC-02 | [Dependency precision](../tests/abstract/acceptance.md) | FR-03 |
| AC-03 | [Safe repair](../tests/abstract/acceptance.md) | FR-04, FR-06 |
| AC-04 | [Target isolation](../tests/abstract/acceptance.md) | FR-05, FR-06 |
| AC-05 | [Bootstrap reports](../tests/abstract/acceptance.md) | BR-04, FR-08 |
| AC-06 | [Public handbook](../tests/abstract/acceptance.md) | FM-30, RULE-04 |
| AC-07 | [Independent projects](../tests/abstract/acceptance.md) | FM-45, FR-09 |
| AC-08 | [Issue reconciliation](../tests/abstract/acceptance.md) | ADR-04, FR-10 |
| AC-09 | [Development status](../tests/abstract/acceptance.md) | FR-11 |
| AC-10 | [Verification and safe adoption](../tests/abstract/acceptance.md) | FM-29, FM-46 |
| AC-11 | [Protected writes](../tests/abstract/acceptance.md) | FR-13 |
| AC-12 | [Reusable workflows](../tests/abstract/acceptance.md) | FM-45, FR-14 |
| AC-13 | [Vocabulary compatibility](../tests/abstract/semantic-index.md) | FR-15, NFR-05 |
| AC-14 | [Meaning survives import](../tests/abstract/semantic-index.md) | FR-16, INV-02, INV-05 |
| AC-15 | [Moves and ambiguity](../tests/abstract/semantic-index.md) | FR-17, INV-03 |
| AC-16 | [Answers and witnesses](../tests/abstract/semantic-index.md) | FR-18, INV-12, NFR-03 |
| AC-17 | [Projection precision](../tests/abstract/semantic-index.md) | FR-19, INV-08 |
| AC-18 | [Rebuild comparison](../tests/abstract/semantic-index.md) | FR-20, INV-01, INV-09, NFR-04 |
| AC-19 | [Non-executing extraction](../tests/abstract/semantic-index.md) | FM-43, FR-21, INV-04, NFR-02, UC-04 |
| AC-20 | [Offline exploration](../tests/abstract/semantic-index.md) | FR-22, NFR-06 |
| AC-21 | [Revalidation boundaries](../tests/abstract/semantic-index.md) | FM-44, FR-23, INV-06, INV-07, INV-13 |
| AC-22 | [Protected repair](../tests/abstract/semantic-index.md) | FR-24, INV-10, INV-11 |
| AC-23 | [M0 design review](../tests/abstract/semantic-index.md) | BR-05, BR-06, EX-01, EX-02, EX-03, EX-04 |
| AC-24 | [Answer without altering the project](../tests/abstract/questions.md) | AC-12, AC-16, FR-25 |
| AC-25 | [Independent outcomes and replay](../tests/abstract/differential.md) | AC-04, EX-01, FM-03, FR-06 |
| AC-26 | [Exercise the framework against itself](../tests/abstract/self-hosting.md) | AC-22, AC-25, FM-10 |
| AC-27 | [Specification coverage](../tests/abstract/coverage.md) | FR-08, FR-26, RULE-04 |
| AC-28 | [Demonstrate practical fault detection](../tests/abstract/engine-correctness.md) | AC-17, AC-21, AC-22, AC-26, ARCH-14, FM-11 |
| AC-29 | [Separate change evidence from inventory coverage](../tests/abstract/commit-check.md) | AC-26, FM-12 |
| AC-30 | [Exercise the effective hook](../tests/abstract/hook-activation.md) | AC-07, AC-29, FM-13 |
| AC-31 | [Compare a billing brief with known combinations](../tests/abstract/relevance.md) | AC-16, FM-14 |
| AC-32 | [Separate test execution from certification](../tests/abstract/relevance.md) | AC-27, AC-31, FM-15, FM-46 |
| AC-33 | [Select context in the framework checkout](../tests/abstract/relevance-adoption.md) | AC-31, FM-16 |
| AC-34 | [Carry scope across a change](../tests/abstract/relevance-adoption.md) | AC-32, AC-33, FM-17 |
| AC-35 | [Compare staged and CI verdicts](../tests/abstract/relevance-adoption.md) | AC-29, AC-33, FM-18 |
| AC-36 | [Discover omissions without inferring applicability](../tests/abstract/relevance-review.md) | AC-33, FM-19, FM-45 |
| AC-37 | [Distinguish justification from evidence](../tests/abstract/relevance-review.md) | AC-36, FM-20 |
| AC-38 | [Compare review states in Git](../tests/abstract/relevance-review.md) | AC-35, FM-21 |
| AC-39 | [Inspect the vocabulary without duplicating it](../tests/abstract/reflective-ontology.md) | FM-22 |
| AC-40 | [Model applicability in two domains](../tests/abstract/reflective-ontology.md) | FM-23 |
| AC-41 | [Plan without implying authority](../tests/abstract/reflective-ontology.md) | FM-24 |
| AC-42 | [Distinguish derivation, completeness and authorization](../tests/abstract/reflective-ontology.md) | FM-25 |
| AC-43 | [Challenge learning with negative examples](../tests/abstract/reflective-ontology.md) | FM-26 |
| AC-44 | [Import and map independent vocabularies](../tests/abstract/reflective-ontology.md) | FM-27 |
| AC-45 | [Falsify claims of complete self-description](../tests/abstract/reflective-ontology.md) | FM-28 |
| AC-46 | [Use ontology in ordinary workflows](../tests/abstract/agent-guidance.md) | FM-31 |
| AC-47 | [Maintain and reason over ontologies](../tests/abstract/agent-guidance.md) | FM-32 |
| AC-48 | [Detect missing agent guidance](../tests/abstract/agent-guidance.md) | FM-33 |
| AC-49 | [Map meaning without collapsing identities](../tests/abstract/typed-synthesis.md) | FM-34 |
| AC-50 | [Derive types with shared indices](../tests/abstract/typed-synthesis.md) | FM-35 |
| AC-51 | [Preserve program meaning through exchange](../tests/abstract/typed-synthesis.md) | FM-36 |
| AC-52 | [Challenge a producer’s typing claims](../tests/abstract/typed-synthesis.md) | FM-37 |
| AC-53 | [Distinguish balance, proof and live policy](../tests/abstract/typed-synthesis.md) | FM-38 |
| AC-54 | [Compose a typed candidate within a budget](../tests/abstract/typed-synthesis.md) | FM-39 |
| AC-55 | [Retain a distinguishing counterexample](../tests/abstract/typed-synthesis.md) | FM-40 |
| AC-56 | [Compare source and target observations](../tests/abstract/typed-synthesis.md) | FM-41 |
| AC-57 | [Regenerate only what needs repair](../tests/abstract/typed-synthesis.md) | FM-42 |
| AC-58 | [Distinguish mutation adequacy and detection](../tests/abstract/mutation.md) | FM-47 |
| AC-59 | [Validate portable receipts](../tests/abstract/execution-coverage.md) | FM-48 |
| AC-60 | [Measure Python execution per test](../tests/abstract/execution-coverage.md) | FM-49 |
| AC-61 | [Attribute and reverse-query observations](../tests/abstract/execution-coverage.md) | FM-50 |
| AC-62 | [Reconcile links and uncertainty](../tests/abstract/execution-coverage.md) | FM-51 |
| AC-63 | [Compare baseline and candidate conservatively](../tests/abstract/execution-coverage.md) | FM-52 |
| AC-64 | [Prioritize mutation tests and confirm survivors](../tests/abstract/execution-coverage.md) | FM-53 |
| AC-65 | [Report declared, observed and mutation views](../tests/abstract/execution-coverage.md) | FM-54 |
| AC-66 | [Opt-in claim provenance and promotion gate](../tests/abstract/evidence-guidance.md) | AC-09, AC-10, FM-55 |
| AC-67 | [Independent mutation replay, artifact perturbations and public redaction](../tests/abstract/evidence-guidance.md) | AC-27, AC-28, AC-66, FM-56 |
| AC-68 | [Read-only dependency-ordered next-action guidance](../tests/abstract/evidence-guidance.md) | AC-46, AC-48, AC-66, FM-57 |
| AC-69 | [Review renewal diffs and advisory similarity grouping](../tests/abstract/evidence-guidance.md) | AC-10, AC-66, FM-58 |
| AC-70 | [Opt-in recorder, bounded store, export v1 and redaction](../tests/abstract/workflow-effort.md) | AC-09, AC-10, FM-59 |
| AC-71 | [Planner and validator instrumentation, repeat accounting and warnings](../tests/abstract/workflow-effort.md) | AC-10, AC-28, AC-70, FM-60 |
| AC-72 | [Frozen scenario replays, on/off comparison and negative controls](../tests/abstract/workflow-effort.md) | AC-66, AC-67, AC-68, AC-69, AC-71, FM-61 |
| AC-73 | [Behavioural readiness coverage and faulty controls](../tests/abstract/evidence-guidance.md) | AC-66, AC-68, FM-62 |
| AC-74 | [Repeated added review reasons](../tests/abstract/evidence-guidance.md) | AC-69, FM-63 |
| AC-75 | [Pre-PR readiness summary, growth and determinism](../tests/abstract/evidence-guidance.md) | AC-68, AC-69, AC-73, AC-74, FM-64 |
| AC-76 | [Per-test timing output, disposable record and unavailable controls](../tests/abstract/test-timings.md) | AC-32, FM-65 |
| AC-77 | [Historical collisions, fixtures and reservation controls](../tests/abstract/identity-reservations.md) | AC-01, FM-66 |
| AC-78 | [Deterministic measurement comparison, actionable findings and independent controls](../tests/abstract/workflow-effort.md) | AC-70, AC-71, AC-72, AC-75, FM-67 |
| AC-79 | [Typing bootstrap, offline reuse, failure and guidance controls](../tests/abstract/typing-launcher.md) | AC-28, AC-48, FM-68 |
| AC-80 | [Complete ordered verification, fixture-group fidelity and diagnostic fail-fast controls](../tests/abstract/early-feedback.md) | AC-32, AC-76, FM-69 |
| AC-85 | [Inspect target-neutral ontology mappings with exact ambiguity and gap controls](../tests/abstract/typed-synthesis.md) | FM-73 |
| ADR-01 | [Git owns accepted state](../architecture/decisions/authority.md) | FR-07 |
| ADR-02 | [Keep the bootstrap replaceable](../architecture/decisions/authority.md) | BR-04 |
| ADR-03 | [Project boundary](../architecture/decisions/authority.md) | FR-09 |
| ADR-04 | [Separate engineering state from tracker state](../architecture/decisions/authority.md) | FR-10 |
| ADR-05 | [External semantic links](../architecture/decisions/semantic-index.md) | ADR-01, FR-17 |
| ADR-06 | [Rebuildable storage](../architecture/decisions/semantic-index.md) | ADR-01, FR-07, NFR-01 |
| ADR-07 | [Versioned vocabulary](../architecture/decisions/semantic-index.md) | FR-15, NFR-05 |
| ADR-08 | [Logical identity before location](../architecture/decisions/semantic-index.md) | ARCH-04, FR-17 |
| ADR-09 | [Observe properties selectively](../architecture/decisions/semantic-index.md) | FR-03, FR-19 |
| ADR-10 | [Track origin independently of approval](../architecture/decisions/semantic-index.md) | FR-16, FR-21 |
| ADR-11 | [Isolate extractors](../architecture/decisions/semantic-index.md) | ADR-02, FR-21 |
| ADR-12 | [Conservative uncertainty](../architecture/decisions/semantic-index.md) | FR-20, FR-23 |
| ADR-13 | [Preserve independent review](../architecture/decisions/semantic-index.md) | FR-12, FR-23 |
| ADR-14 | [Reuse through adapters](../architecture/decisions/semantic-index.md) | FR-18, FR-21, FR-22 |
| ADR-15 | [Executable contracts where appropriate](../architecture/decisions/semantic-index.md) | FR-06, FR-23 |
| ADR-16 | [Select targets by semantics](../architecture/decisions/semantic-index.md) | BR-02, FR-05 |
| ADR-17 | [M0 disposition and release boundary](../architecture/decisions/semantic-release.md) | AC-23, ADR-07, ADR-10, ONT-01, ONT-02 |
| ADR-18 | [Compatibility of typed links](../architecture/decisions/semantic-release.md) | AC-14, ARCH-10 |
| ADR-19 | [Exact external anchors](../architecture/decisions/semantic-release.md) | AC-15, ARCH-04, ARCH-05 |
| ADR-20 | [Static Python suggestions and publication scope](../architecture/decisions/semantic-release.md) | AC-19, AC-20, ADR-14 |
| ADR-21 | [Inspect a scoped witness and review a graph edit](../architecture/decisions/semantic-release.md) | AC-16, FM-05, FR-18 |
| ADR-22 | [Evaluate named observations in dependency order](../architecture/decisions/semantic-release.md) | AC-17, FM-07, FR-19 |
| ADR-23 | [Incremental projection and recovery](../architecture/decisions/semantic-release.md) | AC-18, ADR-06, FR-07, FR-20, NFR-01 |
| ADR-24 | [Scope-aware Python observations](../architecture/decisions/semantic-release.md) | AC-19, ADR-20, ARCH-07, FR-21 |
| ADR-25 | [Use the existing query engine for agent questions](../architecture/decisions/agent-exploration.md) | AC-24, FR-22, FR-25 |
| ADR-26 | [Revalidate declared observations with independent boundary cases](../architecture/decisions/revalidation.md) | AC-21, FM-08, FM-09, FR-23, RULE-01 |
| ADR-27 | [Stage reviewed proposals against independent checks](../architecture/decisions/controlled-repair.md) | AC-03, AC-22, FM-02, FR-04, FR-24, RULE-03 |
| ADR-28 | [Compose implementation targets by relevant dimensions](../architecture/decisions/controlled-repair.md) | AC-04, ARCH-03, FR-05 |
| ADR-29 | [Compare each target against an executable contract](../architecture/decisions/differential-verification.md) | AC-25, ADR-26, FM-03, FR-06, RULE-01 |
| ADR-30 | [Exercise the current engine before considering replacement](../architecture/decisions/self-hosting.md) | AC-26, ADR-02, FR-26 |
| ADR-31 | [Check the Git index before creating an engine commit](../architecture/decisions/commit-check.md) | AC-29, ADR-30, FM-12, FR-28 |
| ADR-32 | [Use Git's effective pre-commit path](../architecture/decisions/hook-activation.md) | AC-30, ADR-31, FM-13, FR-29 |
| ADR-33 | [Share a finite model across briefs, views and focused checks](../architecture/decisions/relevance.md) | AC-31, AC-32, FM-14, FM-15, FR-30, FR-31 |
| ADR-34 | [Share the model and compare classification gaps by identity](../architecture/decisions/relevance-adoption.md) | AC-33, AC-34, AC-35, FM-16, FM-17, FM-18 |
| ADR-35 | [Evidence can challenge a classification](../architecture/decisions/relevance-review.md) | AC-36, AC-37, AC-38, FM-19, FM-20, FM-21 |
| ADR-36 | [Bootstrap by vertical slices rather than a replacement engine](../architecture/reflective-ontology.md) | ADR-17, ADR-30, ARCH-17, FM-28 |
| ADR-37 | [Bind claim evidence to observable ontology dependencies](../architecture/model-acceptance.md) | AC-39, FM-22 |
| ADR-38 | [Accept a read-only architecture view and finite domain contexts](../architecture/model-acceptance.md) | AC-40, ADR-37, FM-23 |
| ADR-39 | [Keep capability planning separate from dispatch](../architecture/capability-plans.md) | AC-41, FM-14, FM-15, FM-24 |
| ADR-40 | [Evaluate scoped rules separately from verification](../architecture/scoped-rules.md) | AC-42, ADR-36, FM-25 |
| ADR-41 | [Separate proposals from the accepted Git snapshot](../architecture/learning.md) | AC-43, ADR-36, FM-26 |
| ADR-42 | [Resolve explicit imports before answering scoped questions](../architecture/composition.md) | AC-44, ADR-36, FM-27 |
| ADR-43 | [Freeze the question inventory and compare Git snapshots](../architecture/assessment.md) | AC-45, ADR-36, FM-28 |
| ADR-44 | [Keep operational instructions with their owners](../architecture/agent-guidance.md) | AC-46, AC-47, AC-48 |
| ADR-45 | [Separate canonical syntax, target runtime policy and owned review assets](../architecture/decisions/revalidation.md) | AC-10, AC-19, AC-21, AC-37, FM-29, FM-43, FM-44, FR-12, FR-21, FR-23, FR-36 |
| ADR-46 | [First-party multi-language and custom-format adoption with comment-preserving region digests](../architecture/decisions/authority.md) | AC-01, AC-07, AC-10, AC-12, AC-32, AC-37, FM-45, FM-46, FR-01, FR-09, FR-12, FR-14, FR-31, FR-35, FR-36 |
| ADR-47 | [Deduplicate shared-review witnesses, support multi-baseline cohorts and classify oracle paths by role](../architecture/decisions/revalidation.md) | AC-10, FM-29, FR-12 |
| ADR-48 | [Portable per-test execution evidence with adapter semantics](../architecture/decisions/execution-coverage.md) |  |
| ADR-49 | [Separate per-test attribution, reconciliation and conservative incremental admission](../architecture/decisions/execution-coverage.md) |  |
| ADR-50 | [Derive mutation obligations independently and prioritize tests from evidence](../architecture/decisions/execution-coverage.md) |  |
| ADR-51 | [Opt-in provenance-bound behavioural claims and pure single-verdict guidance](../architecture/decisions/evidence-guidance.md) | AC-66, AC-67, AC-68, ADR-01, FM-55, FM-56, FM-57, FR-65, FR-66, FR-67 |
| ADR-52 | [Advisory normalized rationale grouping and value-level public redaction](../architecture/decisions/evidence-guidance.md) | AC-27, AC-67, AC-69, ADR-47, FM-56, FM-58, FR-66, FR-68 |
| ADR-53 | [Opt-in local recorder with one version 1 export projection](../architecture/decisions/workflow-effort.md) | AC-70, AC-71, AC-72, ADR-01, ADR-51, FM-59, FM-60, FM-61, FR-69, FR-70, FR-71 |
| ADR-54 | [Trusted behavioural readiness and advisory pre-PR summary](../architecture/decisions/evidence-readiness.md) |  |
| ADR-55 | [Keep mutation definitions independent of evaluation with optional campaigns](../architecture/decisions/mutation.md) | AC-58, FM-47, FR-57 |
| ADR-56 | [Shared timing result, disposable JSON and stream output](../architecture/decisions/test-timings.md) | AC-76, FM-65, FR-75 |
| ADR-57 | [Optional offline reservation ledger with Git-reviewed integration](../architecture/decisions/identity-reservations.md) | AC-77, FM-66, FR-76 |
| ADR-58 | [Bounded per-evaluation binding digest memo](../architecture/decisions/evidence-guidance.md) | AC-66, AC-68, AC-73, AC-75, ADR-01, FM-55, FM-57, FM-62, FM-64, FR-65, FR-67, FR-72, FR-74 |
| ADR-59 | [Versioned static measurement registry and read-only comparison over replay V1](../architecture/decisions/workflow-effort.md) | AC-78, ADR-01, ADR-53, ADR-54, FM-67, FR-77, NFR-04 |
| ADR-60 | [One explicit stdlib typing launcher with a tool-owned isolated environment](../architecture/decisions/typing-launcher.md) | AC-79, FM-68, FR-78 |
| ADR-61 | [Serial early-feedback ordering inside the full recorder](../architecture/decisions/early-feedback.md) | AC-80, FM-69, FR-79 |
| ADR-65 | [Read-only target-neutral mapping selector and frozen Selection interface](../architecture/decisions/type-mapping-selector.md) | AC-85, FM-73, FR-83 |
| ARCH-01 | [Boundaries](../architecture/patterns/pipeline.md) | FR-01, FR-08 |
| ARCH-02 | [Planning and execution](../architecture/patterns/pipeline.md) | FM-01, FM-02 |
| ARCH-03 | [Targets and sharing](../architecture/patterns/pipeline.md) | FM-03 |
| ARCH-04 | [Identity and evidence](../architecture/constraints/anchors.md) | FR-01 |
| ARCH-05 | [Resolution policy](../architecture/constraints/anchors.md) | FR-02 |
| ARCH-06 | [Separate storage from authority](../architecture/semantic-index.md) | ADR-01, ADR-05, ADR-06, ADR-07, FR-15, FR-16 |
| ARCH-07 | [Provider boundary](../architecture/semantic-index.md) | ADR-08, ADR-10, ADR-11, ADR-14, FR-17, FR-21 |
| ARCH-08 | [Query and plan boundary](../architecture/semantic-index.md) | ADR-09, ADR-12, ARCH-06, ARCH-07, FM-08, FR-18, FR-19, FR-20 |
| ARCH-09 | [Evidence and publication](../architecture/semantic-index.md) | ADR-13, ADR-15, ADR-16, ARCH-08, FR-22, FR-23, FR-24 |
| ARCH-10 | [Migration without loss](../architecture/semantic-index.md) | ADR-03, ARCH-06, FR-16 |
| ARCH-11 | [Formal specifications and their representations](../architecture/formal-specifications.md) | ARCH-06, ARCH-07, FM-01, FM-02, FM-03, FM-10 |
| ARCH-12 | [Arity and traceability](../architecture/formal-specifications.md) | ARCH-11, FM-04, FR-20, ONT-01, ONT-02 |
| ARCH-13 | [Scoped conformance claims](../architecture/formal-specifications.md) | ARCH-09, ARCH-12, FM-09, FR-23 |
| ARCH-14 | [Simulating incremental changes](../architecture/formal-specifications.md) | AC-18, ARCH-13, FM-01, FM-03, FM-07, FM-08, FR-20 |
| ARCH-15 | [ANVIL as an optional Shen verification backend](../architecture/anvil.md) | ARCH-11, ARCH-12, ARCH-13, FM-10, FR-06 |
| ARCH-16 | [A falsifiable closure experiment](../architecture/anvil.md) | AC-26, ARCH-14, ARCH-15, FM-03 |
| ARCH-17 | [A minimal, domain-independent knowledge kernel](../architecture/reflective-ontology.md) | FR-38, FR-39, FR-40, FR-41, FR-42, FR-43, FR-44 |
| BR-01 | [Preserve engineering decisions](../specifications/business/intent.md) |  |
| BR-02 | [Support several implementations](../specifications/business/intent.md) |  |
| BR-03 | [Keep the project recoverable](../specifications/business/intent.md) |  |
| BR-04 | [Apply the system to itself](../specifications/business/intent.md) |  |
| BR-05 | [Explain the effect of a change](../specifications/business/semantic-dependencies.md) | BR-01, BR-03 |
| BR-06 | [Keep existing artifacts independently usable](../specifications/business/semantic-dependencies.md) | BR-02, BR-03, BR-04 |
| BR-07 | [Maintain trustworthy, extensible knowledge](../specifications/business/reflective-ontology.md) | BR-04, BR-05, BR-06 |
| BR-08 | [Preserve business meaning from domain model to running code](../specifications/business/typed-synthesis.md) | BR-01, BR-02, BR-07 |
| EX-01 | [Greenfield changes a one-cent boundary](../tests/abstract/worked-examples.md) | AC-21, AC-22 |
| EX-02 | [Brownfield keeps intent open](../tests/abstract/worked-examples.md) | AC-14, AC-16, AC-19 |
| EX-03 | [SpecMake indexes its own design](../tests/abstract/worked-examples.md) | AC-14, AC-17 |
| EX-04 | [Synthetic diamond, cycles and missing reads](../tests/abstract/worked-examples.md) | AC-16, AC-18 |
| EX-05 | [Accounting cancellation selects two contexts](../tests/abstract/relevance-evidence.md) | AC-31 |
| EX-06 | [Select accounting tests independently of issuing](../tests/abstract/relevance-evidence.md) | AC-32 |
| FM-01 | [State and observations](../specifications/formal/model.md) | FR-03, FR-06 |
| FM-02 | [Repair relation](../specifications/formal/model.md) | FR-04 |
| FM-03 | [Invariants](../specifications/formal/model.md) | FR-05, FR-07 |
| FM-04 | [Snapshot and well-formed edges](../specifications/formal/graph.md) | FM-01, ONT-02, ONT-03 |
| FM-05 | [Scoped reachability and negative answers](../specifications/formal/graph.md) | FM-04, FR-18 |
| FM-06 | [Resolve regions before comparing content](../specifications/formal/identity.md) | ARCH-04, ARCH-05, FR-17 |
| FM-07 | [Classify observations conservatively](../specifications/formal/validity.md) | FM-01, FM-06, FR-19 |
| FM-08 | [Recompute to a safe stopping point](../specifications/formal/validity.md) | FM-05, FM-07, FR-20, FR-23 |
| FM-09 | [Separate applicability from acceptance](../specifications/formal/validity.md) | FM-01, FR-12, FR-23, RULE-01 |
| FM-10 | [Observable engine decisions](../specifications/formal/self-hosting.md) | FR-03, FR-10, FR-12, FR-26 |
| FM-11 | [Decisions, observations and fault detection](../specifications/formal/engine-correctness.md) | FM-01, FM-03, FM-08, FM-09, FM-10, FR-27 |
| FM-12 | [Admission of an engine change](../specifications/formal/commit-check.md) | FM-10, FR-28 |
| FM-13 | [Hook state and transitions](../specifications/formal/hook-activation.md) | FM-12, FR-29 |
| FM-14 | [Applicability lattice](../specifications/formal/relevance.md) | FM-01, FR-30 |
| FM-15 | [Focused execution](../specifications/formal/relevance.md) | FM-10, FM-14, FR-31 |
| FM-16 | [Framework coverage and projections](../specifications/formal/relevance-adoption.md) | FM-14, FR-32 |
| FM-17 | [Workflow obligations](../specifications/formal/relevance-adoption.md) | FM-15, FM-16, FR-33 |
| FM-18 | [Candidate validity and incremental adoption](../specifications/formal/relevance-adoption.md) | FM-12, FM-16, FR-34 |
| FM-19 | [Candidate witnesses](../specifications/formal/relevance-review.md) | FM-16, FR-35 |
| FM-20 | [Decision freshness](../specifications/formal/relevance-review.md) | FM-19, FR-36 |
| FM-21 | [Snapshot admission](../specifications/formal/relevance-review.md) | FM-20, FR-37 |
| FM-22 | [Reflective registry projection](../specifications/formal/reflective-ontology.md) | FR-38 |
| FM-23 | [Applicability and architecture projection](../specifications/formal/reflective-ontology.md) | FR-39 |
| FM-24 | [Capability plan contract](../specifications/formal/reflective-ontology.md) | FR-40 |
| FM-25 | [Scoped derivations and checks](../specifications/formal/reflective-ontology.md) | FR-41 |
| FM-26 | [Knowledge revision protocol](../specifications/formal/reflective-ontology.md) | FR-42 |
| FM-27 | [Versioned ontology composition](../specifications/formal/reflective-ontology.md) | FR-43 |
| FM-28 | [Independent admission and scoped completeness](../specifications/formal/reflective-ontology.md) | FR-44 |
| FM-29 | [Contract review inputs](../specifications/formal/contract-review.md) | FR-12 |
| FM-30 | [Requirement navigation](../specifications/formal/handbook.md) | FR-08, RULE-04 |
| FM-31 | [Use ontology in ordinary workflows](../specifications/formal/agent-guidance.md) | FR-45 |
| FM-32 | [Maintain and reason over ontologies](../specifications/formal/agent-guidance.md) | FR-46 |
| FM-33 | [Detect missing agent guidance](../specifications/formal/agent-guidance.md) | FR-47 |
| FM-34 | [Representation and identity](../specifications/formal/typed-synthesis.md) | FR-48 |
| FM-35 | [Rule application](../specifications/formal/typed-synthesis.md) | FR-49 |
| FM-36 | [Program structure and observation](../specifications/formal/typed-synthesis.md) | FR-50 |
| FM-37 | [Independent judgment](../specifications/formal/typed-synthesis.md) | FR-51 |
| FM-38 | [Discharging obligations](../specifications/formal/typed-synthesis.md) | FR-52 |
| FM-39 | [Search contract](../specifications/formal/typed-synthesis.md) | FR-53 |
| FM-40 | [Witness preservation](../specifications/formal/typed-synthesis.md) | FR-54 |
| FM-41 | [Observable refinement](../specifications/formal/typed-synthesis.md) | FR-55 |
| FM-42 | [Safe incremental regeneration](../specifications/formal/typed-synthesis.md) | FR-56 |
| FM-43 | [Canonical Python syntax extraction](../specifications/formal/identity.md) | FM-06, FR-21 |
| FM-44 | [Target runtime compatibility and provenance](../specifications/formal/validity.md) | FM-01, FM-09, FR-23 |
| FM-45 | [Multi-language source discovery, binary whole-file indexing and comment-preserving region witnesses](../specifications/formal/identity.md) | FM-06, FM-19, FR-01, FR-02, FR-09, FR-14, FR-35 |
| FM-46 | [Language-agnostic semantic test inventory and validator-backed evidence](../specifications/formal/relevance.md) | FM-15, FM-29, FR-12, FR-26, FR-31 |
| FM-47 | [Evaluate independent mutation cases](../specifications/formal/mutation.md) | FR-57 |
| FM-48 | [Portable execution receipt](../specifications/formal/execution-coverage.md) | FR-58 |
| FM-49 | [Python collection semantics](../specifications/formal/execution-coverage.md) | FR-59 |
| FM-50 | [Per-test attribution and combination](../specifications/formal/execution-coverage.md) | FR-60 |
| FM-51 | [Reconciliation with declared links](../specifications/formal/execution-coverage.md) | FR-61 |
| FM-52 | [Incremental comparison and admission](../specifications/formal/execution-coverage.md) | FR-62 |
| FM-53 | [Mutation selection and detection](../specifications/formal/execution-coverage.md) | FR-63 |
| FM-54 | [Integrated execution reporting](../specifications/formal/execution-coverage.md) | FR-64 |
| FM-55 | [Opt-in claim lattice and provenance evaluation](../specifications/formal/evidence-guidance.md) | FM-09, FM-29, FR-65 |
| FM-56 | [Observation continuity, completion accounting and public redaction](../specifications/formal/evidence-guidance.md) | FM-11, FM-55, FR-66 |
| FM-57 | [Pure dependency-ordered guidance projection](../specifications/formal/evidence-guidance.md) | FM-55, FM-56, FR-67 |
| FM-58 | [Renewal comparison and normalized rationale grouping](../specifications/formal/evidence-guidance.md) | FM-29, FM-55, FR-68 |
| FM-59 | [Bounded local session store and version 1 exchange contract](../specifications/formal/workflow-effort.md) | FM-09, FM-29, FR-69 |
| FM-60 | [Semantic repeats, retries, instrumentation facts and advisory warnings](../specifications/formal/workflow-effort.md) | FM-29, FM-59, FR-70 |
| FM-61 | [Frozen replays, independent oracles and on/off comparison](../specifications/formal/workflow-effort.md) | FM-55, FM-56, FM-57, FM-58, FM-60, FR-71 |
| FM-62 | [Trusted behavioural readiness decision](../specifications/formal/evidence-guidance.md) | FM-55, FM-57, FR-72 |
| FM-63 | [Repeated reason-addition grouping](../specifications/formal/evidence-guidance.md) | FM-58, FR-73 |
| FM-64 | [Readiness summary projection and growth accounting](../specifications/formal/evidence-guidance.md) | FM-57, FM-58, FM-62, FM-63, FR-74 |
| FM-65 | [Versioned per-test timing records](../specifications/formal/test-timings.md) | FM-15, FM-46, FR-75 |
| FM-66 | [Cross-revision collision and reservation validation](../specifications/formal/identity-reservations.md) | FM-06, FR-76 |
| FM-67 | [Deterministic measurement comparison, validation and finding identity](../specifications/formal/workflow-effort.md) | FM-59, FM-60, FM-61, FM-64, FR-77, NFR-04 |
| FM-68 | [Typing environment selection, setup and check outcome](../specifications/formal/typing-launcher.md) | FM-11, FR-78 |
| FM-69 | [Complete ordered discovery, fixture-group plan and diagnostic record](../specifications/formal/early-feedback.md) | FM-15, FM-46, FR-79 |
| FM-73 | [Scoped mapping selection, reviewed basis and deterministic gaps](../specifications/formal/typed-synthesis.md) | FR-83 |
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
| FR-15 | [Validate a versioned vocabulary](../specifications/functional/ontology.md) | FR-01, UC-13 |
| FR-16 | [Keep typed assertions distinct](../specifications/functional/ontology.md) | FR-07, FR-10, UC-02, UC-03, UC-11, UC-14 |
| FR-17 | [Bind external identities to regions](../specifications/functional/semantic-index.md) | FR-01, FR-02, UC-06, UC-07 |
| FR-18 | [Query a bounded graph](../specifications/functional/semantic-index.md) | FR-08, UC-02, UC-03, UC-04, UC-05, UC-10, UC-11, UC-15 |
| FR-19 | [Declare what a dependency consumes](../specifications/functional/change-management.md) | FR-03, UC-01, UC-08, UC-12 |
| FR-20 | [Maintain an equivalent incremental index](../specifications/functional/change-management.md) | FR-03, FR-07, UC-10, UC-15 |
| FR-21 | [Extract Python observations](../specifications/functional/semantic-index.md) | FR-09, UC-04, UC-07, UC-14 |
| FR-22 | [Inspect one revision offline](../specifications/functional/exploration.md) | FR-08, FR-18, UC-02, UC-05, UC-09, UC-11, UC-14, UC-15 |
| FR-23 | [Revalidate and justify each cutoff](../specifications/functional/change-management.md) | FR-06, FR-12, FR-19, FR-20, UC-01, UC-05, UC-08, UC-09, UC-12 |
| FR-24 | [Bound a repair by affected claims](../specifications/functional/change-management.md) | FR-04, FR-05, FR-13, FR-23, UC-01, UC-08, UC-12 |
| FR-25 | [Answer questions from scoped evidence](../specifications/functional/questions.md) | FR-12, FR-14, FR-18, FR-19, FR-21 |
| FR-26 | [Apply the engineering workflow to SpecMake](../specifications/functional/self-hosting.md) | BR-04, FR-06, FR-17, FR-24 |
| FR-27 | [Make engine decisions independently checkable](../specifications/functional/engine-correctness.md) | BR-04, BR-05, FR-26, NFR-01, NFR-03, NFR-05 |
| FR-28 | [Enforce engine change traceability before commit](../specifications/functional/commit-check.md) | FR-04, FR-06, FR-10, FR-26 |
| FR-29 | [Activate and verify the pre-commit hook](../specifications/functional/hook-activation.md) | FR-09, FR-28 |
| FR-30 | [Compile the agent's context for a change](../specifications/functional/relevance.md) | FR-15, FR-16, FR-18, FR-25 |
| FR-31 | [Run focused Python checks](../specifications/functional/relevance.md) | FR-06, FR-26, FR-30 |
| FR-32 | [Model SpecMake's own relevancy lattice](../specifications/functional/relevance-adoption.md) | FR-26, FR-30 |
| FR-33 | [Use relevancy throughout agent workflows](../specifications/functional/relevance-adoption.md) | FR-14, FR-25, FR-31, FR-32 |
| FR-34 | [Enforce relevancy at commit time](../specifications/functional/relevance-adoption.md) | FR-28, FR-29, FR-32 |
| FR-35 | [Detect possible relevance omissions](../specifications/functional/relevance-review.md) | FR-26, FR-32 |
| FR-36 | [Review and invalidate relevance decisions](../specifications/functional/relevance-review.md) | FR-12, FR-35 |
| FR-37 | [Enforce relevance review before commit](../specifications/functional/relevance-review.md) | FR-34, FR-36 |
| FR-38 | [Query ontology definitions as knowledge](../specifications/functional/reflective-ontology.md) | BR-07, FR-15, FR-16, FR-18 |
| FR-39 | [Integrate the system model and relevance](../specifications/functional/reflective-ontology.md) | BR-07, FR-30, FR-32, FR-38 |
| FR-40 | [Discover typed capabilities and compose plans](../specifications/functional/reflective-ontology.md) | BR-07, FR-14, FR-24, FR-39 |
| FR-41 | [Evaluate declared inference and constraint rules](../specifications/functional/reflective-ontology.md) | BR-07, FR-23, FR-38 |
| FR-42 | [Learn and revise ontology knowledge from evidence](../specifications/functional/reflective-ontology.md) | BR-07, FR-35, FR-36, FR-39, FR-41 |
| FR-43 | [Compose independently versioned ontologies](../specifications/functional/reflective-ontology.md) | BR-07, FR-38, FR-42 |
| FR-44 | [Validate self-description and kernel evolution independently](../specifications/functional/reflective-ontology.md) | BR-07, FR-26, FR-37, FR-40, FR-43 |
| FR-45 | [Use ontology in ordinary workflows](../specifications/functional/agent-guidance.md) | FR-14, FR-33, FR-38, FR-39, FR-40, FR-41, FR-42, FR-43, FR-44 |
| FR-46 | [Maintain and reason over ontologies](../specifications/functional/agent-guidance.md) | FR-45 |
| FR-47 | [Detect missing agent guidance](../specifications/functional/agent-guidance.md) | FR-28, FR-45, FR-46 |
| FR-48 | [Formal ontology-to-type mappings](../specifications/functional/typed-synthesis.md) | BR-08, FR-38, FR-43, FR-83 |
| FR-49 | [Declarative domain-specific typing rules](../specifications/functional/typed-synthesis.md) | BR-08, FR-41, FR-48 |
| FR-50 | [Typed intermediate representation](../specifications/functional/typed-synthesis.md) | BR-08, FR-40, FR-48, FR-49 |
| FR-51 | [Independent type checker](../specifications/functional/typed-synthesis.md) | BR-08, FR-06, FR-49, FR-50 |
| FR-52 | [Refinement predicates and proof obligations](../specifications/functional/typed-synthesis.md) | BR-08, FR-06, FR-41, FR-51 |
| FR-53 | [Type-directed synthesis and function composition](../specifications/functional/typed-synthesis.md) | BR-08, FR-40, FR-50, FR-51, FR-52 |
| FR-54 | [Counterexample-guided implementation generation](../specifications/functional/typed-synthesis.md) | BR-08, FR-04, FR-06, FR-24, FR-53 |
| FR-55 | [Target-language generation and semantic preservation](../specifications/functional/typed-synthesis.md) | BR-08, FR-05, FR-06, FR-50, FR-51, FR-52 |
| FR-56 | [Incremental regeneration preserving existing valid implementations](../specifications/functional/typed-synthesis.md) | BR-08, FR-03, FR-04, FR-23, FR-24, FR-54, FR-55 |
| FR-57 | [Measure project mutation evidence through optional campaigns](../specifications/functional/mutation.md) | BR-04, FR-63, FR-64 |
| FR-58 | [Portable execution evidence](../specifications/functional/execution-coverage.md) | BR-03, FR-06, FR-12, NFR-01 |
| FR-59 | [Python adapter](../specifications/functional/execution-coverage.md) | FR-27, FR-58, NFR-05 |
| FR-60 | [Per-test attribution](../specifications/functional/execution-coverage.md) | FR-26, FR-58, FR-59 |
| FR-61 | [Reconciliation and ontology](../specifications/functional/execution-coverage.md) | FR-12, FR-26, FR-58, FR-60 |
| FR-62 | [Incremental checks and admission](../specifications/functional/execution-coverage.md) | FR-12, FR-58, FR-61 |
| FR-63 | [Mutation integration with #32 and #34](../specifications/functional/execution-coverage.md) | FR-27, FR-58, FR-60, FR-62 |
| FR-64 | [Integrated reporting](../specifications/functional/execution-coverage.md) | FR-11, FR-58, FR-61, FR-62, FR-63, NFR-06 |
| FR-65 | [Represent opt-in behavioural claims and provenance-bound evidence](../specifications/functional/evidence-guidance.md) | BR-01, BR-03, FR-11, FR-12, FR-27, FR-44 |
| FR-66 | [Verify behavioural observations across replay, completion and redaction boundaries](../specifications/functional/evidence-guidance.md) | BR-01, BR-03, FR-26, FR-27, FR-65 |
| FR-67 | [Guide read-only next actions for unproven acceptance claims](../specifications/functional/evidence-guidance.md) | BR-01, BR-03, FR-33, FR-45, FR-47, FR-65, FR-66 |
| FR-68 | [Inspect contract-review renewals and advisory rationale groups](../specifications/functional/evidence-guidance.md) | BR-01, BR-03, FR-12, FR-65 |
| FR-69 | [Record opt-in local workflow effort sessions and export version 1 JSON](../specifications/functional/workflow-effort.md) | BR-01, BR-03, FR-11, FR-12 |
| FR-70 | [Instrument shared preservation planning and validator launches without changing outcomes](../specifications/functional/workflow-effort.md) | BR-01, BR-03, FR-12, FR-26, FR-27, FR-69 |
| FR-71 | [Replay frozen workflow scenarios with independent oracle checks and negative controls](../specifications/functional/workflow-effort.md) | BR-01, BR-03, FR-65, FR-66, FR-67, FR-68, FR-69, FR-70 |
| FR-72 | [Require current behavioural coverage and distinguish faulty controls for new framework delivery](../specifications/functional/evidence-guidance.md) | BR-01, BR-03, FR-12, FR-27, FR-28, FR-34, FR-44, FR-65, FR-67 |
| FR-73 | [Detect repeated added review-reason passages advisably](../specifications/functional/evidence-guidance.md) | BR-01, BR-03, FR-12, FR-68 |
| FR-74 | [Give one inexpensive versioned pre-PR readiness summary](../specifications/functional/evidence-guidance.md) | BR-01, BR-03, FR-11, FR-28, FR-34, FR-67, FR-68, FR-72, FR-73 |
| FR-75 | [Record per-test timings during Python test runs](../specifications/functional/test-timings.md) | BR-01, BR-03, FR-11, FR-26, FR-31 |
| FR-76 | [Report identity collisions and validate reservations before integration](../specifications/functional/identity-reservations.md) | BR-01, BR-03, FM-06, FR-01, FR-02, FR-04, FR-28 |
| FR-77 | [Compare pinned workflow effort observations deterministically and preview actionable findings](../specifications/functional/workflow-effort.md) | BR-01, BR-03, FR-12, FR-69, FR-70, FR-71, FR-74, NFR-04 |
| FR-78 | [Bootstrap and run pinned Python typing checks](../specifications/functional/typing-launcher.md) | FR-27, FR-47 |
| FR-79 | [Prioritize complete Python test verification from observed failures and affected selection with diagnostic fail-fast](../specifications/functional/early-feedback.md) | BR-01, BR-03, FR-27, FR-31, FR-47, FR-75 |
| FR-83 | [Inspect versioned ontology-to-type mappings with explicit ambiguity and gap diagnostics](../specifications/functional/typed-synthesis.md) | BR-08, FR-43 |
| INV-01 | [Rebuild equivalence](../specifications/formal/invariants.md) | FM-03, FM-08, NFR-01 |
| INV-02 | [Endpoint integrity](../specifications/formal/invariants.md) | FM-04 |
| INV-03 | [No silent rebinding](../specifications/formal/invariants.md) | FM-06 |
| INV-04 | [Attributable inference](../specifications/formal/invariants.md) | NFR-03, ONT-03 |
| INV-05 | [Authority separation](../specifications/formal/invariants.md) | ADR-01, ONT-03 |
| INV-06 | [Fresh premises](../specifications/formal/invariants.md) | FM-09 |
| INV-07 | [Independent support](../specifications/formal/invariants.md) | FM-01, FM-09 |
| INV-08 | [Local cutoff](../specifications/formal/invariants.md) | FM-03, FM-08 |
| INV-09 | [Cache disposability](../specifications/formal/invariants.md) | FM-03, FR-07 |
| INV-10 | [Idempotent application](../specifications/formal/invariants.md) | FM-03, FR-24 |
| INV-11 | [Preserve accepted work](../specifications/formal/invariants.md) | FM-02, FR-13 |
| INV-12 | [Explain every action](../specifications/formal/invariants.md) | FM-05, NFR-03 |
| INV-13 | [Review independence](../specifications/formal/invariants.md) | FM-09, FR-12 |
| NFR-01 | [Reproducibility](../specifications/nonfunctional/quality.md) | FR-07, UC-10 |
| NFR-02 | [Non-invasive adoption](../specifications/nonfunctional/quality.md) | FR-09, UC-07 |
| NFR-03 | [Explainability](../specifications/nonfunctional/quality.md) | UC-09, UC-14 |
| NFR-04 | [Performance accounting](../specifications/nonfunctional/quality.md) | UC-12 |
| NFR-05 | [Portability and extension](../specifications/nonfunctional/quality.md) | ADR-02, UC-13 |
| NFR-06 | [Safe publication](../specifications/nonfunctional/quality.md) | FR-13, UC-05 |
| ONT-01 | [Kinds and inheritance](../specifications/functional/vocabulary.md) | FR-15 |
| ONT-02 | [Relationship signatures](../specifications/functional/vocabulary.md) | FR-16, ONT-01 |
| ONT-03 | [Provenance and decisions](../specifications/functional/vocabulary.md) | FR-16, ONT-02 |
| PLAN-00 | [M0 Design review](../architecture/semantic-roadmap.md) | AC-23, ARCH-10 |
| PLAN-01 | [M1 Vocabulary](../architecture/semantic-roadmap.md) | AC-13, ARCH-06, PLAN-00 |
| PLAN-02 | [M2 Typed graph](../architecture/semantic-roadmap.md) | AC-14, ARCH-10, PLAN-01 |
| PLAN-03 | [M3 External identity](../architecture/semantic-roadmap.md) | AC-15, ARCH-07, PLAN-02 |
| PLAN-04 | [M4 Graph queries](../architecture/semantic-roadmap.md) | AC-16, ARCH-08, PLAN-02, PLAN-03 |
| PLAN-05 | [M5 Property reads](../architecture/semantic-roadmap.md) | AC-17, FM-07, PLAN-04 |
| PLAN-06 | [M6 Incremental index](../architecture/semantic-roadmap.md) | AC-18, FM-08, PLAN-05 |
| PLAN-07 | [M7 Python facts](../architecture/semantic-roadmap.md) | AC-19, ARCH-07, PLAN-03, PLAN-06 |
| PLAN-08 | [M8 Trace explorer](../architecture/semantic-roadmap.md) | AC-20, ARCH-09, PLAN-04, PLAN-06 |
| PLAN-09 | [M9 Semantic revalidation](../architecture/semantic-roadmap.md) | AC-21, FM-09, PLAN-05, PLAN-06, PLAN-07 |
| PLAN-10 | [M10 Controlled repair](../architecture/semantic-roadmap.md) | AC-22, ARCH-09, PLAN-09 |
| PLAN-11 | [Practical correctness of the Python engine](../architecture/engine-correctness.md) | AC-28, ARCH-01, ARCH-12, ARCH-13, FM-11, FR-27 |
| PLAN-12 | [Incremental reflective ontology roadmap](../architecture/reflective-ontology.md) | AC-39, AC-40, AC-41, AC-42, AC-43, AC-44, AC-45, ADR-36 |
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
| PROC-16 | [specmake-explore](../.agents/skills/specmake-explore/SKILL.md) | SK-16 |
| PROC-17 | [specmake-repair](../.agents/skills/specmake-repair/SKILL.md) | SK-17 |
| PROC-18 | [ontology-maintenance](../.agents/skills/ontology-maintenance/SKILL.md) | SK-18 |
| PROC-19 | [ontology-reasoning](../.agents/skills/ontology-reasoning/SKILL.md) | SK-19 |
| RULE-01 | [Independent evidence](../rules/validators/evidence.md) | FR-06 |
| RULE-02 | [From intent to patches](../rules/transformations/refinement.md) | FR-04 |
| RULE-03 | [Versioned skill contracts](../rules/agent-workflows.md) | BR-04, FR-03, FR-06 |
| RULE-04 | [GitHub Pages handbook](../rules/generators/reports.md) | BR-04, FR-05, FR-08 |
| RULE-05 | [Development report](../rules/generators/reports.md) | FR-10, FR-11 |
| SK-01 | [specify contract](../.agents/skills/specify/contract.json) | BR-01, FM-17, FR-08, RULE-03 |
| SK-02 | [formalize contract](../.agents/skills/formalize/contract.json) | ARCH-11, ARCH-12, ARCH-13, FM-01, FM-02, FM-03, FM-17, FR-41, FR-45, RULE-03 |
| SK-03 | [impact-analysis contract](../.agents/skills/impact-analysis/contract.json) | ARCH-02, ARCH-03, FM-17, FR-03, FR-19, FR-30, FR-39, FR-45, RULE-03 |
| SK-04 | [design contract](../.agents/skills/design/contract.json) | ADR-01, ARCH-01, ARCH-03, ARCH-12, FM-17, FR-43, FR-45, RULE-03 |
| SK-05 | [implement contract](../.agents/skills/implement/contract.json) | ARCH-02, FM-02, FM-17, FR-04, FR-33, FR-40, FR-45, FR-57, FR-58, FR-59, FR-60, FR-61, FR-62, FR-63, FR-64, FR-78, RULE-03 |
| SK-06 | [generate-tests contract](../.agents/skills/generate-tests/contract.json) | AC-03, ARCH-14, FM-17, FR-06, RULE-01, RULE-03 |
| SK-07 | [verify contract](../.agents/skills/verify/contract.json) | AC-10, ARCH-13, FM-01, FM-17, FR-06, FR-07, FR-12, FR-23, FR-27, FR-31, FR-44, FR-45, FR-65, FR-66, FR-67, FR-68, FR-69, FR-70, FR-71, FR-72, FR-73, FR-74, FR-75, FR-77, FR-78, FR-79, RULE-01, RULE-03 |
| SK-08 | [manage-target contract](../.agents/skills/manage-target/contract.json) | AC-04, AC-11, ARCH-03, FM-17, FR-05, FR-08, FR-13, FR-45, RULE-03, RULE-04, RULE-05 |
| SK-09 | [architecture-review contract](../.agents/skills/architecture-review/contract.json) | ADR-01, ARCH-01, ARCH-12, FM-03, FM-17, FR-32, FR-38, FR-45, RULE-03 |
| SK-10 | [maintain-traceability contract](../.agents/skills/maintain-traceability/contract.json) | ARCH-04, ARCH-05, FM-17, FM-19, FM-20, FM-21, FR-01, FR-02, FR-07, FR-15, FR-20, FR-21, FR-45, FR-76, RULE-03 |
| SK-11 | [triage-issue contract](../.agents/skills/triage-issue/contract.json) | AC-08, ADR-04, FM-17, FR-10, FR-42, FR-45, RULE-03 |
| SK-12 | [resolve-issue contract](../.agents/skills/resolve-issue/contract.json) | AC-08, ADR-04, FM-17, FR-10, RULE-03 |
| SK-13 | [request-decision contract](../.agents/skills/request-decision/contract.json) | AC-08, ADR-04, FM-17, FR-10, RULE-03 |
| SK-14 | [reconcile-issues contract](../.agents/skills/reconcile-issues/contract.json) | AC-08, ADR-04, FM-17, FR-10, RULE-03 |
| SK-15 | [prepare-pull-request contract](../.agents/skills/prepare-pull-request/contract.json) | AC-08, ADR-04, FM-17, FR-09, FR-10, FR-11, FR-14, FR-26, FR-28, FR-29, FR-34, FR-35, FR-36, FR-37, FR-44, FR-45, FR-46, FR-47, FR-72, FR-73, FR-74, FR-78, RULE-03 |
| SK-16 | [specmake-explore contract](../.agents/skills/specmake-explore/contract.json) | AC-24, FM-17, FR-01, FR-16, FR-17, FR-18, FR-19, FR-21, FR-22, FR-25, FR-38, FR-45, RULE-03 |
| SK-17 | [specmake-repair contract](../.agents/skills/specmake-repair/contract.json) | AC-22, FM-02, FM-17, FR-04, FR-05, FR-23, FR-24, FR-45, RULE-03 |
| SK-18 | [ontology-maintenance contract](../.agents/skills/ontology-maintenance/contract.json) | FM-17, FR-38, FR-42, FR-43, FR-46, FR-83, RULE-03 |
| SK-19 | [ontology-reasoning contract](../.agents/skills/ontology-reasoning/contract.json) | FM-17, FR-39, FR-40, FR-41, FR-44, FR-46, RULE-03 |
| UC-01 | [What changes with a rule?](../specifications/business/semantic-dependencies.md) | BR-05 |
| UC-02 | [Why does this line exist?](../specifications/business/semantic-dependencies.md) | BR-06 |
| UC-03 | [Which requirements lack an implementation?](../specifications/business/semantic-dependencies.md) | BR-05 |
| UC-04 | [Which behavior lacks a specification?](../specifications/business/semantic-dependencies.md) | BR-06 |
| UC-05 | [What does a test establish?](../specifications/business/semantic-dependencies.md) | BR-05 |
| UC-06 | [Did a move preserve identity?](../specifications/business/semantic-dependencies.md) | BR-06 |
| UC-07 | [Can we adopt this tree unchanged?](../specifications/business/semantic-dependencies.md) | BR-06 |
| UC-08 | [Does this refactoring preserve the contract?](../specifications/business/semantic-dependencies.md) | BR-05 |
| UC-09 | [Can we reuse this result?](../specifications/business/semantic-dependencies.md) | BR-05 |
| UC-10 | [Can we recover without the cache?](../specifications/business/semantic-dependencies.md) | BR-06 |
| UC-11 | [Which statements disagree?](../specifications/business/semantic-dependencies.md) | BR-05 |
| UC-12 | [Where can propagation stop?](../specifications/business/semantic-dependencies.md) | BR-05 |
| UC-13 | [Can a project extend the vocabulary?](../specifications/business/semantic-dependencies.md) | BR-06 |
| UC-14 | [Why was this edge suggested?](../specifications/business/semantic-dependencies.md) | BR-06 |
| UC-15 | [What differs between revisions?](../specifications/business/semantic-dependencies.md) | BR-05 |
