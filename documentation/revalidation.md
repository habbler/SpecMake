# Which checks can SpecMake reuse?

In SpecMake 0.11, `specmake revalidate` prints a JSON plan without executing the project's validators or recording approvals. It reports configured validators, removed validators, requirements with review gates and unresolved obligations. A successful command means the plan was computed. Use `specmake check` for the acceptance gate.

For a first-class executable oracle with one or more implementations, see [specification-driven comparison](comparison.md).

## Try a one-cent rule change

With SpecMake installed, start at the framework root and work in a disposable copy of [the ledger example](../examples/revalidation/). Inspect the commands first. Verification runs trusted project code with your permissions.

```sh
work=$(mktemp -d)
cp -R examples/revalidation/. "$work/"
cd "$work"
specmake revalidate
specmake verify --affected
specmake revalidate
specmake review FR-01
```

Both validators initially pass. Each requirement still needs an independent [contract review](../USING.md#contract-review). If you approve the original contract, make that decision before changing the rule to see it become stale. Otherwise the review remains missing.

1. In metadata/semantic.json change the value of BR-01's `tolerance@1` from 0 to 1. Run `specmake revalidate`. Balance needs a recheck. Amount retains its evidence.
2. Run `specmake verify --affected`. Expect a nonzero exit. Run `specmake revalidate` again. The balance witness shows that the candidate rejects 100 against 99. The predicate and independent acceptance table now accept it.
3. In candidate.py change the return expression to `abs(debit - credit) <= 1`. Repeat both commands. The checker also covers 101 and the two outside values 98 and 102. Passing restores execution evidence. Review the changed contract separately.

## Read the plan

| Validator action | Meaning |
| --- | --- |
| retain | The declared inputs and observations justify reuse. A different active branch can produce the same answer. |
| recheck | Evidence is absent, stale or inconclusive. Inspect reasons for unavailable inputs or prerequisites before rerunning. |
| repair | A checker supplied a concrete disagreement. Inspect the witness and decide which artifact is wrong. No automatic edits occur. |
| request decision | Support is disputed, circular, unsupported or blocked by an obligation. Resolve the cause first. |

The validator's changes show before and after fingerprints. Read changes show selectors and observation digests. Premises map edge IDs to prerequisite validators. Requirement eligibility also depends on approval, acceptance cases, evidence and blockers. A requirement can need a decision while its validator says retain.

## Declare a property validator

Use [specmake.toml](../examples/revalidation/specmake.toml) with [semantic.json](../examples/revalidation/metadata/semantic.json). Each checker owns one Claim with a requirement in its subject closure. Declare target, kind, assumptions, version, subjects and input globs including the checker itself. List every file that can affect the result. Pin external tools and record their versions. Use separate claims for separate targets.

Matching named reads for the claim and target (including wildcard reads) supply one JSON object on standard input, keyed by read name. Write a single JSON object to standard output. Send logging to standard error.

- Exit 0 with `{"verdict":"pass"}` for success.
- Exit 1 with `{"verdict":"disagreement","witness":{"input":[100,99],"expected":true,"actual":false}}` for a counterexample.
- Other results, including timeouts and malformed replies, are unknown.

Accepted `assumes` edges require current supporting checks. A subject-specific run includes prerequisites. A dependent requirement also needs its prerequisite requirements approved. Independent checks can proceed while a cycle is blocked.

`verify --affected` updates metadata/provenance/validators.json, replacing active reads even when equal outputs allow reuse. Plain `verify` reruns all available checks. Existing command validators keep their subject and file boundaries. Projects without command validators can still inspect review gates and obligations.

The engine trusts the declared scope, checker and versioned receipts. It cannot observe hidden file reads or remote state. Use full reruns when those inputs are uncontrolled. The ledger demonstrates finite tests. Universal proofs and automatic repair remain outside [ADR-26](../architecture/decisions/revalidation.md).
