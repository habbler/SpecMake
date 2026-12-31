---
name: dependency-discussion
globs:
  - 'requirements-*.txt'
  - 'pyproject.toml'
  - 'package.json'
keywords:
  - 'add a dependency'
  - 'add dependency'
  - 'new dependency'
  - 'third-party library'
  - 'install a package'
  - 'install package'
hooks:
  - type: PreToolUse
    tool: bash
    match: '(pip3?\s+install|python3?\s+-m\s+pip\s+install|poetry\s+add|uv\s+(add|pip)|npm\s+install|yarn\s+add|pnpm\s+add)'
  - type: PreToolUse
    tool: shell
    match: '(pip3?\s+install|python3?\s+-m\s+pip\s+install|poetry\s+add|uv\s+(add|pip)|npm\s+install|yarn\s+add|pnpm\s+add)'
  - type: PreToolUse
    tool: edit
    match: '(requirements-.*\.txt|pyproject\.toml|package\.json)'
  - type: PreToolUse
    tool: write
    match: '(requirements-.*\.txt|pyproject\.toml|package\.json)'
---

# Discuss new dependencies first

If you are only reading these files or planning, continue without pausing.

Before adding, installing or changing a dependency, stop and discuss it with the user:

- What missed fault or assurance need justifies it?
- What is the maintenance cost, and what is the fallback?
- Prefer the existing toolchain or a deterministic stdlib/script approach.
- Keep the Python engine runnable on Python 3.10+; 3.11+ uses only the standard library (3.10 additionally needs tomli).
- Keep development tools optional unless the project already requires them.

See `CONTRIBUTING.md`, `USING.md` and `.agents/skills/verify/SKILL.md`.
