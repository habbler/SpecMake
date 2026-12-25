"""Generate boundary cases without importing the production implementation."""

import json
import sys

limit = json.load(sys.stdin)["limit"]
if type(limit) is not int or limit < 0:
    raise ValueError("invalid cent tolerance")
cases = {}
for d in (2, 100, 10**20):
    for offset in {0, limit, -limit, limit + 1, -limit - 1}:
        c = d + offset
        if c > 0:
            cases[f"{d}-{c}"] = {"input": [d, c], "allowed": [d - limit <= c <= d + limit]}
print(json.dumps({"cases": cases}, sort_keys=True))
