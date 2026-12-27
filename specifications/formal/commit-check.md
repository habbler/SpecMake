# Change review predicate

## FM-12 Admission of an engine change

Let B be the comparison commit and I the staged tree. Compare regular Python sources under implementations/python by relative path. For each changed file, compare functions by qualified name and Python AST including decorators, defaults and nested bodies. A new or unequal function must independently have a witness. For changes with no such function, including removals and module statements, require an explicit path assignment in metadata/module-requirements.json when the module AST changes. Identical syntax needs no new witness.

A witness for function f is an accepted Python implements edge anchored at f whose target R is an indexed framework FR. A file assignment names R directly. Require an active development mapping for R, a mapped AC with a trace path through an FM to R and an accepted Python verifies binding from a resolved unittest declaration to R. Require current passing suite evidence for that mapping. A proposed link, a test linked to another requirement or an isolated example cannot substitute. For a new FR used as a witness require a local obligation linking it. An unchanged prior FR may be reused.

Admit exactly when all required witnesses exist and the framework report check succeeds for engine edits. Missing base, invalid source, ambiguous binding or unavailable evidence fails closed. With no changed Python engine file this Python predicate has no work. FM-18 applies independently. The predicate describes the staged result, not intermediate edits. A final diff cannot prove a specification was written first.
