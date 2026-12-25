"""Optional historical adapter with a one-sided comparison bug."""

import json
import sys

debit, credit = json.load(sys.stdin)["input"]
print(json.dumps({"observation": debit - credit <= 1}))
