# Identity across revisions

M0 proposal for review. The examples describe expected behavior.

## FM-06 Resolve regions before comparing content

Proposed. For identity x and revision s, let B(x,s) be the ordered sequence of required (role, ordinal, locator) records. A locator has path, byte interval, source fingerprint and recoverable text context. Structural hints are optional. Let C(b,s) contain all candidates meeting the binding policy for region b. Compare UTF-8 bytes at half-open intervals. Use one-based Unicode scalar columns for display at this boundary. Providers report their own offset convention for conversion.

    resolve(b,s) = conflicting  if explicit identity assertions disagree
                   missing      if no candidate remains
                   ambiguous    if multiple remain or a unique match lacks support
                   resolved     otherwise

Apply the first matching rule. Resolve x only if every required region resolves consistently and uniquely. Compare revision identity separately from logical ID. Equal digests across files do not establish identity. A unique unchanged declaration moved in the same scope preserves x. A second identical declaration in an equally plausible scope needs a decision. A split records successors and retires the former binding without recycling x.
