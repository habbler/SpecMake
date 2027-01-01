# Test timing diagnostics

## FR-75 Record per-test timings during Python test runs

Record wall time and optional self/child CPU time per test and aggregate by module for full-suite and focused Python unittest runs. Emit a versioned disposable timing record under ignored `.build/` without changing tracked receipts or test outcomes. Show per-test durations in verbose output and a concise slowest-tests footer after every run. When a configured custom test command cannot expose per-test timings, write an explicit unavailable record rather than leaving stale data. Timing write failures warn without changing exit status or tracked evidence.
