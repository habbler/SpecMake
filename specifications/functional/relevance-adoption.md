# Using relevancy in SpecMake

## FR-32 Model SpecMake's own relevancy lattice

A maintainer planning a framework change can select a requirement, process or component in SpecMake itself and obtain the applicable clauses, prerequisites and linked source and tests under FR-30. Maintain a versioned framework model of feasible combinations and explicit relevancy attributes for every framework functional and nonfunctional requirement, formal clause, invariant and abstract acceptance case. Include planned work.

Publish a nested block diagram showing directed data flows, protocols and payload types, and a process diagram showing steps, conditions and participating components. Derive both from the same model used for context selection. Example projects have independent models.

## FR-33 Use relevancy throughout agent workflows

Teach agents how to select, inspect and maintain context in AGENTS.md, user documentation and the applicable repository and installed skills and their contracts. Before design or implementation, show the selected scope, applicable clauses, prerequisites, linked code and tests, and unresolved gaps. Revisit the selection when scope changes.

During specification and maintenance, update classifications, relationships and affected diagrams alongside the change. During verification and review, explain test selection, uncovered work and fallback under FR-31. Preserve read-only workflows and existing approval boundaries.

## FR-34 Enforce relevancy at commit time

Give contributors the same deterministic relevancy verdict locally on the staged snapshot and in CI on the equivalent candidate and base. Check changes to specifications, classifications, model relationships and published views even when no Python source changes. Identify each violation and its location.

Require complete classification in SpecMake. Allow adopting projects to opt into incremental coverage while preventing new gaps. Reject invalid declarations in either mode. Human review remains responsible for whether a structurally valid classification expresses the intended scope.
