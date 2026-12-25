# Compare an implementation with an executable specification

SpecMake 0.13 runs a contract over declared inputs, generates test cases and compares the business result of each required implementation with the allowed results. A single implementation is enough. An older version can serve as a historical reference, even if it contains a known error.

## Try the ledger

Install SpecMake from this revision. Inspect the [executable predicate](../examples/differential/oracle.py), [adapter](../examples/differential/adapter.py) and [comparison policy](../examples/differential/balance.json). Commands run trusted local code with your permissions. Work in a disposable copy from the framework root.

```sh
work=$(mktemp -d)
cp -R examples/differential/. "$work/"
cd "$work"
specmake compare balance
specmake verify --affected
specmake revalidate
```

The specification generates 14 positive cent pairs near the inclusive boundary, including large integers. It checks its own answers against five separately reviewed examples for debit 100. The adapter returns a native status string. The policy maps it to a Boolean before comparison.

- `compare` prints JSON without updating receipts. Check `result`, the per-case observations and any errors. The exit code is zero for a pass, one for disagreement or inconclusive execution. Invalid configuration is a CLI error.
- `verify` records evidence under the workspace's metadata/provenance/validators.json. The existing `--affected` option reuses current passing results. The independent [review gate](../USING.md#contract-review) still applies.
- `revalidate` plans without running the commands. A disagreement calls for repair. Inconclusive execution needs investigation and a recheck.

## Compare a replacement

To include the supplied one-sided legacy implementation, add this entry beside `candidate` inside the `targets` object of balance.json.

```json
"previous": {
  "version": "1",
  "command": ["{python}", "-B", "previous.py"],
  "files": ["previous.py"],
  "reference": true
}
```

Run `specmake compare balance` again. For 100 against 102, the specification allows only false. The candidate rejects the entry. The previous implementation accepts it. The report shows a difference and lists previous in `reference_mismatches`. The candidate still passes. Remove the reference flag to require both implementations to conform. At least one target must always be required. All configured participants must return a usable observation.

To expose a shared bug, temporarily replace `abs(debit - credit) <= 1` with `debit - credit <= 1` in ledger.py. With both targets required, the case now has two failures and `different` is false. Matching answers alone cannot establish correctness.

## Replay a counterexample

Run `specmake verify` with the bug present. Expect a nonzero exit. Copy the fixture digest printed for case 100-102. Restore ledger.py and mark the older implementation as a reference again. Substitute the digest below.

```sh
specmake compare balance --replay DIGEST
specmake verify
```

Replay uses the stored input and allowed set with the current adapters. It shows the original observations alongside the new results. It bypasses case generation and leaves evidence unchanged. A full verification is still necessary when the contract changes. Individual fixtures survive subsequent passing runs under the same validator name. Keep the receipt in Git for history. Inspect the data before committing because inputs and observations are recorded verbatim.

## Adapter contract

Start with [specmake.toml](../examples/differential/specmake.toml) and the [named reads](../examples/differential/metadata/semantic.json). Use a differential property validator with a comparison file in place of a single command. Declare its subjects, assumption list, target, version and input globs. Each adapter declares a distinct command, version and files. Include all local code and data dependencies. The policy and adapter files participate in invalidation. The oracle's declared files must be separate from implementation files. Explicit command scripts and oracle inputs are protected during controlled repair.

1. The oracle receives a JSON object of named read values on standard input. For example, `{"limit":1}`. It returns an object such as `{"cases":{"edge":{"input":[100,102],"allowed":[false]}}}`. Provide at least one independently reviewed case in the policy's examples. The generated inputs and allowed sets must match those examples.
2. Each target receives only `{"input":[100,102]}` in a fresh process for each case. It returns one JSON object such as `{"observation":"UNBALANCED"}` and exits zero. Translate expected native exceptions or error codes into explicit observations in the adapter. A process crash is inconclusive.
3. An optional normalization table maps each raw observation to a business result. Without a table the observation is used directly. Values are type-sensitive. For instance, numeric zero and Boolean false are distinct. Multiple allowed results support nondeterministic contracts. Different valid results are reported separately from violations.

Timeout applies to the whole comparison. Malformed or duplicate JSON keys, unknown mappings, timeouts and a missing or contradicted example prevent a pass. Invalid configuration and missing declared files fail before execution.

## Limits

These are finite checks. The runner cannot guarantee independence when programs share undeclared logic. It uses a fresh process per target and case, so startup costs can dominate large suites. Encode a stateful sequence as one case with explicit setup. Fixtures isolate one case without minimizing the input itself. See [ADR-29](../architecture/decisions/differential-verification.md) and [AC-25](../tests/abstract/differential.md).
