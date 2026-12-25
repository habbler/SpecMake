# Refinement graph

## RULE-02 From intent to patches

Business intent yields functional clauses and user documentation. Functional clauses yield formal predicates and examples. Predicates yield implementation contracts, abstract cases and proof obligations. A target adapter turns contracts into implementation candidates and cases into executable tests. Technical documentation reads interfaces and relevant behaviour. Record each transformation as a versioned rule with input queries, allowed writes and its own validator.

Allow one-to-many and many-to-one refinements. For legacy code, infer proposed intent on a separate review path. A discrepancy is a question for the author. Never silently redefine input intent from output behaviour.
