# Independent scope checks

## ADR-35 Evidence can challenge a classification

Keep file ownership and observed co-changes outside the lattice. Test ownership describes a reviewed test area, not measured execution. Shared utilities and cross-boundary integration tests often give false positives. A dependency can be essential evidence without making its producer applicable to every consumer. Require an explicit decision instead of propagating scope. Use versioned observations for history because shallow clones and staged archives have different Git histories. A missing observation is not evidence of independence.
