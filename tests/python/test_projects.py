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

    def test_tracker_round_trip(self):
        import json
        self.cli("init")
        with (self.root / "specmake.toml").open("a") as out:
            out.write('[github]\nrepository = "org/example"\n')
        (self.area / "specifications/a.md").write_text("## BR-01 Intent\n## ADR-01 Outcome\n")
        folder = self.area / "metadata/obligations"
        folder.mkdir()
        record = dict(title="Balance", kind="decision", escalate=True,
                      cases={"boundary": "One cent"}, question="Allow tolerance?",
                      links={"questions": ["BR-01"]}, targets=["python"])
        path = folder / "OBL-01.json"
        path.write_text(json.dumps(record))
        draft = json.loads(self.cli("github", "preview"))
        self.assertIn("specmake:OBL-01", draft["body"])
        snap = self.root / "sample.json"
        snap.write_text(json.dumps(dict(repository="org/example", issues=[
            dict(number=4, state="closed", body=draft["body"])])))
        command = ("github", "reconcile", "--snapshot", str(snap))
        self.assertIn("review-binding", self.cli(*command))
        (self.area / "metadata/github.json").write_text('{"OBL-01":4}')
        self.assertIn("closed-unresolved", self.cli(*command))
        self.assertIn("org/example#4", self.cli("issues", "BR-01"))
        self.assertIn("OBL-01 -> BR-01", self.cli("impact", "github:4"))
        self.assertFalse(self.cli("unresolved", "--target", "unrelated"))
        record.update(json.loads(self.cli("resolution", "OBL-01", "ADR-01")))
        path.write_text(json.dumps(record))
        self.assertFalse(self.cli("unresolved"))
        self.assertIn("linked", self.cli(*command))

    def test_polyglot_and_custom_format_discovery(self):
        built_in = [
            "src/Ledger.hs",
            "src/Lit.lhs",
            "ledger.cabal",
            "src/lower.shen",
            "klambda/core.kl",
            "runtime/jit.c",
            "runtime/jit.h",
            "src/index.js",
            "src/esm.mjs",
            "src/cjs.cjs",
            "ui/view.jsx",
        ]
        custom = [
            "dsl/posting.rules",
            "ir/chunk.ir",
        ]
        ignored = [
            "dist-newstyle/build.hs",
            ".stack-work/x.hs",
            "build/shen-jit.c",
            "node_modules/pkg/index.js",
            "coverage/out.js",
            "target/debug.c",
            "out/gen.c",
            "custom-cache/skip.rules",
        ]
        for rel in built_in + custom + ignored:
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("raise RuntimeError('must not execute')\n")

        self.cli("init", "--existing")
        found = [line.removeprefix("candidate ") for line in self.cli("discover").splitlines()]
        self.assertEqual(found, sorted(built_in))

        cfg = self.root / "specmake.toml"
        base_cfg = cfg.read_text()
        cfg.write_text(base_cfg.replace(
            'sections = ["specmake-data/specifications/**/*.md"]\n',
            'sections = ["specmake-data/specifications/**/*.md"]\n'
            'extensions = [".rules", ".IR"]\n'
            'ignore = ["custom-cache"]\n',
        ))
        found_custom = [line.removeprefix("candidate ") for line in self.cli("discover").splitlines()]
        self.assertEqual(found_custom, sorted(built_in + custom))

        for bad_line in (
            'extensions = ["dsl"]\n',
            'extensions = ["../x"]\n',
            'ignore = ["a/b"]\n',
            'extension = [".rules"]\n',
        ):
            with self.subTest(bad_line=bad_line.strip()):
                cfg.write_text(base_cfg.replace(
                    'sections = ["specmake-data/specifications/**/*.md"]\n',
                    'sections = ["specmake-data/specifications/**/*.md"]\n' + bad_line,
                ))
                self.cli("discover", status=2)
