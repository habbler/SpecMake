# Compile a change brief

Run from the checkout root with Python 3.10+ and the normal SpecMake dependencies.

```sh
python3 implementations/python/specmake.py --project examples/relevance relevance change.json
python3 implementations/python/specmake.py --project examples/relevance relevance change.json --json
python3 -m unittest discover -s tests/python -p test_relevance.py -v
```

The first command produces Markdown for an agent or a Mermaid viewer. The second returns machine-readable entries, matching contexts, selectors, prerequisite edge IDs, accepted evidence, diagnostics and diagram source. The command uses the usual disposable index and semantic caches. It writes no decisions.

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
