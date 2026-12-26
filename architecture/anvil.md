# Evaluating ANVIL for SpecMake

[SpecMake issue #10](https://github.com/habbler/SpecMake/issues/10) · [ANVIL revision inspected](https://github.com/pyrex41/ANVIL/tree/9787c2feb3f0ac15574258087e620ea9fedfc514) · [Formal specification design](formal-specifications.md) · [Comparison runner](../documentation/comparison.md) · [Current oracle](../tools/core_contract.py)

Upstream sources at the inspected revision include the [packet example](https://github.com/pyrex41/ANVIL/blob/9787c2feb3f0ac15574258087e620ea9fedfc514/examples/packet.shen), [design limits](https://github.com/pyrex41/ANVIL/blob/9787c2feb3f0ac15574258087e620ea9fedfc514/docs/design.md), [manifest code](https://github.com/pyrex41/ANVIL/blob/9787c2feb3f0ac15574258087e620ea9fedfc514/tools/anvil-manifest.shen), [CLI tests](https://github.com/pyrex41/ANVIL/blob/9787c2feb3f0ac15574258087e620ea9fedfc514/tests/anvil.py), [kernel prototype](https://github.com/pyrex41/ANVIL/blob/9787c2feb3f0ac15574258087e620ea9fedfc514/docs/hol-kernel.md).

## ARCH-15 ANVIL as an optional Shen verification backend

Proposed experiment, tracked by OBL-16. Can a Shen model of dependency closure find faults in the Python engine and supply reusable evidence for a named law? The assessment below comes from reading ANVIL revision `9787c2f`. We have not run it or adopted it as a dependency. The existing Python oracle and normal SpecMake build remain independent of ANVIL.

Start with the closure part of FM-10. It is finite, has a precise least-set definition and already has an independent baseline. Keep GitHub reconciliation and review freshness on the existing path. Consider the stateful FM-08 experiment in ARCH-14 only after evaluating this smaller case.

| ANVIL facility | Proposed use | Limit to record |
|---|---|---|
| `defdata` and `defverified` | Define finite graphs and extract equations from Shen functions | Review the extracted fragment. Guarded clauses using `where` are skipped during extraction. |
| `anvil.fuzz-law` | Search for and shrink counterexamples | Record the generator, bounds and replay input. A finite pass covers the sampled cases. |
| `anvil.verify-law`, induction and equational reasoning | Attempt named laws over the model | Preserve axioms and assumptions. Bounded search can be inconclusive. |
| `verify --manifest` and `verify --check-manifest` | Capture names and versions, then rerun verification | A manifest is a build witness. Independent proof checking needs its own evidence. |

The upstream packet example shows how to combine a definition, a generated check and named laws. Proof planning and kernel replay may merit later experiments. Leave native compilation and optimization outside this trial. Generating both sides of the comparison from one model would risk reproducing the same defect twice.

## ARCH-16 A falsifiable closure experiment

For a finite directed graph G with defined prerequisites and a set of roots R, let C(G,R) be the least set containing R and closed under prerequisite edges. Compare sets for the laws. Check FM-10's sorted, duplicate-free output separately so normalization cannot hide an ordering or duplication error.

    R ⊆ C(G,R)
    x ∈ C(G,R) and x → y imply y ∈ C(G,R)
    C(G,C(G,R)) = C(G,R)
    For every closed S containing R, C(G,R) ⊆ S

The first three laws allow a faulty implementation that always returns every node. In a graph with just a → b and isolated x, roots {a} must yield {a,b}. The candidate {a,b,x} violates leastness. Require the experiment to expose this fault even if idempotence succeeds.

1. Pin ANVIL and its Shen toolchain. In a disposable environment reproduce the upstream packet example and a failing law. Record platform, commands, versions and runtime. ANVIL executes the supplied Shen code, so restrict the trial to reviewed inputs.
2. Write the Shen definition independently of the Python worklist. Exercise the four FM-10 closure cases in `tools/core_contract.py` and additional bounded graphs. Record separately which laws were proved under assumptions, falsified, sampled or left unresolved.
3. Build a small adapter that emits SpecMake comparison cases with inputs and allowed results. Run the existing Python engine adapter against those cases. Cross-check the reviewed examples and retain a reproducible mismatch for a deliberately faulty engine in a disposable copy. The verification manifest alone does not supply an executable oracle.
4. Bind the model, law and Python conformance result separately using ARCH-13. A law established about Shen supplies no direct proof about Python. Keep the existing Python comparison runnable when ANVIL is absent.
5. Record a decision to adopt, restrict or defer this backend. Compare defects caught, setup effort, reproducibility, execution cost and maintenance against the current Python baseline. If the adapter cannot reliably exercise the model, evaluate law checking alone.

Illustrative commands for the proposed model file, once it exists, are shown below.

    anvil verify --manifest closure.json closure.shen
    anvil verify --check-manifest closure.json

Index the model and each law by stable identity and source anchor. Retain the raw manifest as evidence alongside the exact model and imported inputs, tool versions, assumptions and target. ANVIL records law names in its verification manifest. Require the expected law set from a separately reviewed policy. Challenge the importer by deleting a required law, modifying an imported definition and changing the toolchain. A missing law, stale input, unavailable tool or timeout must prevent a current passing claim. Preserve any counterexample and distinguish failed checks from inconclusive runs.

The decision can be negative. A useful outcome is a replayable example showing exactly where the method fails. For a follow-up, test whether the same approach catches the stale read set in ARCH-14. SpecMake would still need to generate and replay state transitions.
