# Engineering obligations and GitHub Issues

Start with the [Brownfield experiment](https://github.com/habbler/SpecMake_test_Brownfield/tree/main/specmake-data/metadata). Six probe differences need three decisions. Each group has one stable ID. An issue may also originate with a person reporting a problem via the [issue form](.github/ISSUE_TEMPLATE/engineering.yml). Triage it, choose affected IDs and record the existing issue number directly. Do not republish a user report.

## Offline data

Paths below are relative to the workspace declared in specmake.toml. The project root and workspace may differ. Add one file per independently resolvable group, for example metadata/obligations/OBL-01.json.

```json
{
  "title": "Decide the balance rule",
  "kind": "decision",
  "question": "Is one cent acceptable in either direction?",
  "cases": {
    "one-over": "101 debit against 100 credit",
    "one-under": "99 debit against 100 credit"
  },
  "links": {"questions": ["BR-01"], "observed_in": ["SRC-01"]},
  "targets": ["python"],
  "blocked_by": [],
  "escalate": true
}
```

Use existing artifact IDs in links and obligation IDs in blocked_by. Case keys must be unique across the project. Omitted or empty targets apply to all targets. Kind is free text. Escalate controls publication eligibility. A missing blocker, cycle, unknown artifact or duplicate binding is an input error.

```sh
specmake index
specmake unresolved --target python
specmake issues SRC-01
specmake explain OBL-01
specmake impact OBL-01
```

Issues lists groups reachable from the supplied artifact, including internal groups. Explain follows prerequisites. Impact starts from the linked artifacts and follows consumers conservatively. A shared probe can connect otherwise independent questions. These paths suggest review scope, not mandatory edits. Run check separately for generated reports. Open obligations do not fail a report check.

## Optional GitHub adapter

In the root specmake.toml add a section like the following, substituting your actual repository.

```toml
[github]
repository = "owner/project"
```

Use metadata/github.json for reviewed bindings, e.g. `{"OBL-01": 42}` within that repository. Recheck all bindings when moving the project to another owner or fork. Commands accept the local alias `github:42` wherever a trace query accepts a group. Issue links in drafts point to the main branch.

```sh
specmake github preview
specmake github reconcile
specmake github reconcile --snapshot /path/to/snapshot.json
specmake impact github:42
```

Preview emits one JSON line per escalated unresolved group, including bound groups. Reconcile compares open and closed threads. Live access requires an authenticated GitHub CLI with gh api --paginate --slurp support. Snapshots need no credentials. Supply a complete issue list for the specified repository, excluding pull requests.

```json
{"repository":"owner/project","issues":[{"number":42,"state":"open","body":"<!-- specmake:OBL-01 -->"}]}
```

| Result | Interpretation |
|---|---|
| triage | Unbound incoming issue. Inspect before mapping. |
| create | Eligible group with no known match. Review before publishing. |
| review-binding | Marker found. Check the original and record its number. |
| linked | No lifecycle mismatch detected. |
| missing or conflict | Investigate incomplete data or conflicting identities. |
| closed-unresolved | Discussion closed without current engineering evidence. |
| review-closure | Current evidence exists but discussion is open. |
| blocked or internal | No new publication proposed. |

Only `specmake github publish OBL-01 --repo owner/project` makes a remote write. Review the exact draft and repository first. It scans live issues before creating one thread. Record the returned number in Git. No automatic edits, assignment, closure or comment import. A marker is a matching hint, not proof of authorship. Serialize publishers per repository. Concurrent launches or removing both marker and binding can defeat duplicate prevention. After any uncertain write, reconcile and inspect GitHub before retrying.

## Closing the engineering loop

1. Confirm the decision with the responsible person. Record it as an indexed clause and add independent tests or other evidence. Re-run the affected checks.
2. Run `specmake resolution OBL-01 ADR-01 TEST-01` using real evidence IDs. This previews a JSON field. Review it before adding the resolution field to the existing group. Include at least one additional indexed evidence ID distinct from the original subjects.
3. Review the [pull request](.github/pull_request_template.md) with the affected IDs and results. Run unresolved and reconcile again. Close the discussion only when appropriate.

The receipt binds the group definition, artifact inputs and named evidence including their transitive declared dependencies by digest. It does not execute tests, validate semantics or recursively attest every dependency. Blockers must be resolved. A changed question or digest makes the receipt stale. If a link is removed or added, review and replace incompatible receipts. Keep private discussions and snapshots out of Git.
