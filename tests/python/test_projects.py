from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from implementations.python.specmake import ROOT


class Projects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.area = self.root / "specmake-data"

    def cli(self, *args, status=0):
        result = subprocess.run([sys.executable, str(ROOT / "implementations/python/specmake.py"),
                                 "--project", str(self.root), *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stdout

    def test_new(self):
        self.cli("init")
        (self.area / "specifications/rules.md").write_text("## BR-01 Intent\nBalance.\n")
        self.cli("check", status=1)
        self.cli("build")
        self.cli("check")
        self.assertIn("1 artifacts", self.cli("index"))
        self.cli("init", "--existing", status=2)
        self.cli("check")

    def test_existing(self):
        source = self.root / "old file.py"
        raw = b"raise RuntimeError('must not execute')\n"
        source.write_bytes(raw)
        self.cli("init", status=2)
        self.cli("init", "--existing")
        self.assertIn("old file.py", self.cli("discover"))
        with (self.root / "specmake.toml").open("a") as out:
            out.write('SRC-01 = "old file.py"\n')
        (self.area / "specifications/obs.md").write_text("## OBS-01 Existing\n## AC-01 Probe\n")
        (self.area / "metadata/dependencies/trace.json").write_text(
            '{"OBS-01":["SRC-01"],"AC-01":["OBS-01"],"SRC-01":["AC-01"]}')
        self.cli("build")
        self.assertIn("../../old%20file.py", (self.area / "documentation/catalog.md").read_text())
        self.assertEqual(self.cli("impact", "SRC-01").splitlines(),
                         ["SRC-01", "SRC-01 -> OBS-01", "SRC-01 -> OBS-01 -> AC-01"])
        self.assertIn("AC-01 -> OBS-01 -> SRC-01", self.cli("explain", "AC-01"))
        self.cli("impact", "UNKNOWN", status=2)
        self.assertEqual(source.read_bytes(), raw)
        source.write_bytes(raw + b"# change\n")
        self.assertIn("inventory.json", self.cli("check", status=1))

    def test_escape(self):
        self.cli("init")
        with (self.root / "specmake.toml").open("a") as out:
            out.write('SRC-01 = "../outside.py"\n')
        self.cli("index", status=2)
