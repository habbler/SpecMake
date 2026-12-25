# Vocabulary and relationship requirements

M0 proposal for review. The examples describe expected behavior.

## FR-15 Validate a versioned vocabulary

Proposed. Validate kinds, relations and their allowed endpoints before importing facts. Report every duplicate, unknown kind, inheritance cycle, invalid endpoint and unsupported version by ID and source. Reject the candidate as one unit. Permit additional namespaced kinds with declared parents. A change to a kind definition invalidates observations that used it.

## FR-16 Keep typed assertions distinct

Proposed. Preserve direction, property, target, origin and standing on each relationship. Permit multiple links between the same endpoints. Expose both asserted and disputed claims. Retain the authoring locator and review history when a suggestion is accepted or superseded. Import each existing dependency as a generic prerequisite without inventing a stronger meaning. Round-trip the original pairs.
