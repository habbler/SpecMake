# SpecMake 0.6 · Trace an engineering decision

Start with the [public example](https://habbler.github.io/SpecMake/trace.html). Follow FR-15 to the implementation and test declarations. The project keeps those two bindings in [metadata/semantic.json](../metadata/semantic.json). Neither Python file needs an annotation.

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

Standing defaults to accepted. Select proposed, rejected, superseded or all with `--standing`. Repeat `--relation` to include multiple types. An unscoped link matches any target. The original CLI commands `impact` and `explain` still follow the original dependencies. `graph pairs` exports just those consumer/prerequisite pairs for compatibility checks.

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

```sh
specmake graph snapshot --cold > before.json
# Edit a source or switch to another revision with the same project layout.
specmake graph changes before.json
specmake graph snapshot --audit > after.json
```

Store temporary snapshots outside any input glob and exclude them from publication. They can contain source details, pending decisions and provider observations. Snapshot paths accepted by the CLI are project-relative. Keep the environment and tool version fixed. Use a distinct snapshot for each revision.

The comparison uses both generations of links. Selectors include whole@1, content@1, title@1, location@1 and signature@1 where available. A node can declare additional versioned values under properties. Missing projections remain unknown. An unchanged observation is local to one edge. Check the full recheck list and wider_check_required before interpreting a result. The command never skips a mandatory check.

## Inspect Python without executing it

In the Greenfield project, add `"python": ["src/*.py","tests/*.py"]` at the top level of the version 1 sidecar. From the project root run:

```sh
specmake graph impact src.ledger.can_import --relation calls --standing proposed --audit
```

Expect three test methods. The parser caches content-keyed AST facts in the workspace's disposable .build/semantic.sqlite. It reconnects all callers after a change. Static suggestions may be wrong in the presence of shadowing, dynamic dispatch or import tricks. Diagnostics mark unsupported calls and parse errors. To reject a suggestion, copy the edge with its full basis into the sidecar and change standing to rejected. Changed observations require fresh consideration. The Python provider is optional.

## Publish a limited view

The [example manifest](../metadata/public-trace.json) names the public nodes, labels and edges. The [target](../targets/explorer.json) produces docs/trace.html through the guarded build. Preview with `specmake graph explore metadata/public-trace.json`. The standalone page includes approved identifiers and labels, relation names, endpoint and status information. Review all of these fields before publishing. The full handbook is a separate export of indexed sources and has no such filter. A private project must check both destinations.

## Trial a single replacement

Use only a trusted checkout, trusted candidate and trusted validator commands. This executes the replacement in a temporary project copy. It does not sandbox processes, restrict network access or hide environment variables. Do not run it on untrusted submissions.

```sh
specmake trial SRC-01 ../candidate.py
```

The source must be an unshared, mapped SRC file covered by a validator that also covers a TEST ID. All configured validators run. The trial omits Git metadata, symlinks, .venv, .build and cached bytecode. Inspect the diff and independently verify the expected behavior. Only then repeat the command with `--accept DIGEST` using the printed digest. This reruns the trial and rechecks the input boundary. Only the selected source is replaced. Run normal verification, review and build separately. A trial never promotes evidence from its temporary copy. There is no automatic patch generator or general test-independence checker.

## Measurement and remaining work

On Linux with Python 3.12, [the projection benchmark](../tools/bench_graph.py) took the following times in milliseconds across 30 measured runs per cell. Each pair is median / p95. This measures SQLite projection from in-memory rows, excluding the legacy Markdown scan and optional AST parsing. Cold resets the tables. Edit changes one producer in the final group. Peak process RSS across the run was about 68 MiB.

| Nodes | Cold | Warm | One edit |
|---|---|---|---|
| 100 | 4.0 / 6.5 | 4.4 / 6.6 | 3.6 / 6.5 |
| 1,000 | 25.1 / 39.5 | 20.8 / 48.3 | 24.0 / 36.2 |
| 10,000 | 298.7 / 361.8 | 284.0 / 323.7 | 285.2 / 365.8 |

Warm indexing still scans the complete declarations and compares serialized rows. It avoids rewriting unchanged rows and reuses unchanged Python parses. The audit compares the stored projection with a fresh extraction using the same builder, so shared logic errors require independent fixtures. A speedup is not guaranteed.

See the [roadmap](status.md) for the open gates. Automatic capture of dynamic reads, full branch and merge recovery, historical query support, semantic cutoff, a general explorer and multi-file repair remain in development.
