---
name: architecture-review
description: Review module boundaries, typed contracts, interactions and failure recovery for coupling, information leakage, duplicated policy and avoidable complexity. Read only.
---

Compare process participants, guards and directed payload types with the brief. Report discrepancies without repairs. Use the relevancy brief and refresh it when scope changes. If unavailable, explain the gap and broaden review.

# Review a system through changes

Leave the working tree unchanged. Read project instructions, any adjacent contract, the relevant requirements and one real execution path. Distinguish current defects from planned capabilities. Cite observed evidence and mark inferred interactions.

1. Choose a representative rule change and a second independent change such as adding a target or replacing storage. Trace callers, public interface, domain owner, adapters and effects. List which components must change and why. Look for policy repeated in several modules, dependencies in both directions, representation leakage, hidden I/O, cache-only authority and bypasses around the owner.
2. Compare the producer's and consumer's types. Check parameter roles, units, optionality, collection order, error variants, compatibility and validation of untrusted data. Look for states the interface accepts that the domain forbids. Check exhaustiveness when a new state is added. A well-typed amount in the wrong currency remains a bug.
3. Replay a success and an interrupted interaction on paper. Identify who commits, who can observe partial state, who retries and who reconciles an unknown outcome. Try a duplicate message, out-of-order callback or concurrent update where applicable. If two components assume the other performs rollback, describe the exact failing sequence.
4. Ask what could be removed. Prefer an existing type, checker or function over an extra service, adapter or dependency unless it buys a named guarantee. Keep a second implementation when its independence catches shared mistakes. Identical production and oracle logic can hide the same bug.

For Python inspect broad dictionaries, unchecked casts, mutable defaults and unvalidated external records at the boundary. For Haskell inspect partial matches and where effects escape the domain. For ABAP inspect released interfaces, shared DDIC semantics and transaction ownership. Apply equivalent checks in the project's own language.

Report findings by severity with path and line, violated clause, shortest counterexample, affected callers, smallest corrective boundary and a regression check. If no defect is established, state the paths examined and gaps. Do not prescribe a split just because a module is large.

## Feature guidance

Replace uppercase arguments and example inputs with project values. Commands for the framework require a trusted SpecMake checkout.

- In SpecMake compare `specmake relevance --views` with the declared processes and components to identify missing ownership.
- Check `specmake graph schema` before changing a type. Inspect projected definitions and affected consumers.
