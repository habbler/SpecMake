# SpecMake 0.14 · Trace an engineering decision

[Revalidate named observations](revalidation.md) to check a property against an executable predicate and independent acceptance cases.

Start with the [public example](https://habbler.github.io/SpecMake/trace.html). Follow FR-15 to the implementation and test declarations. The project keeps those two bindings in [metadata/semantic.json](../metadata/semantic.json). Neither Python file needs an annotation.

## Ask an agent

Use [the exploration workflow](../USING.md#ask-questions-about-a-project) for a cited answer. Start with `specmake graph find "keyword"` to identify a subject. Then `specmake graph brief ID` returns bounded paths in both directions, relevant evidence and related obligations. These local commands do not change the public export.

## Run the example

Install the checkout in a virtual environment with Python 3.10 or later. Run from the repository root.

```sh
python -m pip install .
specmake index
specmake graph schema
specmake graph show FR-15
specmake graph impact FR-15 --relation verifies --target python --audit
specmake graph explain SUITE-01 --depth 2
specmake graph pairs
specmake graph gaps
specmake graph assess
```

The impact query should find SUITE-01 through profile-regression. Paths contain edge IDs, starting with an empty path for the seed. Look up both endpoints with `graph show`. The two directions are outgoing and incoming respectively for explain and impact. These are structural traversals. Filter by relation to distinguish calls, implementation links and evidence. Conflicts are traversable both ways. A partial response can reflect provider diagnostics outside the selected path. An unknown ID is an error. A complete answer is scoped to the declarations and filters in this snapshot.

Standing defaults to accepted. Select proposed, deferred, rejected, superseded or all with `--standing`. Repeat `--relation` to include multiple types. An unscoped link matches any target. The original CLI commands `impact` and `explain` still follow the original dependencies. `graph pairs` exports just those consumer/prerequisite pairs for compatibility checks.

## Add a typed link

Use the workspace from specmake.toml. The optional file is `metadata/semantic.json` in SpecMake and `specmake-data/metadata/semantic.json` under the default project layout. The following example assumes a project with an existing FM-01, such as Greenfield.

```json
{
  "version": "1",
  "vocabulary": {
    "version": "1",
    "parents": {"money.Currency": "Constraint"}
  },
  "nodes": {
    "POLICY-01": {"kind": "money.Currency", "title": "Single currency"}
  },
  "edges": [
    {
      "id": "currency-limit",
      "source": "POLICY-01",
      "relation": "constrains",
      "target": "FM-01",
      "property": "whole@1",
      "context": {"target": "python"},
      "origin": "authored",
      "standing": "proposed",
      "basis": {"reason": "The caller selects one currency before validation"}
    }
  ]
}
```

Run `specmake graph explain POLICY-01 --standing proposed`. Check the endpoint, basis and target before changing standing in Git. A link can have the same endpoints as another link with a different property. Preserve each ID. Never reuse the reserved legacy: prefix. An accepted assertion with a missing endpoint fails `check`. The invalid candidate does not replace the previous semantic snapshot on a schema error. Dangling identities remain queryable as gaps.

The [profile](../ontology/semantic-index.json) defines the built-in kinds, field names, signatures and roles. Extensions use namespaced identifiers, one parent and existing relation roles. Add a `relations` object beside parents for domain-specific signatures. No extension can override a built-in definition. For external projects, unknown artifact prefixes default to Artifact. Set the precise kind in nodes as needed. The semantic graph is additive. Validation and contract approval still use the conservative declared scope. A custom property written in the sidecar does not prove a contract.

## Attach a region

```sh
specmake anchor implementations/python/vocabulary.py 0 30
specmake graph show REGISTRY-01
```

The first command prints a candidate using a half-open UTF-8 byte interval. Choose a distinguishing interval and put the returned object in the new node's regions list. Use role and ordinal to assemble multiple regions. Add a search array such as `["src/**/*.py"]` to look across moves. Enable only paths relevant to the binding. The file path is always included. Exact text must match with the supplied context. A context-free anchor requires an unchanged position and digest. A weak or repeated match stays ambiguous. For a split, retain a retired node with `"retired": true` and attach supersedes links from each successor. See [ADR-19](../architecture/decisions/semantic-release.md).

## Compare two revisions

Ask why an assertion holds at a particular commit, or compare the current worktree with a baseline.

```sh
specmake graph why SUITE-01 FR-15 --at HEAD --target python --text
specmake graph why FR-15 SUITE-01 --reverse --relation verifies
specmake graph gaps --at HEAD --target python
specmake graph changes --since HEAD --audit
specmake graph changes --since HEAD~1 --at HEAD --text
```

The first query returns the profile-regression link and the observed requirement. Change the target to java and the search explains why the link was excluded. For a known destination, no witness with a complete search means no path in scope. A depth limit that leaves unexplored nodes makes the search partial and the missing witness unknown. The gap report follows accepted implements links through formalizes and refines. Its list of unresolved questions includes the recorded cases. An implementation without a contract is a review candidate. A project may intentionally have requirements that need no implementation.

Git must have the requested objects locally. SpecMake reads regular blobs into a temporary directory, using the installed engine and the selected revision's declarations. Historical trees containing symlinks, submodules or tracked cache paths are unsupported. No checkout or historical validator runs. Untracked inputs are visible only in the working tree. Changing the tool version can change the interpretation of both sides.

The JSON plan groups reasons by affected consumer in `recheck`. Each reason identifies the edge, target and before/after observations. `decisions` records edge edits, including changes in standing. Keep an edge ID and change its standing and basis in Git to record a disposition. `orphaned_links` flags lost accepted bindings and unresolved links. `removed_assertions` flags missing assertion identities, including possible moves. The target filter scopes rechecks. Node changes and removed assertions describe the full inventory.

For projects outside Git, save the baseline explicitly.


```sh
specmake graph snapshot --cold > before.json
# Edit a source or switch to another revision with the same project layout.
specmake graph changes before.json
specmake graph snapshot --audit > after.json
```

Store temporary snapshots outside any input glob and exclude them from publication. They can contain source details, pending decisions and provider observations. Snapshot paths accepted by the CLI are project-relative. Keep the environment and tool version fixed. Use a distinct snapshot for each revision.

The comparison uses both generations of links. Selectors include whole@1, content@1, title@1, location@1 and signature@1 where available. A node can declare additional versioned values under properties. Missing projections remain unknown. An unchanged observation is local to one edge. Check the full recheck list and wider_check_required before interpreting a result. The command never skips a mandatory check.

## Track the inputs of a decision

Run `specmake graph reads profileBinding` here to inspect a conditional locator. In a Greenfield copy, add these fields to the version 1 semantic JSON object.

```json
{
  "version": "1",
  "environment": {"useFormal": true},
  "reads": {
    "ruleTitle": {
      "consumer": "TEST-01", "version": "1", "target": "python",
      "select": {
        "if": {"environment": "useFormal"}, "equals": true,
        "then": {"node": "FM-01", "property": "title@1"},
        "else": {"node": "FR-01", "property": "title@1"}
      }
    },
    "inventory": {
      "consumer": "TEST-01", "version": "1", "target": "python",
      "select": {"members": {"kind": "Requirement", "path": "specifications/*.md"}}
    }
  }
}
```

Save a snapshot, switch useFormal to false, then inspect `graph reads ruleTitle` and `graph changes before.json`. The active set now reads FR-01. Even with equal titles the selector records the replacement so the next edit follows FR-01. The inventory reads sorted IDs including subtypes. An empty set gaining a member changes its answer. Path globs use case-sensitive fnmatch on project paths.

Use `{"exists":"FM-02"}` to observe absence or `{"query":"ruleTitle"}` to consume another result. Definitions must be acyclic, including inactive branches. A referenced query must match the consumer target or use `*`. Environment values are declared JSON inputs. Never place secrets in this file. Missing values and incomplete discovery can produce unknown answers and require wider checks.

Changing a definition or its version triggers direct review even if the answer is unchanged. The evaluator recomputes named reads on every snapshot. Its cutoff applies to advisory plans only. A complete inventory requires the relevant sources to be indexed. An unchanged function signature alone cannot establish unchanged behavior.


## Inspect Python without executing it

Enable the provider in the project's `metadata/semantic.json` inside the configured workspace. For Greenfield, merge the following fields into `specmake-data/metadata/semantic.json` and preserve existing declarations.

```json
{"version":"1","python":["src/*.py","tests/*.py"]}
```

```sh
specmake graph python
specmake graph python tests/test_ledger.py
specmake graph impact src.ledger.can_import --relation calls --standing proposed --audit
specmake graph impact src.ledger --relation imports --standing proposed
specmake graph show tests.test_ledger.LedgerTests.test_split
```

Greenfield has five call sites in three test methods. The impact query returns one shortest path per caller. The file report lists every proposed edge ID. Inspect the snapshot for all sites, including repeated calls in one method. A file can have known calls and partial coverage at the same time. Brownfield also has three direct callers when `audit/*.py` is included. The audit module calls the probe, which in turn calls the ledger.

### Which function does a name refer to?

```python
from .strict import balance as check
check(100, 99)                        # strict.balance
from .tolerant import balance as check
check(100, 99)                        # tolerant.balance

def evaluate(check):
    return check(100, 99)             # supplied by the caller
```

Each direct import takes effect at its own position. The parameter hides both imports. A later direct import inside evaluate could establish another local binding. Conditional imports, late-bound closures and receiver dispatch may have several targets. Inspect `files[path].unresolved` for the reason, spelling, call range and possible alternatives. Same-name methods are search leads. The provider does not know which instance receives a call.

### What the report guarantees

The extractor reads UTF-8 bytes with the installed Python grammar. It never imports the project. Module names follow project-relative paths. Only indexed modules and functions can receive proposed import and call edges. Other imports remain visible as syntax. Function, class, native assertion and call locations use half-open byte ranges, with one-based display lines and columns. A call's binding pair gives the declaration line and zero-based UTF-8 byte column. The provider recognizes `self.assertX(...)` by spelling, so it labels those nodes as candidates.

A missing file pattern, syntax error or unresolved call makes the scan partial. The parser caches file facts and reconnects unchanged callers. A repaired parse must agree with a cold scan. A complete scan describes the supported syntax in the declared files. Runtime patching, arbitrary assignments, import hooks, external libraries and whole-program dispatch remain outside this boundary.

To review a suggestion, copy the edge with its full basis into the sidecar and change standing to accepted, rejected or deferred. A change to the source, binding or provider version can invalidate an accepted basis. The original decision remains visible with a stale extraction gap. Inspect the new candidate before updating the decision. See [ADR-24](../architecture/decisions/semantic-release.md) and the [regression fixtures](../tests/python/test_python_provider.py).

## Publish a limited view

The [example manifest](../metadata/public-trace.json) names the public nodes, labels and edges. The [target](../targets/explorer.json) produces docs/trace.html through the guarded build. Preview with `specmake graph explore metadata/public-trace.json`. The standalone page includes approved identifiers and labels, relation names, endpoint and status information. Review all of these fields before publishing. The full handbook is a separate export of indexed sources and has no such filter. A private project must check both destinations.

## Trial a single replacement

For projects with an implementation manifest, use [controlled repair](controlled-repair.md). The single-file command below is for unmanaged projects.

Use only a trusted checkout, trusted candidate and trusted validator commands. This executes the replacement in a temporary project copy. It does not sandbox processes, restrict network access or hide environment variables. Do not run it on untrusted submissions.

```sh
specmake trial SRC-01 ../candidate.py
```

The source must be an unshared, mapped SRC file covered by a validator that also covers a TEST ID. All configured validators run. The trial omits Git metadata, symlinks, .venv, .build and cached bytecode. Inspect the diff and independently verify the expected behavior. Only then repeat the command with `--accept DIGEST` using the printed digest. This reruns the trial and rechecks the input boundary. Only the selected source is replaced. Run normal verification, review and build separately. A trial never promotes evidence from its temporary copy. There is no automatic patch generator or general test-independence checker.

## Recover after a branch switch or merge

Run these commands from the project root. For a merge commit, replace HEAD in the comparison with HEAD^1 to compare the worktree against the first parent.

```sh
specmake index
specmake graph snapshot --audit --stats
specmake graph changes --since HEAD --text
specmake check
```

The snapshot goes to stdout. Counts go to stderr. Each declared node and each Python source file counts as one input to the projection. Exact external regions are always recomputed so that a newly matching file can make an old binding ambiguous. Every invocation scans declarations, reconnects call sites and evaluates named reads. A cache entry is reusable only for matching inputs, stored bytes, vocabulary and provider version. The checksum detects accidental damage. It assumes a trusted local workspace.

The change plan separates node fields (`changed`), classifications (`categories`), receipt transitions (`evidence_changes`) and outstanding work (`pending_evidence`). Pending work can remain even when a diff is empty. A change to a function's syntax tree can affect behavior even if the signature is identical. The plan reports that possibility separately from changes to explicit `behavior@1` observations.

| What you see | Meaning and recovery |
|---|---|
| Unmerged Git paths | Resolve each conflict and stage the resolution. Inspect a committed tree with `--at HEAD` while the worktree is unmerged. |
| Duplicate ID or JSON key | Inspect both definitions. Preserve one definition per identity or split distinct concepts into distinct IDs and update their links. |
| Partial generation | Inspect gaps, diagnostics and unknown reads. The returned graph describes the candidate. SQLite retains the last complete projection separately from reusable local inputs. |
| Stale validator | Inspect the changed inputs. For a trusted project, `specmake verify --affected` runs the outstanding checks. An unchanged pass runs no validator. |
| Stale decision | Review the changed evidence and the decision independently. A passing validator cannot renew a review. |

A moved clause keeps its ID. Changing its byte offset alone leaves the ordinary validation receipt current. Moving it to another path changes that receipt. The index rejects unresolved Git entries and complete conflict-marker blocks in indexed source files, including literal examples of those markers. A Git checkout needs Git available for that check. Ordinary directories with no Git metadata support offline indexing.

Use `specmake graph snapshot --cold` to bypass reuse. The [recovery tests](../tests/python/test_incremental.py) compare against copies with no database or Git history, and repeat the resolved merge in a depth-one clone. See [ADR-23](../architecture/decisions/semantic-release.md).

## Measurement and remaining work

[Run the benchmark](../tools/bench_graph.py) with `python3 tools/bench_graph.py` on Linux. Each cell ran in a separate process on Linux x86-64, Python 3.12.16, AMD EPYC 9V74, with a temporary SQLite database. After one setup projection, each cell measured 30 runs. The fixture links the D nodes of repeated EX-04 groups. Cold bypasses reuse each time with the OS cache left warm. Edit changes the last group's A.body before timing.

Pairs show median / p95. Read volume uses Linux process rchar, including JSON, SQLite and measurement overhead. Peak RSS is the process high-water mark sampled after each run. The projection excludes the Markdown scan, Python extraction and validator execution. All runs executed zero validators. A separate affected-only test checks that a current receipt suppresses execution.

| Nodes | Mode | Time (ms) | Bytes read | Recomputed nodes | Peak RSS (MiB) |
|---:|---|---:|---:|---:|---:|
| 100 | cold | 5.8 / 7.8 | 129,684.0 / 129,685.0 | 100 / 100 | 16.2 / 16.2 |
| 100 | warm | 5.0 / 7.7 | 113,298.0 / 113,299.0 | 0 / 0 | 16.6 / 16.6 |
| 100 | edit | 5.4 / 9.3 | 121,492.0 / 121,493.0 | 1 / 1 | 16.6 / 16.6 |
| 1,000 | cold | 53.2 / 168.5 | 935,913.5 / 935,914.0 | 1,000 / 1,000 | 21.3 / 21.3 |
| 1,000 | warm | 46.5 / 71.0 | 853,991.0 / 853,992.0 | 0 / 0 | 22.1 / 22.1 |
| 1,000 | edit | 47.0 / 83.5 | 870,377.0 / 870,378.0 | 1 / 1 | 22.4 / 22.4 |
| 10,000 | cold | 763.2 / 921.6 | 13,827,415.0 / 13,827,416.0 | 10,000 / 10,000 | 68.3 / 68.3 |
| 10,000 | warm | 579.8 / 806.8 | 8,379,733.0 / 8,379,734.0 | 0 / 0 | 77.7 / 93.2 |
| 10,000 | edit | 663.4 / 978.2 | 8,396,118.0 / 8,396,119.0 | 1 / 1 | 77.5 / 93.2 |

A single edit recomputed one declaration at every size. At 10,000 nodes median time fell from 763 ms cold to 663 ms for one edit, but the edit p95 exceeded the cold p95. The scan, relinking and serialization still cover the whole graph. These results establish reuse on this fixture and give no latency guarantee.

See the [roadmap](status.md) for the open gates. Whole-program Python analysis, inference of undeclared reads, a general explorer and automated repair generation remain in development.
