## Change and rationale

<!-- Reference related issues. Reserve closing keywords for completed resolutions. -->

## Affected artifacts, obligations and targets

<!-- Include shared outputs, changed assumptions and any intentionally unchanged consumers. -->

## Evidence

<!-- List distinguishing cases, tests run, report checks and any weakened or removed assertions. -->

## Typing

- Command: `python3 tools/typecheck.py` (or explain why typing is outside scope)
- Checked revision and local edits:
- Host/checker: Python 3.12.x / mypy 2.5.0; setup: reused or created `.build/typing`
- Outcomes: Python 3.10; Python 3.12; negative fixture; unrun targets
- Worked pass: `Host: Python 3.12.16`, `Checker: mypy 2.5.0`, `Setup: reused .build/typing`, both targets and negative fixture passed, `Status: passed`.
- Blocked example: `Status: setup blocked`, reason (for example no Python 3.12 host or denied install), recovery command, and `Unrun: Python 3.10, Python 3.12, negative fixture`.

## Outstanding decisions and risks

<!-- Identify blocked work, unavailable checks and what remains unresolved. -->
