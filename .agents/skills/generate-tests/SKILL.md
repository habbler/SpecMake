---
name: generate-tests
description: Derive independent abstract cases and executable regression tests from SpecMake specifications.
---

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

Start with specifications and tests/abstract/acceptance.md. Derive expected observations before consulting implementation details. Partition valid, invalid and unknown inputs. Include a smallest distinguishing case, a stable control and an edge case.

Map cases to tests/python or the requested adapter. Use isolated temporary workspaces for edits. Show that a plausible faulty version fails, using an old revision, an isolated mutation or explicit reasoning labelled as such. Avoid deriving expected output by invoking the code under test.

Return the case-to-clause mapping, executable results and missing coverage. Keep changes to reviewed oracle values visible.
