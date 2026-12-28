# Compile a change brief

Run from the checkout root with Python 3.10+ and the normal SpecMake dependencies.

```sh
python3 implementations/python/specmake.py --project examples/relevance relevance change.json
python3 implementations/python/specmake.py --project examples/relevance relevance change.json --json
python3 -m unittest discover -s tests/python -p test_relevance.py -v
```

The first command produces Markdown for an agent or a Mermaid viewer. The second returns machine-readable entries, matching contexts, selectors, prerequisite edge IDs, accepted evidence, diagnostics and diagram source. The command uses the usual disposable index and semantic caches. It writes no decisions.

## Work on SpecMake itself

Start with the [framework model](../metadata/relevance.json), [classifications](../metadata/semantic.json) and [component and process diagrams](system-views.md). For a context compiler change, run from the repository root.

```sh
python3 implementations/python/specmake.py relevance metadata/context-compilation.json
python3 implementations/python/specmake.py test --change metadata/context-compilation.json --list
```

Record the revision and any local edits separately from the command output. Give the agent the selectors, throughout and partial matches, prerequisites, source and test locations, and remaining gaps. The example covers FR-30, FM-14 and AC-31. For a change that also affects focused execution, use this project-relative change file instead.

```json
{"scope":[{"requirement":"FR-30"},{"requirement":"FR-31"}]}
```

Recompile before design or implementation and whenever the change, graph or model changes. FR-31, FM-15 and AC-32 now apply to part of the change. The static preview adds focused execution checks. Missing verification links can still require full discovery. To run just the directly linked Python tests for these two requirements in a trusted checkout, use `python3 implementations/python/specmake.py test FR-30 FR-31`. That narrower run omits prerequisite coverage.

For a new clause, add its selectors in the same change. Update containment, feasible combinations, typed flows and guarded transitions where applicable. Review both views, keep IDs on moves and retire dangling references. To regenerate the published file safely, inspect existing edits first and use a temporary file.

```sh
tmp=$(mktemp) && python3 implementations/python/specmake.py relevance --views > "$tmp" &&
  cp "$tmp" documentation/system-views.md && rm "$tmp"
```

Read-only inquiries use an existing change file and report unknowns without repairs. Only disposable indexes may change. Without a usable model or matching revision, disclose the gap and inspect the wider dependency graph, sources and tests. Never infer that an omitted item is independent.

## Review possible omissions

Run these commands from the SpecMake checkout. The first is a work list. The second includes intentional boundaries and their reasons. Both inspect the working tree without changing decisions or classifications.

```sh
python3 implementations/python/specmake.py relevance-review --pending
python3 implementations/python/specmake.py relevance-review --json
```

[File ownership and observations](../metadata/relevance-evidence.json) are separate from [applicability](../metadata/relevance.json). For example, FR-27 mentions dependency propagation, evidence validity and repair planning. Removing its Repair coverage produces `FR-27:text:Repair`. FR-11 covers report publication as well as status assessment. The regression tests remove coverage in memory and require the missing relationships to be reported.

| Signal | Evidence and limits |
|---|---|
| implements, verifies | An accepted declaration points to a file owned by a component outside the subject scope. Test ownership describes a test area. It cannot establish runtime coverage. |
| dependency | A direct accepted dependency between requirements has disjoint sets of feasible triples. Prerequisites often legitimately have their own scope. |
| process | An explicit process selector or a phrase such as `process Execute` excludes a participating component at that step. |
| interface | A named payload or qualified protocol, for example `via HTTPS`, names a flow with an excluded endpoint. A bare programming language can be ambiguous. |
| text | A bounded, case-sensitive component label or case-insensitive alias from the terms map occurs in a requirement. |
| history | At least two distinct recorded commits changed a requirement and files owned by an outside component. Coincidence alone does not establish a dependency. |

### Resolve a finding

1. Inspect the subject and witnesses. Review source ownership independently. For a real omission fix the feasible combinations or selectors and recompile the brief. If repair must wait, record `confirmed` and keep the finding blocking.
2. For a deliberate exclusion store `intentional` in [the decisions file](../metadata/relevance-decisions.json) under the exact finding ID. Copy its current fingerprint and supply a specific nonblank reason. For example, the CLI dispatches test commands but workspace discovery does not own execution. Never update fingerprints just to clear the gate.
3. Re-run the preview. Changed evidence makes an existing decision obsolete. Review it again or remove the record when the witness disappears. A disappearing witness with a retained decision also blocks. The digest covers the subject, scope and supporting observations. Resolved Python functions use their static syntax. Other locations fall back to file contents.
4. Regenerate affected views and stage the reviewed model, evidence and decisions. The hook evaluates the index independently of the working copy. Review the same candidate against the trusted base in CI.

### Enable review in another project

