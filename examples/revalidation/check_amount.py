"""AC-02 is independent of the balance tolerance."""

import json
import sys

from amount import valid

if not json.load(sys.stdin)["domain"]:
    sys.exit(2)
for value, expected in [
    (0, False),
    (-1, False),
    (True, False),
    (1.0, False),
    (1, True),
    (100, True),
]:
    actual = valid(value)
    if actual is not expected:
        witness = dict(input=value, expected=expected, actual=actual)
        print(json.dumps(dict(verdict="disagreement", witness=witness)))
        sys.exit(1)
print(json.dumps(dict(verdict="pass")))
