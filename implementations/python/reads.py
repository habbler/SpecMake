"""Pure, versioned read expressions. Only the selected branch is observed."""

from __future__ import annotations

from fnmatch import fnmatchcase
from graphlib import CycleError, TopologicalSorter

if __package__:
    from . import contracts as t
    from . import observations, vocabulary
    from .vocabulary import check, name
else:
    import contracts as t
    import observations
    import vocabulary
    from vocabulary import check, name


def dependencies(expr: t.Record, schema: t.Record) -> set[str]:
    check(isinstance(expr, dict), "expected a read expression")
    keys = set(expr)
    if keys == {"if", "equals", "then", "else"}:
        return set().union(*(dependencies(expr[k], schema) for k in ("if", "then", "else")))
    if keys == {"query"} and name(expr["query"]):
        return {expr["query"]}
    if keys == {"node", "property"} and name(expr["node"]) and isinstance(expr["property"], str):
        check("@" in expr["property"], "version the property selector")
    elif keys == {"members"}:
        scope = expr["members"]
        check(
            isinstance(scope, dict)
            and set(scope) <= {"kind", "path", "scope"}
            and name(scope.get("kind"))
            and scope["kind"] in schema["parents"]
            and isinstance(scope.get("path", "*"), str)
            and scope.get("scope", "instances") in ("instances", "definitions", "all"),
            "invalid membership selector",
        )
    elif not (
        len(keys) == 1 and keys <= {"exists", "environment"} and name(next(iter(expr.values())))
    ):
        raise ValueError(f"unknown read expression {sorted(keys)}")
    return set()


def evaluate(config: t.Record, graph: t.Record, schema: t.Record) -> dict[str, t.Query]:
    queries = config.get("reads", {})
    env = config.get("environment", {})
    check(
        isinstance(queries, dict) and isinstance(env, dict), "reads and environment must be objects"
    )
    reg_nodes = vocabulary.registry_nodes(graph)
    instance_nodes: t.Records = graph["nodes"]
    nodes, _ = vocabulary.view(graph)
    schedule = {}
    for key, definition in queries.items():
        check(
            name(key)
            and isinstance(definition, dict)
            and set(definition) == {"consumer", "version", "target", "select"}
            and all(
                isinstance(definition[k], str) and definition[k]
                for k in ("consumer", "version", "target")
            )
            and definition["consumer"] in nodes,
            f"invalid read {key} or missing consumer",
        )
        deps = dependencies(definition["select"], schema)
        check(deps <= queries.keys(), f"{key}: unknown queries {sorted(deps - queries.keys())}")
        schedule[key] = sorted(deps)
    for key, prerequisites in schedule.items():
        for dep in prerequisites:
            check(
                queries[dep]["target"] in ("*", queries[key]["target"]),
                f"{key}: incompatible target for {dep}",
            )
    try:
        order = list(TopologicalSorter(schedule).static_order())
    except CycleError as exc:
        raise ValueError(f"cyclic read definitions {exc.args[1]}") from exc

    by_kind = {}
    results: dict[str, t.Query] = {}
    for key in order:
        definition = queries[key]
        active: list[t.ActiveRead] = []

        def value(expr: t.Record) -> t.Observation:
            if "if" in expr:
                condition = value(expr["if"])
                if condition["state"] != "known":
                    return dict(state="unknown", reason="unknown branch condition")
                return value(
                    expr[
                        "then" if observations.same(condition["value"], expr["equals"]) else "else"
                    ]
                )
            unknown = None
            result: object = None
            observed: t.Observation
            if "query" in expr:
                other = results[expr["query"]]
                observed = other["output"]
                active.append(dict(selector=expr, observation=observed))
                return observed
            if "environment" in expr:
                if expr["environment"] not in env:
                    unknown = "undeclared environment input"
                else:
                    result = env[expr["environment"]]
            elif "members" in expr:
                scope = expr["members"]
                kind = scope["kind"]
                member_scope = scope.get("scope", "instances")
                cache_key = (member_scope, kind)
                if cache_key not in by_kind:
                    pool = (
                        instance_nodes
                        if member_scope == "instances"
                        else reg_nodes
                        if member_scope == "definitions"
                        else nodes
                    )
                    by_kind[cache_key] = [
                        (k, n)
                        for k, n in pool.items()
                        if vocabulary.subtype(schema, n["kind"], kind)
                        and n.get("resolution") != "retired"
                    ]
                candidates = by_kind[cache_key]
                result = sorted(
                    k
                    for k, n in candidates
                    if "path" not in scope or any(fnmatchcase(p, scope["path"]) for p in paths(n))
                )
                if graph["diagnostics"] or any(
                    n.get("resolution", "resolved") != "resolved" for _, n in candidates
                ):
                    unknown = "incomplete collection"
            else:
                target_key = expr.get("node", expr.get("exists"))
                node = nodes.get(target_key) if isinstance(target_key, str) else None
                if "exists" in expr and not node and not graph["diagnostics"]:
                    result = False
                elif node is None or node.get("resolution", "resolved") != "resolved":
                    unknown = "missing or unresolved subject"
                elif "exists" in expr:
                    result = True
                else:
                    result = observations.projection(node, expr["property"])
                    if result is None:
                        unknown = "unavailable property"
            observed = (
                dict(state="unknown", reason=unknown)
                if unknown
                else dict(state="known", value=result)
            )
            active.append(dict(selector=expr, observation=observed))
            return observed

        output = value(definition["select"])
        results[key] = dict(definition=definition, active=active, output=output)
    return results


def paths(node: t.Record) -> t.Iterator[str]:
    if node.get("path"):
        yield node["path"]
    if node.get("location"):
        yield node["location"]["path"]
    for region in node.get("regions", []):
        if region["selected"]:
            yield region["selected"]["path"]