Add `review = true` to the existing `[relevance]` section. Create workspace `metadata/relevance-evidence.json` with three objects, `owners` (project-relative file to component), `terms` (component to alias list) and `history` (commit to requirement IDs and paths). Include every implementation and test file used by accepted links. The framework additionally requires all engine modules and Python test modules to have owners. Decisions are optional until a finding needs a disposition. Incremental mode permits only identical, previously unreviewed findings from the base. Missing evidence, confirmed omissions and obsolete decisions cannot be grandfathered.

Preview co-changes for explicit commits with available first parents and indexable snapshots. For example, the two non-merge commits below introduced the two original Git controls. The command emits a JSON object for review and does not update the evidence file.

```sh
python3 implementations/python/specmake.py relevance-review --history 0c7445a7 718cb760
```

Merge reviewed observations into the history object using full commit IDs. Old revisions or paths that no longer resolve need manual review. Only the recorded sample enters the verdict. The initial framework sample contains 17 non-merge commits with requirement and owned file changes. It revealed the connection between FR-12 and Workspace configuration. A separate Workflows signal came from a shared adoption suite and a multi-feature commit. The hook never mines a local clone's history. A clean preview is relative to declared evidence and cannot establish semantic completeness.

## Enable staged coverage checks in another project

The framework requires complete coverage of all indexed sections and workflows, including planned work. Projects using the coverage check must classify BR, FR, NFR, FM, INV and AC sections subject to the selected mode. Other projects opt in via specmake.toml. The views path is workspace-relative and optional for consumers.

```toml
[relevance]
mode = "incremental"
views = "documentation/system-views.md"
```

Use `complete` to disallow missing classifications. In incremental mode, only IDs already unclassified at the comparison revision may remain unclassified. Moving a clause keeps its ID. Repairing a gap cannot offset a new one. With no baseline, all IDs need classifications. Both modes reject invalid declarations, unknown or empty selectors, broken hierarchies and stale configured views. For an explicit universal selector include a nonempty `relevancy_reason` alongside `relevancy` in the node's properties. A structurally valid but misleading classification still needs review.

