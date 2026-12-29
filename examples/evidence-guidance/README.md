# Evidence guidance example

Demonstrates a green mapped unit test (`test_adult.ClassifierTests.test_supplied_killed`) alongside a pending opt-in behavioural claim (`CLM-01` / `OBS-MUTATION`).

From the repository root, run read-only inspection without importing or executing the example's tests:

```sh
python3 implementations/python/specmake.py --project examples/evidence-guidance next FR-01
python3 implementations/python/specmake.py --project examples/evidence-guidance next FR-01 --json
python3 implementations/python/specmake.py --project examples/evidence-guidance next FR-01 --public --json
```

In a trusted checkout, run `python3 -m examples.evidence-guidance.tools.evaluator` from the repository root. This executes the original and mutant tests in temporary copies and writes the observation and separate ledger only under a temporary directory. Expect one kill at age 18, a supported claim and no mapped human approval. The original example stays pending.
