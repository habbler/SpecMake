"""Run this repository's tests explicitly and record their observed inputs."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from implementations.python import development, specmake


def fingerprint():
    config = json.loads((ROOT / "metadata/development.json").read_text("utf8"))
    return development.inputs(ROOT, config, specmake.index(ROOT))


class Checks(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = []

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.append(test.id())


if __name__ == "__main__":
    before = fingerprint()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests/python"))
    checks = unittest.TextTestRunner(resultclass=Checks).run(suite)
    if before != fingerprint():
        sys.exit("Inputs changed during verification. Record discarded.")
    result = "passed" if checks.wasSuccessful() and len(checks.passed) == checks.testsRun else "incomplete"
    record = dict(inputs=before, result=result, passed=sorted(checks.passed))
    target = ROOT / "metadata/provenance/tests.json"
    target.write_bytes(specmake.encode(record))
    sys.exit(int(result != "passed"))
