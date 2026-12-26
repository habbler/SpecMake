"""FM-10. Finite contract independent of the SpecMake implementation."""

import json
import sys
from itertools import product


def generate():
    # Least fixed point, deliberately independent of the production worklist.
    graphs = {
        "diamond": ({"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": [], "x": []}, ["a"]),
        "cycle": ({"a": ["b"], "b": ["a"], "c": []}, ["b"]),
        "empty": ({"a": ["a"]}, []),
        "multiple": ({"a": ["b"], "b": [], "c": []}, ["c", "a", "a"]),
    }
    for name, (edges, roots) in graphs.items():
        reached = set(roots)
        for _ in edges:
            reached |= {y for x in reached for y in edges[x]}
        yield name, ["closure", edges, roots], sorted(reached)

    yield "no-review", ["review", None, None], "missing"
    for name, token, reason, verdict in [
        ("old-review", "old", "Approved", "stale"),
        ("blank", "current", "  ", "stale"),
        ("malformed", "current", False, "stale"),
        ("approved", "current", "Reviewed example", "current"),
    ]:
        yield name, ["review", token, reason], verdict

    for state, discussion in product(("resolved", "open", "blocked", "stale"), ("open", "closed")):
        name = "premature" if (state, discussion) == ("open", "closed") else f"{state}-{discussion}"
        aligned = (state == "resolved") == (discussion == "closed")
        result = (
            "linked"
            if aligned
            else {"open": "review-closure", "closed": "closed-unresolved"}[discussion]
        )
        yield name, ["issue", state, discussion], result


if __name__ == "__main__":
    if not json.load(sys.stdin).get("contract"):
        raise ValueError("FM-10 is unavailable")
    print(json.dumps({"cases": {k: dict(input=x, allowed=[y]) for k, x, y in generate()}}))
