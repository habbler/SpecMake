# A system that can understand and develop its own model

## BR-07 Maintain trustworthy, extensible knowledge

A maintainer or agent can discover what SpecMake knows about itself, why an assertion is accepted, which questions remain unanswered, what operations are available and which evidence supports their guarantees. The same knowledge machinery should support another domain without requiring a second copy of the engineering rules. A newly discovered concept or relationship is a proposal, not truth. The maintainer can inspect, challenge, revise or reject it and find affected claims without losing earlier decisions. Start with SpecMake itself as the first application; retain independently trusted checks and an ordinary recoverable Git checkout.

Completeness means answering an explicit set of competency questions within a declared revision, scope and evidence boundary, not knowing every fact about arbitrary programs. A specialist reasoner or documentation-only project need not adopt the entire system.
