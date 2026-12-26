"""Repository-local text anchors. A weak match never becomes a binding."""

from __future__ import annotations

if __package__:
    from . import contracts as t
    from . import outputs, project
    from .vocabulary import check
else:
    import contracts as t
    import outputs
    import project
    from vocabulary import check


def span(path: str, raw: bytes, start: int, end: int) -> t.Record:
    before = raw[:start]
    return dict(
        path=path,
        start=start,
        end=end,
        line=before.count(b"\n") + 1,
        column=len(before.split(b"\n")[-1].decode()) + 1,
        digest=outputs.sha(raw[start:end]),
    )


def anchor(root: t.Path, path: str, start: int, end: int) -> t.Record:
    raw = project.local(root, path).read_bytes()
    check(0 <= start < end <= len(raw), "invalid UTF-8 byte interval")
    return dict(
        span(path, raw, start, end),
        text=raw[start:end].decode(),
        prefix=raw[:start].decode()[-32:],
        suffix=raw[end:].decode()[:32],
        role="body",
        ordinal=0,
    )


def resolve(root: t.Path, regions: t.Rows) -> t.Record:
    check(isinstance(regions, list) and regions, "regions must be a nonempty array")
    result, keys = [], set()
    for r in regions:
        check(
            isinstance(r, dict)
            and isinstance(r.get("text"), str)
            and r["text"]
            and isinstance(r.get("role"), str)
            and r["role"]
            and type(r.get("ordinal")) is int
            and r["ordinal"] >= 0
            and isinstance(r.get("path"), str),
            "invalid region",
        )
        key = r["role"], r["ordinal"]
        check(key not in keys, f"duplicate region {key}")
        keys.add(key)
        paths = {project.local(root, r["path"])}
        patterns = r.get("search", [])
        check(isinstance(patterns, list), "search must be an array")
        for pattern in patterns:
            check(isinstance(pattern, str) and pattern, "invalid region search")
            project.local(root, pattern)
            paths.update(root.glob(pattern))
        quote = r["text"].encode()
        candidates, supported = [], []
        prefix, suffix = r.get("prefix", ""), r.get("suffix", "")
        check(isinstance(prefix, str) and isinstance(suffix, str), "invalid context")
        for file in sorted(paths):
            if not file.is_file():
                continue
            path = file.relative_to(root).as_posix()
            raw = project.local(root, path).read_bytes()
            start = raw.find(quote)
            while start >= 0:
                end = start + len(quote)
                candidate = span(path, raw, start, end)
                candidates.append(candidate)
                if (
                    raw[:start].endswith(prefix.encode())
                    and raw[end:].startswith(suffix.encode())
                    and (
                        prefix
                        or suffix
                        or (
                            path == r["path"]
                            and start == r.get("start")
                            and candidate["digest"] == r.get("digest")
                        )
                    )
                ):
                    supported.append(candidate)
                start = raw.find(quote, start + 1)
        if r.get("digest", outputs.sha(quote)) != outputs.sha(quote):
            state = "conflicting"
        elif not candidates:
            state = "missing"
        elif len(supported) == 1 and (len(candidates) == 1 or prefix or suffix):
            state = "resolved"
        else:
            state = "ambiguous"
        result.append(
            dict(
                role=key[0],
                ordinal=key[1],
                resolution=state,
                candidates=candidates,
                selected=supported[0] if state == "resolved" else None,
            )
        )
    result.sort(key=lambda r: (r["ordinal"], r["role"]))
    state = next(
        s
        for s in ("conflicting", "missing", "ambiguous", "resolved")
        if any(r["resolution"] == s for r in result)
    )
    return dict(regions=result, resolution=state)
