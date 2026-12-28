# Project mutation campaigns

FR-57 / FM-47 / AC-58 define the mutation campaign and admission contract. Issue #32 remains open while the reusable fault-catalogue adapter, mandatory framework adoption, additional non-code campaigns and full cost calibration are completed. A C target trial is included in the unit suite.

## Configure a consumer

Add to `specmake.toml`:

```toml
[mutation]
policy = "mutation-policy.json"
```

The policy is reviewed independently of the plugin. Version 1 accepts a JSON document of this form:

```json
{
  "version": 1,
  "timeout": 30,
  "minimum_score": 1,
  "mutator": ["python3", "{controller}/mutator.py"],
  "exclusions": {"README.md": "Editorial documentation only"},
  "cases": {
    "age-boundary": {
      "subject": "FR-01",
      "kind": "Implementation",
      "target": "python",
      "operator": "inclusive-boundary",
      "path": "src/age.py",
      "old": "age >= 18",
      "new": "age > 18",
      "covers": ["src/age.py", "tests/*", "mutator.py", "oracle.py", "mutation-policy.json", "specmake.toml"],
      "check": ["python3", "{controller}/oracle.py"],
      "control": {"outcome": "pass"},
      "expected": {"outcome": "killed", "witness": "age 18"}
    }
  }
}
```

`covers` is a list of project-relative glob patterns matched against added, changed and removed staged files. Each matching case is required. Unmatched changes block admission unless a reviewed exclusion explains why they are inapplicable. Use a broad pattern when selection is uncertain. A full input digest conservatively invalidates evidence when any tracked file other than the receipt changes. Review exclusions, the policy and the evaluator as rigorously as test assertions.

The mutator receives one JSON document on stdin with version 1 and a `cases` object of selected case definitions. It must return a versioned JSON object on stdout, for example:

```json
{"version":1,"mutants":[{"id":"age-boundary","path":"src/age.py","old":"age >= 18","new":"age > 18"}]}
```

Only one exact UTF-8 substitution per case is supported in version 1. The emitted substitution must agree with the independently reviewed old and new strings in the required case. The mutator may use any executable that accepts JSON, including a compiled C executable, Haskell program, Shen-JIT launcher or Node.js script. Use command arrays and `{controller}` for the frozen check and plugin paths, and `{tree}` for the disposable trial tree. The evaluator's working directory is the trial tree. It receives JSON containing the case ID and subject. It must exercise the selected artifact and return an exact JSON observation. Use a successful process exit for a valid observation, including an intended rejection. A crash or timeout is inconclusive. An unrelated diagnostic must differ from the expected observation. The evaluator should invoke the target's actual build, tests or semantic checks and verify specific witnesses. It must not infer the expected observation from mutated source. For a test-quality mutation, replay the same independently frozen faulty implementation against the original and modified tests.

The `expected.outcome` values are `killed`, `static`, `formal`, `propagation`, `preserved`, and `equivalent`. Equivalence requires reviewed rationale. A dynamic survivor matches the passing control or explicitly reports `survived`. The report separates these outcomes, missing and invalid cases, and inconclusive runs. An empty dynamic denominator yields JSON null. Every required case must match its expected observation independently of the score.

## Run and admit

Stage the complete input candidate before execution. Use trusted executable inputs only. Each trial runs in a temporary directory, with ordinary process permissions. This is isolation from accidental source edits; it is not an operating-system sandbox for hostile code.

```sh
git add <reviewed-inputs>
specmake mutation run
# Review metadata/provenance/mutation.json and the printed summary.
git add metadata/provenance/mutation.json
specmake hooks run
```

To compare against a PR base, use `specmake mutation run --base BASE` and `specmake hooks run --base BASE`. To replay all configured cases, add `--full` to the mutation run. The same receipt is checked by the framework and consumer staged hooks when a mutation policy is configured. Ordinary reporting never executes a plugin. Existing projects can adopt this capability by introducing their reviewed policy and installing the hook. Removing an existing policy is rejected.

CI can run a campaign on the staged merge result, stage the generated local receipt, and check hooks against the same base. Retain the report as a CI artifact. A periodic full campaign can use the same command with `--full`. Choose scheduling and thresholds using measured project cost and independent required cases. The Python boundary fixture is in `tests/python/test_mutation.py`.

## Historical catalogue experiment

On commit `08fc7db94bbfd500aa10956d152265b61649eb32` a diagnostic replay used all 19 cases from `tools/mutation_baseline.py` through protocol version 1. The frozen focused checks detected 19 of 19 in 27.159 seconds of serial campaign time, including a separate clean control per case. The dynamic score was 1.0, with no survivors or invalid or inconclusive results in the final run. E6 uses the previously documented relocated `receipts.py` predicate. The first run rejected R5 as inconclusive because the evaluator expected a single test ID rather than the four independently named subtests (`before`, `omit-0`, `omit-1`, `after`). The final evaluation required all four exact subtest failures. The existing three property replays still passed with their original fixtures.