Install the [project hook](../USING.md#git-hooks). Use `specmake hooks run` locally and `specmake hooks run --base "$BASE"` in CI with the checked-out candidate in the index and a trusted comparison commit available locally. Generate the configured file with `specmake relevance --views` and stage the reviewed result. The ordinary report check alone does not compare classification gaps against Git.

## Describe the system once

See [the example model](../examples/relevance/metadata/relevance.json). Put metadata/relevance.json in the configured workspace. Each axis maps a label to its parent or null. Use indexed IDs for the requirement axis. A context names one feasible combination of requirement, process and component. List only combinations that exist. A parent includes every context assigned to a descendant. A context assigned directly to a parent does not implicitly belong to any child.

Flows have source, destination, protocol and message type in that order. Give replies their own direction. Process steps have predecessor, successor and condition. The diagrams show the entire model, highlighting the selected components and steps. Flow cycles are allowed. Containment cycles are errors. Protocols and types are labels, without schema or implementation validation.

## Attach scope to clauses

In [metadata/semantic.json](../examples/relevance/metadata/semantic.json), an indexed clause keeps its ID and source. Add the relevancy property to its node. For example, FM-01 applies within Accounting during Cancel.

```json
{"properties":{"relevancy":[{"component":"Accounting","process":"Cancel"}]}}
```

Use the same selector language in the project-relative change file.

```json
{"scope":[{"process":"Validate"},{"component":"Accounting","process":"Cancel"}]}
```

Each object intersects its axis memberships. The list unions those results. An omitted axis is unrestricted. An explicit [{}] means all declared contexts. Missing relevancy means unclassified. Empty lists, impossible combinations and unknown labels fail the command.

## Interpret the result

Scopes form the powerset lattice over declared context IDs, ordered by inclusion. Meet is intersection, join is union, bottom is empty and top is the entire model. Selectors can express unions of observable combinations. Identical rows cannot be distinguished by axis selectors.

For a nonempty change C and scope S, C contained in S means throughout. Nonempty overlap without containment means partial. Both include the clause text. Disjoint rules are omitted unless needed as prerequisites. Accepted depends_on edges bring in transitive prerequisites. Accepted implements, verifies and formalizes edges provide related pointers. A link alone never establishes applicability or a passing test.

The example change selects post and record. Expanding it to Cancel also brings in duplicate checking. A change to a shared protocol may affect both ends, so explicitly scope both endpoints when appropriate. Communication alone cannot determine impact. The brief covers only declared combinations. Review unclassified IDs, unresolved locations and graph gaps before treating the selection as sufficient. Use graph brief for deeper evidence. No automated inference from prose, target filtering or context-size limit is applied.

## Run focused tests

Preview the selection before executing trusted Python code. From the repository root run

```sh
specmake --project examples/relevance test --change change.json --list
specmake --project examples/relevance test --change change.json
specmake --project examples/relevance test FM-01
specmake test FR-30 FR-31
```

The example runs three of five tests. One checks both the document ID and the original reference. One checks the negative amount. The third checks retention because its scope is unknown. Issuing and duplicate detection are outside this change. Broaden the change to Cancel to include duplicate detection. Each test is selected once, even when several subjects point to it.

Explicit IDs select direct verification links only. Change scopes include prerequisites, partial matches and unclassified rules of the supported requirement and specification kinds. The static inventory recognizes unittest.TestCase methods in tests/python/test*.py using accepted Python or wildcard verifies links anchored at the declaration. Direct links to formal clauses are supported. Other runners, dynamically created tests and indirect coverage cannot be inferred. No test module is imported for --list.

Review the reported unlinked tests. In change mode they trigger full discovery. Missing test coverage for a required subject, a graph gap, or no matches also triggers full discovery. Broken test anchors stop selection. A focused run is diagnostic and leaves certification to the full test recorder. Run only trusted projects. Test code has the same access as any local test process.

## Billing example views

The highlights show the two accounting components and cancellation steps selected by [change.json](../examples/relevance/change.json). The surrounding system stays visible so that callers and alternative paths can be reviewed.

### Component diagram

```mermaid
flowchart LR
  subgraph n1["Billing"]
    subgraph n0["Accounting"]
      n3["Journal"]
      n4["Ledger"]
    end
    n2["Gateway"]
  end
  n2 -->|HTTPS POST / ReversalRequest| n4
  n4 -->|HTTPS response / PostingReceipt| n2
  n4 -->|Event bus / ReversalPosted| n3
  style n3 fill:#ccfbf1,stroke:#0f766e,color:#134e4a
  style n4 fill:#ccfbf1,stroke:#0f766e,color:#134e4a
```

### Process diagram

```mermaid
flowchart TD
  subgraph n1["Invoice"]
    subgraph n0["Cancel"]
      n3["Record / Journal"]
      n4["Reject / Gateway"]
      n5["Reverse / Ledger"]
      n6["Validate / Gateway"]
    end
    n2["Issue / Gateway"]
  end
  n6 -->|Valid| n5
  n6 -->|Duplicate| n4
  n5 -->|Posted| n3
  style n3 fill:#ccfbf1,stroke:#0f766e,color:#134e4a
  style n5 fill:#ccfbf1,stroke:#0f766e,color:#134e4a
```

## Inspect the model in the graph

The optional model view uses the same revision and billing metadata as the change brief.

```sh
specmake --project examples/relevance graph find ReversalRequest --model
specmake --project examples/relevance graph show model:component:Ledger --model
specmake --project examples/relevance graph why model:component:Ledger FM-01 --model
```

Copy the interface ID from the search result into `graph show ID --model`. Its outgoing edges identify source, target, protocol and payload in `basis.role`. Protocol and payload are unverified labels. A transition records its guard and ordered endpoints. Identities use the directed, labelled tuple, so reordering the array moves the source pointer and preserves the ID.

A component or step leads to participating contexts, including those of descendants. A context leads to its requirement and matching classifications. Inspect the edge roles to distinguish applicability from subsequent prerequisites. The overlay contributes no links to the ordinary dependency graph or test selector.

## Declare finite domain dimensions

A project with domain selectors alone can use this shape in `metadata/relevance.json`.

```json
{
  "dimensions": {
    "Country": {"DE": null, "FR": null},
    "AccountingPrinciple": {"HGB": null, "IFRS": null}
  },
  "contexts": {
    "local": {"Country": "DE", "AccountingPrinciple": "HGB"},
    "group": {"Country": "DE", "AccountingPrinciple": "IFRS"}
  }
}
```

Use the same dimension names in change scopes and clause classifications. Selecting DE includes both contexts. A clause restricted to HGB applies partially to that change and is disjoint from an IFRS-only change. An unclassified clause stays unknown. Selecting FR with HGB is invalid because no such context exists.

For this shape, `relevance --views` lists the declared tuples. Component evidence review and architecture diagrams require the three-axis model with flows and steps.

## Preview a typed plan

Run `specmake capabilities` to discover the Python bindings and the project's indexed workflow contracts. For a conditional plan, save the following as `request.json` in the project and run `specmake capabilities request.json`.

```json
{
  "goal": "TestNames",
  "inputs": {
    "root": "ProjectRoot",
    "graph": "Graph",
    "texts": "ClauseTexts",
    "path": "ChangeFile"
  },
  "effects": ["read"]
}
```

This describes available types, without opening a change file or running tests. The planner connects the change brief to selection and then to test names. Supplying `"brief": "ChangeBrief"` instead of `texts` and `path` starts with selection. Named inputs must match exactly. A missing input or incompatible type leaves a gap.

A goal of `DiagnosticStatus` additionally requires execute and possible write effects, because project tests can perform writes. The effects list only limits the search. Even a plan with no gaps grants no authority. A false premise rejects a composition. Missing or caller-asserted premises remain pending independent verification. Existing workflows with prose contracts appear in discovery only.
