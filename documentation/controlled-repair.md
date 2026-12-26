# Controlled repair in SpecMake 0.12

A repair takes a directory of proposed files from a developer, generator or agent. SpecMake checks what the proposal would change, verifies it in temporary copies and applies a reviewed digest. The project owns its requirements, checker and target definitions.

## Try changing a posting limit

Install SpecMake from this revision. From the framework root, inspect the [example checker](../examples/posting/project/check.py), [manifest](../examples/posting/project/metadata/implementations.json) and [candidate](../examples/posting/candidate). The new rule allows five cents. The old code and configuration still allow only one.

```sh
work=$(mktemp -d)
cp -R examples/posting/project "$work/project"
cp -R examples/posting/candidate "$work/candidate"
cd "$work/project"
specmake repair plan ../candidate
specmake repair preview ../candidate
```

The plan prints JSON, including case text, validator dependencies, target owners, missing paths, blockers, proposed writes, fingerprints and unified diffs. Planning runs no validator. Keep redirected output outside the project and candidate directories because ordinary files are included in the preview digest.

The preview runs the old implementation, each partial patch and the complete patch. Expect both omissions to fail. The configurable implementation needs only config/limit.json. The hard-coded implementation needs a change inside src/fixed.py. The independent table exercises both signs, the inclusive boundary and values outside it. Rejecting a valid two-cent posting exposes the old behavior.

Review the output, including any ownership changes. Substitute the returned `accept` value for DIGEST only if satisfied.

```sh
specmake repair apply ../candidate --accept DIGEST
specmake repair plan ../candidate
specmake verify
specmake build
specmake check
```

The second plan should have empty `writes` and `diffs`. A changed input or candidate requires a fresh preview. No trial receipts become execution evidence in the checkout. Projects with verified requirements also need [independent review](../USING.md#contract-review) when their contract changes.

## Configure an existing project

1. Settle the intended behavior, formal predicate and independent cases separately. Use `specmake revalidate` to identify disagreements, uncertain evidence and open decisions.
2. Add metadata/implementations.json under the configured workspace. Follow the [schema 1 example](../examples/posting/project/metadata/implementations.json). Commit its definition separately from untrusted proposals. Use `specmake repair plan` to inspect the effective configuration.
3. Give each target a name and dimensions. Language, architecture and persistence are mandatory. Additional axes can describe purpose, framework, testing or deployment. Clone a target with `extends` and override dimensions. Definitions are versioned in Git. These values describe choices. The project supplies actual implementations and validators.
4. Give each logical output a unique project-relative path, owners, relevant axes including language, and validators. Every owner must agree on relevant values. A pure calculation can omit persistence if no persistence behavior affects it. A storage adapter that consumes persistence must include it. Use a distinct path for each incompatible result.
5. Declare an independent TEST subject or property checker. Each designated validator must observe the output through its subject closure or input globs. For new files, use a matching glob before registering a required file ID. Existing mapped files must be present for indexing. An optional region contains two unique literal delimiters. Only the text between them may change.
6. Mirror only changed files under a separate candidate directory. Supported roots are src, lib, config, generated and (since 0.14) implementations. Keep specifications, tests, checker dependencies, manifests and receipts outside the writable set. Paths not explicitly listed are protected. A candidate changing an assertion in the example's check.py is rejected.
7. For ownership-only changes, omit the directory from plan, preview and apply. Remove retiring owners from the manifest. Remove the output declaration when the last owner leaves. Inspect the reported orphan state. Physical files remain available for separate review. Keep an empty manifest when retiring all targets.

Commit accepted files and the workspace's metadata/provenance/implementations.json together. The normal check detects drift, missing outputs and unresolved blockers. Existing report targets still use `plan` and `build`.

## Using an agent

After `specmake agents sync` (or `agents init` for a new pack), try asking the agent to “Use $specmake-repair to preview a correction for the approved posting limit. Keep the tests unchanged.” Review the digest and diff before authorizing application. With unsettled Brownfield rules, the expected response is to identify the open decisions and preserve the source.

## When a validator leaves files behind

SpecMake compares ordinary file contents before and after the validator suite in **every** temporary copy. This includes the original project, each partial candidate and the full candidate. A failing check on a modified copy cannot establish that a replacement is necessary. A passing check on a modified copy cannot justify applying the proposal.

The designated validator receipt may change. A new log or other persistent file inside the snapshot causes rejection. The error names the stage, such as `before`, `omit-0` or `after`. Write disposable logs to an isolated temporary directory. If a generated file is an input to a check, include it in the reviewed proposal and validator inputs. Hiding such a file in an ignored directory would make its changes invisible.

This adds two snapshot scans per control copy. It compares final contents, so it cannot detect writes reversed before the suite returns. The workspace and external proposal are also rechecked after staging. If either has changed, inspect the edits and obtain a fresh preview.

## Safety and cost

- Use trusted checkouts, validators and proposals. Preview and apply execute code with the caller's permissions. Temporary copies isolate ordinary relative writes. Absolute writes, network access and other side effects remain possible.
- Copies omit .git, .build, .venv, symbolic links, bytecode and Python cache directories. The digest covers ordinary file contents. Environment changes and external services need separate controls.
- Each invocation takes one proposal. For N existing changed files in a multi-file repair, each preview and application runs up to N + 2 full validator suites. A file must explain a failure under a designated check on the base and again when omitted. This is a conservative test of file necessity. It cannot prove semantic minimality or detect every weak oracle.
- Timeouts and unavailable required checks prevent a successful final validation. An obsolete digest cannot authorize an updated proposal. A failed replacement triggers best-effort rollback of earlier writes, preserving intervening edits. No transaction spans a process or power failure. Keep the accepted baseline in Git, inspect the diff after an interruption, restore only confirmed damaged files and plan again.
- [ADR-27 and ADR-28](../architecture/decisions/controlled-repair.md) record the scope. Automatic synthesis, general checker independence analysis and physical removal of orphaned files are outside this release.
