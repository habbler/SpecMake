# Early failure feedback decision

## ADR-61 Serial early-feedback ordering inside the full recorder

Decision: add an explicit `--ordered` mode to `tools/record_checks.py` over standard unittest discovery groups, with `--plan` preview and diagnostic `--failfast`, using prior failures, FR-31 selection and FR-75 durations only as ranking hints. Keep reference discovery as fallback and the sole receipt semantics for complete runs.

Consequences: fixture groups stay contiguous and native within-class order stays intact; non-standard suites fall back with a reported reason; diagnostic observations live under ignored `.build/` and have no certification authority; no scheduler, service, automatic repair, new mandatory gate or evidence reuse is introduced.

Rejected alternatives: flattening or re-instantiating test cases (breaks class/module fixtures); sorting individual test cases across classes (breaks fixture groups); reordering custom suites or bypassing `load_tests`; promoting partial fail-fast results to the full receipt; adding a persistent scheduler or parallel scheduler in this slice (kept separate for #60/#73); reusing prior receipts from ordering hints (requires a separately reviewed evidence protocol and fails the #70 boundary control).
