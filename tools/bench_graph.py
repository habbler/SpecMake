"""Linux NFR-04 projection measurements. Run each cell in a separate process."""

from pathlib import Path
import json
import resource
import statistics
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from implementations.python import project, semantic


def fixture(n):
    nodes, edges, reads = {}, [], {}
    for i in range(n // 10):
        prefix = f"Group{i}."
        for name in "ABCDEFGHXY":
            nodes[prefix + name] = dict(
                kind="Implementation" if name in "FG" else "Artifact",
                title=name,
                properties={"body@1": 0},
            )
        for src, dst, prop in [
            ("B", "A", "title"),
            ("C", "A", "body"),
            ("D", "B", "whole"),
            ("D", "C", "whole"),
            ("F", "G", "whole"),
            ("G", "F", "whole"),
        ]:
            edges.append(link(prefix + src, prefix + dst, prop))
        if i:
            edges.append(link(prefix + "D", f"Group{i - 1}.D", "whole"))
        reads[prefix + "members"] = dict(
            consumer=prefix + "E",
            target="*",
            version="1",
            select={"members": {"kind": "Function", "path": f"group{i}/*"}},
        )
    return dict(version="1", nodes=nodes, edges=edges, reads=reads)


def link(src, dst, prop):
    return dict(
        id=src + ":" + dst,
        source=src,
        target=dst,
        property=prop + "@1",
        relation="calls" if src.endswith((".F", ".G")) else "depends_on",
        context={},
        origin="authored",
        standing="accepted",
        basis={"example": "EX-04"},
    )


def bytes_read():
    return int(Path("/proc/self/io").read_text().splitlines()[0].split()[1])


def measure(n, mode):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        project.initialize(root, False)
        data = fixture(n)
        path = root / "specmake-data/metadata/semantic.json"
        path.write_text(json.dumps(data))
        semantic.snapshot(root, [])
        samples = []
        for i in range(30):
            if mode == "edit":
                data["nodes"][f"Group{n // 10 - 1}.A"]["properties"]["body@1"] = i + 1
                path.write_text(json.dumps(data))
            stats = {}
            prior = bytes_read()
            start = time.perf_counter()
            graph = semantic.snapshot(root, [], cold=mode == "cold", stats=stats)
            elapsed = (time.perf_counter() - start) * 1000
            samples.append(
                [
                    elapsed,
                    bytes_read() - prior,
                    stats["recomputed"],
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                ]
            )
            assert len(graph["nodes"]) == n and graph["generation"] == "complete"
            assert stats["recomputed"] == {"cold": n, "warm": 0, "edit": 1}[mode]
            del graph
        print(
            n,
            mode,
            *[f"{statistics.median(c):.1f}/{sorted(c)[28]:.1f}" for c in zip(*samples)],
            flush=True,
        )


if __name__ == "__main__":
    if len(sys.argv) > 1:
        measure(int(sys.argv[1]), sys.argv[2])
    else:
        print("nodes mode ms rchar recomputed_nodes process_peak_KiB (median/p95)", flush=True)
        for count in (100, 1000, 10000):
            for case in ("cold", "warm", "edit"):
                subprocess.run([sys.executable, __file__, str(count), case], check=True)
