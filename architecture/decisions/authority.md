# Authority and history

## ADR-01 Git owns accepted state

A database-first design makes joins easy but requires reliable two-way import, merge and export for ordinary editors. File-only scans avoid cache management but repeatedly parse large trees. Use Git for revisions and a disposable SQLite read model per worktree. The working tree is a proposed revision. No auto-commit on generation.

Store semantic links and receipts in small mergeable sidecars or explicit inline annotations. Choose one owner per fact. A receipt records output digest, rule, input projections and their observed values, avoiding self-referential commit hashes. A Git blob ID may locate historical text but a shallow checkout must still work. Keep reviewed model outputs because regeneration can be expensive or unavailable. Omit reproducible disposable binaries. Back up referenced external artifacts separately if later introduced.

On merge, resolve conflicting identities and ownership before regenerating derived views. Never union competing passing receipts without checking their subjects. Recompute affected claims against the merged tree. A missing model prevents regeneration but need not invalidate an independent proof.

## ADR-02 Keep the bootstrap replaceable

Start with Python standard library and SQLite for indexing and two deterministic reports. This choice does not bind future target languages. Compare Shake's typed queries, Salsa's early cutoff and PIE's persistent scheduling against the acceptance suite before choosing an engine. Evaluate Datalog for collection dependencies, restricted Shen for contracts and an SMT solver for selected obligations. None is a required runtime dependency today.

A one-way derivation is appropriate for generated reports. Legacy implementations may contain undocumented rules. Import these as proposed specifications with provenance and human review before treating them as authoritative. Explore bidirectional model repair for such projects.

## ADR-03 Project boundary

The CLI reads schema 1 from the selected root. A project declares its source globs, stable whole-file IDs, optional skill contracts and output workspace. Keep repository-specific rules in the consumer. Use an isolated specmake-data folder on adoption to avoid naming collisions. SpecMake itself retains its original layout by selecting the root as its workspace. Separate the installed package version from the project schema. Pin consumers to an exact Git revision for reproducible experiments.

The generic reports cover Markdown sections and explicitly mapped UTF-8 files. The bundled HTML handbook describes SpecMake. Consumer projects can supply their own Pages template and optional example while sharing the index, renderer and verification logic. Language-specific analysis, inferred contracts, automated target creation and model-driven repair remain future work.

## ADR-04 Separate engineering state from tracker state

One obligation represents a common resolution for one or more cases. Stable case keys avoid accidental reuse. Each obligation has typed artifact links, optional targets, blockers and an escalation flag. An open group lacks evidence. A blocked group waits for prerequisites. A resolved group has a reviewed receipt matching the definition and selected artifact digests. A stale group has a receipt that no longer matches. Blocked takes precedence. Receipt freshness says nothing about the soundness of the human decision.

Keep the obligation and accepted evidence in Git. Associate issue numbers through an optional mapping scoped to a repository. SQLite stores disposable details. Live reconciliation reads a snapshot and never edits accepted state. A marker identifies a potential match even after a title edit. A second issue carrying the same marker requires investigation. Closing a discussion cannot silently settle an unanswered policy question.

For example, the Brownfield fixture groups six differences into balance, type and emptiness questions. A project with ten thousand stale checks should generally recompute them internally and expose only questions that actually need intervention.
