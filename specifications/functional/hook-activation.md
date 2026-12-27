# Git integration

## FR-29 Activate and verify the pre-commit hook

At a Git project root, initialize the local SpecMake hook in an unused default slot. Offer explicit installation for an existing checkout. Preserve other hooks, configured hook directories and parent repositories. Report a conflict and provide an explicit integration path. Require a recognized executable hook for check. Warn on build without modifying Git configuration or suppressing existing failures. Give agents a read-only status command.

Framework commits retain FR-28. Other projects run their own check on a temporary staged snapshot, including the first commit. A missing hook in a Git clone requires local setup. Standalone directories and disposable snapshots without their own Git worktree remain usable without hook configuration.
