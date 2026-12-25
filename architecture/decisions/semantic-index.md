# Decisions pending review

M0 proposal for review. The examples describe expected behavior.

## ADR-05 External semantic links

Proposed. Brownfield cannot require changes to vendor files.

Decision under review. Keep cross-file claims in versioned sidecars and recognize native identifiers.

Alternative and cost. Mandatory annotations simplify locality but edit every foreign source.

Reconsideration. Use native references where a compiler already maintains them. Revisit if most bindings duplicate compiler IDs.

## ADR-06 Rebuildable storage

Proposed. A clone must reproduce a review without sharing a database.

Decision under review. Rebuild local SQLite from Git and declared providers. Store accepted decisions separately.

Alternative and cost. A committed database simplifies startup but obscures merge conflicts and couples schema upgrades.

Reconsideration. Revisit partial or remote caches when measured rebuild costs exceed an agreed budget.

## ADR-07 Versioned vocabulary

Proposed. A project may add a currency constraint.

Decision under review. Declare kinds and signatures in a project profile and check extension compatibility.

Alternative and cost. An enum in core is simpler for a fixed vocabulary but forces releases for domain additions.

Reconsideration. Keep the initial vocabulary small. Revisit inheritance if two independent domains need incompatible meanings.

## ADR-08 Logical identity before location

Proposed. Moving code changes paths, lines and sometimes scope.

Decision under review. Resolve explicit IDs and external anchors against each revision. Retain relocation evidence.

Alternative and cost. Path and line alone are cheap but can silently select a sibling after insertion.

Reconsideration. A generated immutable file can use a content address. Revisit after measuring ambiguous moves.

## ADR-09 Observe properties selectively

Proposed. A caller may read only a signature.

Decision under review. Declare a selector and its version on precise reads. Use whole-artifact reads otherwise.

Alternative and cost. Whole-file hashes are simpler and safer when extractors cannot establish completeness.

Reconsideration. Use the coarse path when selectivity saves little work or a property cannot be justified.

## ADR-10 Track origin independently of approval

Proposed. An inferred call may be accepted later.

Decision under review. Retain origin and basis when a decision changes its standing.

Alternative and cost. A single trusted flag loses the distinction between observation and approval.

Reconsideration. Revisit record size if fine-grained provider provenance dominates the index. Never discard the reproducible basis.

## ADR-11 Isolate extractors

Proposed. Projects do not share a programming language.

Decision under review. Require a common fact interface with declared limits. Start with a Python syntax adapter.

Alternative and cost. Embedding one parser in the kernel reduces setup for single-language trees but constrains extension.

Reconsideration. Revisit process isolation for trusted compilers when measured overhead warrants it.

## ADR-12 Conservative uncertainty

Proposed. An incomplete graph can make a needed check disappear.

Decision under review. Fall back to wider checks or defer the decision. Include the missing scope in the explanation.

Alternative and cost. Assuming no dependents is fast but unsafe when a provider fails.

Reconsideration. Permit a narrower fallback only after its coverage boundary has independent evidence.

## ADR-13 Preserve independent review

Proposed. The current 0.5 gate separates test runs from contract review.

Decision under review. Preserve that gate for property-level claims and expose the exact reviewed premises.

Alternative and cost. A new pass alone can restore an obsolete oracle. Reviewing every display change adds noise.

Reconsideration. Narrow review scope if a presentation-only projection can be demonstrated independent of semantics.

## ADR-14 Reuse through adapters

Proposed. The ledger study found reusable capabilities and differences between cold and incremental results.

Decision under review. Evaluate SpecD as an optional fact provider, StrictDoc as a staged export and Drasil as an optional model or generator. Pin each evaluated version.

Alternative and cost. Directly adopting a tool's database as authority simplifies integration but ties reconstruction to that provider.

Reconsideration. Prefer a tool alone for a documentation-only project. Revisit integration after measuring accuracy, maintenance and setup.

## ADR-15 Executable contracts where appropriate

Proposed. Some predicates can be executed in their natural language.

Decision under review. Allow one artifact to serve as formal specification and implementation. Require independent examples and distinguish roles.

Alternative and cost. Always translating adds another possible semantic mismatch. Reusing the predicate as its own oracle is circular.

Reconsideration. Separate a reference model when performance or effects require a different implementation.

## ADR-16 Select targets by semantics

Proposed. A project may need a handbook and a proof but only one executable.

Decision under review. Select the best representation per subsystem and define shared observable contracts. No universal backend or mandatory implementation language.

Alternative and cost. A common intermediate program can reduce duplication in multi-platform products but may erase domain-specific guarantees.

Reconsideration. Revisit a shared backend when several real targets share algorithms and their deployment requirements justify translation.
