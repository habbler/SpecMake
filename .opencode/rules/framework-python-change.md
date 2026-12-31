---
name: framework-python-change
globs:
  - 'implementations/python/**/*.py'
  - 'tools/**/*.py'
---

# Changing SpecMake framework code

If you are only reading or analysing code or planning, continue without pausing; report gaps and findings without edits.

Before changing framework behaviour, follow `AGENTS.md` and `CONTRIBUTING.md`:

- State the governing FR, formal specification, acceptance IDs and affected targets.
- Check `python3 implementations/python/specmake.py hooks status` before editing. Never disable or suppress checks.
- Write or amend intent, formal rules, abstract cases and trace edges before implementation. Reuse an existing contract for a repair when it distinguishes the defect.
- Establish a baseline and a distinguishing case. Validate existing behaviour first and preserve passing code and unrelated edits.
- Bind changed functions and independent tests to the governing FR in `metadata/semantic.json`. Update coverage publication in `targets/coverage.json`, development mappings, shared evidence and generated reports.
- New Python modules and tests need owners in `metadata/relevance-evidence.json`. Keep new engine modules in strict mypy scope (`python3 tools/check_types.py`, Python 3.10 and 3.12).
- Keep the engine runnable on Python 3.10+ with the standard library. Python 3.11+ needs no third-party packages; keep development tools optional.
- Run the staged check and evidence refresh sequence before committing. Report remaining gaps by ID.

See `AGENTS.md`, `CONTRIBUTING.md`, and `documentation/self-hosting.md`.
