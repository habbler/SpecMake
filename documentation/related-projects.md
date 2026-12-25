# Projects similar to SpecMake

Which project comes closest depends on what you want to do. **Drasil** is the closest match for generating several implementations and documents from shared knowledge. **SpecD** is the closest match for tracing a change through a codebase with an agent. **StrictDoc** is the closest match for browsing the relationships between requirements and source code.

This comparison uses the linked project documentation. See the [source review and Greenfield results](ledger-comparison.md) for the trials completed and their limits. The experiment design below describes the wider comparison.

## What SpecMake does today

[SpecMake 0.4.1](https://github.com/habbler/SpecMake/tree/9b75c3436db921457f7852175fe40d905750823e) indexes repository files, follows declared dependencies, runs configured validators and generates reports and a searchable handbook. Git preserves accepted inputs, generated outputs and verification records. The SQLite index can be rebuilt from a checkout.

For example, editing a business rule can invalidate a previously passing test result even if the test file is unchanged. Running `specmake build` updates the reports. The validator must run again to provide fresh evidence. Even then, a passing test only establishes what its assertions check.

The [design](../architecture/patterns/pipeline.md) also calls for incremental repair across specifications, implementations, tests and documentation, with language and architecture targets that can share intermediate results. General repair, automatic code generation across languages and proof checking remain development goals. See the [development report](status.md) for current scope.

## Related projects

| Project | What it shares with SpecMake | What to examine |
|---|---|---|
| [Drasil](https://github.com/JacquesCarette/Drasil) | Generates software artifacts from shared domain knowledge, with a focus on scientific software. | How one model supports multiple languages and consistent documentation. |
| [SpecD](https://github.com/specd-sdd/SpecD) | Connects behavioral specifications, source files, symbols and dependencies for agent-assisted development. | How its [code graph](https://github.com/specd-sdd/SpecD/blob/main/docs/guide/code-graph.md) identifies affected symbols in an existing codebase. |
| [StrictDoc](https://strictdoc-project.github.io/features/) | Links text requirements to source code and generates navigable HTML, coverage views and traceability matrices. | How readers find missing links and compare revisions. |
| [Doorstop](https://github.com/doorstop-dev/doorstop) | Maintains version-controlled requirements and records parent fingerprints on links. | How [validation](https://github.com/doorstop-dev/doorstop/blob/develop/docs/cli/validation.md) flags a link for review when its parent changes. |
| [OpenFastTrace](https://github.com/itsallcode/openfasttrace) | Traces requirements to implementations and identifies missing or obsolete work. | How a project declares which downstream artifacts must exist. |
| [Traceboard](https://github.com/ghopgaurav/traceboard) | Links requirements, tests, code and defects. Distinguishes covered, stale, failing and uncovered requirements. | How it explains a passing result tied to an earlier requirement revision. |
| [Prompt Driven Development (PDD)](https://github.com/promptdriven/pdd) | Uses natural-language prompts as versioned inputs for code generation. | Which implementation choices must be recorded to survive regeneration. |
| [OpenSpec](https://github.com/Fission-AI/OpenSpec/blob/main/docs/concepts.md) | Describes incremental changes to existing specifications through deltas. | How proposed changes stay separate from accepted behavior until incorporated. |
| [GitHub Spec Kit](https://github.com/github/spec-kit) | Guides agents through specification, planning and implementation. | Where workflow steps can invoke deterministic checks and record their results. |

## Three design questions

### Where should shared knowledge live?

Drasil treats software artifacts as views of shared knowledge. Its [generated examples](https://jacquescarette.github.io/Drasil/) include implementations of the same model in Python, C++, C#, Java and Swift. Its Haskell framework is particularly relevant to the design of intermediate representations for different targets.

SpecMake starts with [repository files as the authority](../architecture/decisions/authority.md). That allows a team to adopt it around existing code and independently written tests. The trade-off is that conflicting statements can survive in separate files. The dependency graph must expose those conflicts for review. In a well-understood scientific domain where all outputs can be regenerated, a single Drasil-style model may be simpler.

### What changed, and what needs review?

Doorstop's suspect links and Traceboard's stale coverage answer different questions. Is the relationship between two requirements still valid? Does a recorded test result still apply to the current requirement? A reviewer may need to answer the first even after a fresh test run answers the second.

SpecMake also needs to distinguish which part of an input a consumer reads. A wording edit may change a handbook and invalidate evidence while leaving a catalog of titles and paths byte-for-byte identical. The [formal model](../specifications/formal/model.md) describes the intended validity rules.

### How much can be recovered from existing software?

SpecD's symbol graph and StrictDoc's coverage views offer two starting points for the [Brownfield project](https://github.com/habbler/SpecMake_test_Brownfield). A call graph can reveal which functions use a balance check. It cannot establish whether accepting an empty entry was intentional. That decision needs an approved rule or a recorded question for the owner.

## A comparison using the Greenfield ledger

Start with [Greenfield](https://github.com/habbler/SpecMake_test_Greenfield) and compare Drasil, SpecD and StrictDoc first. Pin each tool version and record the effort required to represent the original contract. Keep the same independently reviewed acceptance cases across tools. Run each trial from the original baseline.

| Trial | Change | What to observe |
|---|---|---|
| Wording | Clarify BR-01 without changing its title or meaning. | Which outputs change, which evidence becomes stale and whether the catalog stays unchanged. |
| Behavior | In an experimental branch, allow a difference of at most one cent. | For a debit of 100, credits of 99, 100 and 101 should pass. Credits of 98 and 102 should fail. Check whether the formal rule, tests, code and handbook agree. |
| Conflicting edit | Manually edit a generated output before changing its input. | Whether the tool preserves the edit, reports a conflict or overwrites it. |
| Additional target | Add a second implementation language. | Which specifications and test cases can be reused, and whether both implementations reach the same decisions. |

For each trial, record what the tool **detected**, **regenerated** and **verified** separately. Count manual edits and unrelated rewrites. Mark unsupported operations explicitly. Check the results against the independent cases so that a generator cannot validate a mistaken rule merely by repeating it in its own tests.

The decision is which components SpecMake should reuse. For a project that only needs browsable requirements and source traceability, adopting StrictDoc directly may already meet the goal.

[Back to the SpecMake README](../README.md)
