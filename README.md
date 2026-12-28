# SpecMake

[Specification coverage](https://habbler.github.io/SpecMake/coverage.html) · [Unlinked functions](https://habbler.github.io/SpecMake/coverage.html#status=unlinked) · [Unit tests](https://habbler.github.io/SpecMake/coverage.html#view=tests) · [Unlinked tests](https://habbler.github.io/SpecMake/coverage.html#view=tests&status=unlinked) · [Requirements](https://habbler.github.io/SpecMake/coverage.html#view=requirements)

**[Development status and roadmap](documentation/status.md)** · [Open work](https://github.com/habbler/SpecMake/issues?q=is%3Aissue+is%3Aopen) · [Closed issues](https://github.com/habbler/SpecMake/issues?q=is%3Aissue+is%3Aclosed)

[Use SpecMake in a new or existing project](USING.md) · [Greenfield](https://github.com/habbler/SpecMake_test_Greenfield) · [Brownfield](https://github.com/habbler/SpecMake_test_Brownfield)

A Make-like system for keeping requirements, formal specifications, implementations, tests and documentation consistent across software targets.

**0.5 · Contract review.** [Review a requirement](USING.md#contract-review) independently of a passing test run. [Set up validators and reusable workflows](USING.md#agent-assisted-development). SpecMake already indexes its own requirements and generates a catalog, inventory, development report and handbook. A person or agent can supply a repair candidate. Proof checking and automatic synthesis remain design goals.

[Planned improvements to Python engine correctness](architecture/engine-correctness.md) · [Decision audit](documentation/engine-audit.md) · [Type checking](CONTRIBUTING.md#check-python-types) · [Fault baseline](documentation/mutation-baseline.md) · [Property tests](documentation/property-testing.md) · [Issue #11](https://github.com/habbler/SpecMake/issues/11)

## Ask SpecMake a question

> $specmake-explore Which tests support FR-15, and what remains unverified?

The [read-only workflow](.agents/skills/specmake-explore/SKILL.md) uses local graph queries to cite paths, source locations and evidence. Try `specmake graph find vocabulary` and `specmake graph brief FR-15` directly. [Setup and examples](USING.md#ask-questions-about-a-project).

## Change context and focused tests

[Review possible scope omissions](documentation/relevance.md#review-possible-omissions) with `python3 implementations/python/specmake.py relevance-review --pending`.

See [SpecMake’s own component and process diagrams](documentation/system-views.md) and [framework change example](documentation/relevance.md#work-on-specmake-itself).

[Compile a change brief and view component and process diagrams](documentation/relevance.md). Preview linked tests with `specmake test FR-30 FR-31 --list`. Remove `--list` to run them without refreshing the full-suite receipt.

## Reflective ontology roadmap

[Assessment and incremental development path](development/reflective-ontology.md) · [Requirements FR-38–FR-44](specifications/functional/reflective-ontology.md) · [Formal model](specifications/formal/reflective-ontology.md) · [Acceptance scenarios](tests/abstract/reflective-ontology.md) · [Architecture](architecture/reflective-ontology.md). Proposed work, not implemented functionality.

## Semantic index · 0.14

[See how SpecMake checks itself](documentation/self-hosting.md). Inspect unlinked engine functions, compare three decisions with executable contracts and try a repair drill in a disposable copy.

[Formal specifications, arity and conformance claims](architecture/formal-specifications.md) · [Proposed simulation experiment](https://habbler.github.io/SpecMake/#ARCH-14) · [ANVIL evaluation proposal](architecture/anvil.md)

[Compare an implementation with an executable specification](documentation/comparison.md). Try `specmake compare balance` in the [ledger example](examples/differential/). Add a historical reference or further targets only when useful.

[Try controlled repair](documentation/controlled-repair.md) with the [posting example](examples/posting/). Preview a two-file patch, preserve shared work and confirm that the next plan has no writes.

[Try semantic revalidation](documentation/revalidation.md). Run `specmake revalidate` to see which checks can be retained and which approvals need attention. Use `specmake verify --affected` to run trusted checks.

[Design and roadmap](development/semantic-index.md) · [Read the worked histories](tests/abstract/worked-examples.md) · [Inspect the vocabulary](ontology/semantic-index.json)

[Use the graph CLI](documentation/semantic-graph.md) · [Explore the public trace](https://habbler.github.io/SpecMake/trace.html)

[Inspect Python calls and imports](documentation/semantic-graph.md#inspect-python-without-executing-it) with `specmake graph python` in projects that declare Python paths. The report shows proposed links, source spans and unresolved calls.

After a branch switch or merge, [check the incremental index](documentation/semantic-graph.md#recover-after-a-branch-switch-or-merge) with `specmake graph snapshot --audit --stats`. Compare receipts and open work with `specmake graph changes --since HEAD`.

Run `specmake graph why SUITE-01 FR-15 --at HEAD --text` to see the reviewed test link at a commit. Use `specmake graph changes --since HEAD` to compare working files with that commit. [Named reads](documentation/semantic-graph.md#track-the-inputs-of-a-decision) capture which inputs a conditional decision used.

Run `specmake graph impact FR-15 --audit` to see which artifacts consume the vocabulary requirement. The typed graph preserves legacy dependencies and supports external regions. Python facts, snapshot comparisons, public export and controlled repair previews are available for evaluation. Validator selection remains conservative.

## Try it

Run from the repository root with Python 3.10+ and SQLite support. Python 3.11+ needs no third-party packages. On 3.10 install tomli first.

```sh
python3 implementations/python/specmake.py check
python3 -m unittest discover -s tests/python -v
```

Edit a sentence under BR-01 in [the business specification](specifications/business/intent.md). Run the following commands on a development branch.

```sh
python3 implementations/python/specmake.py plan
python3 implementations/python/specmake.py build
git diff
```

Expect the [handbook](docs/index.html), the [inventory](documentation/inventory.json) and [development report](documentation/status.md) to change as the recorded test evidence goes stale. The [catalog](documentation/catalog.md) consumes titles and links, so it stays untouched. Edit the heading and the catalog changes too. The development report tracks functional requirements and evidence separately. Build refuses unexpected edits. Follow the [evidence refresh sequence](CONTRIBUTING.md#updating-the-development-report) to restore verification. Check returns 0 for current reports and configured evidence, 1 for drift, pending reviews or failed checks and 2 for input errors. Plan and check only update the disposable index.

## Read the design

| Question | Starting point |
|---|---|
| What should users be able to do? | [Functional contract](specifications/functional/system.md) |
| What does it mean for evidence to remain valid? | [Formal model and invariants](specifications/formal/model.md) |
| How does a change travel through the system? | [Pipeline and target sharing](architecture/patterns/pipeline.md) |
| What survives a fresh clone? | [Authority decisions](architecture/decisions/authority.md) |
| How do references survive edits? | [Text anchors](architecture/constraints/anchors.md) |
| How are tests kept independent? | [Evidence](rules/validators/evidence.md) and [refinement](rules/transformations/refinement.md) |
| What does a real change look like? | [Posting tolerance example](examples/posting/README.md) |
| What is implemented? | [Report contract](rules/generators/reports.md) and [development plan](CONTRIBUTING.md) |

## Design lineage

[Compare SpecMake with related projects](documentation/related-projects.md), including Drasil, SpecD and StrictDoc, and read the [Greenfield source review and experiment results](documentation/ledger-comparison.md).

[Build Systems à la Carte](https://simon.peytonjones.org/assets/pdfs/build-systems-original.pdf) and [Shake](https://shakebuild.com/) inform the scheduler. [Salsa](https://github.com/salsa-rs/salsa) and [PIE](https://www.pl.informatik.uni-mainz.de/files/2019/04/pie-design.pdf) motivate tracked reads and persistent execution. [Model synchronization](https://arxiv.org/abs/2005.14510) motivates preserving existing decisions. [W3C Web Annotation](https://www.w3.org/TR/annotation-model/#text-quote-selector) informs textual anchoring. Compare [SpecD](https://github.com/specd-sdd/SpecD) for specification impact analysis.

## Agent-assisted development

[Design typed interfaces, formalize rules and find counterexamples](USING.md#designing-and-checking-a-system). Install the shared procedures with `specmake agents init`, or refresh an existing installation with `specmake agents sync`.

[AGENTS.md](AGENTS.md) defines project conventions. The [nineteen repository skills](.agents/skills) cover specification, formalization, impact analysis, design, implementation, test generation, verification, target management, architecture review, traceability, issue workflows, ontology maintenance and reasoning. Each has a [versioned contract](rules/agent-workflows.md). For example, ask Codex to run `$impact-analysis` on a proposed FR-02 change before editing the resolver. The Python bootstrap remains usable without an agent.

## GitHub Pages

Open [docs/index.html](docs/index.html) locally after checkout for the offline handbook. The [Pages target](targets/github-pages.json) generates it from indexed sources, the posting example and [the page template](implementations/python/handbook.html). Run the same plan, build and check commands as for the other reports. Commit the generated page and receipt. To publish at [the project URL](https://habbler.github.io/SpecMake/), select **Deploy from a branch → main → /docs** in [Pages settings](https://github.com/habbler/SpecMake/settings/pages). The build command does not change hosting settings. [Use a project template](USING.md#project-documentation-on-github-pages) for another repository.

## Engineering obligations

[Use GitHub Issues with SpecMake](ISSUES.md) to group decision requests, trace their impact, check for duplicate threads and record accepted evidence. Ordinary builds stay offline. See [the three Brownfield decisions](https://github.com/habbler/SpecMake_test_Brownfield/issues) for a worked example.
