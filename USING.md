# Using SpecMake 0.3

Install from a checkout in a virtual environment with Python 3.11 or newer. Python 3.10 needs tomli, declared in the package metadata. From the framework root run `python -m pip install .`. For an uninstalled checkout, substitute `python /path/to/SpecMake/implementations/python/specmake.py` for `specmake`. Commands default to the current directory. Use `specmake --project PATH check` to select another root.

## Start from a rule

In an empty directory run `specmake init`. Create specmake-data/specifications/posting.md with these contents.

```markdown
## BR-01 Balance
Debit and credit totals must match exactly.
```

Run `specmake plan`, inspect the destinations, then run `specmake build` and `specmake check`. Commit the configuration and specmake-data directory. Its SQLite cache is ignored. A clean checkout can rebuild the cache. To add implementation links, follow the next section.

## Adopt part of an existing project

Run `specmake init --existing`, then `specmake discover`. This suggests paths only. Keep the existing layout. Under [files] in specmake.toml add a mapping for each chosen file, for example `SRC-01 = "src/ledger.py"`. Paths and section globs are relative to the project root. Add existing requirements directories to sources.sections. The heading form above gives a stable ID. A whole-file ID survives a rename if the mapping is updated.

When the implementation is known to satisfy the requirement or is intended to implement it, record the dependency in specmake-data/metadata/dependencies/trace.json as `{"SRC-01":["BR-01"]}`. A trace edge alone makes no correctness claim. For an unknown legacy rule, start with an OBS heading and evidence instead of declaring the behaviour correct.

| Command | Result |
|---|---|
| specmake index | Rebuild disposable SQLite tables |
| specmake discover | List unmapped candidate files by extension, including possible untracked files |
| specmake impact BR-01 | Show one shortest declared path to each reachable consumer |
| specmake explain SRC-01 | Follow prerequisites in the opposite direction |
| specmake plan | Preview changed report destinations |
| specmake status | Show development counts, recorded test results and report drift |
| specmake progress | Show requirement stages, remaining scope and milestone gates |
| specmake roadmap | Show milestone criteria, outstanding and resolved obligations, decisions and delivered changes |
| specmake coverage | Show acceptance references, mapped test names and freshness by requirement |
| specmake build | Replace declared reports and receipt |
| specmake check | Exit 0 for current reports, 1 for drift, 2 for input errors |

Run the project's own tests separately. Impact is conservative over recorded edges and cannot find missing dependencies. Keep output files outside input globs. Review file selections before publishing reports, especially for private projects. Initialization creates no Git commits and never copies agent instructions over a project's existing ones.

## Reproduce the two experiments

- [Greenfield](https://github.com/habbler/SpecMake_test_Greenfield) starts with acceptance cases, then implements the contract. Follow BR-01 to the implementation and tests.
- [Brownfield](https://github.com/habbler/SpecMake_test_Brownfield) preserves a synthetic legacy ledger. Compare observed behaviour with its original documentation and inspect unresolved decisions.

Both use the same installed framework. Each pins the tested revision in requirements-dev.txt. Run the commands in each README from its root.

See [engineering obligations](ISSUES.md) for issue intake, offline queries, optional GitHub access and resolution receipts.