This is evidence for the implementation catalogue and the focused evaluator. It does not establish coverage of all changed subjects or non-code operator families. A 27-second full implementation campaign makes a full replay on each framework PR a reasonable candidate cadence. Require every policy-mandated case and an explicit score threshold of 1.0 for this fault catalogue. Measure the additional artifact-kind campaigns before adopting a mandatory policy and choosing a periodic full-run schedule.

The diagnostic used `git archive HEAD` to obtain a disposable copy. The plugin emitted the independently listed `FAULTS` substitutions, with the established E6 relocation. For each case the evaluator ran its corresponding `FOCUSED` test and credited only its assertion failure, with no errors and a passing unmodified control. E2 directly queried the `review_state` predicate on a whitespace-only approval, requiring stale in the control and detecting current in the mutant. R5 required the four exact subtest witnesses. The historical adapter and automatic property replays remain available without alteration.

To reproduce the diagnostic, save the following as `.build/replay-catalogue-v1.py` and run `python3 .build/replay-catalogue-v1.py` from a trusted checkout. It writes the report to `.build/mutation-catalogue-replay.json`.

<details>
<summary>Replay experiment</summary>

```python
import json, os, subprocess, sys, tempfile
from pathlib import Path
repo = Path.cwd()
sys.path.insert(0, str(repo))
from implementations.python import mutation
from tools.mutation_baseline import FAULTS, FOCUSED

with tempfile.TemporaryDirectory(prefix='specmake-catalogue-') as name:
    tree = Path(name)
    archive = subprocess.check_output(['git', 'archive', 'HEAD'], cwd=repo)
    subprocess.run(['tar', '-xf', '-', '-C', str(tree)], input=archive, check=True)
    (tree / 'catalogue_plugin.py').write_text('''import json,sys
r=json.load(sys.stdin)
print(json.dumps({'version':1,'mutants':[dict(id=k,path=c['path'],old=c['old'],new=c['new']) for k,c in r['cases'].items()]}))
''')
    (tree / 'catalogue_check.py').write_text('''import json,sys,subprocess,unittest,os
from pathlib import Path
request=json.load(sys.stdin)
sys.path.insert(0,str(Path.cwd()))
sys.path.insert(0,str(Path.cwd()/'tests/python'))
if request['id']=='E2':
 from implementations.python.development import review_state
 observed=review_state({'inputs':'current','reason':'  '},'current')
 print(json.dumps({'outcome':'pass'} if observed=='stale' else {'outcome':'killed','witness':'blank approval accepted'} if observed=='current' else {'outcome':'unknown','actual':observed}))
else:
 test=sys.argv[1]
 suite=unittest.defaultTestLoader.loadTestsFromName(test)
 result=unittest.TextTestRunner(stream=sys.stderr).run(suite)
 if result.wasSuccessful() and result.testsRun==1 and not result.skipped:
  print(json.dumps({'outcome':'pass'}))
 elif request['id']=='R5' and not result.errors and result.testsRun==1 and [t.id() for t,_ in result.failures]==[test+' (stage='+repr(stage)+')' for stage in ('before','omit-0','omit-1','after')]:
  print(json.dumps({'outcome':'killed','witness':[t.id() for t,_ in result.failures]}))
 elif len(result.failures)==1 and not result.errors and result.testsRun==1 and result.failures[0][0].id()==test:
  print(json.dumps({'outcome':'killed','witness':test}))
 else:
  print(json.dumps({'outcome':'unknown','errors':[t.id() for t,_ in result.errors],'failures':[t.id() for t,_ in result.failures]}))
''')
    cases={}; names=iter(FOCUSED)
    for key,(module,old,new) in FAULTS.items():
        if key=='E6': module,old,new='receipts','if type(exit_code) is not int:','if not isinstance(exit_code, int):'
        name='blank approval accepted' if key=='E2' else next(names)
        path='implementations/python/'+module+'.py'
        cases[key]=dict(subject='FR-27',kind='implementation',target='python',operator=key,path=path,old=old,new=new,covers=[path],check=[sys.executable,'{controller}/catalogue_check.py',name],control={'outcome':'pass'},expected={'outcome':'killed','witness':[name+' (stage='+repr(stage)+')' for stage in ('before','omit-0','omit-1','after')] if key=='R5' else name})
    data=dict(version=1,timeout=120,minimum_score=1,mutator=[sys.executable,'{controller}/catalogue_plugin.py'],cases=cases)
    result=mutation.campaign(tree,data,sorted(cases),[])
    target=repo/'.build/mutation-catalogue-replay.json'; target.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print(result['summary']); print('seconds',result['seconds']); print({k:v['outcome'] for k,v in result['results'].items()})
```

</details>
