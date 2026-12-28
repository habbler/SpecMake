"""FM-25. Finite, scoped Horn rules. No imports from the project or writes to its graph."""
from __future__ import annotations

import hashlib
import itertools
import json
from functools import lru_cache
from typing import NamedTuple

if __package__:
    from . import contracts as t
    from .incremental import canonical
    from .vocabulary import check, name
else:
    import contracts as t
    from incremental import canonical
    from vocabulary import check, name

Atom = tuple[str, ...]


class Instance(NamedTuple):
    rule: str
    head: Atom | None
    positive: tuple[Atom, ...]
    negative: tuple[Atom, ...]


def validate_atom(raw: object, relations: t.Record, types: t.Strings,
                  variables: t.Strings | None = None) -> Atom:
    if not isinstance(raw, list) or not raw or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"invalid atom {raw}")
    signature = relations.get(raw[0], [])
    check(raw[0] in relations and len(signature) == len(raw) - 1, f"invalid signature {raw}")
    for value, sort in zip(raw[1:], signature):
        if variables is not None and value.startswith("?") and name(value[1:]):
            check(variables.setdefault(value, sort) == sort, f"incompatible types for {value}")
        else:
            check(types.get(value) == sort, f"expected {sort} for {value}")
    return tuple(raw)


def stratify(relations: t.Record, rules: t.Records) -> dict[str, int]:
    """Solve level(head) >= level(body) + sign. A strict cycle never stabilizes."""
    levels = dict.fromkeys(relations, 0)
    for _ in range(len(relations)):
        changed = False
        for rule in rules.values():
            if rule["head"] is None:
                continue
            target = rule["head"][0]
            for sign, field in enumerate(("when", "unless")):
                for atom in rule[field]:
                    required = levels[atom[0]] + sign
                    if levels[target] < required:
                        levels[target] = required
                        changed = True
        if not changed:
            return levels
    raise ValueError("unstratified negative cycle")


def substitute(atom: Atom, values: t.Strings) -> Atom:
    return tuple(values.get(x, x) for x in atom)


def compile_rules(source: str) -> tuple[t.Strings, dict[int, list[Instance]], list[Instance]]:
    """Cacheable structure only. Facts, completeness and verdicts are never memoized."""
    universe, relations, rules = json.loads(source)
    types: t.Strings = {}
    for sort, members in universe.items():
        check(name(sort) and isinstance(members, list), f"invalid domain {sort}")
        for entity in members:
            check(name(entity) and entity not in types, f"invalid or ambiguous entity {entity}")
            types[entity] = sort
    for relation, signature in relations.items():
        check(name(relation) and isinstance(signature, list)
              and all(isinstance(x, str) and x in universe for x in signature),
              f"invalid signature for {relation}")
    templates = []
    for key, rule in rules.items():
        check(name(key) and isinstance(rule, dict) and set(rule) ==
              {"version", "source", "evidence", "head", "when", "unless"}, f"invalid rule {key}")
        check(type(rule["version"]) is int and rule["version"] > 0
              and isinstance(rule["source"], str) and rule["source"].strip()
              and isinstance(rule["evidence"], list) and rule["evidence"]
              and all(isinstance(e, str) and e.strip() for e in rule["evidence"]),
              f"missing version, source or evidence for {key}")
        check(isinstance(rule["when"], list) and isinstance(rule["unless"], list),
              f"invalid premises for {key}")
        variables: t.Strings = {}
        positive = tuple(validate_atom(a, relations, types, variables) for a in rule["when"])
        bound = set(variables)
        negative = tuple(validate_atom(a, relations, types, variables) for a in rule["unless"])
        head = None if rule["head"] is None else validate_atom(rule["head"], relations, types, variables)
        check(bound == variables.keys(), f"unbound variables in {key}: {sorted(variables.keys() - bound)}")
        templates.append((Instance(key, head, positive, negative), variables))
    levels = stratify(relations, rules)
    strata: dict[int, list[Instance]] = {}
    constraints: list[Instance] = []
    count = 0
    for template, variables in templates:
        for row in itertools.product(*(universe[sort] for sort in variables.values())):
            count += 1
            check(count <= 100000, "grounding limit exceeded, narrow the scope")
            values = dict(zip(variables, row))
            target = template.head
            instance = Instance(template.rule, substitute(target, values) if target else None,
                                tuple(substitute(a, values) for a in template.positive),
                                tuple(substitute(a, values) for a in template.negative))
            if target:
                strata.setdefault(levels[target[0]], []).append(instance)
            else:
                constraints.append(instance)
    return types, strata, constraints


