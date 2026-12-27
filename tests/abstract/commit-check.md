# Commit check scenarios

## AC-29 Separate change evidence from inventory coverage

1. Reproduce PR #12 against the pre-gate tree. Eight new functions without direct bindings must fail even with a passing example and existing unrelated mappings. Leave the 79 unchanged gaps alone.
2. Given a mapped requirement, an acceptance case depending on its formal specification and a current linked Python test, admit a repair using those same IDs. Break each link separately. An unrelated FM, missing case, proposed edge, wrong target, stale receipt or missing test must not pass. A new governing FR without an obligation fails.
3. Edit a body, add a nested helper and change a decorator. Detect each, but ignore source line shifts. Reject malformed syntax, an unassigned module-only semantic edit and an unassigned deletion.
4. Stage an unlinked helper and remove it only from the working tree. A real Git commit must fail without modifying the index or restoring the file. The inverse unstaged edit must not block a documentation commit. Reject an unknown comparison revision.
