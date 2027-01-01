"""Bootstrap the pinned typing environment and run the strict engine checker."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Iterator, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
ENV_RELATIVE = Path(".build/typing")
LOCK_RELATIVE = Path(".build/typing.lock")
MARKER_NAME = ".specmake-typing.json"
OWNER = "specmake-typecheck"
TARGETS = ("3.10", "3.12")
FIXTURE_PASSED = "Rejected a swapped token and an invalid validator protocol."
FIXTURE_FAILED = "Expected exactly the token and protocol diagnostics."
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
VERSION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
CREDENTIAL_URL = re.compile(r"(https?://)[^/\s@]+@")

try:
    import fcntl
except ImportError:  # pragma: no cover - platform fallback
    fcntl = None  # type: ignore[assignment]


class SetupBlocked(Exception):
    """The typing environment could not be selected or prepared."""

    def __init__(self, reason: str, *, recovery: str | None = None,
                 code: int = 2, details: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.recovery = recovery
        self.code = code
        self.details = details


def parse_requirements(path: Path) -> tuple[tuple[str, str], ...]:
    """Parse only simple pinned distributions from a requirements file."""
    pins: list[tuple[str, str]] = []
    seen: set[str] = set()
    for number, raw in enumerate(path.read_text("utf8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "#" in line or line.count("==") != 1:
            raise SetupBlocked(
                f"requirements-typing.txt line {number} is not a simple pinned distribution",
                recovery="Use one name==version distribution per line with full-line comments only.",
            )
        name, version = (part.strip() for part in line.split("==", 1))
        if not NAME.fullmatch(name) or not VERSION.fullmatch(version):
            raise SetupBlocked(
                f"requirements-typing.txt line {number} is not a simple pinned distribution",
                recovery="Use one name==version distribution per line with full-line comments only.",
            )
        key = name.lower().replace("_", "-").replace(".", "-")
        if key in seen:
            raise SetupBlocked(
                f"requirements-typing.txt repeats distribution {name}",
                recovery="Keep one pinned version per distribution.",
            )
        seen.add(key)
        pins.append((name, version))
    if not pins:
        raise SetupBlocked(
            "requirements-typing.txt contains no pinned distributions",
            recovery="Add the pinned typing distributions to requirements-typing.txt.",
        )
    return tuple(sorted(pins, key=lambda item: item[0].lower()))


def env_python(env: Path) -> Path:
    if os.name == "nt":
        return env / "Scripts" / "python.exe"
    return env / "bin" / "python"


def marker_path(env: Path) -> Path:
    return env / MARKER_NAME


def _host_label(command: Sequence[str]) -> str:
    return " ".join(str(part) for part in command)


def _ensure_build_dir(root: Path) -> Path:
    build = root / ".build"
    if build.is_symlink():
        raise SetupBlocked(
            "project .build path is a symlink; refusing to use or modify it",
            recovery="Remove or replace the .build symlink with a local directory and retry.",
        )
    if build.exists() and not build.is_dir():
        raise SetupBlocked(
            "project .build path is not a directory",
            recovery="Move the conflicting path aside and retry.",
        )
    build.mkdir(parents=True, exist_ok=True)
    return build


def validate_env_location(env: Path, root: Path) -> None:
    """Reject symlink, escaping or non-directory project environments."""
    expected = (root.resolve() / ENV_RELATIVE).resolve()
    build = root.resolve() / ".build"
    if build.is_symlink():
        raise SetupBlocked(
            "project .build path is a symlink; refusing to use or modify the typing environment",
            recovery="Remove or replace the .build symlink with a local directory and retry.",
        )
    if env.is_symlink():
        raise SetupBlocked(
            "project typing environment is a symlink; refusing to follow or modify it",
            recovery="Remove the symlink and rerun so the launcher can create its owned environment.",
        )
    if env.exists():
        if not env.is_dir():
            raise SetupBlocked(
                "project typing environment path is not a directory",
                recovery="Move the conflicting path aside and retry.",
            )
        if env.resolve() != expected:
            raise SetupBlocked(
                "project typing environment escapes the repository .build/typing location",
                recovery="Use a local .build/typing directory or remove the conflicting path.",
            )


def read_marker(env: Path) -> dict[str, object] | None:
    try:
        data = json.loads(marker_path(env).read_text("utf8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_marker(env: Path, data: Mapping[str, object]) -> None:
    env.mkdir(parents=True, exist_ok=True)
    marker_path(env).write_text(
        json.dumps(dict(data), sort_keys=True) + "\n", encoding="utf8"
    )


def owned_marker(root: Path, env: Path) -> dict[str, object] | None:
    marker = read_marker(env)
    if marker is None:
        return None
    if (
        marker.get("version") != 1
        or marker.get("owner") != OWNER
        or marker.get("root") != str(root.resolve())
    ):
        return None
    return marker


def _pins_json(pins: Sequence[tuple[str, str]]) -> list[list[str]]:
    return [[name, version] for name, version in pins]


def _marker(root: Path, pins: Sequence[tuple[str, str]], status: str,
            host: Sequence[str] | None = None) -> dict[str, object]:
    data: dict[str, object] = {
        "version": 1,
        "owner": OWNER,
        "root": str(root.resolve()),
        "status": status,
        "pins": _pins_json(pins),
    }
    if host is not None:
        data["host"] = _host_label(host)
    return data


def sanitize(text: str) -> str:
    return CREDENTIAL_URL.sub(r"\1***@", text)


def run_process(argv: Sequence[str], *, cwd: Path,
                env: Mapping[str, str] | None = None,
                timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(part) for part in argv],
        cwd=str(cwd),
        env=dict(env) if env is not None else None,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def current_command() -> tuple[str, ...]:
    return (sys.executable,)


def probe_version(command: Sequence[str]) -> tuple[int, int, int] | None:
    script = "import sys; print('%d.%d.%d' % sys.version_info[:3])"
    try:
        result = run_process([*command, "-c", script], cwd=ROOT, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    if not lines:
        return None
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", lines[-1])
    if not match:
        return None
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def probe_pins(command: Sequence[str],
               pins: Sequence[tuple[str, str]]) -> dict[str, str | None]:
    script = (
        "import importlib.metadata, json, sys\n"
        "out = {}\n"
        "for name in sys.argv[1:]:\n"
        "    try:\n"
        "        out[name] = importlib.metadata.version(name)\n"
        "    except Exception:\n"
        "        out[name] = None\n"
        "print(json.dumps(out))\n"
    )
    names = [name for name, _ in pins]
    try:
        result = run_process([*command, "-c", script, *names], cwd=ROOT, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return {name: None for name in names}
    if result.returncode != 0:
        return {name: None for name in names}
    lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
    if not lines:
        return {name: None for name in names}
    try:
        data = json.loads(lines[-1])
    except ValueError:
        return {name: None for name in names}
    if not isinstance(data, dict):
        return {name: None for name in names}
    return {name: data.get(name) if isinstance(data.get(name), str) else None for name in names}


def find_path_host() -> tuple[str, ...] | None:
    if os.name == "nt":
        launcher = shutil.which("py")
        if launcher:
            return (launcher, "-3.12")
    candidate = shutil.which("python3.12")
    return (candidate,) if candidate else None


def find_uv_host() -> tuple[str, ...] | None:
    uv = shutil.which("uv")
    if not uv:
        return None
    env = dict(os.environ)
    env["UV_PYTHON_DOWNLOADS"] = "never"
    try:
        result = run_process([uv, "python", "find", "3.12"], cwd=ROOT, env=env, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    lines = [line.strip() for line in (result.stdout or "").splitlines() if line.strip()]
    if not lines:
        return None
    candidate = Path(lines[-1])
    return (str(candidate),) if candidate.is_file() else None


def validate_host(command: Sequence[str], label: str) -> tuple[int, int, int]:
    executable = Path(str(command[0]))
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise SetupBlocked(
            f"{label} is not an executable file: {executable}",
            recovery="Pass --python PATH to an actual Python 3.12 executable.",
        )
    version = probe_version(command)
    if version is None:
        raise SetupBlocked(
            f"could not determine the version of {label}: {executable}",
            recovery="Verify the interpreter runs and reports its Python version, or pass another --python PATH.",
        )
    if version[:2] != (3, 12):
        raise SetupBlocked(
            f"{label} must be Python 3.12, found {version[0]}.{version[1]}.{version[2]}",
            recovery="Pass --python PATH to a Python 3.12 interpreter or install one explicitly with `uv python install 3.12`.",
        )
    return version


def _installed_problem(installed: Mapping[str, str | None],
                       pins: Sequence[tuple[str, str]]) -> str | None:
    problems = []
    for name, version in pins:
        actual = installed.get(name)
        if actual != version:
            problems.append(f"{name} expected {version}, found {actual or 'missing'}")
    return "; ".join(problems) if problems else None


def env_health(root: Path, env: Path, pins: Sequence[tuple[str, str]]) -> tuple[bool, str, tuple[int, int, int] | None]:
    if not env.exists():
        return False, "environment is absent", None
    validate_env_location(env, root)
    marker = owned_marker(root, env)
    if marker is None:
        raise SetupBlocked(
            "project typing environment is unowned; refusing to modify it",
            recovery="Move the unowned .build/typing directory aside and rerun.",
        )
    if marker.get("status") != "complete":
        return False, "previous setup was incomplete", None
    if marker.get("pins") != _pins_json(pins):
        return False, "pinned requirements changed", None
    python = env_python(env)
    if not python.is_file():
        return False, "environment interpreter is missing", None
    version = probe_version((str(python),))
    if version is None or version[:2] != (3, 12):
        return False, "environment interpreter is not Python 3.12", version
    installed = probe_pins((str(python),), pins)
    problem = _installed_problem(installed, pins)
    if problem:
        return False, problem, version
    return True, "healthy", version


def discover_host(root: Path, environ: Mapping[str, str]) -> tuple[tuple[str, ...], tuple[int, int, int]]:
    candidates: list[tuple[tuple[str, ...], str]] = []
    current = current_command()
    if current:
        candidates.append((tuple(str(part) for part in current), "current interpreter"))
    for finder, label in ((find_path_host, "standard PATH launcher"), (find_uv_host, "existing uv-managed installation")):
        found = finder()
        if found:
            if isinstance(found, (str, Path)):
                found = (str(found),)
            candidates.append((tuple(str(part) for part in found), label))
    for command, label in candidates:
        try:
            version = validate_host(command, label)
        except SetupBlocked:
            continue
        return command, version
    raise SetupBlocked(
        "no Python 3.12 host was found",
        recovery=(
            "Install Python 3.12 explicitly when authorized (for example `uv python install 3.12`), "
            "or pass --python PATH to an existing Python 3.12 executable."
        ),
    )


@contextlib.contextmanager
def setup_lock(root: Path, timeout: float = 60.0) -> Iterator[None]:
    build = _ensure_build_dir(root)
    lock = root / LOCK_RELATIVE
    if fcntl is not None:
        descriptor = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise SetupBlocked(
                            "another typing environment setup holds the local lock",
                            recovery="Wait for the other setup to finish and retry.",
                        ) from None
                    time.sleep(0.05)
            os.ftruncate(descriptor, 0)
            os.write(descriptor, f"{os.getpid()}\n".encode())
            yield
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)
    else:  # pragma: no cover - platform fallback
        deadline = time.monotonic() + timeout
        while True:
            try:
                descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.write(descriptor, f"{os.getpid()}\n".encode())
                os.close(descriptor)
                break
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise SetupBlocked(
                        "another typing environment setup holds the local lock",
                        recovery="Wait for the other setup to finish and retry.",
                    ) from None
                time.sleep(0.05)
        try:
            yield
        finally:
            try:
                lock.unlink()
            except FileNotFoundError:
                pass


def _offline_wheelhouse(root: Path, environ: Mapping[str, str]) -> bool:
    configured = False
    for name in ("SPECMAKE_TYPING_WHEELHOUSE", "PIP_FIND_LINKS"):
        value = environ.get(name, "").strip()
        if not value:
            continue
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = root / path
        if "://" in value or value.startswith("//") or not path.is_dir():
            raise SetupBlocked(
                f"{name} must name an existing local wheelhouse directory; remote URLs are not allowed in offline mode",
                recovery=f"Set {name} to an existing local wheelhouse directory or unset it and rerun.",
            )
        configured = True
    return configured


def _remove_owned_env(root: Path, env: Path) -> None:
    validate_env_location(env, root)
    if owned_marker(root, env) is None:
        raise SetupBlocked(
            "project typing environment is unowned; refusing to modify it",
            recovery="Move the unowned .build/typing directory aside and rerun.",
        )
    shutil.rmtree(env)


def setup_environment(root: Path, env: Path, pins: Sequence[tuple[str, str]],
                      host: Sequence[str], *, offline: bool,
                      environ: Mapping[str, str]) -> None:
    if offline:
        _offline_wheelhouse(root, environ)
    validate_env_location(env, root)
    if env.exists():
        _remove_owned_env(root, env)
    env.mkdir(parents=True, exist_ok=False)
    write_marker(env, _marker(root, pins, "incomplete", host))
    try:
        created = run_process([*host, "-m", "venv", str(env)], cwd=root, env=environ, timeout=None)
        if created.returncode != 0:
            details = sanitize((created.stdout or "") + (created.stderr or ""))
            raise SetupBlocked(
                f"virtual environment creation failed with exit {created.returncode}",
                recovery="Verify the selected Python 3.12 host has a working venv module and retry.",
                code=created.returncode,
                details=details,
            )
        python = env_python(env)
        if not python.is_file():
            raise SetupBlocked(
                "virtual environment interpreter is missing after creation",
                recovery="Verify venv support in the selected Python 3.12 host and retry.",
            )
        command = [
            str(python), "-m", "pip", "install", "--disable-pip-version-check",
            "-r", str(root / "requirements-typing.txt"),
        ]
        if offline:
            command.append("--no-index")
            wheelhouse = environ.get("SPECMAKE_TYPING_WHEELHOUSE", "").strip()
            if wheelhouse:
                wheel_path = Path(wheelhouse).expanduser()
                if not wheel_path.is_absolute():
                    wheel_path = root / wheel_path
                command.extend(["--find-links", str(wheel_path)])
        installed = run_process(command, cwd=root, env=environ, timeout=None)
        if installed.returncode != 0:
            details = sanitize((installed.stdout or "") + (installed.stderr or ""))
            raise SetupBlocked(
                f"dependency installation failed with exit {installed.returncode}",
                recovery=(
                    "Check network or local wheelhouse access and rerun the explicit launcher; "
                    "the owned environment remains incomplete until setup succeeds."
                ),
                code=installed.returncode,
                details=details,
            )
        actual = probe_pins((str(python),), pins)
        problem = _installed_problem(actual, pins)
        if problem:
            raise SetupBlocked(
                f"installed distributions do not match pinned requirements: {problem}",
                recovery="Rerun the launcher to repair the owned environment; check the configured package source if it persists.",
            )
        write_marker(env, _marker(root, pins, "complete", host))
    except Exception:
        # Leave the owned directory with an incomplete marker for diagnosis/recovery.
        if env.is_dir() and owned_marker(root, env) is not None:
            try:
                write_marker(env, _marker(root, pins, "incomplete", host))
            except OSError:
                pass
        raise


def _checker_summary(stdout: str, stderr: str, returncode: int) -> tuple[str, str | None, list[str], bool]:
    started = [target for target in TARGETS if f"Checking Python {target}" in stdout]
    fixture_failed = FIXTURE_FAILED in stderr or FIXTURE_FAILED in stdout
    fixture_passed = returncode == 0 and FIXTURE_PASSED in stdout
    unrun: list[str] = []
    if returncode == 0 and len(started) == len(TARGETS) and fixture_passed:
        return "passed", None, [], True
    if fixture_failed:
        return "typecheck failed", "negative fixture", [], False
    failed_target = started[-1] if started else None
    if failed_target is not None:
        index = TARGETS.index(failed_target)
        unrun.extend(f"Python {target}" for target in TARGETS[index + 1:])
    else:
        unrun.extend(f"Python {target}" for target in TARGETS)
    unrun.append("negative fixture")
    if failed_target is not None:
        return "typecheck failed", f"Python {failed_target}", unrun, False
    return "typecheck failed", "checker launch", unrun, False


def _format_version(version: tuple[int, int, int] | None) -> str:
    if version is None:
        return "unknown"
    return f"{version[0]}.{version[1]}.{version[2]}"


def _run_checker(root: Path, python: Path, environ: Mapping[str, str],
                 host_version: tuple[int, int, int] | None,
                 checker_version: str, setup_label: str) -> int:
    result = run_process([str(python), "tools/check_types.py"], cwd=root, env=environ, timeout=None)
    if result.stdout:
        print(sanitize(result.stdout), end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(sanitize(result.stderr), file=sys.stderr, end="" if result.stderr.endswith("\n") else "\n")
    status, failed, unrun, complete = _checker_summary(result.stdout or "", result.stderr or "", result.returncode)
    print(f"Host: Python {_format_version(host_version)}")
    print(f"Checker: mypy {checker_version}")
    print(f"Setup: {setup_label}")
    if complete:
        print("Targets: Python 3.10 passed; Python 3.12 passed; negative fixture passed")
        print("Status: passed")
        return 0
    code = result.returncode if result.returncode != 0 else 1
    print(f"Status: {status} (checker exit {code})")
    if failed:
        print(f"Failed: {failed}")
    print(f"Unrun: {', '.join(unrun) if unrun else 'none'}")
    return code


def _report_blocked(error: SetupBlocked, pins: Sequence[tuple[str, str]],
                    host_version: tuple[int, int, int] | None = None,
                    checker_version: str = "unknown") -> int:
    print("Status: setup blocked")
    print(f"Reason: {error.reason}")
    if error.recovery:
        print(f"Recovery: {error.recovery}")
    if error.details:
        print(sanitize(error.details), file=sys.stderr, end="" if error.details.endswith("\n") else "\n")
    print(f"Host: Python {_format_version(host_version)}")
    print(f"Checker: mypy {checker_version}")
    print("Unrun: Python 3.10, Python 3.12, negative fixture")
    return error.code if error.code else 2


def main(argv: Sequence[str] | None = None, *, root: Path | None = None,
         environ: Mapping[str, str] | None = None) -> int:
    root = (root or ROOT).resolve()
    environ = dict(os.environ if environ is None else environ)
    parser = argparse.ArgumentParser(prog="tools/typecheck.py")
    parser.add_argument("--offline", action="store_true",
                        help="do not download an interpreter or package")
    parser.add_argument("--python", dest="python_path", metavar="PATH",
                        help="explicit Python 3.12 executable to use as the host")
    args = parser.parse_args(argv)
    env = root / ENV_RELATIVE
    try:
        pins = parse_requirements(root / "requirements-typing.txt")
    except SetupBlocked as error:
        return _report_blocked(error, ())
    checker_version = dict(pins).get("mypy", "unknown")
    host_version: tuple[int, int, int] | None = None
    setup_label = "reused .build/typing"
    try:
        env_exists = env.exists() or env.is_symlink()
        if env_exists:
            validate_env_location(env, root)
            if owned_marker(root, env) is None:
                raise SetupBlocked(
                    "project typing environment is unowned; refusing to modify it",
                    recovery="Move the unowned .build/typing directory aside and rerun.",
                )
        explicit: tuple[str, ...] | None = None
        if args.python_path is not None:
            explicit_path = Path(args.python_path)
            explicit_command = (str(explicit_path.resolve()),) if explicit_path.exists() else (str(explicit_path),)
            host_version = validate_host(explicit_command, "explicit Python 3.12 path")
            explicit = explicit_command
        reused = False
        if env_exists:
            healthy, _reason, version = env_health(root, env, pins)
            if healthy:
                marker = owned_marker(root, env) or {}
                if explicit is None or marker.get("host") == _host_label(explicit):
                    reused = True
                    host_version = version
        if not reused:
            if explicit is not None:
                host = explicit
            else:
                host, host_version = discover_host(root, environ)
            if args.offline and not _offline_wheelhouse(root, environ):
                raise SetupBlocked(
                    "offline setup requested but no healthy environment or local wheelhouse is available",
                    recovery=(
                        "Run once without --offline with network authorization, pass --python PATH "
                        "to a healthy Python 3.12 environment, or set PIP_FIND_LINKS to a local wheelhouse."
                    ),
                )
            with setup_lock(root):
                if env.exists():
                    validate_env_location(env, root)
                    healthy, _reason, version = env_health(root, env, pins)
                    if healthy:
                        marker = owned_marker(root, env) or {}
                        if explicit is None or marker.get("host") == _host_label(host):
                            reused = True
                            host_version = version
                if not reused:
                    setup_environment(root, env, pins, host, offline=args.offline, environ=environ)
                    setup_label = "created .build/typing"
                    host_version = probe_version(host)
                    if host_version is None or host_version[:2] != (3, 12):
                        raise SetupBlocked(
                            "selected host did not report Python 3.12 after setup",
                            recovery="Pass --python PATH to a working Python 3.12 executable.",
                        )
        python = env_python(env)
        if not python.is_file():
            raise SetupBlocked(
                "project typing environment interpreter is missing",
                recovery="Rerun the launcher to repair the owned environment.",
            )
        return _run_checker(root, python, environ, host_version, checker_version, setup_label)
    except SetupBlocked as error:
        return _report_blocked(error, pins, host_version, checker_version)


if __name__ == "__main__":
    sys.exit(main())
