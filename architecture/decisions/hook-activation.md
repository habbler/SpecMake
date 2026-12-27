# Local activation

## ADR-32 Use Git's effective pre-commit path

Use a private launcher for consumer projects and delegate to the versioned gate in the framework. Git resolves worktree and configured paths. Enabling a directory automatically could activate unrelated scripts. Preserve existing managers and bind an explicit local review to the entry point. Register again after any change. An arbitrary script can branch or call another script, so registration can attest only to the reviewed entry point. Never run unknown code to probe integration.

The staged copy has no Git metadata. This ends recursion and keeps reports independent of unstaged edits. Checking every enclosing repository would interfere with independent examples and generated snapshots. Local hooks can be bypassed and do not travel with a clone.
