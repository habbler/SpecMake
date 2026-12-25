from src import configurable, fixed

cases = [
    (-6, False),
    (-5, True),
    (-2, True),
    (0, True),
    (1, True),
    (2, True),
    (5, True),
    (6, False),
]
failures = [
    (m.__name__, n)
    for m in (fixed, configurable)
    for n, expected in cases
    if m.accepts(n) is not expected
]
if failures:
    raise SystemExit(f"Wrong answers at {failures}")
