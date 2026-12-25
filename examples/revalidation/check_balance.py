"""Independent, enumerated acceptance cases from AC-01."""

import json
import sys

from predicate import within
from candidate import accepts

tolerance = json.load(sys.stdin)["tolerance"]
if type(tolerance) is not int or tolerance not in (0, 1):
    sys.exit(2)

oracle = {0: (False, False, True, False, False), 1: (False, True, True, True, False)}
for credit, expected in enumerate(oracle[tolerance], start=98):
    for subject, actual in (
        ("predicate", within(100, credit, tolerance)),
        ("candidate", accepts(100, credit)),
    ):
        if actual is not expected:
            witness = dict(input=[100, credit], subject=subject, expected=expected, actual=actual)
            print(json.dumps(dict(verdict="disagreement", witness=witness)))
            sys.exit(1)
print(json.dumps(dict(verdict="pass")))
