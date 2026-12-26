"""ARCH-14. Recompute the selected branch from the latest assignments."""

INITIAL = {"A": 7, "B": 7, "switch": True, "complete": True}
ACTIONS = ("A", "B", "switch", "complete")


def observe(history):
    state = INITIAL.copy()
    last_verified = None
    saved = []
    previous = None
    for step, edit in enumerate([None, *history]):
        if edit is not None:
            field, value = edit
            state[field] = value
        branch = "A" if state["switch"] is True else "B"
        value = state[branch]
        reads = ["switch", "exists:" + branch]
        if value is not None:
            reads.append(branch)
        elif state["complete"]:
            value = "absent"
            reads.append("absent")
        else:
            value = "unknown"
        blocked = not state["complete"]
        run = not blocked and value != last_verified
        if not blocked:
            last_verified = value
            saved = reads
        yield dict(
            output=value,
            reads=reads,
            saved=saved,
            blocked=blocked,
            executed=run,
            diagnostic=blocked,
            recheck=step > 0 and (previous != value or value == "unknown"),
        )
        previous = value


def distances(size, edges, reverse, target):
    """Fixed point by repeated full scans. Node zero is the seed."""
    distance = {0: 0}
    for _ in range(size):
        for start, end, scope in edges:
            if scope not in ("*", target):
                continue
            if reverse:
                start, end = end, start
            if start in distance:
                distance[end] = min(distance.get(end, size), distance[start] + 1)
    return distance
