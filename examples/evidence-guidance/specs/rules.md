# Adult boundary example

## FR-01 Enforce inclusive adult age boundary

Classify age 18 and above as adult and verify the inclusive boundary with independent mutation execution.

## FM-01 Inclusive boundary rule

For integer `age`, `adult(age)` returns `age >= 18` and must distinguish `age >= 18` from `age > 18` at `18`.

## AC-01 Classifier check and boundary mutation replay

Keep the unit classifier test visible while requiring an authenticated mutation replay at age 18 before acceptance.
