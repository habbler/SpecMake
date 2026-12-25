"""Measure the optional SQLite graph projection separately from the legacy scanner."""

from pathlib import Path
import tempfile
import statistics
import time
import sys
import resource

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from implementations.python import project, semantic


def fixture(n):
    rows = []
    for i in range(n):
        base = i - i % 10
        a, b, c, d, e, f, g, h, x, y = [f"Node-{j}" for j in range(base, base + 10)]
        deps = [
            [],
            [a],
            [a],
            [b, c] + ([f"Node-{base - 7}"] if base else []),
            [x],
            [g],
            [f],
            [],
            [],
            [],
        ]
        rows.append(
            dict(id=f"Node-{i}", title=f"n{i}", path="model", digest=str(i), depends=deps[i % 10])
        )
    return rows


def measure(n, mode):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        project.initialize(root, False)
        rows = fixture(n)
        semantic.snapshot(root, rows)
        durations = []
        for i in range(30):
            if mode == "edit":
                rows[-10]["digest"] = f"edit{i}"
            start = time.perf_counter()
            graph = semantic.snapshot(root, rows, cold=mode == "cold")
            durations.append((time.perf_counter() - start) * 1000)
            assert len(graph["nodes"]) == n
        print(
            n,
            mode,
            round(statistics.median(durations), 1),
            round(sorted(durations)[28], 1),
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            flush=True,
        )


if __name__ == "__main__":
    print("nodes mode median_ms p95_ms cumulative_peak_rss_KiB", flush=True)
    for count in (100, 1000, 10000):
        for case in ("cold", "warm", "edit"):
            measure(count, case)
