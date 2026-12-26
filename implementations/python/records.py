"""Reject duplicate keys at every level of an authored JSON object or receipt."""

from __future__ import annotations

if __package__:
    from . import contracts as t
else:
    import contracts as t

import json


def load(path: t.Path) -> t.Record:
    return parse(path, path.read_text("utf8"))


def parse(path: t.Path | str, raw: str | bytes) -> t.Record:
    duplicates = []

    def object_pairs(items: list[tuple[str, object]]) -> t.Record:
        result = {}
        for key, value in items:
            if key in result:
                duplicates.append(key)
            result[key] = value
        return result

    obj = json.loads(raw, object_pairs_hook=object_pairs)
    if duplicates:
        raise ValueError(f"{path}: duplicate keys {duplicates}")
    if not isinstance(obj, dict):
        raise ValueError(f"{path}: expected an object")
    return obj
