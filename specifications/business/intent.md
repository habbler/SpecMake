# What should happen when a requirement changes?

## BR-01 Preserve engineering decisions

A maintainer changes one business rule and asks what needs attention. Show the affected claims and why. Preserve valid implementations, including hand edits and design choices that the specification leaves open. Generate missing artifacts, repair violations and show unresolved questions. The review unit is a coherent Git diff of inputs, outputs and evidence.

## BR-02 Support several implementations

A product owner can add, clone, change or retire a target without rewriting the business rules. Independently evolving implementations must be comparable on their shared observable behaviour. A simulation may deliberately abstract details if the scope is explicit.

## BR-03 Keep the project recoverable

A developer with an ordinary editor and a fresh checkout can inspect requirements, code, tests, documentation and their relationships. A Git backup must suffice to reconstruct what needs checking, even if a model, tool or local cache disappears. A failed reconstruction must expose uncertainty.

## BR-04 Apply the system to itself

Develop SpecMake using the same artifact model it provides. The initial trusted program is small enough to inspect and run offline. The project should be able to replace that program with a different implementation by comparing their results on the same fixtures.
