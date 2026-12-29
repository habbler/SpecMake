"""AC-70 through AC-72. Independent checks for workflow effort recording, export and replays."""

from __future__ import annotations

import contextlib
import json
import os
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
        store = ROOT / ".build/workflow-effort"
        before_store = sorted(p.name for p in store.iterdir()) if store.exists() else []
        example = ROOT / "examples/evidence-guidance"
        before_example = tool._snapshot_digest(example)
        for size in (10, 100):
            for variant in ("repeated", "shared"):
                digests = {}
                for record in ("on", "off"):
                    report = tool.replay("shared", size, variant, record)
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
                report = tool.replay(scenario, None, None, record)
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
        # Typing is blocked without the separately provisioned recovery environment.
        with mock.patch.object(tool, "_typing_checker", return_value={"available": False, "version": None}):
            blocked = tool.replay("typing", None, None, "on")
        self.assertTrue(blocked["blocked"])
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["errors"], ["typing recovery environment missing or lacks mypy"])
        # If the pinned environment is provisioned, the same replay completes with two attempts.
        recovery = ROOT / ".build/typing/bin/python"
        if recovery.exists():
            report = tool.replay("typing", None, None, "on")
            self.assertTrue(report["ok"], report.get("errors"))
            validate_export(self, report["export"])
            self.assertEqual(report["summary"]["commands"], 2)
            self.assertEqual(report["summary"]["typing_attempts"], 2)
            self.assertEqual(report["summary"]["repeats"], 0)
            self.assertEqual(report["summary"]["retries"], 1)
            self.assertEqual(report["summary"]["recoveries"], 1)
            off = tool.replay("typing", None, None, "off")
            self.assertTrue(off["ok"], off.get("errors"))
        # Unknown internal coverage prevents a claimed improvement.
        with mock.patch.dict(os.environ, {recorder.ENV_INTERNAL: "off"}):
            disabled = tool.replay("shared", 10, "repeated", "on")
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
