# Relocating fragments

## ARCH-04 Identity and evidence

Use an explicit ID where possible. A qualified symbol is a locator that can change on rename. Store the source snapshot, repository-relative path, zero-based half-open UTF-8 byte interval and one-based line and column for display. Record the convention for columns. Preserve exact bytes for change detection. A separate normalized search representation needs a reversible position map. For several noncontiguous fragments keep separate anchors.

For short regions cache the quotation, prefix and suffix. For long regions cache independent opening and closing quotations, surrounding context and a content digest. Derive these from a reachable Git blob when possible. Persist compact context for externally attached identities without inline IDs so that shallow clones remain usable. Git history is optional acceleration. Never commit every offset of every heading merely because a line was inserted.

## ARCH-05 Resolution policy

1. Check the original interval against the digest and identity. Use diff hunks to predict new positions and renames.
2. Verify unique explicit IDs globally. Conflicting declarations block the build. Do not fall back to a different explicit ID with identical text.
3. For anonymous regions seek exact text. Then pair ordered start and end quotations, constrained by logical scope and surrounding context. Avoid crossing sibling boundaries. Compare parsed symbols and enclosing structures.
4. Rank unresolved candidates using text similarity and structural context. A model may suggest a match. Require confirmation for weak or conflicting matches and persist the accepted binding. No candidate means missing, multiple plausible matches mean ambiguous. Splits and merges require explicit lineage.
5. Update the index separately from validation. Compare content, location and semantic context independently. A copied paragraph in another scope can have identical text and different meaning.

The original scanner handles explicit headings and mapped files. The semantic graph also supports external exact quotations under ADR-19. Fuzzy and structural matching remain future work.
