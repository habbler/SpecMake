"""Run this repository's tests explicitly and record their observed inputs."""
import argparse
import json
from pathlib import Path
import sys
from typing import Sequence
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from implementations.python import development, specmake, test_timings


def fingerprint():
    config = json.loads((ROOT / "metadata/development.json").read_text("utf8"))
    return development.inputs(ROOT, config, specmake.index(ROOT))


class Checks(test_timings.TimedTextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    before = fingerprint()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests/python"))
    verbosity = 2 if args.verbose else 1
    checks = unittest.TextTestRunner(resultclass=Checks, verbosity=verbosity).run(suite)
    test_timings.report_timings(ROOT, checks.timings, scope="full", stream=checks.stream)
    if before != fingerprint():
        sys.exit("Inputs changed during verification. Record discarded.")
    result = "passed" if checks.wasSuccessful() and len(checks.passed) == checks.testsRun else "incomplete"
    record = dict(inputs=before, result=result, passed=sorted(checks.passed))
    target = ROOT / "metadata/provenance/tests.json"
    target.write_bytes(specmake.encode(record))
    return int(result != "passed")


if __name__ == "__main__":
    sys.exit(main())
