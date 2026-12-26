"""Resolve versioned implementation targets separately from rendered reports."""

from __future__ import annotations

import re
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import outputs, project, records, verification
    from .vocabulary import check
else:
    import contracts as t
    import outputs
    import project
    import records
    import verification
    from vocabulary import check


def names(items: list[str], label: str) -> list[str]:
    check(
        isinstance(items, list)
        and items
        and all(isinstance(s, str) and s for s in items)
        and len(set(items)) == len(items),
        f"expected distinct {label}",
    )
    return sorted(items)


def compose(targets: t.Records) -> t.Records:
    check(isinstance(targets, dict), "invalid targets")
    resolved: t.Records = {}
    visiting = set()

    def resolve(name: str) -> t.Record:
        if name in resolved:
            return resolved[name]
        check(name in targets and name not in visiting, f"unknown or circular base target {name}")
        visiting.add(name)
        spec = targets[name]
        check(
            isinstance(spec, dict)
            and set(spec) <= {"extends", "dimensions"}
            and isinstance(spec.get("dimensions"), dict),
            f"invalid target {name}",
        )
        base = spec.get("extends")
        check(base is None or isinstance(base, str), "invalid base")
        dims = {**(resolve(base) if base is not None else {}), **spec["dimensions"]}
        check(
            {"language", "architecture", "persistence"} <= dims.keys()
            and all(isinstance(v, str) and v.strip() for v in dims.values()),
            f"incomplete target {name}",
        )
        visiting.remove(name)
        resolved[name] = dims
        return dims

    for name in targets:
        resolve(name)
    return resolved


def destination(root: t.Path, rel: str) -> t.Path:
    path = project.local(root, rel)
    check(
        Path(rel).as_posix() == rel
        and len(Path(rel).parts) > 1
        and Path(rel).parts[0] in ("src", "lib", "config", "generated", "implementations")
        and not any(p.startswith(".") or p == "__pycache__" for p in Path(rel).parts)
        and "\\" not in rel
        and not rel.endswith(".pyc")
        and (not path.exists() or path.is_file() and path.stat().st_nlink == 1),
        f"protected destination {rel}",
    )
    return path


def resolve(
    root: t.Path,
    rows: t.Rows,
    checks: t.Checks,
    groups: t.Records,
) -> tuple[t.Records, t.Records]:
    cfg, area = project.config(root)
    manifest = project.local(area, "metadata/implementations.json")
    check(
        manifest.is_file(), f"declare writable outputs in {manifest} before using controlled repair"
    )
    policy = records.load(manifest)
    check(
        set(policy) == {"version", "targets", "outputs"}
        and type(policy["version"]) is int
        and policy["version"] == 1
        and isinstance(policy["outputs"], dict),
        "expected implementation manifest version 1",
    )
    targets = compose(policy["targets"])
    paths = {}
    claimed = set()
    protected = {row["path"] for row in rows if not re.fullmatch(r"(SRC|CFG)-[0-9]+", row["id"])}
    protected.update(
        file.relative_to(root).as_posix() for key, file in project.sources(root, cfg) if not key
    )
    protected.update(Path(arg).as_posix() for c in checks.values() for arg in c["cmd"])
    protected.update(p for c in checks.values() for p in c.get("protected", []))
    protected = {p.casefold() for p in protected}
    for key, s in policy["outputs"].items():
        check(
            isinstance(s, dict)
            and {"path", "owners", "axes", "validators"}
            <= s.keys()
            <= {"path", "owners", "axes", "validators", "region"},
            f"invalid output {key}",
        )
        rel = s["path"]
        path = destination(root, rel)
        check(
            not any(
                path.is_relative_to(area / reserved)
                for reserved in ("metadata", "targets", "documentation")
            )
            and path != area / "specmake.toml",
            f"reserved destination {rel}",
        )
        check(
            rel.casefold() not in claimed
            and rel.casefold() not in protected
            and path.as_posix().casefold() not in protected,
            f"protected or conflicting destination {rel}",
        )
        claimed.add(rel.casefold())
        owners = names(s["owners"], "owners")
        axes = names(s["axes"], "axes")
        check(
            "language" in axes
            and all(owner in targets and set(axes) <= targets[owner].keys() for owner in owners),
            f"{key}: unknown owner or axis",
        )
        basis = {a: targets[owners[0]][a] for a in axes}
        for owner in owners:
            for a, value in basis.items():
                check(targets[owner][a] == value, f"{key}: incompatible {a} for {owner}")
        region = s.get("region")
        if "region" in s:
            check(
                len(names(region, "region markers")) == 2 and path.is_file(),
                f"{key}: need two markers and an existing file",
            )
            outside(path.read_bytes(), region)
        validators = names(s["validators"], "validators")
        ids = [r["id"] for r in rows if r["path"] == rel]
        scope = set(ids)
        for v in validators:
            check(v in checks, f"unknown validator {v}")
            c = checks[v]
            scope.update(c["scope"])
            check(
                "claim" in c or any(k.startswith("TEST-") for k in c["scope"]),
                f"{v}: independent test or property required",
            )
            if path.exists():
                check(
                    set(ids).intersection(c["scope"])
                    or rel in c.get("observed", [])
                    or any(path in root.glob(p) for p in c["spec"].get("inputs", [])),
                    f"{v}: does not cover {rel}",
                )
        blockers = sorted(
            k
            for k, g in groups.items()
            if g["state"] != "resolved" and scope.intersection(g["depends"])
        )
        paths[rel] = dict(
            output=key,
            owners=owners,
            dimensions=basis,
            validators=validators,
            region=region,
            subjects=sorted(scope),
            blockers=blockers,
        )
    return targets, paths


def outside(data: bytes, region: list[str]) -> tuple[bytes, bytes]:
    start, end = (s.encode() for s in region)
    head, _, rest = data.partition(start)
    _, sep, tail = rest.partition(end)
    check(
        data.count(start) == data.count(end) == 1 and sep, "ambiguous or missing protected markers"
    )
    return head, tail


def inventory(
    root: t.Path,
    area: t.Path,
    targets: t.Records,
    paths: t.Records,
    patch: t.Patch,
) -> tuple[t.Path, bytes | None, bytes, t.Records]:
    receipt = project.local(area, "metadata/provenance/implementations.json")
    before = outputs.read(receipt)
    old = records.parse(receipt, before) if before is not None else {}
    previous = old.get("outputs", {})
    current = {}
    events = {}
    for rel, item in paths.items():
        data = outputs.read(destination(root, rel))
        prior = previous.get(rel)
        if rel in patch:
            data = patch[rel]
        if data is None:
            continue
        current[rel] = dict(**item, sha256=outputs.sha(data))
        if current[rel] != prior:
            events[rel] = dict(before=prior, after=current[rel])
    for rel in sorted(previous.keys() - paths.keys()):
        data = outputs.read(destination(root, rel))
        state = (
            "missing"
            if data is None
            else "unchanged"
            if outputs.sha(data) == previous[rel]["sha256"]
            else "modified"
        )
        events[rel] = dict(before=previous[rel], after=None, orphan=state)
    return receipt, before, verification.encode(dict(targets=targets, outputs=current)), events
