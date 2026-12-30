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
        "reviewers": ["fixture reviewer"],
        "families": [{
            "id": "fixture-boundary",
            "subjects": ["fixture-boundary"],
            "paths": ["fixture-rule.txt", "fixture-examples.json", "specifications/**", "specmake-data/specifications/**"],
            "operators": ["exclusive-boundary"],
            "required": True,
            "reason": "Age boundary is inclusive",
        }],
        "cases": {
            "age-boundary": {
                "subject": "fixture-boundary",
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
        "exclusions": {
            "specmake.toml": {"reason": "Enrollment configuration is bound by input digests", "authority": "fixture reviewer"},
            "fixture-mutator.py": {"reason": "Mutator is bound by plugin digest and input digests", "authority": "fixture reviewer"},
            "fixture-check.py": {"reason": "Evaluator is bound by evaluator digest and input digests", "authority": "fixture reviewer"},
            "fixture-mutation.json": {"reason": "Policy revision triggers full campaign and transition review", "authority": "fixture reviewer"},
            "metadata/**": {"reason": "Metadata and evidence receipts are bound by input digests", "authority": "fixture reviewer"},
            ".githooks/**": {"reason": "Hook wiring is bound by input digests", "authority": "fixture reviewer"},
            ".github/**": {"reason": "CI wiring is bound by input digests", "authority": "fixture reviewer"},
            ".build/**": {"reason": "Disposable caches are not project inputs", "authority": "fixture reviewer"},
            "specifications/**": {"reason": "Fixture specifications are mapped to the boundary subject", "authority": "fixture reviewer"},
            "specmake-data/specifications/**": {"reason": "Fixture specifications are mapped to the boundary subject", "authority": "fixture reviewer"},
            "*.py": {"reason": "Consumer fixture Python files are bound by input digests and the boundary oracle", "authority": "fixture reviewer"},
            "tests/**": {"reason": "Fixture tests are bound by suite evidence", "authority": "fixture reviewer"},
        },
    }
    (root / "fixture-mutation.json").write_text(json.dumps(policy))
