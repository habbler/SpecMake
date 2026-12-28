# Project mutation campaigns

FR-57 / FM-47 / AC-58 define the mutation campaign and admission contract. Issue #32 remains open while the framework fault catalogue, mandatory framework adoption, compiled-language trials and cost calibration are completed.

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

Stage the complete input candidate before execution. Use trusted executable inputs only. Each trial runs in a temporary directory, with ordinary process permissions. This is isolation from accidental source edits; it is not an operating-system sandbox for hostile code.

```sh
git add <reviewed-inputs>
specmake mutation run
# Review metadata/provenance/mutation.json and the printed summary.
git add metadata/provenance/mutation.json
specmake hooks run
```

To compare against a PR base, use `specmake mutation run --base BASE` and `specmake hooks run --base BASE`. To replay all configured cases, add `--full` to the mutation run. The same receipt is checked by the framework and consumer staged hooks when a mutation policy is configured. Ordinary reporting never executes a plugin. Existing projects can adopt this capability by introducing their reviewed policy and installing the hook. Removing an existing policy is rejected.

CI can run a campaign on the staged merge result, stage the generated local receipt, and check hooks against the same base. Retain the report as a CI artifact. A periodic full campaign can use the same command with `--full`. Choose scheduling and thresholds using measured project cost and independent required cases. The Python boundary fixture is in `tests/python/test_mutation.py`.
