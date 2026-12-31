# Test timing diagnostics

## FM-65 Versioned per-test timing records

For each executed Python unittest, record stable test ID, module, outcome, nonnegative wall seconds and optional nonnegative self/child CPU seconds. Emit one UTF-8 JSON object with integer `version = 1`, `scope`, `runner`, deterministically ordered `tests` and `modules`, and nullable `unavailable_reason`. Module records aggregate counts and timings from their tests. Verbose output appends a two-decimal `[N.NNs]` suffix to each test status and prints a bounded slowest-tests footer; dots mode remains unchanged. Custom-command runs write empty tests/modules with a nonempty unavailable reason. Missing CPU measurement is JSON null, not zero. Write atomically under `.build/test-timings.json`; write failure produces one warning and never changes the test result or tracked receipt.
