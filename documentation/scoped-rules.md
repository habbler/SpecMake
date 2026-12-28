# Evaluate finite rules

Save the following as `coverage.json` in the project. Run `specmake rules coverage.json` to inspect the result. Add `--cold` to bypass in-process compilation reuse.

```json
{
  "scope": "billing",
  "universe": {"Component": ["Ledger"], "Module": ["post"]},
  "relations": {
    "owns": ["Component", "Module"],
    "implements": ["Module"],
    "uncovered": ["Component"]
  },
  "complete": ["owns", "uncovered"],
  "facts": [["owns", "Ledger", "post"]],
  "rules": {
    "missing": {
      "version": 1, "source": "coverage.json#/rules/missing", "evidence": ["AC-42"],
      "head": ["uncovered", "?c"],
      "when": [["owns", "?c", "?m"]],
      "unless": [["implements", "?m"]]
    },
    "coverage": {
      "version": 1, "source": "coverage.json#/rules/coverage", "evidence": ["AC-42"],
      "head": null, "when": [["uncovered", "?c"]], "unless": []
    }
  }
}
```

With the given facts, the status is `unknown`. The implementation inventory could still contain post. Add `implements` to `complete` only if that inventory is exhaustive for billing. The same input then yields an uncovered Ledger and a violation. Add the fact `["implements","post"]` to obtain `clear-in-scope`. This example has one module per component. For multiple modules, first derive whether any implementation exists per component and negate that complete relation.

Each rule key is its stable ID. A positive integer version, source and evidence references identify its provenance. Entity names are unique across types. All variables in a head or negative atom must occur in a positive atom. Use a null head to report a constraint violation. Premises in each array are conjunctive. An empty positive array allows ground rules.

Use optional `"unknown": [{"atom":["implements","post"],"reason":"timeout"}]` for an inconclusive external observation, or `"denied": [["implements","post"]]` to flag a contradiction if support is found. No external solver runs. The result separates authored facts, derived witnesses, pending conclusions and constraint outcomes. A witness names its rule and ground premises. Follow positive premises back to authored facts or their own witnesses. Completeness applies only to the named scope.

A zero exit code means evaluation finished. Inspect the JSON status for violations, contradictions or unknowns. The evaluator always returns `verified: false`. Use the normal verification workflow for mandatory checks.
