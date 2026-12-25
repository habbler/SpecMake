# Incremental architecture

## ARCH-01 Boundaries

The repository adapter reads an immutable snapshot plus a working-tree overlay. Parsers emit fragments. The resolver binds IDs. The index supplies typed reads to the scheduler. Rules receive a read interface, existing output and target context. They return observations, proposed patches and diagnostics. Only the publisher writes accepted changes. Validators read the proposed snapshot. Neither generators nor validators move Git refs.

Keep a trace graph (implements, refines, verifies, documents, constrains) separate from the directed graph of computation reads. Trace cycles can be useful. Scheduling a cycle requires a declared fixed point over a bounded domain or an explicit diagnostic. Store consumer, producer, projection, query version, observed digest and origin. Reverse indexes answer impact questions. A query node represents membership, including an empty result.

## ARCH-02 Planning and execution

Start with requested target roots. Recursively validate prior reads against the new snapshot. For a changed read, recompute its producer first. Compare the consumed projection, such as a signature instead of a body. Stop propagation at equality. Re-evaluate the consumer when necessary, replacing dynamic reads atomically. Capture negative lookups and environment inputs. Treat untracked I/O as uncacheable. Use content as the safe fallback where no trustworthy semantic projection exists.

Rule operations are validate(existing, context), generate(context) and repair(existing, context). Return pass, fail or unknown from validation. Prefer no change on pass. Failures produce diagnostics that guide candidate search. Unknown blocks automatic acceptance. Bound retries and retain a reproducible failing case. A model can propose a patch or candidate dependency. Only approved dependencies become durable. Keep model identifier, prompt template revision, selected inputs and output digest where appropriate. Exclude credentials, private prompts and transient reasoning.

Plan from a base snapshot. Materialize in a separate worktree, check write ownership, compare expected old bytes, validate the entire proposed change, then present one reviewable diff. If the base changed, replan. Publish by a single Git ref update with an expected parent. Recover from interruption by discarding staging or resuming from the recorded snapshot.

## ARCH-03 Targets and sharing

Resolve component references to immutable definitions. Validate compatibility before any writes. A logical result is identified by rule, subject and relevant target dimensions. Cache variants by complete observed inputs, including the rule version. To reuse a prior dynamic variant, replay its reads against the new target, including the reads that chose the branch. Separate logical identity, content equality and physical ownership.

A Python hexagonal SQLite target and a Python hexagonal PostgreSQL target may share a pure domain module. A Haskell implementation may share the same abstract cases. ABAP Cloud with RAP and HANA may require a separate transaction model. Do not force a common architecture when only the business contract is common.

Add by declaring a root and satisfying missing dependencies. Clone by copying dimensions with a new root ID and distinct destination. Change by comparing old and new resolution. Remove by previewing the reachability difference in FM-03. Removing the last owner of a locally edited output requires reconciliation. Never erase history. Reference, production, verification, prototype, documentation, simulation and migration are possible purposes.
