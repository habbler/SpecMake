# Report generator contract

The bootstrap scans UTF-8 Markdown under specifications, architecture, rules and tests/abstract. A line beginning with two hashes, a space, uppercase letters, a hyphen, digits, a space and a title declares a section until the next such declaration or EOF. Keep examples of this syntax indented, including within fenced blocks. The parser is deliberately lexical. Unknown preambles are outside the fragment set. LF is canonical.

Each targets/*.json declares a format (markdown or json) and a unique flat filename under documentation. The target ID is its filename stem. The trace map lists prerequisites by consumer. The catalog projects IDs, titles, paths and prerequisites. The inventory additionally exposes exact fragment digests. Both sort by ID. SQLite holds offsets, quotes, surrounding text and trace edges. The reports receipt records target settings and output hashes only. Re-rendering checks freshness. This receipt is insufficient for a nondeterministic rule.

The bootstrap rebuilds the index and renders in memory on every run. Only differing files are written. Removing a target leaves its report on disk. Check the Git diff for retired outputs and ownership changes. Build replaces declared report files, so reconcile manual edits first. Use a clean branch for changes spanning multiple files. A write failure may leave partial unstaged results. General transactional patch publication is future work.

The bootstrap also indexes each procedure and contract in .agents/skills as two complete UTF-8 files. Their trace links come from RULE-03. Both enter the same SQLite tables and projections as Markdown sections. The directory is optional for projects with no agent workflows.
