# Workflow effort measurement

Phase 1 of #46 records local, opt-in workflow effort without private transcripts or tracker writes. Sessions live only in ignored `.build/workflow-effort/<session>/` and are bounded to 20 sessions and 1 MiB per event log.

From the repository root in a trusted checkout:

```sh
w=tools/workflow_effort.py
python3 "$w" start --session demo --scenario current-review --base 0a0041ea7c192a5b70b418eccbf0d378aa12e848
python3 "$w" run --session demo --stage review -- python3 implementations/python/specmake.py shared-review --baseline 0a0041ea7c192a5b70b418eccbf0d378aa12e848 --summary
python3 "$w" finish --session demo --outcome complete
python3 "$w" summary --session demo
python3 "$w" export --session demo > .build/demo.json
python3 "$w" remove --session demo
```

Fixed replays use fresh temporary copies and independent checkers:

```sh
python3 "$w" replay --scenario shared --size 10 --variant repeated --record on
python3 "$w" replay --scenario shared --size 10 --variant shared --record on
python3 "$w" replay --scenario guidance --record on
python3 "$w" replay --scenario typing --record on
python3 "$w" replay --scenario collision --record on
```

Add `--record off` for the unrecorded control. Typing replay requires the separately provisioned `.build/typing` environment; a missing environment is reported as blocked. Internal instrumentation can be disabled for a negative control with `SPECMAKE_WORKFLOW_EFFORT_INTERNAL=off`; unknown coverage never supports a claimed improvement. See [the redacted version 1 example](../examples/workflow-effort/export-v1.json).
