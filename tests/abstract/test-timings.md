# Test timing diagnostics acceptance

## AC-76 Per-test timing output, disposable record and unavailable controls

Run verbose and non-verbose unittest suites containing passing, failing, erroring and skipped tests. Expect `[N.NNs]` suffixes only in verbose mode, a concise slowest-tests footer after each run, deterministic version 1 JSON with per-test wall/outcome and aggregated module records, and unchanged tracked test receipt bytes. Run a focused Python test through `specmake test` and expect the same record plus the footer while `.build/test-timings.json` stays untracked. Run a configured custom `[test] command` and expect an explicit unavailable record with empty tests/modules and no stale prior data. Simulate missing CPU support and an unwritable timing path: CPU fields are null and the warning leaves test outcomes and receipts unchanged.
