"""A genuine boundary campaign shared by integration fixtures for other Git gates."""

import json
from pathlib import Path


def install(root: Path):
    """Use a frozen age-18 witness in disposable consumer projects."""
    with (root / "specmake.toml").open("a") as config:
        config.write('\n[mutation]\npolicy="fixture-mutation.json"\n')
    (root / "fixture-rule.txt").write_text("age >= 18\n")
    (root / "fixture-mutator.py").write_text('''import json,sys
r=json.load(sys.stdin)
print(json.dumps({'version':1,'mutants':[dict(id=k,path=c['path'],old=c['old'],new=c['new']) for k,c in r['cases'].items()]}))
''')
    (root / "fixture-check.py").write_text('''import json
from pathlib import Path
rule=Path('fixture-rule.txt').read_text().strip()
if rule=='age >= 18':
    actual=18>=18
elif rule=='age > 18':
    actual=18>18
else:
    raise ValueError('unknown rule')
print(json.dumps({'outcome':'pass'} if actual else {'outcome':'killed','witness':18}))
''')
    policy = {"version": 1, "timeout": 10, "minimum_score": 1,
              "mutator": ["{python}", "{controller}/fixture-mutator.py"],
              "cases": {"age-boundary": {"subject": "fixture-boundary", "kind": "requirement",
                  "target": "python", "operator": "exclusive-boundary", "path": "fixture-rule.txt",
                  "old": ">=", "new": ">", "covers": ["*"],
                  "check": ["{python}", "{controller}/fixture-check.py"],
                  "control": {"outcome": "pass"}, "expected": {"outcome": "killed", "witness": 18}}}}
    (root / "fixture-mutation.json").write_text(json.dumps(policy))
