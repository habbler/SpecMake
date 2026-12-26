"""Inputs to reusable projections. Never cache reachability or validation verdicts."""

from __future__ import annotations

import json

if __package__:
    from . import contracts as t
    from . import outputs
else:
    import contracts as t
    import outputs


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def checksum(token: str, text: str) -> str:
    return outputs.sha((token + "\n" + text).encode())


class Memo:
    """Verify inputs and stored bytes together, and prune absent entries on success."""

    def __init__(self, db: t.Connection, version: str, cold: bool, stats: dict[str, int]) -> None:
        self.db = db
        self.version = version
        self.stats = stats
        db.execute(
            "CREATE TABLE IF NOT EXISTS memo (id TEXT PRIMARY KEY, checksum TEXT, value TEXT)"
        )
        self.previous = (
            {}
            if cold
            else {
                key: (seal, text)
                for key, seal, text in db.execute("SELECT id,checksum,value FROM memo")
            }
        )
        if cold:
            db.execute("DELETE FROM memo")
        self.used: set[str] = set()

    def get(self, key: str, inputs: object, compute: t.Callable[[], t.Record]) -> t.Record:
        self.used.add(key)
        token = canonical([self.version, key, inputs])
        seal, text = self.previous.get(key, (None, ""))
        if seal is not None and checksum(token, text) == seal:
            self.stats["reused"] += 1
            cached: t.Record = json.loads(text)
            return cached
        result = compute()
        self.stats["recomputed"] += 1
        text = canonical(result)
        self.db.execute(
            "INSERT OR REPLACE INTO memo VALUES (?,?,?)", (key, checksum(token, text), text)
        )
        return result

    def finish(self) -> None:
        self.db.executemany(
            "DELETE FROM memo WHERE id=?", [(key,) for key in self.previous.keys() - self.used]
        )


def declared(
    root: t.Path,
    rows: t.Rows,
    declarations: t.Records,
    import_nodes: t.Callable[[t.Path, t.Rows, t.Records], t.Records],
    memo: Memo,
) -> t.Records:
    """External regions depend on all matching files, including future matches."""
    sources = {r["id"]: r for r in rows}
    nodes = {}
    for key in sources.keys() | declarations.keys():
        row = sources.get(key)
        extra = {key: declarations[key]} if key in declarations else {}

        def create() -> t.Record:
            return import_nodes(root, [row] if row else [], extra)[key]

        if isinstance(extra.get(key), dict) and "regions" in extra[key]:
            nodes[key] = create()
            memo.stats["recomputed"] += 1
        else:
            nodes[key] = memo.get("node:" + key, [row, extra], create)
    return nodes


def evidence(assessment: t.Record, groups: t.Records) -> t.Record:
    return dict(
        obligations={
            k: dict(state=g["state"], fingerprint=g["fingerprint"], resolution=g["resolution"])
            for k, g in groups.items()
        },
        validators=assessment["validators"],
        suite=assessment["suite"],
        requirements={
            k: {field: r[field] for field in ("stage", "evidence", "review", "token")}
            for k, r in assessment["requirements"].items()
        },
    )
