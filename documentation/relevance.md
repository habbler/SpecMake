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
