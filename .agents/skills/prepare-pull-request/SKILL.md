---
name: prepare-pull-request
description: Prepare a SpecMake pull request description linking decisions, affected targets and verification evidence.
---

Summarize changes in scope, diagrams, test selection and remaining gaps from the final revision. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

Read the adjacent [contract](contract.json), AGENTS.md and ISSUES.md. Use the command forms documented there.

Inspect the full diff including regenerated reports and changed test expectations. Summarize the request, exact IDs, decision rationale, affected targets, tests actually run and outstanding risks. Use the repository template when present.

Link the issue with a neutral reference while any obligation is open. Use a closing keyword only for a complete authorized resolution. List deferred work separately. Return the draft for review unless publishing the pull request was requested.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- For adoption in an authorized existing checkout use `specmake init --existing` only after checking for conflicting configuration.
- Use `specmake unresolved` to list open decisions and avoid claiming closure.
- Compare `specmake roadmap` with delivered behaviour and report remaining work.
- On first adoption use `specmake agents init` in a clean consumer and check installed procedures before committing.
- In SpecMake run `python3 tools/selfhost.py audit --summary` to identify unlinked functions before review.
- Review `git diff --cached --stat` against the governing requirements before submitting to the framework gate.
- Confirm activation with `specmake hooks status` before relying on local admission.
- Use `specmake hooks run` for staged classification checks and correct uncovered clauses.
- Inspect `specmake relevance-review --json` for missing owners and compare witnesses with the change.
- Revisit `specmake relevance-review --pending` after changes and justify each deliberate exclusion independently.
- Use `specmake hooks run --base HEAD` with the actual comparison base to reproduce the CI decision.
- For framework evolution report the trusted controller and scoped differences from `specmake assess --baseline BASE --candidate TIP`. Keep candidate evidence separate from approval.
- When upgrading an initialized consumer, review local edits, run `specmake agents sync` with permission and inspect changes in ordinary procedures.
- Use `specmake agents check` after installation and confirm both specmake-ontology-maintenance and specmake-ontology-reasoning are available.
- In SpecMake run `specmake agents coverage` before publication and repair missing guidance in its owning procedure and contract.
- Use `specmake next --readiness --baseline BASE --json` to summarize blocking behavioural evidence gaps, versioned `review_required` protected-input reasons, advisory repeated-review groups, growth by category, unavailable measurements and ordered next actions before preparing the PR draft, without requiring authorization files or secrets.
- Use `specmake next --renewals --baseline BASE --json` to inspect repeated added review-reason passages and covered FRs without inferring misconduct or changing review files.
- In a SpecMake framework checkout only, run `python3 tools/typecheck.py` early and again on the final candidate; consumer projects keep their own configured checkers.
