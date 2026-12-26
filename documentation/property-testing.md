# Property tests for the Python engine

[FR-27 and issue 11](https://github.com/habbler/SpecMake/issues/11) · [Decision contract FM-11](../specifications/formal/engine-correctness.md) · [Acceptance cases AC-28](../tests/abstract/engine-correctness.md)

A switch from A to B can leave the result at 7. A value-only test would pass even if the validator still depended on A. The propagation check also asks which inputs the engine saved at that step. This catches the fault before a subsequent edit exposes it.

## Reproduce a failure

Run from the repository root. These commands work without Hypothesis. The second includes the first and exercises the longer controls and graph comparisons.

```sh
python3 tools/property_checks.py --replay
python3 -m unittest discover -s tests/python -p test_histories.py -v
```

Replay compares the unmodified engine with the model, injects one [baseline fault](../tools/mutation_baseline.py) in a temporary copy and checks the complete first disagreement against the saved JSON. A changed mutation site, a crashing checker or a different disagreement fails replay. Inspect the saved actions and the expected and actual fields in the linked examples.

| Fault and example | Smallest history found | First difference | Original [baseline](mutation-baseline.md) | New control |
|---|---|---|---|---|
| [P1](../tests/counterexamples/P1.json) | Switch to B | Step 1 saves A instead of B | Unit tests | TEST-116 detects |
| [E1](../tests/counterexamples/E1.json) | Pass, approve, edit | Step 3 treats the old approval as current | Unit tests and core validator | TEST-117 detects |
| [R1](../tests/counterexamples/R1.json) | Preview, edit note, apply | Step 3 writes despite a stale preview | Unit tests | TEST-118 detects |

All three were caught previously. The new evidence identifies the first incorrect observation independently. TEST-119 checks graph paths.

## Generate and shrink

Use a Python 3.12 development environment. The generator requires Python 3.11 or later. Hypothesis 6.179.0 and its dependency sortedcontainers are development tools.

```sh
python3 -m pip install -r requirements-properties.txt
python3 tools/property_checks.py --examples 100
python3 tools/property_checks.py --shrink P1
python3 tools/property_checks.py --shrink E1
python3 tools/property_checks.py --shrink R1
```

Generation checks the clean engine. Hypothesis simplifies failing examples. The shrink commands deliberately search disposable faulty copies for the specific difference in saved reads, review state or rejection. For repair a preview must precede the first apply. The commands print JSON and leave reviewed examples untouched. Review the rule and the clean control before saving a new discrepancy with the engine revision, assumptions and replay command.

The [workflow](../.github/workflows/properties.yml) budgets 100 examples per domain on pushes and pull requests and 5,000 nightly. A local run on Python 3.12.16 with engine revision `ce1993a` took 12.8 s for propagation, 3.6 s for evidence, 18.0 s for repair and 0.2 s for graphs at the smaller budget. Timing and explored examples vary. The ordinary suite records the deterministic controls only.

## What is covered

The [models](../tests/models) have no engine imports. The [adapters](../tests/properties/engine.py) run disposable projects and compare each observation, starting before the first action. Generated histories contain zero to eight actions, including repetitions.

* Propagation selects A or B, changes values from −2 to 8, removes nodes and toggles provider completeness. It compares values, ordered reads, validator execution, saved reads, diagnostics and recheck decisions. Integer 1 and Boolean true exercise distinct selector inputs.
* Evidence varies passing and failing runs, review attempts, contract edits and restoration. It checks approval separately from test freshness and the resulting verification stage.
* Repair uses the posting fixture. It checks preview, note edits, apply and replanning, including the bytes changed by accepted and rejected operations. The two candidate outputs are fixed.
* Graph checks compare shortest distances from node zero with repeated edge scans in both directions for two targets. Deterministic coverage includes all 512 directed three-node graphs with self-loops allowed and shared edges. Generated graphs have one to eight nodes and up to 24 edges with shared or target-specific scope.

External validator results are simulated in the histories. Existing integration tests exercise real commands. These finite checks leave other action combinations, arbitrary repair proposals and general effect isolation open.
