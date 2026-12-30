"""A genuine enrolled boundary campaign shared by integration fixtures for Git gates."""

import json
from pathlib import Path


def install(root: Path):
    """Use a frozen age-18 witness in disposable enrolled consumer projects."""
    with (root / "specmake.toml").open("a") as config:
        config.write('\n[mutation]\npolicy="fixture-mutation.json"\n')
    (root / "fixture-rule.txt").write_text("age >= 18\n")
    (root / "fixture-examples.json").write_text("[16,18,20]\n")
    (root / "fixture-mutator.py").write_text('''import json,sys
r=json.load(sys.stdin)
print(json.dumps({'version':2,'mutants':[{
  'id':k,'path':c['path'],'old':c['old'],'new':c['new'],
  'subject':c['subject'],'family':c['family'],'operator':c['operator']}
  for k,c in r.get('cases',{}).items()]}))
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
    policy = {
        "version": 2,
        "timeout": 10,
        "mutator": ["{python}", "{controller}/fixture-mutator.py"],
        "families": [{
            "id": "fixture-boundary",
            "subjects": ["FR-01"],
            "paths": ["*"],
            "operators": ["exclusive-boundary"],
            "required": True,
            "reason": "Age boundary is inclusive",
        }],
        "cases": {
            "age-boundary": {
                "subject": "FR-01",
                "kind": "requirement",
                "target": "python",
                "family": "fixture-boundary",
                "operator": "exclusive-boundary",
                "path": "fixture-rule.txt",
                "old": ">=",
                "new": ">",
                "input": {"age": 18},
                "property": "Age 18 remains an adult",
                "covers": ["*"],
                "check": ["{python}", "{controller}/fixture-check.py"],
                "control": {"outcome": "pass"},
                "expected": {"outcome": "killed", "witness": 18},
            }
        },
    }
    (root / "fixture-mutation.json").write_text(json.dumps(policy))
