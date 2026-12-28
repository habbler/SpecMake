# Identity across revisions

M0 proposal for review. The examples describe expected behavior.

## FM-06 Resolve regions before comparing content

Proposed. For identity x and revision s, let B(x,s) be the ordered sequence of required (role, ordinal, locator) records. A locator has path, byte interval, source fingerprint and recoverable text context. Structural hints are optional. Let C(b,s) contain all candidates meeting the binding policy for region b. Compare UTF-8 bytes at half-open intervals. Use one-based Unicode scalar columns for display at this boundary. Providers report their own offset convention for conversion.

    resolve(b,s) = conflicting  if explicit identity assertions disagree
                   missing      if no candidate remains
                   ambiguous    if multiple remain or a unique match lacks support
                   resolved     otherwise

Apply the first matching rule. Resolve x only if every required region resolves consistently and uniquely. Compare revision identity separately from logical ID. Equal digests across files do not establish identity. A unique unchanged declaration moved in the same scope preserves x. A second identical declaration in an equally plausible scope needs a decision. A split records successors and retires the former binding without recycling x.

## FM-43 Canonical Python syntax extraction

For a valid UTF-8 Python module, project each function signature and declaration AST onto a host-version-independent structural tree over the supported language subset. Omit source positions and optional AST fields whose value is empty (`None` or `[]`), while preserving non-empty sequence positions and tagging literal constants with their exact runtime scalar type and representation so distinct types (`bool`, `int`, `float`, `str`, `bytes`, `None`, `Ellipsis`) never collide. Emit a fixed provider schema version independent of the active interpreter cache tag.

For any module valid across two supported Python interpreters, both interpreters must produce identical declaration spans, canonical signatures, syntax digests and provider versions. Comments and non-semantic formatting outside string literals do not change a function's syntax digest. Changing a decorator, parameter default, annotation or body statement changes the syntax digest.

## FM-45 Multi-language source discovery, binary whole-file indexing and comment-preserving region witnesses

For project adoption under FR-09, discover regular unmapped source files whose suffix belongs to the union of the default first-party suffix set (`.md`, `.py`, `.abap`, `.hs`, `.lhs`, `.cabal`, `.shen`, `.kl`, `.c`, `.h`, `.js`, `.mjs`, `.cjs`, `.jsx`) and any validated `sources.extensions` list in `specmake.toml`, excluding hidden components and the union of the default build-directory ignore set (`build`, `dist`, `venv`, `node_modules`, `dist-newstyle`, `.stack-work`, `coverage`, `target`, `out`) and any validated `sources.ignore` directory names. Install portable agent procedures under FR-14 for `generic`, `python`, `haskell`, `abap`, `shen`, `c` and `javascript` profiles.

Require strict UTF-8 decoding for Markdown `sources.sections` and FR-17 text-quote `regions`. For a whole-file `[files]` entry under FR-01 and FR-02, always bind the artifact digest to the SHA-256 of the raw file bytes; when those bytes are non-UTF-8 binary, record empty text-context slices and a deterministic binary summary for rendered views rather than failing indexing. In FM-19 relevance witness computation, when no Python function syntax entry starts at a resolved location, bind the witness to the resolved sub-file region digest over `raw[start:end]` (preserving inline comments and tool annotations inside the anchored span) before falling back to the whole-file digest.
