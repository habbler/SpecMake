# Generating implementations from specifications

## BR-08 Preserve business meaning from domain model to running code

Proposed. A developer wants to derive a missing implementation from approved business rules, reuse existing operations and understand which errors the resulting program excludes. A reviewer needs to trace each guarantee to its source, challenge it independently and see what still needs runtime validation. Changing one rule should preserve valid code and unrelated engineering decisions.

For example, a posting service must distinguish currencies, prevent posting an unbalanced document and respect the current posting period. Currency compatibility can be checked statically when known. Balance requires evidence about the lines. A changing period policy requires a check at the transaction boundary. Treating all three as ordinary type annotations would give the reviewer false assurance.

The first useful demonstration spans a small, explicitly bounded domain, one target and an independently defined reference model. Leave the choice of type theory, implementation language, solver and generation technique open. Existing projects may use validation without synthesis. No proposal here authorizes running generated programs or publishing changes.