cached_rules = lru_cache(maxsize=2)(compile_rules)


def truth(instance: Instance, known: set[Atom], possible: set[Atom], complete: set[str]) -> str:
    """A missing atom is false only in a closed relation with no possible support."""
    uncertain = False
    for atom in instance.positive:
        if atom not in known:
            if atom[0] in complete and atom not in possible:
                return "false"
            uncertain = True
    for atom in instance.negative:
        if atom in known:
            return "false"
        if atom[0] not in complete or atom in possible:
            uncertain = True
    return "unknown" if uncertain else "true"


def witness(instance: Instance, rules: t.Records) -> t.Record:
    spec = rules[instance.rule]
    return dict(rule=instance.rule, version=spec["version"], source=spec["source"],
                evidence=spec["evidence"], when=[list(a) for a in instance.positive],
                unless=[list(a) for a in instance.negative])


def evaluate(document: t.Record, *, cold: bool = False) -> t.Record:
    required = {"scope", "universe", "relations", "facts", "complete", "rules"}
    check(required <= document.keys() <= required | {"unknown", "denied"}, "invalid rule document")
    check(isinstance(document["scope"], str) and document["scope"].strip(), "missing scope")
    check(all(isinstance(document[k], dict) for k in ("universe", "relations", "rules"))
          and document["relations"], "expected finite universe, signatures and rules")
    check(all(isinstance(document.get(k, []), list) for k in ("facts", "complete", "denied", "unknown")),
          "expected fact, completeness and observation arrays")
    relations, rules = document["relations"], document["rules"]
    check(all(isinstance(k, str) and k in relations for k in document["complete"]),
          "unknown relation in completeness declaration")
    complete = set(document["complete"])
    source = canonical([document["universe"], relations, rules])
    types, strata, constraints = (compile_rules if cold else cached_rules)(source)
    authored = {validate_atom(a, relations, types) for a in document["facts"]}
    denied = {validate_atom(a, relations, types) for a in document.get("denied", [])}
    known = authored.copy()
    possible: set[Atom] = set()
    unknown = document.get("unknown", [])
    for gap in unknown:
        check(isinstance(gap, dict) and set(gap) == {"atom", "reason"}
              and isinstance(gap["reason"], str) and gap["reason"].strip(), "invalid unknown observation")
        possible.add(validate_atom(gap["atom"], relations, types))

    proofs: dict[Atom, Instance] = {}
    pending: dict[Atom, Instance] = {}
    for level in sorted(strata):
        # Positive recursion is monotone within a stratum. Negation reads settled lower levels.
        while True:
            before = len(known), len(possible)
            for item in strata[level]:
                head = item.head
                assert head is not None
                if head in proofs:
                    continue
                state = truth(item, known, possible, complete)
                if state == "true":
                    known.add(head)
                    proofs[head] = item
                elif state == "unknown":
                    possible.add(head)
                    pending.setdefault(head, item)
            if before == (len(known), len(possible)):
                break

    conflicts = known & denied
    checks: t.Records = {k: dict(status="clear-in-scope") for k, rule in rules.items() if rule["head"] is None}
    for item in constraints:
        state = truth(item, known, possible, complete)
        if state == "true" or (state == "unknown" and checks[item.rule]["status"] == "clear-in-scope"):
            checks[item.rule] = dict(status="violation" if state == "true" else "unknown",
                                     witness=witness(item, rules))
    if conflicts:
        for verdict in checks.values():
            verdict["status"] = "contradiction"
    undecided = pending.keys() - known
    statuses = {c["status"] for c in checks.values()}
    status = ("contradiction" if conflicts else "violation" if "violation" in statuses
              else "unknown" if unknown or undecided or "unknown" in statuses else "evaluated")
    return dict(scope=document["scope"], revision=hashlib.sha256(canonical(document).encode()).hexdigest(),
                complete=sorted(complete), status=status, verified=False,
                authored=[list(a) for a in sorted(authored)], unknown=unknown,
                derived=[dict(atom=list(a), **witness(proofs[a], rules)) for a in sorted(proofs)],
                pending=[dict(atom=list(a), **witness(pending[a], rules)) for a in sorted(undecided)],
                contradictions=[list(a) for a in sorted(conflicts)], constraints=checks)
