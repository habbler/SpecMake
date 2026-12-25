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

The generic reports cover Markdown sections and explicitly mapped UTF-8 files. The current HTML handbook is specialized to SpecMake's own example and content. Do not copy it unchanged into an unrelated project. Language-specific analysis, inferred contracts, automated target creation and model-driven repair remain future work.
