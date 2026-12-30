"""AC-70 through AC-72. Independent checks for workflow effort recording, export and replays."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from implementations.python import development, project, specmake, verification, workflow_effort as recorder
from tools import workflow_effort as tool
from tests.fixtures.workflow_effort import shared_workload

ROOT = Path(__file__).resolve().parents[2]
BASE = "0a0041ea7c192a5b70b418eccbf0d378aa12e848"
SENTINEL = "SECRET-SENTINEL-46-do-not-store"


def validate_export(test: unittest.TestCase, data: dict[str, object]) -> None:
    required = {
        "version", "instrument_version", "instrument_revision", "session_id", "scenario",
        "size", "variant", "base_sha", "revision", "dirty", "fixture_digest",
        "config_digest", "environment", "cache_state", "sample_count", "outcome",
        "elapsed_ms", "coverage", "events", "summary",
    }
    test.assertTrue(required <= set(data))
    test.assertEqual(data["version"], 1)
    test.assertIsInstance(data["instrument_version"], str)
    test.assertIsInstance(data["instrument_revision"], str)
    test.assertIsInstance(data["session_id"], str)
    test.assertIsInstance(data["scenario"], str)
    test.assertTrue(data["size"] is None or type(data["size"]) is int)
    test.assertTrue(data["variant"] is None or isinstance(data["variant"], str))
    test.assertRegex(str(data["base_sha"]), r"^(?:[0-9a-f]{7,64}|HEAD)$")
    test.assertIsInstance(data["revision"], str)
    test.assertIsInstance(data["dirty"], bool)
    test.assertTrue(data["fixture_digest"] is None or isinstance(data["fixture_digest"], str))
    test.assertTrue(data["config_digest"] is None or isinstance(data["config_digest"], str))
    environment = data["environment"]
    test.assertIsInstance(environment, dict)
    assert isinstance(environment, dict)
    test.assertEqual(set(environment), {"python", "os"})
    test.assertIsInstance(data["cache_state"], str)
    test.assertIs(type(data["sample_count"]), int)
    test.assertGreaterEqual(data["sample_count"], 0)
    test.assertIn(data["outcome"], ("complete", "completed", "incomplete", "pending", "failed", "interrupted", "unknown"))
    test.assertTrue(data["elapsed_ms"] is None or type(data["elapsed_ms"]) is int)
    test.assertIsInstance(data["coverage"], dict)
    test.assertIsInstance(data["summary"], dict)
    events = data["events"]
    test.assertIsInstance(events, list)
    assert isinstance(events, list)
    event_keys = {
        "id", "parent_id", "stage", "operation", "input_digest", "cause", "outcome",
        "duration_ms", "exit_code", "counts",
    }
    seen_ids: set[int] = set()
    for event in events:
        test.assertIsInstance(event, dict)
        assert isinstance(event, dict)
        test.assertEqual(set(event), event_keys)
        test.assertIs(type(event["id"]), int)
        test.assertGreaterEqual(event["id"], 1)
        test.assertNotIn(event["id"], seen_ids)
        seen_ids.add(event["id"])
        test.assertTrue(event["parent_id"] is None or type(event["parent_id"]) is int)
        test.assertIn(event["stage"], recorder.STAGES)
        test.assertIn(event["operation"], recorder.OPERATIONS)
        test.assertTrue(event["input_digest"] is None or isinstance(event["input_digest"], str))
        test.assertIn(event["cause"], recorder.CAUSES)
        test.assertIn(event["outcome"], recorder.OUTCOMES)
        test.assertIs(type(event["duration_ms"]), int)
        test.assertGreaterEqual(event["duration_ms"], 0)
        test.assertTrue(event["exit_code"] is None or type(event["exit_code"]) is int)
        test.assertIsInstance(event["counts"], dict)
        for key, value in event["counts"].items():
            test.assertIsInstance(key, str)
            test.assertIs(type(value), int)
            test.assertGreaterEqual(value, 0)


def scan_bytes(path: Path, needle: str) -> list[str]:
    hits: list[str] = []
    if not path.exists():
        return hits
    for item in path.rglob("*"):
        if item.is_file() and needle.encode() in item.read_bytes():
            hits.append(str(item.relative_to(path)))
    return hits


@contextlib.contextmanager
def recorder_child(root: Path, session_id: str, stage: str = "review"):
    session_dir = recorder.session_path(root, session_id)
    event_id = recorder.begin_command(session_dir, stage, "verify", None, {"commands": 1})
    old = {key: os.environ.get(key) for key in (
        recorder.ENV_DIR, recorder.ENV_PARENT, recorder.ENV_STAGE, recorder.ENV_INTERNAL,
    )}
    os.environ[recorder.ENV_DIR] = str(session_dir)
    os.environ[recorder.ENV_PARENT] = str(event_id)
    os.environ[recorder.ENV_STAGE] = stage
    os.environ[recorder.ENV_INTERNAL] = "1"
    try:
        yield session_dir, event_id
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class Recording(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def _replay(self, *args: object, **kwargs: object) -> dict[str, object]:
        kwargs.setdefault("store_root", self.root / "effort-store")
        return tool.replay(*args, **kwargs)  # type: ignore[arg-type]

    def test_session_lifecycle_export_and_redaction(self) -> None:
        command = [
            sys.executable, "-c",
            f"import sys; print({SENTINEL!r}); print({SENTINEL!r}, file=sys.stderr); sys.exit(7)",
        ]
        # CLI lifecycle in a clean project root.
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT)
        def cli(*args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
            result = subprocess.run(
                [sys.executable, str(ROOT / "tools/workflow_effort.py"), *args],
                cwd=self.root, env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)
            return result
        cli("start", "--session", "demo", "--scenario", "current-review", "--base", BASE)
        self.assertEqual(cli("start", "--session", "demo", "--scenario", "current-review",
                             "--base", BASE, ok=False).returncode, 2)
        failed = cli("run", "--session", "demo", "--stage", "review", "--", *command, ok=False)
        self.assertEqual(failed.returncode, 7)
        self.assertIn(SENTINEL, failed.stdout)
        self.assertIn(SENTINEL, failed.stderr)
        cli("finish", "--session", "demo", "--outcome", "complete")
        summary = cli("summary", "--session", "demo").stdout
        exported = json.loads(cli("export", "--session", "demo").stdout)
        validate_export(self, exported)
        self.assertEqual(exported["outcome"], "complete")
        self.assertEqual(exported["summary"]["commands"], 1)
        self.assertEqual(exported["summary"]["failed"], 1)
        self.assertEqual(exported["events"][0]["exit_code"], 7)
        self.assertEqual(exported["events"][0]["operation"], "opaque")
        self.assertIsNone(exported["events"][0]["input_digest"])
        self.assertEqual(exported["coverage"]["command_classification"], "partial")
        self.assertNotIn(SENTINEL, json.dumps(exported))
        self.assertNotIn(SENTINEL, summary)
        store = self.root / ".build/workflow-effort"
        self.assertEqual(scan_bytes(store, SENTINEL), [])
        raw = "".join(
            item.read_text("utf-8") for item in store.rglob("*") if item.is_file() and item.name != "lock"
        )
        self.assertNotIn(SENTINEL, raw)
        self.assertNotIn(str(self.root), json.dumps(exported))
        cli("remove", "--session", "demo")
        self.assertFalse((store / "demo").exists())
        self.assertEqual(cli("summary", "--session", "demo", ok=False).returncode, 2)

    def test_storage_safety_capacity_truncation_and_incomplete(self) -> None:
        for bad in ("../escape", "a/b", "..", "with space", ""):
            with self.assertRaises(ValueError):
                recorder.create_session(self.root, bad, "shared", BASE)
        # Refuse symlinked store.
        outside = self.root / "outside"
        outside.mkdir()
        (self.root / ".build").mkdir()
        (self.root / ".build/workflow-effort").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            recorder.create_session(self.root, "one", "shared", BASE)
        (self.root / ".build/workflow-effort").unlink()
        for index in range(recorder.MAX_SESSIONS):
            recorder.create_session(self.root, f"s{index:02d}", "shared", BASE)
        with self.assertRaisesRegex(ValueError, "capacity"):
            recorder.create_session(self.root, "overflow", "shared", BASE)
        recorder.remove_session(self.root, "s00")
        recorder.create_session(self.root, "overflow", "shared", BASE)
        # Refuse symlinked session removal.
        (self.root / ".build/workflow-effort/evil").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "symlink"):
            recorder.remove_session(self.root, "evil")
        (self.root / ".build/workflow-effort/evil").unlink()
        recorder.remove_session(self.root, "overflow")
        # Missing finish remains incomplete.
        recorder.create_session(self.root, "unfinished", "shared", BASE)
        exported = recorder.export_session(self.root, "unfinished")
        validate_export(self, exported)
        self.assertEqual(exported["outcome"], "incomplete")
        self.assertIsNone(exported["elapsed_ms"])
        self.assertTrue(any(item["field"] == "elapsed_ms" for item in exported["coverage"]["missing"]))
        # Clear sessions before the bounded-log control.
        for item in list((self.root / ".build/workflow-effort").iterdir()):
            if item.is_dir():
                recorder.remove_session(self.root, item.name)
        # Log truncation is signalled and a finished session is not treated as complete.
        with mock.patch.object(recorder, "MAX_LOG_BYTES", 500):
            recorder.create_session(self.root, "small", "shared", BASE)
            session_dir = recorder.session_path(self.root, "small")
            for index in range(30):
                try:
                    recorder.begin_command(session_dir, "review", "shared_review", "a" * 64, {"commands": 1})
                except ValueError:
                    break
                recorder.finish_command(session_dir, index + 1, "completed", 0, 1, {"commands": 1})
            exported = recorder.export_session(self.root, "small")
            self.assertTrue(exported["coverage"]["truncated"])
            self.assertTrue(any(item["field"] == "event_log" for item in exported["coverage"]["missing"]))
            # finish_session still completes the metadata, but effective outcome stays incomplete.
            meta = recorder.session_meta(self.root, "small")
            self.assertIsNone(meta["outcome"])
            recorder.finish_session(self.root, "small", "complete")
            exported = recorder.export_session(self.root, "small")
            self.assertEqual(exported["outcome"], "incomplete")
        # Write failure preserves child exit status and marks coverage unavailable.
        recorder.create_session(self.root, "writefail", "shared", BASE)
        with mock.patch.object(recorder, "begin_command", side_effect=OSError("disk full")):
            code, _, _, event_id = tool.run_command(
                self.root, "writefail", "review",
                [sys.executable, "-c", "import sys; sys.exit(5)"], capture=True,
            )
        self.assertEqual(code, 5)
        self.assertIsNone(event_id)
        exported = recorder.export_session(self.root, "writefail")
        self.assertTrue(exported["coverage"]["write_failure"])
        self.assertEqual(exported["coverage"]["internal_instrumentation"], "unavailable")

    def test_event_repeat_retry_recovery_and_planner_warning(self) -> None:
        # Shared repeated planner emits one aggregate internal event per call and warns.
        recorder.create_session(
            self.root, "repeat", "shared", BASE, size=4, variant="repeated",
            fixture_digest=tool._fixture_digest("shared"), config_digest=tool._config_digest(),
            revision=BASE, dirty=False, cache_state="cold",
        )
        result_path = self.root / "result.json"
        argv = [
            sys.executable, str(ROOT / "tests/fixtures/workflow_effort/shared_workload.py"),
            "--size", "4", "--variant", "repeated", "--result", str(result_path),
        ]
        code, _, _, _ = tool.run_command(
            self.root, "repeat", "review", argv, capture=True, cwd=ROOT,
        )
        self.assertEqual(code, 0)
        recorder.finish_session(self.root, "repeat", "complete")
        exported = recorder.export_session(self.root, "repeat")
        validate_export(self, exported)
        summary = exported["summary"]
        self.assertEqual(summary["planner_calls"], 4)
        self.assertEqual(summary["repeats"], 3)
        self.assertEqual(summary["consumer_visits"], 16)
        self.assertEqual(summary["affected_claims"], 4)
        self.assertEqual(summary["possible_shared_groups"], 1)
        self.assertEqual(summary["individual_residuals"], 0)
        self.assertEqual(summary["validator_runs"], 0)
        self.assertEqual(summary["full_suites"], 0)
        self.assertEqual(summary["rebuilds"], 0)
        self.assertEqual(summary["cost_per_affected_claim"]["value"], round(5 / 4, 4))
        warnings = summary["warnings"]
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["stage"], "review")
        self.assertIn("shared-review --summary", warnings[0]["action"])
        self.assertIn("never approves", warnings[0]["automatic_action"])
        human = recorder.format_summary(exported)
        self.assertIn("warning: stage review", human)
        self.assertIn("shared-review --summary", human)
        # Shared once has no warning.
        recorder.create_session(
            self.root, "once", "shared", BASE, size=4, variant="shared",
            fixture_digest=tool._fixture_digest("shared"), config_digest=tool._config_digest(),
            revision=BASE, dirty=False, cache_state="cold",
        )
        argv[-1] = str(self.root / "result2.json")
        argv[argv.index("--variant") + 1] = "shared"
        code, _, _, _ = tool.run_command(self.root, "once", "review", argv, capture=True, cwd=ROOT)
        self.assertEqual(code, 0)
        recorder.finish_session(self.root, "once", "complete")
        once = recorder.export_session(self.root, "once")
        self.assertEqual(once["summary"]["planner_calls"], 1)
        self.assertEqual(once["summary"]["repeats"], 0)
        self.assertEqual(once["summary"]["warnings"], [])
        # Zero affected claims has undefined cost per claim, not zero.
        recorder.create_session(self.root, "zero", "guidance", BASE, revision=BASE, dirty=False)
        code, _, _, _ = tool.run_command(
            self.root, "zero", "guidance",
            [sys.executable, "implementations/python/specmake.py", "--project",
             "examples/evidence-guidance", "next", "FR-01", "--json"],
            capture=True, cwd=ROOT,
        )
        self.assertEqual(code, 1)
        recorder.finish_session(self.root, "zero", "complete")
        zero = recorder.export_session(self.root, "zero")
        self.assertEqual(zero["summary"]["affected_claims"], 0)
        self.assertIsNone(zero["summary"]["cost_per_affected_claim"]["value"])
        self.assertEqual(zero["summary"]["cost_per_affected_claim"]["reason"], "zero affected claims")
        self.assertTrue(any(
            item["field"] == "cost_per_affected_claim" for item in zero["coverage"]["missing"]
        ))

    def test_validator_launch_fixture(self) -> None:
        project.initialize(self.root, False)
        area = self.root / "specmake-data"
        (area / "metadata/provenance").mkdir(parents=True, exist_ok=True)
        with (self.root / "specmake.toml").open("a", encoding="utf-8") as handle:
            handle.write(
                '\n[validators.sample]\nkind = "test"\nversion = "1"\n'
                'command = ["{python}", "validator.py"]\ninputs = ["input.txt"]\n'
            )
        (self.root / "validator.py").write_text("print('validator ok')\n", encoding="utf-8")
        input_file = self.root / "input.txt"
        input_file.write_text("first\n", encoding="utf-8")
        recorder.create_session(self.root, "validator", "shared", BASE, revision=BASE, dirty=False)
        with recorder_child(self.root, "validator", "verify") as (_, event_id):
            self.assertEqual(verification.verify(self.root, specmake.index), 0)
            self.assertEqual(verification.verify(self.root, specmake.index), 0)
            # Reuse/affected skip is not a launch.
            self.assertEqual(verification.verify(self.root, specmake.index, affected=True), 0)
            verification.inspect(self.root, specmake.index(self.root))
            input_file.write_text("second\n", encoding="utf-8")
            self.assertEqual(verification.verify(self.root, specmake.index), 0)
            recorder.finish_command(
                recorder.session_path(self.root, "validator"), event_id, "completed", 0, 1, {"commands": 1}
            )
        recorder.finish_session(self.root, "validator", "complete")
        exported = recorder.export_session(self.root, "validator")
        launches = [e for e in exported["events"] if e["operation"] == "validator_launch"]
        self.assertEqual(len(launches), 3)
        self.assertEqual(exported["summary"]["validator_runs"], 3)
        self.assertEqual(exported["summary"]["repeats"], 1)
        self.assertEqual([e["cause"] for e in launches], ["initial", "repeat", "changed_input"])
        self.assertEqual(launches[0]["input_digest"], launches[1]["input_digest"])
        self.assertNotEqual(launches[1]["input_digest"], launches[2]["input_digest"])
        self.assertTrue(all(e["counts"] == {"validator_launches": 1} for e in launches))

    def test_replay_scenarios_on_off_and_negative_controls(self) -> None:
        private_store = self.root / "effort-store"
        private_store.mkdir()
        recorder.create_session(private_store, "keep", "shared", BASE, revision=BASE, dirty=False)
        store = private_store / ".build/workflow-effort"
        before_store = sorted(p.name for p in store.iterdir()) if store.exists() else []
        example = ROOT / "examples/evidence-guidance"
        before_example = tool._snapshot_digest(example)
        for size in (10, 100):
            for variant in ("repeated", "shared"):
                digests = {}
                for record in ("on", "off"):
                    report = self._replay("shared", size, variant, record)
                    digests[record] = report["normalized_result_digest"]
                    self.assertTrue(report["ok"], report.get("errors"))
                    self.assertEqual(report["sample_count"], 1)
                    self.assertGreaterEqual(report["elapsed_ms"], 0)
                    self.assertEqual(report["approval_writes"], 0)
                    self.assertTrue(report["tracked_files_unchanged"])
                    if record == "off":
                        self.assertEqual(report["extra_operations"], 0)
                        self.assertEqual(report["storage_bytes"], 0)
                        self.assertIsNone(report["export"])
                    else:
                        summary = report["summary"]
                        self.assertEqual(summary["commands"], 1)
                        self.assertEqual(summary["planner_calls"], size if variant == "repeated" else 1)
                        self.assertEqual(summary["repeats"], size - 1 if variant == "repeated" else 0)
                        self.assertEqual(summary["consumer_visits"], size * size if variant == "repeated" else size)
                        self.assertEqual(summary["affected_claims"], size)
                        self.assertEqual(summary["possible_shared_groups"], 1)
                        self.assertEqual(summary["individual_residuals"], 0)
                        validate_export(self, report["export"])
                        self.assertNotIn("argv", json.dumps(report["export"]))
                self.assertEqual(digests["on"], digests["off"])
        for scenario in ("guidance", "collision"):
            digests = {}
            for record in ("on", "off"):
                report = self._replay(scenario, None, None, record)
                digests[record] = report["normalized_result_digest"]
                self.assertTrue(report["ok"], report.get("errors"))
                self.assertEqual(report["approval_writes"], 0)
                self.assertTrue(report["tracked_files_unchanged"])
                self.assertTrue(report["fixture_actions"])
                if record == "on":
                    validate_export(self, report["export"])
                    self.assertEqual(report["export"]["summary"]["commands"], 3 if scenario == "guidance" else 2)
                else:
                    self.assertIsNone(report["export"])
                    self.assertEqual(report["extra_operations"], 0)
            self.assertEqual(digests["on"], digests["off"])
        self.assertEqual(tool._snapshot_digest(example), before_example)
        after_store = sorted(p.name for p in store.iterdir()) if store.exists() else []
        self.assertEqual(after_store, before_store)
        self.assertIn("keep", after_store)
        recorder.remove_session(private_store, "keep")
        # Typing is blocked without the separately provisioned recovery environment.
        with mock.patch.object(tool, "_typing_checker", return_value={"available": False, "version": None}):
            blocked = self._replay("typing", None, None, "on")
        self.assertTrue(blocked["blocked"])
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["errors"], ["typing recovery environment missing or lacks mypy"])
        # If the pinned environment is provisioned, the same replay completes with two attempts.
        recovery = ROOT / ".build/typing/bin/python"
        if recovery.exists():
            report = self._replay("typing", None, None, "on")
            self.assertTrue(report["ok"], report.get("errors"))
            validate_export(self, report["export"])
            self.assertEqual(report["summary"]["commands"], 2)
            self.assertEqual(report["summary"]["typing_attempts"], 2)
            self.assertEqual(report["summary"]["repeats"], 0)
            self.assertEqual(report["summary"]["retries"], 1)
            self.assertEqual(report["summary"]["recoveries"], 1)
            off = self._replay("typing", None, None, "off")
            self.assertTrue(off["ok"], off.get("errors"))
        # Unknown internal coverage prevents a claimed improvement.
        with mock.patch.dict(os.environ, {recorder.ENV_INTERNAL: "off"}):
            disabled = self._replay("shared", 10, "repeated", "on")
        self.assertFalse(disabled["ok"])
        self.assertTrue(disabled["inconclusive"])
        self.assertEqual(disabled["coverage"]["internal_instrumentation"], "unavailable")
        # Negative controls for the shared oracle.
        result = shared_workload.run_workload(4, "shared", "assertion-fr-000")
        errors, _ = tool._check_shared_result(result, 4, "shared", "assertion-fr-000")
        self.assertEqual(errors, [])
        self.assertTrue(result["consumers"]["FR-000"]["individual"])
        self.assertEqual(set(result["consumers"]["FR-000"]["residual"]), {
            "test:assertions.py", "validator:bindings", "validator:bindings:tool.py",
        })
        self.assertFalse(result["consumers"]["FR-001"]["individual"])
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(result["groups"][0]["consumers"], ["FR-000", "FR-001", "FR-002", "FR-003"])
        omitted = json.loads(json.dumps(result))
        del omitted["consumers"]["FR-003"]
        self.assertTrue(tool._check_shared_result(omitted, 4, "shared", "assertion-fr-000")[0])
        skipped = json.loads(json.dumps(result))
        skipped["groups"][0]["entries"].pop("validator:bindings:tool.py")
        self.assertTrue(tool._check_shared_result(skipped, 4, "shared", "assertion-fr-000")[0])
        accepted = json.loads(json.dumps(result))
        accepted["consumers"]["FR-000"]["support"] = ["pretend-approved"]
        self.assertTrue(tool._check_shared_result(accepted, 4, "shared", "assertion-fr-000")[0])
        self.assertTrue(tool._check_shared_result(result, 4, "repeated", None)[0])


    def _copy_source(self, label: str) -> Path:
        destination = self.root / label
        shutil.copytree(
            ROOT, destination,
            ignore=shutil.ignore_patterns(".git", ".build", "__pycache__", ".mypy_cache", ".pytest_cache"),
        )
        return destination

    def test_replay_result_identity_and_omitted_validator_witness(self) -> None:
        original_on = self._replay("shared", 10, "shared", "on")
        original_off = self._replay("shared", 10, "shared", "off")
        self.assertTrue(original_on["ok"], original_on.get("errors"))
        self.assertTrue(original_off["ok"], original_off.get("errors"))
        self.assertEqual(original_on["normalized_result_digest"], original_off["normalized_result_digest"])
        identity_keys = {
            "version", "instrument_version", "instrument_revision", "revision", "dirty",
            "base_sha", "scenario", "size", "variant", "fixture_digest", "config_digest",
            "environment",
        }
        for report in (original_on, original_off):
            self.assertTrue(identity_keys <= set(report), sorted(identity_keys - set(report)))
            self.assertEqual(set(report["environment"]), {"python", "os"})
        self.assertEqual(tool.compare_replay_reports(original_on, original_off), [])
        candidate_vs_base = json.loads(json.dumps(original_on))
        candidate_vs_base.update({
            "revision": "different-workload-revision",
            "dirty": True,
            "instrument_revision": "different-instrument-revision",
            "source_instrumented": False,
        })
        self.assertTrue(tool.compare_replay_reports(original_on, candidate_vs_base))
        self.assertEqual(
            tool.compare_replay_reports(original_on, candidate_vs_base, allow_revision_change=True), []
        )
        self.assertTrue(tool.compare_replay_reports({}, {}))
        missing_fixture = [json.loads(json.dumps(original_on)), json.loads(json.dumps(original_off))]
        for report in missing_fixture:
            report.pop("fixture_digest")
            if isinstance(report.get("identity"), dict):
                report["identity"].pop("fixture_digest", None)
        self.assertTrue(tool.compare_replay_reports(*missing_fixture))
        cache_pair = [json.loads(json.dumps(original_on)), json.loads(json.dumps(original_off))]
        cache_pair[0]["cache_state"] = "cold"
        cache_pair[1]["cache_state"] = "warm"
        self.assertTrue(tool.compare_replay_reports(*cache_pair))
        for field, value in (("blockers", ["unexpected"]), ("fallback", ["ambiguous"])):
            copy = self._copy_source("tampered-" + field)
            workload = copy / "tests/fixtures/workflow_effort/shared_workload.py"
            text = workload.read_text("utf-8")
            marker = "    args.result.write_text("
            injection = (
                "    import os as _os\n"
                "    if _os.environ.get('SPECMAKE_WORKFLOW_EFFORT_DIR'):\n"
                f"        result['consumers']['FR-000']['{field}'] = {value!r}\n"
            )
            self.assertIn(marker, text)
            workload.write_text(text.replace(marker, injection + marker, 1), encoding="utf-8")
            tampered_on = self._replay("shared", 10, "shared", "on", source=copy)
            tampered_off = self._replay("shared", 10, "shared", "off", source=copy)
            self.assertFalse(tampered_on["ok"])
            self.assertTrue(tampered_on["errors"])
            self.assertTrue(tampered_off["ok"], tampered_off.get("errors"))
            self.assertNotEqual(tampered_off["fixture_digest"], original_off["fixture_digest"])
            self.assertTrue(tool.compare_replay_reports(original_on, tampered_on))
            self.assertTrue(tool.compare_replay_reports(
                original_on, tampered_on, allow_revision_change=True
            ))
        # Unavailable result differs from an empty result.
        missing_copy = self._copy_source("missing-result")
        workload = missing_copy / "tests/fixtures/workflow_effort/shared_workload.py"
        workload.write_text(
            workload.read_text("utf-8").replace(
                "    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + \"\\n\", encoding=\"utf-8\")",
                "    pass",
            ),
            encoding="utf-8",
        )
        missing = self._replay("shared", 10, "shared", "off", source=missing_copy)
        self.assertFalse(missing["ok"])
        self.assertIsNone(missing["normalized_result_digest"])
        empty_copy = self._copy_source("empty-result")
        workload = empty_copy / "tests/fixtures/workflow_effort/shared_workload.py"
        workload.write_text(
            workload.read_text("utf-8").replace(
                "    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + \"\\n\", encoding=\"utf-8\")",
                "    args.result.write_text('{}', encoding=\"utf-8\")",
            ),
            encoding="utf-8",
        )
        empty = self._replay("shared", 10, "shared", "off", source=empty_copy)
        self.assertFalse(empty["ok"])
        self.assertIsNotNone(empty["normalized_result_digest"])
        # Actual validator launches: an independent fixture witness records two executions
        # while a forged recorder claim says three; the witness must expose the omission.
        witness_root = self.root / "validator-witness"
        witness_root.mkdir()
        project.initialize(witness_root, False)
        area = witness_root / "specmake-data"
        (area / "metadata/provenance").mkdir(parents=True, exist_ok=True)
        with (witness_root / "specmake.toml").open("a", encoding="utf-8") as handle:
            handle.write(
                '\n[validators.sample]\nkind = "test"\nversion = "1"\n'
                'command = ["{python}", "validator.py"]\ninputs = ["input.txt"]\n'
            )
        (witness_root / "validator.py").write_text(
            "from pathlib import Path\nPath('runs.log').open('a').write('x\\n')\n",
            encoding="utf-8",
        )
        (witness_root / "input.txt").write_text("one\n", encoding="utf-8")
        recorder.create_session(witness_root, "witness", "shared", BASE, revision=BASE, dirty=False)
        with recorder_child(witness_root, "witness", "verify") as (_, event_id):
            self.assertEqual(verification.verify(witness_root, specmake.index), 0)
            self.assertEqual(verification.verify(witness_root, specmake.index), 0)
            (witness_root / "input.txt").write_text("two\n", encoding="utf-8")
            self.assertEqual(verification.verify(witness_root, specmake.index), 0)
            recorder.finish_command(
                recorder.session_path(witness_root, "witness"), event_id, "completed", 0, 1, {"commands": 1}
            )
        recorder.finish_session(witness_root, "witness", "complete")
        witness_export = recorder.export_session(witness_root, "witness")
        actual_runs = (witness_root / "runs.log").read_text("utf-8").splitlines()
        self.assertEqual(len(actual_runs), 3)
        self.assertEqual(witness_export["summary"]["validator_runs"], 3)
        recorder.create_session(witness_root, "omitted", "shared", BASE, revision=BASE, dirty=False)
        (witness_root / "runs.log").unlink()
        with recorder_child(witness_root, "omitted", "verify") as (_, event_id):
            self.assertEqual(verification.verify(witness_root, specmake.index), 0)
            self.assertEqual(verification.verify(witness_root, specmake.index), 0)
            # Forge a third recorded launch without executing the validator.
            recorder.record_internal("validator_launch", "a" * 64, "completed", 1, 0, {"validator_launches": 1})
            recorder.finish_command(
                recorder.session_path(witness_root, "omitted"), event_id, "completed", 0, 1, {"commands": 1}
            )
        recorder.finish_session(witness_root, "omitted", "complete")
        omitted_export = recorder.export_session(witness_root, "omitted")
        omitted_runs = (witness_root / "runs.log").read_text("utf-8").splitlines()
        self.assertEqual(len(omitted_runs), 2)
        self.assertEqual(omitted_export["summary"]["validator_runs"], 3)
        self.assertNotEqual(len(omitted_runs), omitted_export["summary"]["validator_runs"])
        self.assertFalse(len(omitted_runs) == 3 == omitted_export["summary"]["validator_runs"])

    def test_counts_classification_union_retries_and_warnings(self) -> None:
        recorder.create_session(self.root, "scopes", "probe", BASE, revision=BASE, dirty=False)
        commands = [
            ("review", [sys.executable, "implementations/python/specmake.py", "review", "FR-11"]),
            ("review", [sys.executable, "implementations/python/specmake.py", "review", "FR-12"]),
            ("test", [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
                      "-p", "test_development.py", "-k", "test_shared_preservation_groups"]),
            ("test", [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
                      "-p", "test_development.py", "-k", "test_acceptance_and_mapping"]),
        ]
        for stage, argv in commands:
            code, _, _, _ = tool.run_command(self.root, "scopes", stage, argv, capture=True, cwd=ROOT)
            self.assertEqual(code, 0)
        interim = recorder.export_session(self.root, "scopes")
        self.assertEqual(interim["summary"]["commands"], 4)
        self.assertEqual(interim["summary"]["focused_attempts"], 2)
        self.assertEqual(interim["summary"]["full_suites"], 0)
        self.assertEqual(interim["summary"]["command_repeats"], 0)
        review_events = [e for e in interim["events"]
                         if e["parent_id"] is None and e["operation"] == "review"]
        self.assertEqual(len(review_events), 2)
        self.assertNotEqual(review_events[0]["input_digest"], review_events[1]["input_digest"])
        self.assertTrue(all(e["input_digest"] for e in review_events))
        test_events = [e for e in interim["events"]
                       if e["parent_id"] is None and e["operation"] == "test"]
        self.assertEqual(len(test_events), 2)
        self.assertNotEqual(test_events[0]["input_digest"], test_events[1]["input_digest"])
        self.assertTrue(all(e["input_digest"] for e in test_events))
        # Repeating exact FR-11 adds one command repeat; internal repeats stay separate.
        code, _, _, _ = tool.run_command(
            self.root, "scopes", "review",
            [sys.executable, "implementations/python/specmake.py", "review", "FR-11"],
            capture=True, cwd=ROOT,
        )
        self.assertEqual(code, 0)
        recorder.finish_session(self.root, "scopes", "complete")
        exported = recorder.export_session(self.root, "scopes")
        self.assertEqual(exported["summary"]["command_repeats"], 1)
        self.assertIn("internal_repeats", exported["summary"])
        # Selection vs execution and safe classification.
        meta = {"fixture_digest": "a" * 64, "size": 10, "variant": "repeated"}
        selection = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "test", "FR-11", "--list"],
            ROOT, meta,
        )
        self.assertEqual(selection[0], "test_selection")
        self.assertNotIn("test_attempts", selection[2])
        focused = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-p", "test_development.py", "-k", "test_shared_preservation_groups"],
            ROOT, meta,
        )
        self.assertEqual(focused[0], "test")
        self.assertEqual(focused[2].get("test_attempts"), 1)
        full = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python"], ROOT, meta
        )
        self.assertEqual(full[0], "full_suite")
        self.assertEqual(full[2].get("full_suites"), 1)
        default_forms = [
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-p", "test*.py"],
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-ptest*.py"],
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "--pattern=test*.py"],
        ]
        for argv in default_forms:
            classified = tool.classify_command(argv, ROOT, meta)
            self.assertEqual(classified[0], "full_suite")
            self.assertEqual(classified[1], full[1])
            self.assertEqual(classified[2].get("full_suites"), 1)
        narrower = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-p", "test_workflow*.py"],
            ROOT, meta,
        )
        self.assertEqual(narrower[0], "test")
        self.assertIsNotNone(narrower[1])
        self.assertEqual(narrower[2].get("test_attempts"), 1)
        default_keyword = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-p", "test*.py", "-k", "test_acceptance_and_mapping"],
            ROOT, meta,
        )
        self.assertEqual(default_keyword[0], "test")
        self.assertIsNotNone(default_keyword[1])
        self.assertNotEqual(default_keyword[1], narrower[1])
        self.assertNotEqual(default_keyword[1], full[1])
        invalid_path = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "../outside",
             "-p", "test*.py"],
            ROOT, meta,
        )
        self.assertEqual(invalid_path[0], "test")
        self.assertIsNone(invalid_path[1])
        self.assertEqual(invalid_path[2].get("test_attempts"), 1)
        discovery_probe = subprocess.run(
            [sys.executable, "-c", (
                "import json, unittest\n"
                "def count(pattern):\n"
                "    suite = unittest.TestLoader().discover('tests/python', pattern=pattern)\n"
                "    def walk(items):\n"
                "        for item in items:\n"
                "            if isinstance(item, unittest.TestSuite):\n"
                "                yield from walk(item)\n"
                "            else:\n"
                "                yield item.id()\n"
                "    return len(list(walk(suite)))\n"
                "print(json.dumps({'default': count('test*.py'), "
                "'narrow': count('test_workflow*.py')}))\n"
            )],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        self.assertEqual(discovery_probe.returncode, 0, discovery_probe.stderr)
        counts = json.loads(discovery_probe.stdout)
        self.assertGreater(counts["default"], 0)
        self.assertGreater(counts["narrow"], 0)
        self.assertLess(counts["narrow"], counts["default"])
        fixture_discovery = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/fixtures"], ROOT, meta
        )
        typing_discovery = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/typing"], ROOT, meta
        )
        self.assertNotEqual(fixture_discovery[0], "full_suite")
        self.assertNotEqual(typing_discovery[0], "full_suite")
        self.assertEqual(fixture_discovery[2].get("full_suites", 0), 0)
        self.assertEqual(typing_discovery[2].get("full_suites", 0), 0)
        self.assertIsNotNone(fixture_discovery[1])
        self.assertIsNotNone(typing_discovery[1])
        self.assertNotEqual(fixture_discovery[1], typing_discovery[1])
        # Repeating the same focused selection is a positive command-repeat control.
        recorder.create_session(self.root, "focused-repeat", "probe", BASE, revision=BASE, dirty=False)
        focused_argv = [
            sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
            "-p", "test_development.py", "-k", "test_acceptance_and_mapping",
        ]
        for _ in range(2):
            code, _, _, _ = tool.run_command(
                self.root, "focused-repeat", "test", focused_argv, capture=True, cwd=ROOT,
            )
            self.assertEqual(code, 0)
        recorder.finish_session(self.root, "focused-repeat", "complete")
        focused_repeat = recorder.export_session(self.root, "focused-repeat")
        self.assertEqual(focused_repeat["summary"]["focused_attempts"], 2)
        self.assertEqual(focused_repeat["summary"]["full_suites"], 0)
        self.assertEqual(focused_repeat["summary"]["command_repeats"], 1)
        # Attached/separate selectors, repeated -k, harmless verbosity and unknown switches.
        attached = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-ptest_development.py", "-ktest_acceptance_and_mapping", "-v"],
            ROOT, meta,
        )
        separate = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-p", "test_development.py", "-k", "test_acceptance_and_mapping", "-v"],
            ROOT, meta,
        )
        self.assertEqual(attached[0], "test")
        self.assertEqual(attached[1], separate[1])
        self.assertEqual(attached[2].get("test_attempts"), 1)
        self.assertNotIn("full_suites", attached[2])
        multi_key = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
             "-ptest_development.py", "-ktest_acceptance_and_mapping",
             "-ktest_shared_preservation_groups", "-v"],
            ROOT, meta,
        )
        self.assertEqual(multi_key[0], "test")
        self.assertNotEqual(multi_key[1], attached[1])
        self.assertNotEqual(multi_key[1], None)
        unknown_switch = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python", "--unknown"],
            ROOT, meta,
        )
        self.assertEqual(unknown_switch[0], "test")
        self.assertIsNone(unknown_switch[1])
        self.assertEqual(unknown_switch[2].get("test_attempts"), 1)
        # One real child pair using attached options.
        recorder.create_session(self.root, "attached-pair", "probe", BASE, revision=BASE, dirty=False)
        for keyword in ("test_acceptance_and_mapping", "test_shared_preservation_groups"):
            code, _, _, _ = tool.run_command(
                self.root, "attached-pair", "test",
                [sys.executable, "-m", "unittest", "discover", "-s", "tests/python",
                 "-ptest_development.py", f"-k{keyword}", "-v"],
                capture=True, cwd=ROOT,
            )
            self.assertEqual(code, 0)
        recorder.finish_session(self.root, "attached-pair", "complete")
        attached_export = recorder.export_session(self.root, "attached-pair")
        self.assertEqual(attached_export["summary"]["focused_attempts"], 2)
        self.assertEqual(attached_export["summary"]["full_suites"], 0)
        self.assertEqual(attached_export["summary"]["command_repeats"], 0)
        # Tiny temporary Git fixture with two commits: aliases equal, distinct commits differ,
        # unavailable ref abstains offline.
        git_repo = self.root / "git-fixture"
        git_repo.mkdir()
        def git(*args: str) -> str:
            run = subprocess.run(["git", *args], cwd=git_repo, capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, run.stderr)
            return run.stdout.strip()
        git("init", "-q")
        git("config", "user.name", "Fixture")
        git("config", "user.email", "fixture@example.invalid")
        (git_repo / "state.txt").write_text("one\n", encoding="utf-8")
        git("add", "state.txt")
        git("commit", "-qm", "first")
        first_commit = git("rev-parse", "HEAD")
        (git_repo / "state.txt").write_text("two\n", encoding="utf-8")
        git("add", "state.txt")
        git("commit", "-qm", "second")
        second_commit = git("rev-parse", "HEAD")
        next_head = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "next", "--renewals",
             "--baseline", "HEAD", "--json"],
            git_repo, meta,
        )
        next_second = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "next", "--renewals",
             "--baseline", second_commit, "--json"],
            git_repo, meta,
        )
        next_second_short = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "next", "--renewals",
             "--baseline", second_commit[:8], "--json"],
            git_repo, meta,
        )
        next_first = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "next", "--renewals",
             "--baseline", first_commit, "--json"],
            git_repo, meta,
        )
        unavailable = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "next", "--renewals",
             "--baseline", "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef", "--json"],
            git_repo, meta,
        )
        self.assertEqual(next_head[0], "guidance_inspection")
        self.assertIsNotNone(next_head[1])
        self.assertEqual(next_head[1], next_second[1])
        self.assertEqual(next_head[1], next_second_short[1])
        self.assertNotEqual(next_head[1], next_first[1])
        self.assertIsNone(unavailable[1])
        unsupported_next = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "next", "FR-11",
             "--ledger", f"/tmp/{SENTINEL}"],
            git_repo, meta,
        )
        self.assertIsNone(unsupported_next[1])
        self.assertNotIn(SENTINEL, json.dumps(unsupported_next))
        ambiguous = tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-k"], ROOT, meta
        )
        self.assertEqual(ambiguous[0], "test")
        self.assertIsNone(ambiguous[1])
        safe_review = tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "review", "FR-11",
             "--reason", SENTINEL],
            ROOT, meta,
        )
        self.assertNotIn(SENTINEL, json.dumps(safe_review))
        # Distinct affected consumers across plans use a bounded privacy-safe union.
        recorder.create_session(self.root, "union", "probe", BASE, revision=BASE, dirty=False)
        union_code = (
            "import sys; sys.path.insert(0, '.'); "
            "from implementations.python import development; "
            "from tests.fixtures.workflow_effort.shared_workload import fixture; "
            "claims, prior = fixture(2); "
            "[development.preservation_plan({k: claims[k]}, {k: prior[k]}, {}) for k in sorted(claims)]"
        )
        code, _, _, _ = tool.run_command(
            self.root, "union", "review", [sys.executable, "-c", union_code], capture=True, cwd=ROOT,
        )
        self.assertEqual(code, 0)
        recorder.finish_session(self.root, "union", "complete")
        union = recorder.export_session(self.root, "union")
        self.assertEqual(union["summary"]["planner_calls"], 2)
        self.assertEqual(union["summary"]["consumer_visits"], 2)
        self.assertEqual(union["summary"]["affected_claims"], 2)
        recorder.create_session(self.root, "union-repeat", "probe", BASE, revision=BASE, dirty=False)
        repeat_code = (
            "import sys; sys.path.insert(0, '.'); "
            "from implementations.python import development; "
            "from tests.fixtures.workflow_effort.shared_workload import fixture; "
            "claims, prior = fixture(2); k='FR-000'; "
            "[development.preservation_plan({k: claims[k]}, {k: prior[k]}, {}) for _ in range(2)]"
        )
        code, _, _, _ = tool.run_command(
            self.root, "union-repeat", "review", [sys.executable, "-c", repeat_code], capture=True, cwd=ROOT,
        )
        self.assertEqual(code, 0)
        recorder.finish_session(self.root, "union-repeat", "complete")
        union_repeat = recorder.export_session(self.root, "union-repeat")
        self.assertEqual(union_repeat["summary"]["consumer_visits"], 2)
        self.assertEqual(union_repeat["summary"]["affected_claims"], 1)
        # A single ordinary plan visiting unaffected consumers does not warn.
        recorder.create_session(self.root, "quiet", "probe", BASE, revision=BASE, dirty=False)
        quiet_code = (
            "import sys\n"
            "sys.path.insert(0, '.')\n"
            "from implementations.python import development\n"
            "from tests.fixtures.workflow_effort.shared_workload import fixture\n"
            "claims, prior = fixture(2)\n"
            "for k in claims:\n"
            "    prior[k]['manifest'] = claims[k]['manifest']\n"
            "    prior[k]['inputs'] = development.review_digest(prior[k]['manifest'])\n"
            "    claims[k]['review'] = 'current'\n"
            "development.preservation_plan(claims, prior, {})\n"
        )
        code, _, _, _ = tool.run_command(
            self.root, "quiet", "review", [sys.executable, "-c", quiet_code], capture=True, cwd=ROOT,
        )
        self.assertEqual(code, 0)
        recorder.finish_session(self.root, "quiet", "complete")
        quiet = recorder.export_session(self.root, "quiet")
        self.assertEqual(quiet["summary"]["consumer_visits"], 2)
        self.assertEqual(quiet["summary"]["affected_claims"], 0)
        self.assertEqual(quiet["summary"]["warnings"], [])
        # Retry history resets after success and unknown inputs never claim changed-input recovery.
        recorder.create_session(self.root, "opaque-retry", "probe", BASE, revision=BASE, dirty=False)
        for code_value in (1, 0, 0):
            code, _, _, _ = tool.run_command(
                self.root, "opaque-retry", "test",
                [sys.executable, "-c", f"import sys; sys.exit({code_value})"], capture=True, cwd=ROOT,
            )
            self.assertEqual(code, code_value)
        recorder.finish_session(self.root, "opaque-retry", "complete")
        opaque_retry = recorder.export_session(self.root, "opaque-retry")
        self.assertEqual(opaque_retry["summary"]["recoveries"], 0)
        self.assertEqual(opaque_retry["summary"]["repeats"], 0)
        self.assertEqual(opaque_retry["summary"]["retries"], 1)
        # Known identical inputs: failure -> success -> success = 1 retry, 2 repeats, 0 recoveries.
        recorder.create_session(self.root, "known-retry", "probe", BASE, revision=BASE, dirty=False)
        session_dir = recorder.session_path(self.root, "known-retry")
        for index, outcome in enumerate(("failed", "completed", "completed")):
            event_id = recorder.begin_command(
                session_dir, "test", "test", "a" * 64, {"commands": 1, "test_attempts": 1}
            )
            recorder.finish_command(session_dir, event_id, outcome, 0 if outcome == "completed" else 1, 1,
                                    {"commands": 1, "test_attempts": 1})
        recorder.finish_session(self.root, "known-retry", "complete")
        known_retry = recorder.export_session(self.root, "known-retry")
        self.assertEqual(known_retry["summary"]["retries"], 1)
        self.assertEqual(known_retry["summary"]["repeats"], 2)
        self.assertEqual(known_retry["summary"]["recoveries"], 0)
        # Changed-input recovery is counted once and later success is not a retry.
        recorder.create_session(self.root, "changed-retry", "probe", BASE, revision=BASE, dirty=False)
        session_dir = recorder.session_path(self.root, "changed-retry")
        for digest, outcome in (("a" * 64, "failed"), ("b" * 64, "completed"), ("b" * 64, "completed")):
            event_id = recorder.begin_command(
                session_dir, "test", "test", digest, {"commands": 1, "test_attempts": 1}
            )
            recorder.finish_command(session_dir, event_id, outcome, 0 if outcome == "completed" else 1, 1,
                                    {"commands": 1, "test_attempts": 1})
        recorder.finish_session(self.root, "changed-retry", "complete")
        changed_retry = recorder.export_session(self.root, "changed-retry")
        self.assertEqual(changed_retry["summary"]["retries"], 1)
        self.assertEqual(changed_retry["summary"]["recoveries"], 1)
        self.assertEqual(changed_retry["summary"]["repeats"], 1)
        # Interleaved operations keep independent retry histories.
        recorder.create_session(self.root, "interleaved", "probe", BASE, revision=BASE, dirty=False)
        session_dir = recorder.session_path(self.root, "interleaved")
        for operation, digest, outcome in (
            ("test", "a" * 64, "failed"),
            ("typing", "b" * 64, "completed"),
            ("test", "a" * 64, "completed"),
        ):
            event_id = recorder.begin_command(session_dir, "test", operation, digest, {"commands": 1})
            recorder.finish_command(session_dir, event_id, outcome, 0 if outcome == "completed" else 1, 1,
                                    {"commands": 1})
        recorder.finish_session(self.root, "interleaved", "complete")
        interleaved = recorder.export_session(self.root, "interleaved")
        self.assertEqual(interleaved["summary"]["retries"], 1)
        self.assertEqual(interleaved["summary"]["repeats"], 1)
        self.assertEqual(interleaved["summary"]["recoveries"], 0)

    def test_invalid_session_operations_rejected_before_spawn(self) -> None:
        recorder.create_session(self.root, "closed", "probe", BASE, revision=BASE, dirty=False)
        marker = self.root / "marker.txt"
        code, _, _, _ = tool.run_command(
            self.root, "closed", "test",
            [sys.executable, "-c", "print('ok')"], capture=True, cwd=self.root,
        )
        self.assertEqual(code, 0)
        recorder.finish_session(self.root, "closed", "complete")
        before = {
            path.name: path.read_bytes()
            for path in recorder.session_path(self.root, "closed").iterdir()
            if path.is_file() and path.name != "lock"
        }
        with self.assertRaises(ValueError):
            tool.run_command(
                self.root, "closed", "test",
                [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('EXECUTED_AFTER_FINISH')"],
                capture=True, cwd=self.root,
            )
        self.assertFalse(marker.exists())
        after = {
            path.name: path.read_bytes()
            for path in recorder.session_path(self.root, "closed").iterdir()
            if path.is_file() and path.name != "lock"
        }
        self.assertEqual(after, before)
        # Invalid stage is rejected before spawn.
        recorder.create_session(self.root, "stage", "probe", BASE, revision=BASE, dirty=False)
        with self.assertRaises(ValueError):
            tool.run_command(
                self.root, "stage", "not-a-stage",
                [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('bad')"],
                capture=True, cwd=self.root,
            )
        self.assertFalse(marker.exists())
        # An active writer is rejected before spawn.
        session_dir = recorder.session_path(self.root, "stage")
        event_id = recorder.begin_command(session_dir, "test", "test", None, {"commands": 1})
        with self.assertRaises(ValueError):
            tool.run_command(
                self.root, "stage", "test",
                [sys.executable, "-c", f"open({str(marker)!r}, 'w').write('active')"],
                capture=True, cwd=self.root,
            )
        self.assertFalse(marker.exists())
        recorder.finish_command(session_dir, event_id, "completed", 0, 1, {"commands": 1})
        # Genuine recorder I/O failure on a valid run preserves workload behaviour.
        recorder.create_session(self.root, "iofail", "probe", BASE, revision=BASE, dirty=False)
        with mock.patch.object(recorder, "begin_command", side_effect=OSError("disk full")):
            code, out, _, event = tool.run_command(
                self.root, "iofail", "test",
                [sys.executable, "-c", "print('WORKLOAD_OK')"], capture=True, cwd=self.root,
            )
        self.assertEqual(code, 0)
        self.assertIn("WORKLOAD_OK", out)
        self.assertIsNone(event)
        self.assertTrue(recorder.export_session(self.root, "iofail")["coverage"]["write_failure"])

    def test_checked_in_v1_example_and_classification(self) -> None:
        example = json.loads((ROOT / "examples/workflow-effort/export-v1.json").read_text("utf-8"))
        validate_export(self, example)
        self.assertEqual(example["version"], 1)
        self.assertEqual(example["scenario"], "shared")
        self.assertEqual(example["events"][1]["operation"], "preservation_plan")
        self.assertEqual(example["events"][1]["parent_id"], example["events"][0]["id"])
        self.assertEqual(example["events"][1]["counts"]["consumer_visits"], 2)
        self.assertEqual(set(example["environment"]), {"python", "os"})
        # Allowlist classification; opaque commands carry no digest of raw arguments.
        meta = {"fixture_digest": "a" * 64, "size": 10, "variant": "repeated"}
        self.assertEqual(tool.classify_command(
            [sys.executable, "implementations/python/specmake.py", "build"], ROOT, meta
        )[0], "build")
        self.assertEqual(tool.classify_command(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/python"], ROOT, meta
        )[0], "full_suite")
        self.assertEqual(tool.classify_command(
            [".build/typing/bin/python", "tools/check_types.py"], ROOT, meta
        )[0], "typing")
        opaque = tool.classify_command(
            [sys.executable, "-c", f"print({SENTINEL!r})"], ROOT, meta
        )
        self.assertEqual(opaque[0], "opaque")
        self.assertIsNone(opaque[1])
        self.assertNotIn(SENTINEL, json.dumps(opaque))
