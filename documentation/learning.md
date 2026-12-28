# Review ontology proposals

Run `specmake learn` in a Git project to compare accepted implementation and test links with the file owners in `metadata/relevance-evidence.json`. Both a missing classification and a shared test can produce a candidate. Check the proposed contexts before deciding. A component selector may cover more than one process.

To ask about a missing concept, save an observation outside the accepted inputs, for example in `.build/incoming.json`. Run `specmake learn .build/incoming.json --at HEAD`. The current checkout supplies only the named observation file. Choose a trusted committed revision for accepted inputs. Use an earlier revision to replay an earlier review.

```json
{
  "observations": [{
    "kind": "type", "key": "billing.Currency", "value": "Constraint",
    "provider": "ledger-import", "version": "1", "locator": "billing.csv#2",
    "premises": ["FR-01"], "question": "Which postings share a unit?",
    "example": "EUR plus EUR", "counterexample": "EUR plus GBP"
  }]
}
```

The example requires an existing FR-01. Premises reference graph nodes, assertions or schema names. Unresolved references prevent eligibility. Each candidate contains its exact observation set, validation result, impacted identities and witnesses. Conflicting definitions are invalid. Identical repeated observations count once.

| Kind | Key | Value |
|---|---|---|
| type | Namespaced kind | Parent kind |
| relation | Namespaced relation | Source and target kinds and role using the registry fields |
| mapping | New assertion ID | Object with source, target and relation |
| classification | Artifact ID | Component label |
| constraint | Constraint ID | A [rule document](scoped-rules.md) with that null-head rule |
| capability | New capability ID | Object with inputs and outputs mapping ports to ontology kinds, and an effects array |

## Record an independent review

In the configured workspace, protect both files through the project's Git review process. Commit `metadata/learning-reviewers.json` with a list such as `{"reviewers":["maintainer"]}` before producing the proposal. The reviewer must be independent of its providers. SpecMake relies on the project to enforce actual reviewer identity and trusted history. Never use an agent-controlled branch as an authorization source.

Append an object to the `events` array of `metadata/learning-reviews.json` in a separate reviewed commit. Include the exact returned `proposal` object, `reviewer`, `reason` and `state`. Choose approved, intentional, rejected, retired or superseded. Supersession also needs a `replacement` proposal ID. Keep old events intact. Repeat the command with the same observations to inspect the outcome.

Approval is eligible only with valid evidence at the same base. A changed or missing witness reopens review. The base covers all committed files except the ledger plus the active evaluator versions, so even unrelated edits can trigger review. No command here installs a mapping, executes a capability or edits the accepted projection. Reported questions and examples remain review evidence, not automatically proven assertions.
