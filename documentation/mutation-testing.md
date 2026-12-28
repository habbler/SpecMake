# Project mutation campaigns

FR-57 / FM-47 / AC-58 define the mutation campaign and admission contract. Issue #32 remains open while further operator families, trend reporting and independent policy review remain open. The framework now requires a full campaign for any changed tracked input; the C target trial and consumer staged enforcement are covered by unit tests.

## Configure a consumer

Add to `specmake.toml`:

```toml
[mutation]
policy = "mutation-policy.json"
```

The policy is reviewed independently of the plugin. Version 1 accepts a JSON document of this form:

```json
{
  "version": 1,
  "timeout": 30,
  "minimum_score": 1,
  "mutator": ["python3", "{controller}/mutator.py"],
  "exclusions": {"README.md": "Editorial documentation only"},
  "cases": {
    "age-boundary": {
      "subject": "FR-01",
      "kind": "Implementation",
      "target": "python",
      "operator": "inclusive-boundary",
      "path": "src/age.py",
      "old": "age >= 18",
      "new": "age > 18",
      "covers": ["src/age.py", "tests/*", "mutator.py", "oracle.py", "mutation-policy.json", "specmake.toml"],
      "check": ["python3", "{controller}/oracle.py"],
      "control": {"outcome": "pass"},
      "expected": {"outcome": "killed", "witness": "age 18"}
    }
  }
}
```

`covers` is a list of project-relative glob patterns matched against added, changed and removed staged files. Each matching case is required. Unmatched changes block admission unless a reviewed exclusion explains why they are inapplicable. Use a broad pattern when selection is uncertain. A full input digest conservatively invalidates evidence when any tracked file other than the receipt changes. Review exclusions, the policy and the evaluator as rigorously as test assertions.

The mutator receives one JSON document on stdin with version 1 and a `cases` object of selected case definitions. It must return a versioned JSON object on stdout, for example:

```json
{"version":1,"mutants":[{"id":"age-boundary","path":"src/age.py","old":"age >= 18","new":"age > 18"}]}
```

Only one exact UTF-8 substitution per case is supported in version 1. The emitted substitution must agree with the independently reviewed old and new strings in the required case. The mutator may use any executable that accepts JSON, including a compiled C executable, Haskell program, Shen-JIT launcher or Node.js script. Use command arrays and `{controller}` for the frozen check and plugin paths, and `{tree}` for the disposable trial tree. The evaluator's working directory is the trial tree. It receives JSON containing the case ID and subject. It must exercise the selected artifact and return an exact JSON observation. Use a successful process exit for a valid observation, including an intended rejection. A crash or timeout is inconclusive. An unrelated diagnostic must differ from the expected observation. The evaluator should invoke the target's actual build, tests or semantic checks and verify specific witnesses. It must not infer the expected observation from mutated source. For a test-quality mutation, replay the same independently frozen faulty implementation against the original and modified tests.

The `expected.outcome` values are `killed`, `static`, `formal`, `propagation`, `preserved`, and `equivalent`. Equivalence requires reviewed rationale. A dynamic survivor matches the passing control or explicitly reports `survived`. The report separates these outcomes, missing and invalid cases, and inconclusive runs. An empty dynamic denominator yields JSON null. Every required case must match its expected observation independently of the score.

## Run and admit

Complete the ordinary evidence refresh and report build first, then stage the complete input candidate before execution. Use trusted executable inputs only. Each trial runs in a temporary directory, with ordinary process permissions. This is isolation from accidental source edits; it is not an operating-system sandbox for hostile code.

```sh
git add <reviewed-inputs>
specmake mutation run
# Review metadata/provenance/mutation.json and the printed summary.
git add metadata/provenance/mutation.json
specmake hooks run
```

