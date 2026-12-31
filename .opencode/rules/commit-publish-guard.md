---
name: commit-publish-guard
globs:
  - '.githooks/**'
keywords:
  - 'git commit'
  - 'git push'
  - 'open a pull request'
  - 'open a PR'
  - 'create a pull request'
  - 'make a pull request'
  - 'create a PR'
  - 'make a PR'
  - 'publish issue'
  - 'publish release'
  - 'github publish'
hooks:
  - type: PreToolUse
    tool: bash
    match: '(git\s+(commit|push)|gh\s+(pr|issue)\s+(create|edit|merge|close|reopen|comment)|specmake\s+github|github\s+publish|--no-verify|core\.hooksPath)'
  - type: PreToolUse
    tool: shell
    match: '(git\s+(commit|push)|gh\s+(pr|issue)\s+(create|edit|merge|close|reopen|comment)|specmake\s+github|github\s+publish|--no-verify|core\.hooksPath)'
---

# Before committing or publishing

If you are only inspecting history or planning, continue without pausing.

Before a commit, push, pull-request or issue write, or other external publish:

- Check `python3 implementations/python/specmake.py hooks status`. Never disable, suppress or bypass checks (`--no-verify`, changing `core.hooksPath`).
- Follow the evidence refresh sequence in `CONTRIBUTING.md` first. Stage the complete reviewed change, including generated reports and receipts.
- Run the staged check (`sh .githooks/pre-commit`) on the exact candidate before committing or publishing.
- Preview external writes and verify the destination repository. Ordinary report builds and reconciliation stay free of tracker writes; only explicit `specmake github publish` writes.
- Keep private conversations, credentials and temporary model context out of Git.
- Use the PR template with affected IDs, scope and evidence.

See `CONTRIBUTING.md`, `ISSUES.md` and `.agents/skills/prepare-pull-request/SKILL.md`.
