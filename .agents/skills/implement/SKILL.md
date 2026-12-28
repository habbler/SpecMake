---
name: implement
description: Generate or repair a SpecMake implementation for an approved requirement while preserving valid behaviour.
---

Trace the brief to the code before editing and reselect after changes to interfaces or scope. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

Read the adjacent [contract](contract.json) and apply the repository's AGENTS.md.

When developing SpecMake itself, follow the mandatory framework steps in AGENTS.md first. Identify the FR, FM and AC in the framework index. If a necessary rule is missing, specify it before writing code. Verify the staged change with the repository hook before publication.

Find the governing clause and target. Inspect current changes and run a distinguishing check before editing. Identify whether the difference lives in configuration, a shared rule or an adapter. If the behaviour already passes, investigate missing evidence before changing code.

Generate only missing pieces or repair the smallest responsible unit. Keep calculation and I/O separate. Use deterministic tools for parsing and hashing. Do not hard-code a value that the target already reads from configuration.

Recheck the original failure, unaffected cases and report plan. Return the patch scope, before and after results and any unresolved obligation.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- For an authorized repair inspect `specmake repair preview` with the local candidate arguments and stop on unrelated writes.
- Repeat `specmake relevance change.json` after scope changes and explain any newly selected obligations.
- Before choosing an operation use `specmake capabilities request.json` to inspect prerequisites, effects and missing inputs. A plan grants no permission to execute.

- For admission of changed tracked inputs, establish the reviewed mutation policy, complete the ordinary evidence refresh, stage reviewed inputs and use `specmake mutation run` to evaluate required cases. Review survivors and missing coverage before staging the receipt.
