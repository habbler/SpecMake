# Where SpecMake makes decisions

[Issue #11](https://github.com/habbler/SpecMake/issues/11) · [Plan](../architecture/engine-correctness.md) · [Fault baseline](mutation-baseline.md)

This is the 11.1 audit of the [Python engine at 5b046e3](https://github.com/habbler/SpecMake/tree/5b046e3dcd91f771f2c831bb35aec263f4d5eff5/implementations/python). Line numbers below refer to that revision. [FR-27](../specifications/functional/engine-correctness.md) and [FM-11](../specifications/formal/engine-correctness.md) describe the proposed destination. The audit records current behavior. It does not settle the requirement or OBL-17.

## Engine-wide type checking

The rollout covers all 30 Python files in the engine, including the six audited modules, CLI, package entry points and adapters. All 182 function and method definitions in this revision have annotated parameters (apart from the implicit receiver) and return types. The count includes the index callback protocol. The implementation audit counts its declaration as unlinked.

Run `python3 tools/typecheck.py` from the root (see [the development check](../CONTRIBUTING.md#check-python-types)). The explicit launcher validates or prepares an isolated Python 3.12 host environment under `.build/typing`, verifies the pinned distributions including `tomli`, and always runs the unchanged strict checker: mypy 2.5.0 with 3.10 and 3.12 as static targets plus the negative fixture. We retained the checker used for the receipt experiment. No checker runs during ordinary SpecMake operations. We did not benchmark competing checkers.

| Boundary | What the checker sees |
|---|---|
| [Shared interfaces](../implementations/python/contracts.py) | The index callback accepts a project path and named output maps. Read observations distinguish a known value from an unknown reason. Checks carry command, scope, fingerprint and state, with extra fields for bound claims and comparisons. |
| [Review](../implementations/python/development.py) and [repair](../implementations/python/controlled.py) | Distinct review and repair token types prevent accidental substitution in typed calls. They remain strings in JSON and CLI usage. Freshness comparisons still run at execution time. |
| [File writes](../implementations/python/outputs.py) | A destination is a path. Proposed content is bytes. A prior value can also be absent. Repair rejects an input or proposed file that vanishes during collection. |
| [Negative checks](../tests/typing/invalid.py) | The checker must reject a repair token passed to review and an unknown validator protocol. The script checks the diagnostic category and implicated types, so an unavailable checker or unrelated failure cannot satisfy the fixture. |

**Limits.** The configuration checks package imports. The standalone script selects alternative imports at runtime and is exercised by the CLI tests. Open JSON records still allow dynamic values through `Record`. Argparse, SQLite, provider data and external commands require runtime validation. For example, a token read from arbitrary JSON can have the correct static type and still refer to an obsolete proposal. The type checker cannot replace the stale-preview test. Tests, development tools and user projects are outside the engine typing target. Checking a Python version statically does not execute its interpreter.

## Follow-up · first typed decision

The original counterexample below is fixed. With the new engine its output is `passed unknown 0 0`. The current inconsistent receipt is ineligible for reuse and the successful rerun replaces it. The original observation and fault table remain pinned to the baseline.

[receipts.decide](../implementations/python/receipts.py) owns the shared verdict rule. The protocol is a literal type. External result and exit code enter as objects and undergo exact runtime checks. The immutable decision includes the state and a reason. The adapters project the state into the existing API. They still own freshness, active reads, witness structure, comparison details and writes. The reason is internal. These checks do not authenticate stored evidence.

The initial experiment covered only receipts.py. The engine-wide check below supersedes that experiment.

[Adoption tests](../tests/python/test_adoption.py) cover missing codes, contradictions, rerun and validator version changes. [Receipt tests](../tests/python/test_receipts.py) distinguish command failure from semantic disagreement, check Boolean exit codes and reject equal expected and actual values from a live checker. The repeated-decision check guards file opens and subprocess execution only. This leaves broader effect checks and generated histories open.

In fresh copies the focused tests detected E4 (validator_version), E6 (claim_receipt and decisions) and E7 (equal_witness). All three escaped the original checks. E6 now changes the integer check in receipts.decide. The replay tool retains the old location for the pinned baseline. This was a targeted recheck, not a new 19-fault measurement.

## First finding worth reproducing

An ordinary command validator can report **passed** with a recorded exit code of **1**. I reproduced this on the unmodified engine with a disposable adoption project. I changed only the stored exit code after a successful run. Inspection still returned passed. Running `verify --affected` returned success and left the 1 in place. This demonstrates acceptance of inconsistent stored evidence. It does not show that a newly executed failing command earns a pass.

Run from the root with the existing test fixture. Its cleanup deletes the temporary project.

```sh
python3 - <<'PY'
import json, sys
sys.path.insert(0, "tests/python")
from test_adoption import Adoption, specmake, verification
case = Adoption("test_validate")
case.setUp()
try:
    assert case.cli("verify") == 0
    _, path, _, saved = verification.inspect(case.root, specmake.index(case.root))
    before = case.state()
    saved["unit"]["exit_code"] = 1
    path.write_text(json.dumps(saved))
    observed = case.state()
    rc = case.cli("verify", "--affected")
    code = json.loads(path.read_text())["unit"]["exit_code"]
finally:
    case.doCleanups()
print(before, observed, rc, code)  # passed passed 0 1
PY
```

[verification.inspect](../implementations/python/verification.py#L81) trusts the saved result when the fingerprint matches. [revalidation.receipt_state](../implementations/python/revalidation.py#L198) adds structural and exit checks for semantic claims. Neither fingerprinting inputs nor checking the structure authenticates a receipt. The useful question here is whether the evidence is internally consistent.

## Decision owners and interactions

The six files contain 48 Python function definitions including nested helpers. None has parameter or return annotations (AST inventory). This says where static checking could start. It says nothing about the number of defects.

| Owner | Inputs and decision | Effects, callers and failure path |
|---|---|---|
| [reads.evaluate](../implementations/python/reads.py#L41) | Definitions, environment, graph and vocabulary → per-query definition, active observations and known value or unknown reason. Checks both branches for scheduling, evaluates one. | In memory. Rejects cycles and incompatible targets. A missing node can mean known false for existence, while diagnostics make that absence uncertain. Returned selectors and definitions can alias caller data. |
| [observations.compare](../implementations/python/observations.py#L40) | Two snapshots and optional target → changed reads, orphaned links, rechecks and need for wider checking. Walks reverse edges from both generations. | In memory. Rejects malformed snapshot shapes. Unknown reads can require work even when their serialized values agree. This is an impact report, not permission to reuse a validator result. |
| [revalidation.bind](../implementations/python/revalidation.py#L66) | Binds checks to graph claims and premises. [read_basis](../implementations/python/revalidation.py#L27) separates definition hashes, selected values and active observations. [receipt_state](../implementations/python/revalidation.py#L198) classifies missing, stale, unknown, failed or passed evidence. | Binding loads project state and calls back into semantic and index code. The receipt predicate itself needs no I/O. Unresolved prerequisites can block a check despite a passing local receipt. |
| [verification.inspect and verify](../implementations/python/verification.py#L20) | Validator declarations, subject closure, input file bytes and receipts → applicable checks. Expands selected prerequisites. Chooses reuse or execution. | Reads files, invokes commands or comparison, re-inspects inputs, then commits receipts through Batch. A command timeout yields unknown. Changed inputs abort publication. Rerun against fresh inputs. |
| [development.assess](../implementations/python/development.py#L92) | Test inventory, validators, obligations, acceptance cases and decisions → readiness and stage. [review_state](../implementations/python/development.py#L81) checks token and reason. [gate](../implementations/python/revalidation.py#L363) requires grounded premises. | Assessment loads records and may build the graph. The gate mutates requirement rows. Only the explicit review operation records approval. A rerun cannot update an old review token. |
| [controlled.run](../implementations/python/controlled.py#L170) | [inspect](../implementations/python/controlled.py#L86) resolves scope and ownership. The plan includes base and candidate hashes, edits and ownership changes. An accepted token binds this plan. | [validate](../implementations/python/controlled.py#L114) executes checks in disposable copies. Recheck workspace, scope and proposal before applying. On rejection obtain a fresh preview. [Batch.apply](../implementations/python/outputs.py#L44) rechecks destinations and attempts rollback of unchanged writes on errors. |

## Three changes to follow through the system

1. **A and B both return 7.** Switch the selector from A to B. The impact report should explain the replaced read. The validator can retain its result if the rest of its basis is unchanged. The saved active trace must now refer to B. Editing A alone should leave the trace alone. Changing B to 8 should invalidate the result. Losing B's property should block reuse. Putting the active trace into the result fingerprint would cause unnecessary runs at the switch.
2. **A reviewed contract changes.** A passing rerun restores execution evidence. The review token covers contract, validator fingerprints and applicable test inputs independently. The old decision is stale. Even a current local decision cannot ground a cycle of unreviewed premises. Keep readiness, review freshness and final stage separate.
3. **A candidate changes during validation.** The workspace may still match the preview. Comparing only destination bytes cannot detect an edit in the external proposal folder. Conversely, an unrelated workspace edit can leave the candidate unchanged. Check both again before writing. A successful apply should leave no writes on the next plan. Snapshot scope excludes symlinks, Git data, build and environment directories and Python caches. Copies run trusted code and provide no security isolation or crash-atomic transaction.

## Smallest useful next boundary

Start with the stored verdict. Reproduce the inconsistent exit code above in a regression test, then agree on compatibility for old receipts with missing fields. A proposed rule is to classify contradictory current evidence as unknown and require a rerun. Keep missing and fingerprint mismatch distinct. Check a fresh pass, a nonzero command exit, a Boolean masquerading as zero, a timeout and a missing field.

Use one pure function for the common verdict and exit-code rule. Pass a validated validator kind, a result alternative and an integer process status or no status. Return a tagged outcome with a reason. Keep JSON decoding, fingerprint comparison, semantic witness checks, comparison details and writes at their existing boundaries. An ordinary process can legitimately fail with code 7. Requiring every failure to have exit 1 and a counterexample would break ordinary command validators.

Then tackle read values and repair preconditions separately. A query ID, a validator name and a review token are all strings today. Give them distinct types where they cross boundaries. Preserve JSON distinctions such as true versus 1. Copy or freeze nested observations at the boundary, and test that later edits to the source do not rewrite the recorded decision. Keep queues and maps local. Keep disk scans and subprocesses in adapters. Avoid introducing a framework for these small decisions.

The [fault table](mutation-baseline.md) distinguishes uncovered behaviors from failures in the original implementation. The next comparison needs the same controls and reviewed checks, followed by the independent histories and type-checking evidence in [AC-28](../tests/abstract/engine-correctness.md).
