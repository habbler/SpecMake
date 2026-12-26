# How SpecMake checks itself

SpecMake 0.14 uses its existing Python engine to develop the same repository. The initial scope covers direct function links, three independently checked decisions and a controlled repair drill. The [decision](../architecture/decisions/self-hosting.md) keeps replacement by a second engine as a separate, deferred project.

## Inspect the implementation

[Browse the coverage table](https://habbler.github.io/SpecMake/coverage.html) or [show only unlinked functions](https://habbler.github.io/SpecMake/coverage.html#status=unlinked). Filter by module and search for function names or requirement IDs. Copy the URL to share a filtered view. Open docs/coverage.html locally for the same table. Source links follow main on GitHub, and requirement links open the generated handbook.

The [coverage target](../targets/coverage.json) uses the same audit as the CLI. Its publication list authorizes all function names and locations within the listed modules. Review new names before publishing. A function in an unlisted module stops the build until its module is reviewed. The report excludes function bodies and anchor text. Rebuild through the normal plan, build and check workflow.

Run from the framework root.

```sh
python3 tools/selfhost.py audit --summary
python3 tools/selfhost.py audit
python3 implementations/python/specmake.py graph explain project.closure --relation implements --target python --depth 1
python3 implementations/python/specmake.py graph impact FR-12 --relation implements --target python --depth 1
```

The audit joins function locations from the Python extractor with accepted declaration anchors in [semantic.json](../metadata/semantic.json). The full JSON includes paths, lines, requirement IDs and function names without a direct link. It includes nested functions and methods. A helper can be governed indirectly. An unlinked name is a review candidate, and a linked declaration alone establishes no behavioral guarantee.

When introducing a new decision, review the governing requirement, add a Function node with a stable ID and distinguishing declaration anchor, and link it with an authored implements edge. Inspect the graph and rerun the audit. Missing or ambiguous declared bindings fail the audit. Three required decision links are also checked for removal. New functions without a mapping remain visible without silently assigning intent.

## Inspect unit tests and requirements

[Unit tests](https://habbler.github.io/SpecMake/coverage.html#view=tests) lists each unittest method once. [Unlinked tests](https://habbler.github.io/SpecMake/coverage.html#view=tests&status=unlinked) includes checks of internal mechanics. Leave these unassigned when they express no requirement. A passing run alone gives a test no authority to define intended behaviour.

[Requirements](https://habbler.github.io/SpecMake/coverage.html#view=requirements) lists direct implementation and test counts. Select a count to see the corresponding declarations. Supported means at least one of each and passing evidence for the mapped checks, including any required validators. Review is a separate decision. Partial implementation can still pass every mapped example. See [development status](status.md) for the scope of each claim.

The framework opts into semantic test links in [development.json](../metadata/development.json). To map a check, add a stable Test ID with a declaration region in [semantic.json](../metadata/semantic.json). Use a distinctive declaration quotation and context starting at the def keyword. Add an accepted verifies edge for each reviewed requirement, with Python target and a basis for the decision. Reuse the same node for multiple requirements. For example, SUITE-01 binds test_semantic.Graph.test_profile to FR-15 through profile-regression.

```sh
specmake graph impact FR-15 --relation verifies --target python --depth 1
specmake coverage
```

The report parses tests/python/test*.py without running tests. It uses test-prefixed methods of direct unittest.TestCase or TestCase subclasses in top-level classes. The suite compares this inventory with actual discovery. Dynamically assembled suites and inherited methods would require another adapter. Ambiguous or missing accepted declarations block the build. New test modules require publication review in [coverage.json](../targets/coverage.json). Follow the [evidence refresh procedure](../CONTRIBUTING.md#updating-the-development-report) after changing tests or links.

## Challenge the implementation

```sh
python3 implementations/python/specmake.py compare core
python3 implementations/python/specmake.py revalidate
```

The [executable specification](../tools/core_contract.py) uses the standard library alone. The [adapter](../tools/core_adapter.py) invokes the selected checkout. The [policy](../metadata/core.json) includes a separately specified example for each operation. Each case runs in a fresh process.

| Function | Governing requirement | Independent check |
| --- | --- | --- |
| project.closure | FR-03 | Compute a least fixed point for a diamond, a cycle, empty roots and multiple roots |
| development.review_state | FR-12 | Distinguish missing, obsolete, malformed and current decisions |
| github_issues.reconcile | FR-10 | Check all eight combinations of four engineering states and two discussion states for a unique binding |

These 17 finite cases exercise [FM-10](../specifications/formal/self-hosting.md). They leave general correctness, competing tracker markers and many other behaviors to additional evidence. No live tracker access is needed.

## Exercise recovery

```sh
python3 tools/selfhost.py drill
```

Run only in a trusted checkout. The unchanged controller copies the project into a temporary directory, removes the token comparison in the copy and checks that old-review reports current instead of stale. A proposal touching the oracle must be rejected. The controller then previews the saved original function, applies the reviewed test fixture in the copy and checks that a second plan has no writes. The original source and receipt fingerprints must be unchanged. The drill tests detection and recovery using a known correction. It does not synthesize a fix or authorize changes to the checkout.

Only the review decision region in development.py is currently writable through the [implementation manifest](../metadata/implementations.json). For real repairs use an independently trusted controller and the [controlled repair procedure](controlled-repair.md). Review any expansion of that boundary first. Staging is not a security sandbox.

## Refresh project evidence

Use `python3 implementations/python/specmake.py verify --affected` to record the root validators, then follow [the evidence refresh procedure](../CONTRIBUTING.md). Property evidence is runtime-specific. A different interpreter or platform may require a new run and independent review. The suite includes the audit and repair drill. The root validators never recursively launch the suite. A successful drill cannot renew a contract approval.

The [development report](status.md) tracks FR-26 and AC-26. [OBL-15](../metadata/obligations/OBL-15.json) preserves the migration comparison and fallback conditions from the original issue 9.
