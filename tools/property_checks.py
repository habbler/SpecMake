"""Compare bounded histories, replay witnesses or isolate a single engine fault."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.properties.engine import MODELS, difference
from tools.mutation_baseline import FAULTS

DOMAINS = {"P1": "propagation", "E1": "evidence", "R1": "repair"}


def isolate(fault, shrink):
    """Mutate only a disposable copy. The fresh interpreter imports only that engine."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        if base.is_relative_to(ROOT):
            raise ValueError("use a temporary directory outside the checkout")
        for name in (
            "implementations",
            "tests",
            "examples/posting",
            "tools",
            "ontology",
        ):
            shutil.copytree(
                ROOT / name,
                base / name,
                ignore=shutil.ignore_patterns("__pycache__", ".build"),
            )
        module, old, new = FAULTS[fault]
        path = base / "implementations/python" / (module + ".py")
        source = path.read_text("utf8")
        if source.count(old) != 1:
            raise ValueError(f"{fault}: expected one mutation site")
        path.write_text(source.replace(old, new), encoding="utf8")
        domain = DOMAINS[fault]
        if shrink:
            code = f"from tests.properties.generated import minimize; result = minimize({domain!r})"
        else:
            actions = fixture(fault)["actions"]
            code = f"from tests.properties.engine import difference; result = difference({domain!r}, {actions!r})"
        run = subprocess.run(
            [sys.executable, "-c", code + "; import json; print(json.dumps(result))"],
            cwd=base,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if run.returncode:
            raise RuntimeError(run.stderr)
        return json.loads(run.stdout)


def fixture(fault):
    return json.loads(
        (ROOT / "tests/counterexamples" / (fault + ".json")).read_text("utf8")
    )


def replay(fault):
    case = fixture(fault)
    domain = DOMAINS[fault]
    if (
        case["version"] != 1
        or case["fault"] != fault
        or case["step"] != len(case["actions"])
    ):
        raise AssertionError("fixture does not match model")
    clean = difference(domain, case["actions"])
    if clean:
        raise AssertionError(clean)
    observed = isolate(fault, False)
    if observed is None or json.dumps(
        {k: case[k] for k in observed}, sort_keys=True
    ) != json.dumps(observed, sort_keys=True):
        raise AssertionError((case, observed))
    print(f"{fault}: control passed, fault detected at step {case['step']}")


def main():
    os.environ.setdefault(
        "HYPOTHESIS_STORAGE_DIRECTORY", str(ROOT / ".build/hypothesis")
    )
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--shrink", choices=DOMAINS)
    mode.add_argument("--examples", type=int, default=100)
    args = parser.parse_args()
    if args.replay:
        for fault in DOMAINS:
            replay(fault)
    elif args.shrink:
        print(json.dumps(isolate(args.shrink, True), indent=2))
    else:
        if args.examples < 1:
            parser.error("--examples must be positive")
        from tests.properties.generated import generate

        for domain in [*MODELS, "graph"]:
            start = time.monotonic()
            generate(domain, args.examples)
            print(
                f"{domain}: passed, budget {args.examples}, {time.monotonic() - start:.1f}s",
                flush=True,
            )


if __name__ == "__main__":
    main()
