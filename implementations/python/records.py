"""Reject duplicate keys at every level of an authored JSON object or receipt."""

import json


def load(path):
    return parse(path, path.read_text("utf8"))


def parse(path, raw):
    duplicates = []

    def object_pairs(items):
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