To compare against a PR base, use `specmake mutation run --base BASE` and `specmake hooks run --base BASE`. To replay all configured cases, add `--full` to the mutation run. The same receipt is checked by the framework and consumer staged hooks when a mutation policy is configured. Ordinary reporting never executes a plugin. A project without a mutation policy cannot admit changed tracked inputs, including on the first commit. Install or upgrade by introducing a reviewed policy before committing changes. Removing an existing policy is rejected. Removing an independently required case requires an explicit `retirements` entry with its stable ID and reviewed rationale. A changed policy triggers a full campaign.

CI can run a campaign on the staged merge result, stage the generated local receipt, and check hooks against the same base. Retain the report as a CI artifact. A periodic full campaign can use the same command with `--full`. Choose scheduling and thresholds using measured project cost and independent required cases. The Python boundary fixture is in `tests/python/test_mutation.py`.

## Historical catalogue experiment

On commit `08fc7db94bbfd500aa10956d152265b61649eb32` a diagnostic replay used all 19 cases from `tools/mutation_baseline.py` through protocol version 1. The frozen focused checks detected 19 of 19 in 27.159 seconds of serial campaign time, including a separate clean control per case. The dynamic score was 1.0, with no survivors or invalid or inconclusive results in the final run. E6 uses the previously documented relocated `receipts.py` predicate. The first run rejected R5 as inconclusive because the evaluator expected a single test ID rather than the four independently named subtests (`before`, `omit-0`, `omit-1`, `after`). The final evaluation required all four exact subtest failures. The existing three property replays still passed with their original fixtures.

This is evidence for the implementation catalogue and the focused evaluator. It does not establish coverage of all changed subjects or non-code operator families. A 27-second full implementation campaign makes a full replay on each framework PR a reasonable candidate cadence. Require every policy-mandated case and an explicit score threshold of 1.0 for this fault catalogue. The framework now extends this catalogue with independent non-code observations and runs the full set for any applicable change. The CI workflow reruns campaigns against the comparison base and nightly.

The diagnostic used `git archive HEAD` to obtain a disposable copy. The plugin emitted the independently listed `FAULTS` substitutions, with the established E6 relocation. For each case the evaluator ran its corresponding `FOCUSED` test and credited only its assertion failure, with no errors and a passing unmodified control. E2 directly queried the `review_state` predicate on a whitespace-only approval, requiring stale in the control and detecting current in the mutant. R5 required the four exact subtest witnesses. The historical adapter and automatic property replays remain available without alteration.

## Framework policy and CI

The checked-in `metadata/mutation-policy.json` registers `tools/mutation_catalogue.py` as the JSON adapter and independent evaluator. All changed tracked paths select all required cases. This conservative policy includes implementation faults, requirement propagation, a formal boundary, ontology and architecture diagnostics, traceability, relevance, test quality and validator configuration. Changes that remove a required case without recorded rationale fail admission. Generated outputs, policy and other evidence inputs participate in the staged digest. Only `metadata/provenance/mutation.json` is omitted from its own digest.

Run `specmake mutation run` after staging reviewed framework inputs, then stage the receipt and run `specmake hooks run`. For a PR CI re-evaluates the staged merge snapshot against the PR base, stages the fresh CI receipt and invokes the same offline gate. It also uploads the campaign report. A scheduled nightly run selects all required cases. The first enforced full campaign matched all 28 cases in 35.348 seconds: 20 dynamic kills, three static rejections, one formal rejection and four propagation or preservation witnesses. Dynamic score was 1.0, with all nine artifact kinds represented and no misses. The 19 historic faults are included, with the established E6 relocation and four R5 subtest witnesses. M1 exercises missing-policy rejection itself, M2 exercises receipt-only admission, and M3 detects verification performed after disposable indexes are created. A no-change campaign retains existing evidence, while deleting the receipt or substituting a weaker result fails admission. Run `python3 implementations/python/specmake.py mutation run --full` on the staged checkout to reproduce the campaign. The conservative full selection avoids skipping unknown scope; broader operator families and per-subject adequacy remain areas for policy growth under OBL-50.
