# Test timing diagnostics decisions

## ADR-56 Shared timing result, disposable JSON and stream output

Per-test timings must be observable without dirtying deterministic test receipts or coupling future scheduling to two runners. Use one shared standard-library module at `implementations/python/test_timings.py` for the timed `unittest.TextTestResult`, payload/writer and slowest-tests formatting. Keep human output on the `unittest` runner stream and write only ignored `.build/test-timings.json` as data. Reject standard-library `logging` because its global handlers and separate stream can interleave with unittest output and it is not a versioned data format. Reject duplicating helpers in `focused.py` and `record_checks.py` because schema and failure policy would drift. Custom commands write an explicit unavailable record rather than retaining stale timings. Timing write failure is diagnostic only and never changes test status or tracked receipts.
