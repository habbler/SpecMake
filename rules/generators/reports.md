# Report generator contract

The bootstrap scans UTF-8 Markdown under specifications, architecture, rules and tests/abstract. A line beginning with two hashes, a space, uppercase letters, a hyphen, digits, a space and a title declares a section until the next such declaration or EOF. Keep examples of this syntax indented, including within fenced blocks. The parser is deliberately lexical. Unknown preambles are outside the fragment set. LF is canonical.

Each flat report definition under targets/ declares a format (markdown, json or development) and a unique flat filename under documentation. The target ID is its filename stem. The trace map lists prerequisites by consumer. The catalog projects IDs, titles, paths and prerequisites. The inventory additionally exposes exact fragment digests. Both flat reports sort by ID. SQLite holds offsets, quotes, surrounding text and trace edges. The reports receipt records target settings and output hashes only. Re-rendering checks freshness. This receipt is insufficient for a nondeterministic rule.

The bootstrap rescans on every run. Compare managed content with the last published receipt and inspect specmake plan --diff before build. Authored and external targets permit comparison only. Mixed Markdown and HTML targets require one marked section. Conflicts stop a batch. File replacement is atomic per file, with best-effort rollback across files. Removing a target leaves its report on disk.

The bootstrap also indexes each procedure and contract in .agents/skills as two complete UTF-8 files. Their trace links come from RULE-03. Both enter the same SQLite tables and projections as Markdown sections. The directory is optional for projects with no agent workflows.

## RULE-04 GitHub Pages handbook

The github-pages format exclusively owns docs/index.html. Consumer projects may provide a trusted HTML template and optional Markdown example. Render whole source files as escaped code. The target specifies the source repository as owner/name. Render the indexed bodies, IDs, titles, prerequisites, reverse trace links, the worked posting example and the trusted handbook template into one UTF-8 page. Escape repository text. The renderer supports simple paragraphs, ordered lists, tables, inline code and indented code blocks. No general Markdown engine is required. The handbook distinguishes current behaviour from proposed capabilities.

For each working feature (in progress, implemented, verified or released), the framework handbook supplies a usage section with an example and an observable result or limit. The renderer links a functional requirement to its matching trusted template section, identified by `use-FR-NN`. Projects may omit sections. Keep guidance out of the accepted clause text so an example can change without revising the requirement.

The empty docs/.nojekyll marker is tracked deployment configuration. Publishing is separate from generation. Select Deploy from a branch, main, /docs in GitHub Pages settings. Only publish material suitable for public readers. For a private project with confidential specifications, keep the page local or use access-controlled hosting.

## RULE-05 Development report

Render the requirement matrix, milestone gates, issue links, resolved and outstanding work, decision questions and test mappings from the same offline assessment as the CLI. The development target writes a Markdown file under documentation. The handbook embeds the assessment when project metadata is present. Use the reviewed lifecycle and evidence policy in CONTRIBUTING.md. Do not query GitHub, run tests or modify the test record during a report build.
