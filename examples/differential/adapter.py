import json
import sys

from ledger import post

debit, credit = json.load(sys.stdin)["input"]
print(json.dumps({"observation": post(debit, credit)}))
