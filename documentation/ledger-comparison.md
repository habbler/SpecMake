# What survives a one-cent change?

Source review and Greenfield experiments, 25 December 2026

**Follow-up in 0.5.** The result below describes 0.4.1. The [contract review gate](../USING.md#contract-review) now keeps the changed requirement under review after a passing rerun. See the [one-cent regression](../tests/python/test_adoption.py).

**The most consequential result was in SpecMake itself.** After changing the business rule to permit a one-cent difference, I could restore “verified” by rerunning the old tests. Those tests still required rejection. This matters more than adding another generator because a green report can conceal a disagreement about the intended behavior.

| Project | Evidence | Decision for SpecMake |
|---|---|---|
| Drasil | Haskell source review of the Projectile example and generator | Separate domain knowledge, computation order and target choices. |
| SpecD | Published graph library run against Greenfield, plus a separate review of upstream source | Use symbol discovery to suggest links. Require incremental and fresh results to agree before relying on them to skip tests. |
| StrictDoc | Python source review and HTML exports from four converted clauses | Consider an optional export for traceability. Keep generated pages in a separate build directory. |
| SpecMake | Control runs with the existing Greenfield configuration | Distinguish a current test run from acceptance of revised intent. |

These are design recommendations. No framework behavior or accepted ledger requirements changed in this study.

## Baseline and comparison method

The [Greenfield snapshot](https://github.com/habbler/SpecMake_test_Greenfield/tree/a3041bd91f4998f8b3915aee4d5e21074a34ad9a) pins [SpecMake 0.4.1](https://github.com/habbler/SpecMake/tree/9b75c3436db921457f7852175fe40d905750823e). BR-01 requires exact balance. FR-01 defines valid inputs. FM-01 formalizes acceptance. AC-01 provides independent examples. The implementation and tests are separate Python files.

For a debit of 100 cents, the expected decisions for valid credits are:

| Credit | 98 | 99 | 100 | 101 | 102 |
|---|---|---|---|---|---|
| Original rule | Reject | Reject | Accept | Reject | Reject |
| Experimental tolerance of one cent | Reject | Accept | Accept | Accept | Reject |

The table is an independent expectation. The main trials deliberately changed one input at a time to reveal disagreements. No tool was asked to infer a business decision from the code. The comparison covers specific components and does not rank entire products or measure implementation effort.

## SpecMake control

In a disposable Greenfield checkout, changing “Accept a journal entry” to “Accept a single journal entry” made the validator stale. The plan listed the handbook, inventory, status and report receipt. The catalog stayed current. Adding a manual marker to the handbook caused the build to stop and preserve the marker.

In a clean checkout, replace the exact-balance sentences of BR-01 with “Accept a journal entry when its debit and credit totals differ by at most one cent.” Keep the currency and scope constraints. Leave FM-01, AC-01, the implementation and the tests alone. Run:

```sh
specmake status
specmake verify FR-01
specmake build
specmake check
specmake status
python -c 'from src.ledger import can_import; print(can_import([100], [99]))'
```

The status changed from review required to one verified requirement. The function still returns False. In a separate trial changing only the implementation to use an absolute difference of at most one cent, the original suite reported three failures. The tests actively defend the previous rule.

**Proposed regression test.** After an upstream edit, a passing run can refresh execution evidence. A separate review should record whether the linked predicate and acceptance cases still express the changed rule. A wording clarification can be acknowledged without rewriting tests. A behavioral change should keep the discrepancy visible until it is resolved. Requiring a human review for every formatting change would add noise, so scope the check to the relevant clause content.

## Drasil — how to represent more than one target

The [Projectile entry point](https://github.com/JacquesCarette/Drasil/blob/b6c456d619d6106d33cae62c5cb1f974825cb98a/code/drasil-example/projectile/app/Main.hs) passes a system description, a requirements document declaration and a list of choices into one driver. Three details are worth carrying over.

1. **Represent a fact once.** [Body.hs](https://github.com/JacquesCarette/Drasil/blob/b6c456d619d6106d33cae62c5cb1f974825cb98a/code/drasil-example/projectile/lib/Drasil/Projectile/Body.hs) assembles model definitions, inputs, outputs, constraints and a symbol database. [ChunkDB.hs](https://github.com/JacquesCarette/Drasil/blob/b6c456d619d6106d33cae62c5cb1f974825cb98a/code/drasil-database/lib/Drasil/Database/ChunkDB.hs#L101-L164) retrieves dependencies from chunk references and maintains reverse links on insertion. It checks for missing dependencies. For SpecMake, derive reverse links from the canonical forward references and make a missing prerequisite explicit.
2. **Distinguish a computational plan from traceability.** [CodeSpec.hs](https://github.com/JacquesCarette/Drasil/blob/b6c456d619d6106d33cae62c5cb1f974825cb98a/code/drasil-code/lib/Language/Drasil/CodeSpec.hs#L57-L102) takes an ordered list of calculations whose inputs are available at each step. The [imperative generator](https://github.com/JacquesCarette/Drasil/blob/b6c456d619d6106d33cae62c5cb1f974825cb98a/code/drasil-code/lib/Language/Drasil/Code/Imperative/Generator.hs#L188-L225) uses that order to generate functions. A requirement linked to a test does not by itself specify how to compute an answer.
3. **Vary choices independently.** [Choices.hs](https://github.com/JacquesCarette/Drasil/blob/b6c456d619d6106d33cae62c5cb1f974825cb98a/code/drasil-example/projectile/lib/Drasil/Projectile/Choices.hs) defines five configurations. They vary language lists, modularity, program versus library, data bundling, numeric representation and logging. One configuration names seven languages. An individual configuration can select a subset.

For the ledger, share the predicate and independent acceptance vectors. Put the host language's input checks, amount representation and library interface in the target. For a brownfield system with independently maintained code, translating every existing decision into a new domain model up front would be expensive. Start with one bounded calculation.

**Limit.** No GHC, Cabal or Stack was installed. I reviewed the Haskell source and did not compile Drasil or generate a ledger with it.

## SpecD — incremental versus fresh graphs

I ran [@specd/code-graph 0.1.0](https://www.npmjs.com/package/@specd/code-graph/v/0.1.0) with Node 24.24.0 and its default SQLite store. The adapter supplied four specification nodes and their declared dependencies. The package discovered the Python functions and callers. The experiment did not use the full SpecD CLI or infer a link from prose to Python.

For each trial the script creates an index, reopens it unchanged, edits one input and compares the updated store with a new store built from exactly the same edited files.

| Trial | Reindexed on edit | Incremental query | Fresh query |
|---|---|---|---|
| Clarify BR-01 | One specification, zero Python files | No direct dependents | FM-01 and FR-01 |
| Change only the comparison in can_import | One Python file, zero specifications | No direct callers | test_examples, test_order_and_immutability and test_split |

Both original indexes returned the expected links. Both unchanged runs indexed zero files and zero specifications and preserved the links. Neither edit reported indexing errors. The function name, path and line stayed fixed.

In the installed bundle, SQLite removal deletes relations touching either endpoint (dist/index.js lines 2041–2050). The spec indexing loop skips identical hashes and emits dependencies from changed nodes (6469–6485). When BR-01 is replaced, its incoming links belong to unchanged consumers. This explains the missing specification links. The caller result is a separate observation.

The [upstream indexer](https://github.com/specd-sdd/SpecD/blob/f0a04e4adf914c5508087d1a6fc3d77107ab8488/packages/code-graph/src/application/use-cases/index-code-graph.ts#L2662-L2690) at f0a04e4 uses a different indexing pipeline, including [bulk write sessions](https://github.com/specd-sdd/SpecD/blob/f0a04e4adf914c5508087d1a6fc3d77107ab8488/packages/code-graph/src/application/use-cases/index-code-graph.ts#L2974-L3006). The measurements apply only to the published package tested. They do not establish that the current CLI has the same behavior.

**Implication.** An empty impact result is unsafe grounds for skipping tests until the index has passed a comparison against a clean rebuild. Compare edge identities as well as counts. On disagreement, rebuild or run the broader validator.

## StrictDoc — traceability and generated files

I ran [StrictDoc 0.33.1](https://pypi.org/project/strictdoc/0.33.1/) with Python 3.12.16. The converter emits four SDoc requirements with parent relations and two explicit file links. Text markup preserves the indented predicate. The default reStructuredText parser rejected its indentation. The adapter maps FM-01 to the implementation and AC-01 to the tests. This projection omits the separate TEST-01 to SRC-01 dependency.

The export generated a traceability matrix, coverage page and source pages with links back to FM-01 and AC-01. Pointing FM-01 at a nonexistent file failed validation. The [file traceability index](https://github.com/strictdoc-project/strictdoc/blob/5ab61c5b6a1aea5fa615d30e297433218dd589f0/strictdoc/core/file_traceability_index.py#L118-L161) handles file and range markers independently of the [requirements graph](https://github.com/strictdoc-project/strictdoc/blob/5ab61c5b6a1aea5fa615d30e297433218dd589f0/strictdoc/core/traceability_index_builder.py#L750-L812). A file link demonstrates an association. It cannot establish that the linked test ran or still asserts the right result.

| Order of operations | Observed result |
|---|---|
| Edit the rule, then append a marker to the generated document page and export | Old rule and manual marker remained. |
| Touch the source so it is newer, then export again | Updated rule appeared and the manual marker disappeared. |

The [dependency manager](https://github.com/strictdoc-project/strictdoc/blob/5ab61c5b6a1aea5fa615d30e297433218dd589f0/strictdoc/core/file_dependency_manager.py#L86-L146) uses modification times. Export into a clean staging directory when reproducibility matters. SpecMake can compare the staged content with the recorded output before publishing. For a team needing only browsable traceability, direct StrictDoc use may be sufficient.

## Second language check

In a separate scratch trial I hand-wrote a JavaScript version using arrays of positive BigInt values. It passed the 297 split combinations, selected invalid inputs and a large-integer case. JavaScript Number maps 10^40 and 10^40 + 1 to the same value. BigInt preserved the one-cent difference. A JavaScript target must document how it represents integer cents, since its values differ from Python's built-in integers.

SpecD indexed all three source and test files in a clean store. StrictDoc linked the JavaScript file to FM-01 after I added a File relation. Neither operation generated the implementation. This was a representation experiment, not a complete cross-language conformance test.

## Python provider replay in SpecMake 0.9

The pinned adapter script with Node 24.24.0 and @specd/code-graph 0.1.0 reproduced the two incremental omissions in the original comparison. This result is specific to that version and fixture. The [built-in extractor](semantic-graph.md#inspect-python-without-executing-it) was run on a disposable Greenfield copy with the same wording and comparison edits. Each result was compared with a cold rebuild.

| Edit | SpecMake warm and cold | SpecD incremental | SpecD fresh |
|---|---|---|---|
| BR-01 wording | Both dependents and three callers | No dependents, three callers | Both dependents and three callers |
| Predicate body | Both dependents and three callers | Both dependents, no callers | Both dependents and three callers |

These are structural observations. Preserving a caller after the one-cent edit says nothing about whether the new behavior is acceptable. The independent validation and contract review still apply.

## Reproduce the two adapter trials

Use a scratch directory with the [graph script](../examples/comparison/graph.mjs) and [StrictDoc script](../examples/comparison/strictdoc_trial.py) copied into it. These are optional experiments with their own dependencies. Both scripts copy inputs to temporary directories and leave the checkout unchanged.

```sh
git clone https://github.com/habbler/SpecMake_test_Greenfield.git green
git -C green checkout --detach a3041bd91f4998f8b3915aee4d5e21074a34ad9a
npm install --save-exact @specd/code-graph@0.1.0
node graph.mjs green
python3 -m venv .venv
. .venv/bin/activate
python -m pip install strictdoc==0.33.1
python strictdoc_trial.py green
```

The graph script prints the store name, files and specifications indexed, incoming requirement links and Python callers. The StrictDoc script prints the rule and marker state and checks the missing-file diagnostic. Native Node dependencies must be installed with their normal install scripts. Direct package versions are pinned here, transitive versions may vary.

[Related projects](related-projects.md) · [SpecMake README](../README.md)
