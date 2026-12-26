"""Exercise the implementation in the selected checkout, including a staged candidate."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path.cwd()))
from implementations.python import development, github_issues, project


def observe(operation, left, right):
    if operation == "closure":
        rows = [dict(id=k, depends=v, path=k, digest=k) for k, v in left.items()]
        return list(project.closure(rows, right))
    if operation == "review":
        decision = None if left is None else dict(inputs=left, reason=right)
        return development.review_state(decision, "current")
    if operation == "issue":
        group = dict(id="OBL-01", state=left)
        return github_issues.reconcile(group, 1, [dict(number=1, state=right)])[0]
    raise ValueError(operation)


if __name__ == "__main__":
    print(json.dumps({"observation": observe(*json.load(sys.stdin)["input"])}))
