# Recognized Git hooks

## FM-13 Hook state and transitions

The applicability boundary is a project root with its own .git entry. Resolve its effective pre-commit via Git. An ordinary executable file is active if it matches the managed launcher, the framework's staged versioned hook at its canonical path, or a separately registered manager at the reviewed path and content digest. Missing, disabled, changed or unrecognized hooks are inactive. External registration is a local assertion about delegation. It does not prove execution.

For applicable projects check succeeds iff ordinary checks succeed and activation holds. Build preserves its ordinary verdict and warns if inactive. Automatic installation creates only an absent default local file, with exclusive creation. Never replace a file or change core.hooksPath. An explicit install is idempotent on active hooks and fails on conflicts. Inspection must not execute a discovered hook. A staged check propagates failure and leaves sources and index unchanged.
