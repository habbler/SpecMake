# Functional contract

These requirements describe the intended system. See the roadmap for implementation status.

## FR-01 Identify fragments

Index paragraphs, formal clauses, types, contracts, function bodies, test cases, architectural decisions, evidence and whole files. Assign stable IDs independent of location. Allow several regions per ID, with a role and ordinal for each. Reject duplicate identity declarations. A move changes location and may change scope, imports or visibility. Report these as separate observations.

## FR-02 Relocate safely

Record line and column, byte boundaries, text and context. Resolve unchanged regions cheaply. Search changed files and candidate moves. Report resolved, missing, ambiguous or conflicting with supporting observations. Never redirect a dependency solely on a fuzzy match. A user can bind a candidate explicitly and persist the resolution in Git.

## FR-03 Track the actual inputs

Record typed reads including projections, absence, queries, rule versions, tool configuration and relevant target dimensions. A new matching rule must invalidate a prior empty collection. Retain declared semantic links even when an execution path does not visit them. Explain a change as paths from changed observations to the requested result.

## FR-04 Validate before editing

Plan without changing tracked files. Recheck affected claims before proposing changes. Generate when absent, repair when invalid and leave a valid artifact intact. A timeout is inconclusive. Stage proposals separately, run independent checks and expose the diff. Reject stale proposals if the working tree inputs have changed. No silent edits to authoritative requirements to satisfy a failing test.

## FR-05 Manage target lifetimes

Compose purpose, language, architecture, persistence, framework, testing and deployment from versioned definitions. Reject incompatible combinations with specific reasons. Preview creation, cloning, changes and removal. Share results only across equivalent relevant inputs. Retire exclusively owned outputs after review. Preserve shared outputs, modified files and history. Detect competing writers to one path or overlapping regions.

## FR-06 Verify claims

Record the subject, property, scope, assumptions, checker, verdict and observations. Distinguish proof, executable tests, static checks and human judgement. Generate abstract cases from specifications independently of production code. Compare normalized target observations with the oracle and each other. Preserve disagreements as reproducible fixtures.

## FR-07 Recover across revisions

Commit authored sources, accepted generated outputs, explicit and accepted inferred links, rules, target descriptors and validation receipts. Reindex after checkout, branch switch and merge. Detect missing inputs, merge conflicts and stale receipts. Reconstruct the same outstanding obligations after deleting SQLite. Cached success alone cannot establish validity.

## FR-08 Report and review

Provide machine-readable and human-readable plans with artifact IDs, targets, old and new observations, decisions and reasons. Distinguish proposed, accepted and rejected edits. A failed batch leaves the accepted revision usable. Review includes changed tests, weakened assumptions and orphaned dependencies.

## FR-09 Adopt a project without moving its sources

The same installed command operates on its own checkout and independent projects. New projects start with a configuration, trace map and two report targets. Existing projects keep their layout and commands. Initialization must reject a collision before writing. File discovery offers candidates for explicit inclusion. Reading files must not execute them. Preserve the distinction between observed behaviour, inferred intent, proposals, accepted specifications and evidence for a particular claim.

## FR-10 Track unresolved engineering obligations

Group related cases into independently resolvable obligations. Link their subjects and evidence by stable ID. A group can block another group. Report unresolved work per target with no network access. Preserve enough information in Git to reconstruct these answers after deleting the cache. Automatic work stays internal unless explicitly escalated.

Offer an optional GitHub adapter. Identify review candidates from existing discussions, preview decision requests, check open and closed issues before publication and flag conflicting bindings. A human accepts the engineering decision through repository review. Changing an issue title, assignee or state does not establish a claim. A pull request should distinguish related issues from completed resolutions.

## FR-11 Report development status

From a clean checkout, show the implementation stage of every functional requirement, its acceptance criteria, mapped tests, outstanding obligations and related GitHub issues. Separate plans from delivered capability. Expose open and resolved work, blockers, decisions, milestone exit criteria and test evidence in the CLI, a Git-readable report and the handbook. Surface missing mappings and stale evidence. A successful report build or closed discussion alone must never promote a requirement.

## FR-12 Verify changes across declared dependencies

Projects configure named checks with a command, subjects, optional file patterns, timeout and version. Running a check is explicit. Bind the verdict to the command and its declared inputs, including reachable prerequisites and edge changes. Selecting a requirement runs checks covering that ID. Affected-only runs skip current passes. A report rebuild cannot turn a missing, stale, failed or inconclusive configured check into success.

For requirements declared verified or released, require an explicit review of the claim, acceptance cases and mapped checks. Bind a reason to the reviewed inputs. Passing checks alone cannot renew this decision. Missing or stale review blocks the requirement, dependent milestones and the project check. A review cannot override failed evidence or open blockers.

For semantic suites, scope each decision to its declared dependencies and shared inputs. Report changed inputs and the checks required to reconsider them. Preserve global execution evidence and fall back conservatively when scope is uncertain. Preview shared preservation groups and explicitly record a reviewed, exact transition for named consumers without rewriting their original decisions. Deduplicate authenticated historical binding witnesses across shared decisions, support explicit compaction of superseded replay payloads while preserving lightweight decision provenance, and authenticate multi-baseline cohorts independently without merging revisions. Expose remaining differences and distinguish retained acceptance from direct acceptance in both assessment and review previews while surfacing baseline differences from the original approval. Protect declared and configured tests and validator oracles by role rather than filename prefix, requiring individual review for semantic, dependency, test or oracle changes and current independent execution evidence for eligibility.

## FR-13 Preserve authored content during generation

Preview diffs without editing tracked files. Treat existing authored and external destinations as protected. For generated outputs compare the previous owned bytes to their receipt. For mixed reports own only a single marked region. Refuse conflicting batches before writing, recheck destinations during application and attempt rollback on write failure.

## FR-14 Install project agent workflows

An installed package supplies portable agent procedures without copying the framework checkout. Compose them with selected language guidance and existing project conventions. Share the full procedures for decomposition, typed interfaces and interactions, selection of formal representations, independent counterexamples and proportionate verification. Keep the default workflow usable without specialized checkers. Preserve existing instructions and unrelated skills. Detect edits during synchronization. The external agent performs implementation work under review.
