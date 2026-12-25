# Controlled repair and ownership

## ADR-27 Stage reviewed proposals against independent checks

Accept one external candidate directory per attempt from a person, deterministic generator or agent. Keep authority in a separately reviewed manifest and acceptance cases. Inspect the base, each existing changed file omitted in turn for multi-file changes, and the complete candidate. Require a failing covering validator on the base and omission for each replacement. Require every final validator to pass. Refuse changes outside the permitted files and marked regions. A missing output can be created only with declared coverage. Retain all passing implementations that lack a distinguishing failure.

Apply only the reviewed digest after repeating the checks and comparing inputs. Use guarded replacements and best-effort rollback. Leave verification and contract approval separate. Replanning the accepted proposal must yield no writes. This demonstrates file-level necessity under declared checks. The cost of rerunning every omission can be inappropriate for a large repository or a slow hardware test. Staging copies are suitable for trusted local programs only. Hard crash recovery requires Git or a separate backup.

## ADR-28 Compose implementation targets by relevant dimensions

Version the schema 1 manifest in Git. Resolve single-parent target overrides and record effective dimensions. Require language, architecture and persistence. Let individual outputs declare the relevant axes including language. Only explicit co-owners with equal projections may share a path. Reject competing writers, incompatible values and circular inheritance. Validate each declared output against an independent test subject or property checker. Changing the manifest conservatively invalidates execution evidence.

Retiring a target removes its ownership after preview. Show the previous and proposed owners, retain shared files and classify orphan content. Leave physical deletion for separate review. This protects edited files at the cost of possible unused files. Projects requiring immediate removal of obsolete deployed binaries need an explicit deployment cleanup policy. A dimension names an implementation choice. It does not install a database driver or establish runtime compatibility.
