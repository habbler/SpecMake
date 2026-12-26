"""Check the engine and make sure wrong roles trigger the intended diagnostics."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MYPY = [sys.executable, "-m", "mypy", "--strict", "--no-pretty"]


def main() -> int:
    for target in ("3.10", "3.12"):
        print(f"Checking Python {target}", flush=True)
        status = subprocess.run(
            [*MYPY, "--python-version", target, "implementations/python"],
            cwd=ROOT,
            check=False,
        )
        if status.returncode:
            return status.returncode

    fixture = "tests/typing/invalid.py"
    negative = subprocess.run(
        [*MYPY, fixture], cwd=ROOT, text=True, stdout=subprocess.PIPE, check=False
    )
    errors = [line for line in negative.stdout.splitlines() if ": error:" in line]
    expected = (
        ("review_state", "RepairToken", "ReviewToken"),
        ("decide", "other", "claim"),
    )
    if (
        negative.returncode != 1
        or len(errors) != len(expected)
        or not all(
            any(
                line.replace("\\", "/").startswith(fixture + ":")
                and "[arg-type]" in line
                and all(term in line for term in terms)
                for line in errors
            )
            for terms in expected
        )
    ):
        print(negative.stdout, file=sys.stderr)
        print("Expected exactly the token and protocol diagnostics.", file=sys.stderr)
        return 1
    print("Rejected a swapped token and an invalid validator protocol.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
