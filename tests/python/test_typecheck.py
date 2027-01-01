"""Independent checks for the pinned typing launcher."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from implementations.python import agents, guidance
from tools import typecheck

ROOT = Path(__file__).resolve().parents[2]
PINS = (("mypy", "2.5.0"), ("tomli", "2.5.0"))
CHECKER_OK = (
    "Checking Python 3.10\n"
    "Checking Python 3.12\n"
    "Rejected a swapped token and an invalid validator protocol.\n"
)


def completed(argv, code=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(list(argv), code, stdout, stderr)


class Typecheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "tools").mkdir()
        (self.root / "tools/check_types.py").write_text("pass\n")
        (self.root / "requirements-typing.txt").write_text(
            "mypy==2.5.0\n# comment\ntomli==2.5.0\n"
        )
        self.host = self.root / "host312"
        self.host.write_text("#!/bin/sh\n")
        self.host.chmod(0o755)
        self.current = self.root / "current314"
        self.current.write_text("#!/bin/sh\n")
        self.current.chmod(0o755)
        self.env = self.root / ".build/typing"
        self.env_python = self.env / "bin/python"

    def marker(self, *, status="complete", pins=PINS, host=None):
        self.env.mkdir(parents=True, exist_ok=True)
        data = {
            "version": 1,
            "owner": "specmake-typecheck",
            "root": str(self.root),
            "status": status,
            "pins": [[name, version] for name, version in pins],
            "host": str(host or self.host),
        }
        (self.env / ".specmake-typing.json").write_text(json.dumps(data))

    def healthy_env(self, *, host=None):
        self.marker(host=host)
        self.env_python.parent.mkdir(parents=True, exist_ok=True)
        self.env_python.write_text("#!/bin/sh\n")
        self.env_python.chmod(0o755)

    def versions(self, mapping):
        def probe(command):
            key = tuple(str(part) for part in command)
            value = mapping.get(key)
            if value is None:
                value = mapping.get(str(command[0]))
            return value
        return probe

    def pins_for(self, mapping=None):
        mapping = mapping or {}

        def probe(command, pins):
            key = str(command[0])
            values = mapping.get(key, {name: version for name, version in pins})
            return {name: values.get(name) for name, _ in pins}
        return probe

    def invoke(self, args=(), *, versions=None, pins=None, run=None, environ=None,
               current=None, path_host=None, uv_host=None):
        versions = versions or {str(self.host): (3, 12, 16), str(self.env_python): (3, 12, 16)}
        outputs = []
        calls = []

        def default_run(argv, *, cwd, env=None, timeout=None):
            if len(argv) > 2 and argv[1:3] == ["-m", "venv"]:
                env_dir = Path(argv[3])
                (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                python = env_dir / "bin/python"
                python.write_text("#!/bin/sh\n")
                python.chmod(0o755)
                return completed(argv)
            if len(argv) > 2 and argv[1:3] == ["-m", "pip"]:
                return completed(argv)
            if len(argv) > 1 and str(argv[1]).endswith("tools/check_types.py"):
                return completed(argv, 0, CHECKER_OK)
            raise AssertionError(f"unexpected subprocess: {argv}")

        runner = run or default_run

        def wrapped_run(argv, *, cwd, env=None, timeout=None):
            calls.append(([str(x) for x in argv], str(cwd)))
            return runner(argv, cwd=cwd, env=env, timeout=timeout)

        with (
            mock.patch.object(typecheck, "probe_version", side_effect=self.versions(versions)),
            mock.patch.object(typecheck, "probe_pins", side_effect=pins or self.pins_for()),
            mock.patch.object(typecheck, "run_process", side_effect=wrapped_run),
            mock.patch.object(typecheck, "current_command", return_value=(str(current or self.current),)),
            mock.patch.object(typecheck, "find_path_host", return_value=path_host),
            mock.patch.object(typecheck, "find_uv_host", return_value=uv_host),
        ):
            out = io.StringIO()
            err = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = typecheck.main(list(args), root=self.root, environ=environ or {})
        outputs.append((out.getvalue(), err.getvalue()))
        return code, outputs[0][0], outputs[0][1], calls

    def test_precedence_and_environment_boundaries(self):
        self.assertEqual(typecheck.parse_requirements(self.root / "requirements-typing.txt"), PINS)
        bad = self.root / "bad.txt"
        for text in (
            "mypy>=2.5\n",
            "mypy==2.5.0 # inline\n",
            "-r other.txt\n",
            "mypy==2.5.0\ntomli==2.5.0 --hash=sha256:abc\n",
            "mypy @ https://example.invalid/mypy.whl\n",
        ):
            with self.subTest(text=text):
                bad.write_text(text)
                with self.assertRaises(typecheck.SetupBlocked):
                    typecheck.parse_requirements(bad)

        # Invalid explicit path fails closed even when an owned healthy environment exists.
        self.healthy_env()
        code, out, _, calls = self.invoke(["--python", str(self.root / "missing")])
        self.assertNotEqual(code, 0)
        self.assertIn("setup blocked", out)
        self.assertIn("explicit", out.lower())
        self.assertEqual(calls, [])

        # Healthy owned environment is preferred over current, PATH and uv hosts.
        code, out, _, calls = self.invoke()
        self.assertEqual(code, 0)
        self.assertIn("reused", out)
        self.assertEqual([argv for argv, _ in calls], [[str(self.env_python), "tools/check_types.py"]])

        # A 3.14 default plus an explicit 3.12 path selects the explicit host.
        shutil.rmtree(self.env)
        seen = []

        def run(argv, *, cwd, env=None, timeout=None):
            seen.append([str(x) for x in argv])
            if argv[1:3] == ["-m", "venv"]:
                env_dir = Path(argv[3])
                (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                (env_dir / "bin/python").write_text("#!/bin/sh\n")
                return completed(argv)
            if argv[1:3] == ["-m", "pip"]:
                return completed(argv)
            return completed(argv, 0, CHECKER_OK)

        code, out, _, _ = self.invoke(
            ["--python", str(self.host)],
            versions={str(self.host): (3, 12, 16), str(self.current): (3, 14, 4)},
            run=run,
        )
        self.assertEqual(code, 0)
        self.assertTrue(seen and seen[0][0] == str(self.host) and "-m" in seen[0])
        self.assertIn("created", out)

        # Missing host is setup blocked with actionable uv and explicit path recovery.
        shutil.rmtree(self.env)
        code, out, _, calls = self.invoke(
            versions={str(self.current): (3, 14, 4)},
            current=self.current,
        )
        self.assertNotEqual(code, 0)
        self.assertIn("setup blocked", out)
        self.assertIn("uv python install 3.12", out)
        self.assertIn("--python", out)
        self.assertEqual(calls, [])

        # Symlink, escaping and unowned environments are rejected without mutation.
        outside = self.root / "outside"
        outside.mkdir()
        (self.env.parent).mkdir(exist_ok=True)
        self.env.symlink_to(outside, target_is_directory=True)
        code, out, _, calls = self.invoke(["--python", str(self.host)])
        self.assertNotEqual(code, 0)
        self.assertIn("symlink", out.lower())
        self.assertEqual(calls, [])
        self.env.unlink()
        self.env.mkdir(parents=True)
        (self.env / "keep").write_text("user")
        code, out, _, calls = self.invoke(["--python", str(self.host)])
        self.assertNotEqual(code, 0)
        self.assertIn("unowned", out.lower())
        self.assertNotIn("separate environment", out.lower())
        self.assertEqual((self.env / "keep").read_text(), "user")
        self.assertEqual(calls, [])
        escaped = self.root / "escaped"
        escaped.mkdir()
        with self.assertRaises(typecheck.SetupBlocked) as caught:
            typecheck.validate_env_location(escaped, self.root)
        self.assertIn("escapes", str(caught.exception))
        shutil.rmtree(self.env)
        shutil.rmtree(self.env.parent)
        outside_build = self.root / "outside-build"
        (outside_build / "typing").mkdir(parents=True)
        self.env.parent.symlink_to(outside_build, target_is_directory=True)
        code, out, _, calls = self.invoke(["--python", str(self.host)])
        self.assertNotEqual(code, 0)
        self.assertIn("symlink", out.lower())
        self.assertEqual(calls, [])
        self.assertFalse((outside_build / "typing" / ".specmake-typing.json").exists())

    def test_setup_reuse_drift_offline_and_lock(self):
        # Cold setup writes a complete marker, installs pins and runs checker.
        code, out, _, calls = self.invoke(
            ["--python", str(self.host)],
            pins=self.pins_for({str(self.env_python): {"mypy": "2.5.0", "tomli": "2.5.0"}}),
        )
        self.assertEqual(code, 0)
        self.assertEqual([argv[1:3] for argv, _ in calls[:2]], [["-m", "venv"], ["-m", "pip"]])
        self.assertEqual(calls[2][0], [str(self.env_python), "tools/check_types.py"])
        marker = json.loads((self.env / ".specmake-typing.json").read_text())
        self.assertEqual(marker["status"], "complete")
        self.assertEqual(marker["pins"], [["mypy", "2.5.0"], ["tomli", "2.5.0"]])
        self.assertIn("created", out)
        self.assertIn("Host: Python 3.12.16", out)
        self.assertIn("Checker: mypy 2.5.0", out)

        # Warm healthy offline reuse executes only the checker, with no installer.
        def checker_only(argv, *, cwd, env=None, timeout=None):
            self.assertEqual([str(x) for x in argv], [str(self.env_python), "tools/check_types.py"])
            return completed(argv, 0, CHECKER_OK)

        code, out, _, calls = self.invoke(["--offline"], run=checker_only)
        self.assertEqual(code, 0)
        self.assertIn("reused", out)
        self.assertEqual(len(calls), 1)

        # Wrong installed version or missing tomli triggers owned repair in normal mode.
        for installed in (
            {"mypy": "2.5.1", "tomli": "2.5.0"},
            {"mypy": "2.5.0", "tomli": None},
        ):
            with self.subTest(installed=installed):
                self.healthy_env()
                state = {"good": False}

                def changing_pins(command, pins, values=installed, flags=state):
                    if flags["good"]:
                        return {name: version for name, version in pins}
                    return {name: values.get(name) for name, _ in pins}

                def repairing_run(argv, *, cwd, env=None, timeout=None, flags=state):
                    if argv[1:3] == ["-m", "venv"]:
                        env_dir = Path(argv[3])
                        (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                        (env_dir / "bin/python").write_text("#!/bin/sh\n")
                        return completed(argv)
                    if argv[1:3] == ["-m", "pip"]:
                        flags["good"] = True
                        return completed(argv)
                    return completed(argv, 0, CHECKER_OK)

                code, out, _, calls = self.invoke(
                    ["--python", str(self.host)],
                    pins=changing_pins,
                    run=repairing_run,
                )
                self.assertEqual(code, 0)
                self.assertEqual([argv[1:3] for argv, _ in calls[:2]], [["-m", "venv"], ["-m", "pip"]])
                self.assertEqual(json.loads((self.env / ".specmake-typing.json").read_text())["status"], "complete")

        # Changed requirements: normal mode recreates; offline fails without installer.
        self.healthy_env()
        (self.root / "requirements-typing.txt").write_text("mypy==2.5.1\ntomli==2.5.0\n")
        code, out, _, calls = self.invoke(["--offline"])
        self.assertNotEqual(code, 0)
        self.assertIn("setup blocked", out)
        self.assertEqual(calls, [])
        self.assertEqual((self.env / ".specmake-typing.json").exists(), True)
        code, out, _, calls = self.invoke(["--python", str(self.host)])
        self.assertEqual(code, 0)
        self.assertEqual([argv[1:3] for argv, _ in calls[:2]], [["-m", "venv"], ["-m", "pip"]])
        self.assertEqual(calls[2][0], [str(self.env_python), "tools/check_types.py"])
        marker = json.loads((self.env / ".specmake-typing.json").read_text())
        self.assertEqual(marker["status"], "complete")
        self.assertEqual(marker["pins"], [["mypy", "2.5.1"], ["tomli", "2.5.0"]])
        self.assertIn("created", out)

        # Interrupted install leaves no complete marker and preserves installer code.
        (self.root / "requirements-typing.txt").write_text(
            "mypy==2.5.0\n# comment\ntomli==2.5.0\n"
        )
        shutil.rmtree(self.env)

        def failing_pip(argv, *, cwd, env=None, timeout=None):
            if argv[1:3] == ["-m", "venv"]:
                env_dir = Path(argv[3])
                (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                (env_dir / "bin/python").write_text("#!/bin/sh\n")
                return completed(argv)
            if argv[1:3] == ["-m", "pip"]:
                return completed(argv, 7, "installer failed\n", "")
            raise AssertionError(argv)

        code, out, _, _ = self.invoke(["--python", str(self.host)], run=failing_pip)
        self.assertEqual(code, 7)
        self.assertIn("setup blocked", out)
        marker = json.loads((self.env / ".specmake-typing.json").read_text())
        self.assertEqual(marker["status"], "incomplete")

        # Recovery from interrupted setup based on actual health.
        code, out, _, calls = self.invoke(
            ["--python", str(self.host)],
            pins=self.pins_for({str(self.env_python): {"mypy": "2.5.0", "tomli": "2.5.0"}}),
        )
        self.assertEqual(code, 0)
        self.assertEqual([argv[1:3] for argv, _ in calls[:2]], [["-m", "venv"], ["-m", "pip"]])

        # Exclusive setup lock rejects a concurrent owner and succeeds after release.
        with typecheck.setup_lock(self.root, timeout=1):
            with self.assertRaises(typecheck.SetupBlocked):
                with typecheck.setup_lock(self.root, timeout=0.05):
                    pass
        with typecheck.setup_lock(self.root, timeout=0.05):
            pass

    def test_checker_argv_order_status_and_unrun_targets(self):
        # Cold setup exact argv order.
        calls = []

        def run(argv, *, cwd, env=None, timeout=None):
            calls.append(([str(x) for x in argv], str(cwd)))
            if argv[1:3] == ["-m", "venv"]:
                env_dir = Path(argv[3])
                (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                (env_dir / "bin/python").write_text("#!/bin/sh\n")
                return completed(argv)
            if argv[1:3] == ["-m", "pip"]:
                return completed(argv)
            if str(argv[1]).endswith("tools/check_types.py"):
                return completed(argv, 0, CHECKER_OK)
            raise AssertionError(argv)

        code, _, _, _ = self.invoke(
            ["--python", str(self.host)],
            pins=self.pins_for({str(self.env_python): {"mypy": "2.5.0", "tomli": "2.5.0"}}),
            run=run,
        )
        self.assertEqual(code, 0)
        self.assertEqual(calls[0][0], [str(self.host), "-m", "venv", str(self.env)])
        self.assertEqual(
            calls[1][0],
            [str(self.env_python), "-m", "pip", "install", "--disable-pip-version-check",
             "-r", str(self.root / "requirements-typing.txt")],
        )
        self.assertEqual(calls[2], ([str(self.env_python), "tools/check_types.py"], str(self.root)))

        # Checker failures preserve exit status and report unrun targets/fixture.
        self.healthy_env()
        cases = [
            ("Checking Python 3.10\n", "mypy error\n", 1, "Python 3.12", "negative fixture", "typecheck failed"),
            ("Checking Python 3.10\nChecking Python 3.12\n", "mypy error\n", 2, "Python 3.12", "negative fixture", "typecheck failed"),
            ("Checking Python 3.10\nChecking Python 3.12\n", "Expected exactly the token and protocol diagnostics.\n", 1, "negative fixture", None, "typecheck failed"),
        ]
        for stdout, stderr, rc, failed, unrun, status in cases:
            with self.subTest(rc=rc, stdout=stdout):
                code, out, _, calls = self.invoke(
                    run=lambda argv, *, cwd, env=None, timeout=None, s=stdout, e=stderr, r=rc: completed(argv, r, s, e)
                )
                self.assertEqual(code, rc)
                self.assertIn(status, out)
                self.assertIn(failed, out)
                if unrun:
                    self.assertIn("unrun", out.lower())
                    self.assertIn(unrun, out)
                self.assertEqual(len(calls), 1)

        # Setup failures preserve installer status, sanitize credentials and do not run checker.
        shutil.rmtree(self.env)

        def denied(argv, *, cwd, env=None, timeout=None):
            if argv[1:3] == ["-m", "venv"]:
                env_dir = Path(argv[3])
                (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                (env_dir / "bin/python").write_text("#!/bin/sh\n")
                return completed(argv)
            if argv[1:3] == ["-m", "pip"]:
                return completed(argv, 9, "https://user:secret@example.invalid/simple\n", "")
            raise AssertionError("checker must not run after installer failure")

        code, out, err, _ = self.invoke(["--python", str(self.host)], run=denied)
        self.assertEqual(code, 9)
        self.assertIn("setup blocked", out)
        self.assertNotIn("secret", out + err)
        self.assertIn("unrun", out.lower())
        marker = json.loads((self.env / ".specmake-typing.json").read_text())
        self.assertNotEqual(marker["status"], "complete")

        # Missing venv interpreter and missing pip are setup failures.
        shutil.rmtree(self.env)

        def no_python(argv, *, cwd, env=None, timeout=None):
            if argv[1:3] == ["-m", "venv"]:
                return completed(argv)
            raise AssertionError(argv)

        code, out, _, _ = self.invoke(["--python", str(self.host)], run=no_python)
        self.assertNotEqual(code, 0)
        self.assertIn("setup blocked", out)

        shutil.rmtree(self.env)

        def no_pip(argv, *, cwd, env=None, timeout=None):
            if argv[1:3] == ["-m", "venv"]:
                env_dir = Path(argv[3])
                (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                (env_dir / "bin/python").write_text("#!/bin/sh\n")
                return completed(argv)
            if argv[1:3] == ["-m", "pip"]:
                return completed(argv, 1, "No module named pip\n", "")
            raise AssertionError(argv)

        code, out, _, _ = self.invoke(["--python", str(self.host)], run=no_pip)
        self.assertNotEqual(code, 0)
        self.assertIn("setup blocked", out)

        # Cold offline fails promptly with actionable nonzero, no installer.
        shutil.rmtree(self.env)
        code, out, _, calls = self.invoke(["--python", str(self.host), "--offline"])
        self.assertNotEqual(code, 0)
        self.assertIn("setup blocked", out)
        self.assertIn("offline", out.lower())
        self.assertEqual(calls, [])

        # Explicit local wheelhouse allows offline install with --no-index.
        wheelhouse = self.root / "wheelhouse"
        wheelhouse.mkdir()
        offline_calls = []

        def wheel_run(argv, *, cwd, env=None, timeout=None):
            offline_calls.append([str(x) for x in argv])
            if argv[1:3] == ["-m", "venv"]:
                env_dir = Path(argv[3])
                (env_dir / "bin").mkdir(parents=True, exist_ok=True)
                (env_dir / "bin/python").write_text("#!/bin/sh\n")
                return completed(argv)
            if argv[1:3] == ["-m", "pip"]:
                return completed(argv)
            return completed(argv, 0, CHECKER_OK)

        code, out, _, _ = self.invoke(
            ["--python", str(self.host), "--offline"],
            environ={"PIP_FIND_LINKS": str(wheelhouse)},
            pins=self.pins_for({str(self.env_python): {"mypy": "2.5.0", "tomli": "2.5.0"}}),
            run=wheel_run,
        )
        self.assertEqual(code, 0)
        pip_argv = next(argv for argv in offline_calls if argv[1:3] == ["-m", "pip"])
        self.assertIn("--no-index", pip_argv)

        shutil.rmtree(self.env)
        offline_calls.clear()
        code, out, _, _ = self.invoke(
            ["--python", str(self.host), "--offline"],
            environ={"SPECMAKE_TYPING_WHEELHOUSE": str(wheelhouse)},
            pins=self.pins_for({str(self.env_python): {"mypy": "2.5.0", "tomli": "2.5.0"}}),
            run=wheel_run,
        )
        self.assertEqual(code, 0)
        pip_argv = next(argv for argv in offline_calls if argv[1:3] == ["-m", "pip"])
        self.assertIn("--no-index", pip_argv)
        self.assertEqual(pip_argv[pip_argv.index("--find-links") + 1], str(wheelhouse))

        for name, value in (
            ("SPECMAKE_TYPING_WHEELHOUSE", "https://example.invalid/wheels"),
            ("PIP_FIND_LINKS", "https://example.invalid/wheels"),
            ("SPECMAKE_TYPING_WHEELHOUSE", str(self.root / "missing-wheelhouse")),
        ):
            with self.subTest(name=name, value=value):
                shutil.rmtree(self.env, ignore_errors=True)
                code, out, _, calls = self.invoke(
                    ["--python", str(self.host), "--offline"],
                    environ={name: value},
                    pins=self.pins_for({str(self.env_python): {"mypy": "2.5.0", "tomli": "2.5.0"}}),
                    run=lambda *args, **kwargs: self.fail("offline setup must not invoke a subprocess"),
                )
                self.assertNotEqual(code, 0)
                self.assertIn("setup blocked", out)
                self.assertIn("local", out.lower())
                self.assertIn("offline", out.lower())
                self.assertEqual(calls, [])
                self.assertFalse(self.env.exists())

    def test_guidance_boundary_and_coverage(self):
        self.assertEqual(guidance.violations(ROOT), [])
        pack = json.loads((ROOT / "implementations/python/workflows.json").read_text())
        installed = dict(agents.procedures(pack, "Use the project's configured checker.", "generic", ""))
        for role in ("implement", "verify", "prepare-pull-request"):
            text = installed["specmake-" + role].decode()
            self.assertIn("python3 tools/typecheck.py", text)
            self.assertIn("SpecMake framework checkout only", text)
            self.assertIn("consumer projects keep their own configured checkers", text)
        for path in ("AGENTS.md", "CONTRIBUTING.md", ".github/pull_request_template.md"):
            text = (ROOT / path).read_text()
            self.assertIn("python3 tools/typecheck.py", text)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / ".agents/skills", root / ".agents/skills")
            for path in ("metadata/development.json", "implementations/python/workflows.json", "pyproject.toml"):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT / path, root / path)
            self.assertEqual(guidance.violations(root), [])
            guide = root / ".agents/skills/implement/SKILL.md"
            guide.write_text(guide.read_text().replace("python3 tools/typecheck.py", "python3 tools/other.py"))
            self.assertIn("FR-78", str(guidance.violations(root)))
            contract = root / ".agents/skills/verify/contract.json"
            spec = json.loads(contract.read_text())
            spec["requires"].remove("FR-78")
            contract.write_text(json.dumps(spec))
            self.assertIn("FR-78: unknown", str(guidance.violations(root)))

    def test_no_implicit_provisioning(self):
        for path in (ROOT / "implementations/python").glob("*.py"):
            text = path.read_text()
            self.assertNotIn("tools/typecheck.py", text, path)
            self.assertNotIn("requirements-typing.txt", text, path)
        hook = (ROOT / ".githooks/pre-commit").read_text()
        self.assertNotIn("typecheck.py", hook)
        config = (ROOT / "specmake.toml").read_text()
        self.assertNotIn("typecheck.py", config)
        self.assertNotIn("requirements-typing.txt", config)
        # Installed consumer procedures carry only the explicitly framework-scoped note.
        pack = json.loads((ROOT / "implementations/python/workflows.json").read_text())
        installed = dict(agents.procedures(pack, "Use the project's configured checker.", "generic", ""))
        for role in ("implement", "verify", "prepare-pull-request"):
            text = installed["specmake-" + role].decode()
            self.assertIn("SpecMake framework checkout only", text)
            self.assertNotIn("automatically install", text.lower())
        # A disposable consumer project gets its own guidance without framework provisioning.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            from implementations.python import project
            project.initialize(root, False)
            (root / "AGENTS.md").write_text("Keep local rules\n")
            config = root / "specmake.toml"
            with config.open("a") as out:
                out.write('[agents]\nlanguage="python"\nguidance="AGENTS.md"\n')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(agents.run(root, "init"), 0)
            guide = (root / ".agents/skills/specmake-implement/SKILL.md").read_text()
            self.assertIn("SpecMake framework checkout only", guide)
            self.assertIn("Use the project's Python environment", guide)
            self.assertFalse((root / "tools/typecheck.py").exists())
