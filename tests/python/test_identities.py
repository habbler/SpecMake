import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from implementations.python import identities

ROOT = Path(__file__).resolve().parents[2]


def git(root, *args, check=True):
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="t@example.invalid",
               GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="t@example.invalid")
    result = subprocess.run(["git", *args], cwd=root, text=True, capture_output=True, env=env)
    if check and result.returncode:
        raise AssertionError(f"git {' '.join(args)}: {result.stderr}")
    return result.stdout.strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf8")


def init_repo(root, name="Fixture"):
    root.mkdir(parents=True, exist_ok=True)
    write(root / "specmake.toml", f"""[project]
name = "{name}"
schema = 1
workspace = "."

[sources]
sections = ["specifications/**/*.md"]
""")
    write(root / "metadata/dependencies/trace.json", "{}\n")
    write(root / "metadata/semantic.json", '{"version":"1"}\n')
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "t@example.invalid")
    return root


def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-m", message)
    return git(root, "rev-parse", "HEAD")


class Collisions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def fixture(self, name="Fixture"):
        return init_repo(self.tmp / name, name)

    def test_collision_historical_main_vs_mutation(self):
        report = identities.collisions(ROOT, "125d3bb", "eb7d754")
        self.assertEqual(report["left"], git(ROOT, "rev-parse", "125d3bb^{commit}"))
        self.assertEqual(report["right"], git(ROOT, "rev-parse", "eb7d754^{commit}"))
        self.assertEqual(report["base"], git(ROOT, "merge-base", "125d3bb", "eb7d754"))
        self.assertEqual(report["known"], ["ADR-47", "OBL-50"] + [f"TEST-{n}" for n in range(228, 237)])
        self.assertEqual(report["unknown"], [])
        self.assertTrue(report["complete"])
        by_id = {row["id"]: row for row in report["collisions"]}
        self.assertEqual(by_id["TEST-228"]["left"]["declarations"][0]["anchor_text"],
                         "test_shared_preservation")
        self.assertEqual(by_id["TEST-228"]["right"]["declarations"][0]["anchor_text"],
                         "test_boundary_and_freshness")
        self.assertTrue(by_id["ADR-47"]["left"]["references"])
        self.assertEqual(by_id["ADR-47"]["right"]["references"], [])
        self.assertEqual(by_id["ADR-47"]["origin"], "independent_introduction")

    def test_collision_historical_mutation_vs_coverage(self):
        report = identities.collisions(ROOT, "eb7d754", "0c32e1b")
        self.assertEqual(report["known"], ["ADR-47", "OBL-50"] + [f"TEST-{n}" for n in range(228, 238)])
        self.assertEqual(report["unknown"], [])
        by_id = {row["id"]: row for row in report["collisions"]}
        self.assertEqual(by_id["TEST-237"]["left"]["declarations"][0]["anchor_text"],
                         "test_mutation_snapshot_precedes_index")
        self.assertEqual(by_id["TEST-237"]["right"]["declarations"][0]["anchor_text"],
                         "test_validation_and_staleness")

    def test_collision_ancestor_has_no_collisions(self):
        report = identities.collisions(ROOT, "125d3bb", "0c32e1b")
        self.assertEqual(report["known"], [])
        self.assertEqual(report["unknown"], [])
        self.assertEqual(report["collisions"], [])
        self.assertTrue(report["complete"])

    def test_reviewed_remap_and_reference_witnesses(self):
        report = identities.collisions(ROOT, "125d3bb", "eb7d754")
        by_id = {row["id"]: row for row in report["collisions"]}
        expected = {
            "ADR-47": "ADR-55",
            "OBL-50": "OBL-57",
            "TEST-228": "TEST-361",
            "TEST-229": "TEST-362",
            "TEST-230": "TEST-335",
            "TEST-231": "TEST-336",
            "TEST-232": "TEST-337",
            "TEST-233": "TEST-338",
            "TEST-234": "TEST-339",
            "TEST-235": "TEST-340",
            "TEST-236": "TEST-341",
        }
        for old in expected:
            resolution = by_id[old]["proposed_resolution"]
            self.assertEqual(resolution["left"]["action"], "pending")
            self.assertEqual(resolution["right"]["action"], "pending")
            self.assertTrue(resolution["unresolved"])
        self.assertNotIn("reviewed_remaps", report)
        fixture = json.loads((ROOT / "tests/fixtures/issue50/historical-remaps.json").read_text())
        self.assertEqual(fixture["reviewed"], "2026-12-31")
        for old, new in expected.items():
            self.assertEqual(fixture["remaps"][old], new)
        self.assertIsNone(fixture["remaps"]["TEST-237"])
        self.assertEqual(fixture["unchanged"], ["FR-57", "AC-58", "FM-47"])
        mutation_vs_coverage = identities.collisions(ROOT, "eb7d754", "0c32e1b")
        row237 = {row["id"]: row for row in mutation_vs_coverage["collisions"]}["TEST-237"]
        self.assertEqual(row237["proposed_resolution"]["left"]["action"], "pending")
        self.assertEqual(row237["proposed_resolution"]["right"]["action"], "pending")
        inventory = identities.inventory(ROOT, "3bc17eb")
        self.assertNotIn("TEST-237", report["known"])
        expected_refs = [
            {"kind": "semantic_edge", "witness": "implements-specmake.main-FR-57",
             "field": "basis.decision", "target": "ADR-55"},
            {"kind": "semantic_edge", "witness": "verifies-TEST-361-FR-57",
             "field": "source", "target": "TEST-361"},
            {"kind": "github_binding", "witness": "OBL-57", "field": "binding", "target": "OBL-57"},
        ]
        self.assertEqual(identities.verify_reference_witnesses(inventory, expected_refs), [])
        # Removing the reference or rebinding it to the inherited ADR-47 must fail independent witness checks.
        broken = json.loads(json.dumps(inventory))
        refs = broken["ids"]["ADR-55"]["references"]
        for ref in refs:
            if ref["kind"] == "semantic_edge" and ref["witness"] == "implements-specmake.main-FR-57":
                ref["target"] = "ADR-47"
        self.assertTrue(identities.verify_reference_witnesses(broken, expected_refs))
        removed = json.loads(json.dumps(inventory))
        removed["ids"]["ADR-55"]["references"] = []
        self.assertTrue(identities.verify_reference_witnesses(removed, expected_refs))
        # The reviewed fixture is owned verification input: changing it must stale both
        # the suite receipt fingerprint and the CLM-77 observation without touching real evidence.
        from implementations.python import development, evidence_guidance, outputs, specmake

        fixture_rel = "tests/fixtures/issue50/historical-remaps.json"
        dev_cfg = json.loads((ROOT / "metadata/development.json").read_text(encoding="utf-8"))
        self.assertIn(fixture_rel, dev_cfg["evidence_inputs"])
        rows = specmake.index(ROOT)
        observed = development.evidence_files(ROOT, dev_cfg)
        self.assertIn(fixture_rel, observed)
        baseline_inputs = development.inputs(ROOT, dev_cfg, rows, files=observed)
        perturbed_files = dict(observed)
        perturbed_files[fixture_rel] = "0" * 64
        self.assertNotEqual(
            baseline_inputs, development.inputs(ROOT, dev_cfg, rows, files=perturbed_files)
        )
        claims_cfg = json.loads((ROOT / "metadata/claims.json").read_text(encoding="utf-8"))
        claim = next(item for item in claims_cfg["claims"] if item["id"] == "CLM-77-IDENTITY")
        observation = claim["observations"][0]
        self.assertIn(fixture_rel, observation["test_paths"])
        self.assertIn(fixture_rel, [item.get("path") for item in observation["inputs"]])
        provenance = json.loads((ROOT / "metadata/provenance/claims.json").read_text(encoding="utf-8"))
        record = next(item for item in provenance["observations"] if item["claim_id"] == "CLM-77-IDENTITY")
        self.assertIn(fixture_rel, record["test_digests"])
        input_key = f"input:{fixture_rel}:file:"
        self.assertIn(input_key, record["input_digests"])
        with tempfile.TemporaryDirectory() as tmp:
            copy_root = Path(tmp)
            relative_paths = {
                fixture_rel,
                observation["case_path"],
                observation["subject"],
                *observation["test_paths"],
                *(item["path"] for item in observation["inputs"]),
            }
            for relative in sorted(relative_paths):
                destination = copy_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                if relative == fixture_rel:
                    fixture_text = (ROOT / relative).read_text(encoding="utf-8")
                    destination.write_text(
                        fixture_text.replace('"reviewed": "2026-12-31"', '"reviewed": "2026-12-30"'),
                        encoding="utf-8",
                    )
                else:
                    destination.write_bytes((ROOT / relative).read_bytes())
            changed_bindings = evidence_guidance.observation_binding_digests(copy_root, observation)
            self.assertNotEqual(changed_bindings.get(input_key), record["input_digests"].get(input_key))
            self.assertNotEqual(
                outputs.sha((copy_root / fixture_rel).read_bytes()),
                record["test_digests"][fixture_rel],
            )
            verdict = evidence_guidance.verify_control_observation(
                observation, [record], copy_root, claims_cfg["producers"], {}, False,
                expected_target=claim["target"], claim_expected=claim["expected_outcome"],
                trusted_root=ROOT,
            )
            self.assertEqual(verdict["status"], "stale")

    def test_collision_independent_and_identical_declarations(self):
        root = self.fixture()
        write(root / "specifications/base.md", "## BR-01 Base\n\nBase.\n")
        base = commit(root, "base")
        git(root, "checkout", "-b", "left")
        write(root / "specifications/left.md", "## FR-99 Left\n\nLeft body.\n")
        commit(root, "left")
        git(root, "checkout", base)
        git(root, "checkout", "-b", "right")
        write(root / "specifications/right.md", "## FR-99 Right\n\nRight body.\n")
        commit(root, "right")
        report = identities.collisions(root, "left", "right")
        self.assertEqual(report["known"], ["FR-99"])
        self.assertEqual(report["base"], base)
        self.assertEqual(report["collisions"][0]["status"], "collision")
        # Identical independent declarations still collide.
        git(root, "checkout", "-b", "same", base)
        write(root / "specifications/same.md", "## FR-98 Same\n\nSame.\n")
        commit(root, "same")
        git(root, "checkout", "-b", "same2", base)
        write(root / "specifications/same.md", "## FR-98 Same\n\nSame.\n")
        commit(root, "same2")
        identical = identities.collisions(root, "same", "same2")
        self.assertEqual(identical["known"], ["FR-98"])
        empty = init_repo(self.tmp / "Empty")
        empty_base = commit(empty, "empty base")
        git(empty, "checkout", "-b", "left")
        write(empty / "specifications/left.md", "## FR-01 Left\n\nLeft.\n")
        commit(empty, "left")
        git(empty, "checkout", "-b", "right", empty_base)
        write(empty / "specifications/right.md", "## FR-01 Right\n\nRight.\n")
        commit(empty, "right")
        empty_report = identities.collisions(empty, "left", "right")
        self.assertEqual(empty_report["known"], ["FR-01"])
        self.assertTrue(empty_report["complete"])
        self.assertEqual(empty_report["base"], empty_base)

    def test_inherited_edit_and_move_not_collision(self):
        root = self.fixture()
        write(root / "specifications/base.md", "## FR-01 Original\n\nBody.\n")
        base = commit(root, "base")
        git(root, "checkout", "-b", "left")
        write(root / "specifications/base.md", "## FR-01 Original\n\nLeft edited body.\n")
        commit(root, "edit")
        git(root, "checkout", "-b", "right", base)
        write(root / "specifications/base.md", "## FR-01 Original\n\nRight edited body.\n")
        commit(root, "edit right")
        report = identities.collisions(root, "left", "right")
        self.assertEqual(report["known"], [])
        self.assertEqual(report["unknown"], [])
        self.assertEqual(report["inherited"][0]["status"], "inherited_edit")
        # Unambiguous move on one side stays inherited.
        git(root, "checkout", "-b", "moved", base)
        (root / "specifications/base.md").unlink()
        write(root / "specifications/moved.md", "## FR-01 Original\n\nMoved body.\n")
        commit(root, "move")
        moved = identities.collisions(root, "moved", "right")
        self.assertEqual(moved["known"], [])
        self.assertEqual(moved["unknown"], [])
        self.assertEqual(moved["inherited"][0]["status"], "inherited_move")

    def test_ambiguous_reuse_unknown_and_scope_history_diagnostics(self):
        root = self.fixture()
        write(root / "specifications/base.md", "## FR-01 Original\n\nBody.\n")
        base = commit(root, "base")
        git(root, "checkout", "-b", "left")
        write(root / "specifications/base.md", "## FR-01 Original\n\nLeft.\n")
        commit(root, "left")
        git(root, "checkout", "-b", "reuse", base)
        (root / "specifications/base.md").unlink()
        commit(root, "delete")
        write(root / "specifications/base.md", "## FR-01 Replacement\n\nNew meaning.\n")
        commit(root, "reintroduce")
        reused = identities.collisions(root, "left", "reuse")
        self.assertIn("FR-01", reused["unknown"])
        self.assertNotIn("FR-01", reused["known"])
        self.assertTrue(reused["complete"])
        self.assertFalse(reused["clean"])
        git(root, "checkout", "-b", "same-reuse", base)
        (root / "specifications/base.md").unlink()
        commit(root, "delete unchanged endpoint")
        write(root / "specifications/base.md", "## FR-01 Original\n\nBody.\n")
        commit(root, "restore unchanged endpoint")
        unchanged = identities.collisions(root, base, "same-reuse")
        self.assertIn("FR-01", unchanged["unknown"])
        self.assertNotIn("FR-01", unchanged["known"])
        self.assertTrue(unchanged["complete"])
        self.assertFalse(unchanged["clean"])
        # Incompatible project scope is explicit.
        git(root, "checkout", "-b", "scope", base)
        write(root / "specmake.toml", (root / "specmake.toml").read_text().replace('name = "Fixture"', 'name = "Other"'))
        commit(root, "scope")
        scope = identities.collisions(root, "left", "scope")
        self.assertFalse(scope["complete"])
        self.assertTrue(any("scope" in item.lower() or "project" in item.lower() for item in scope["diagnostics"]))
        # Unrelated histories have no merge base.
        git(root, "checkout", "--orphan", "orphan")
        git(root, "rm", "-rf", ".")
        write(root / "specifications/base.md", "## FR-01 Original\n\nOrphan.\n")
        write(root / "specmake.toml", (self.tmp / "Fixture" / "specmake.toml").read_text() if False else """[project]
name = "Fixture"
schema = 1
workspace = "."

[sources]
sections = ["specifications/**/*.md"]
""")
        write(root / "metadata/dependencies/trace.json", "{}\n")
        commit(root, "orphan")
        orphan = identities.collisions(root, "left", "orphan")
        self.assertFalse(orphan["complete"])
        self.assertTrue(any("merge base" in item.lower() for item in orphan["diagnostics"]))

    def test_inventory_sources_whole_files_workflows_obligations_semantic_and_refs(self):
        root = self.fixture()
        write(root / "specifications/spec.md", "## FR-01 Requirement\n\nBody.\n\n## ADR-01 Decision\n\nDecision.\n\n## FM-01 Predicate\n\nPredicate.\n\n## AC-01 Example\n\nExample.\n")
        write(root / "src/demo.py", "VALUE = 1\n")
        write(root / "examples/spec.md", "## EX-01 Example\n\nNot declared.\n")
        write(root / "metadata/dependencies/trace.json", json.dumps({"FR-01": ["ADR-01"]}))
        write(root / "metadata/obligations/OBL-01.json", json.dumps({
            "title": "Decide", "kind": "decision", "question": "Question?",
            "cases": {"one-case": "One."}, "links": {"requirement": ["FR-01"]},
            "targets": ["python"], "blocked_by": [], "escalate": False}))
        write(root / "tests/test_demo.py", "\ndef test_demo():\n    pass\n")
        write(root / "metadata/semantic.json", json.dumps({
            "version": "1",
            "nodes": {
                "TEST-001": {"kind": "Test", "regions": [{"path": "tests/test_demo.py", "role": "declaration",
                                                           "ordinal": 0, "text": "def test_demo(", "prefix": "\n"}]},
                "FR-01": {"properties": {"relevancy": [{"requirement": "FR-01"}]}},
            },
            "edges": [{"id": "verifies-TEST-001-FR-01", "source": "TEST-001", "target": "FR-01",
                       "relation": "verifies", "property": "whole@1", "context": {"target": "python"},
                       "standing": "accepted", "origin": "authored",
                       "basis": {"case": "AC-01", "contract": "FM-01", "decision": "ADR-01"}}],
        }))
        write(root / ".agents/skills/demo/contract.json", json.dumps({
            "id": "SK-01", "name": "demo", "version": 1, "requires": ["FR-01"],
            "inputs": ["input"], "outputs": ["output"], "validators": ["check"], "preserves": ["meaning"]}))
        write(root / ".agents/skills/demo/SKILL.md", "---\nname: demo\ndescription: Demo workflow.\n---\n\nDo work.\n")
        text = (root / "specmake.toml").read_text().replace("[sources]\n", "[project]\nworkflows = true\n\n[sources]\n")
        # Build a clean valid config with workflows and a whole-file artifact.
        write(root / "specmake.toml", """[project]
name = "Fixture"
schema = 1
workspace = "."
workflows = true

[sources]
sections = ["specifications/**/*.md"]

[files]
SRC-01 = "src/demo.py"
""")
        commit(root, "inventory")
        inv = identities.inventory(root, "HEAD")
        self.assertTrue(inv["known"])
        for key in ("FR-01", "ADR-01", "SRC-01", "SK-01", "PROC-01", "OBL-01", "TEST-001"):
            self.assertIn(key, inv["ids"])
        self.assertNotIn("EX-01", inv["ids"])
        self.assertEqual(inv["ids"]["FR-01"]["declarations"][0]["title"], "Requirement")
        self.assertIn("start", inv["ids"]["FR-01"]["declarations"][0]["locator"])
        self.assertTrue(inv["ids"]["FR-01"]["references"])
        self.assertIn("python", inv["ids"]["OBL-01"]["targets"])
        self.assertTrue(any(c.get("target") == "python" for c in inv["ids"]["TEST-001"]["contexts"]))

    def test_inventory_duplicates_and_dangling_diagnostics(self):
        root = self.fixture()
        write(root / "specifications/spec.md", "## FR-01 One\n\nA.\n\n## FR-01 Two\n\nB.\n")
        commit(root, "duplicate")
        inv = identities.inventory(root, "HEAD")
        self.assertFalse(inv["known"])
        self.assertTrue(any("duplicate" in item.lower() for item in inv["diagnostics"]))
        report = identities.collisions(root, "HEAD", "HEAD")
        self.assertFalse(report["complete"])
        self.assertTrue(report["diagnostics"])
        other = self.fixture("Dangling")
        write(other / "specifications/spec.md", "## FR-02 One\n\nA.\n")
        write(other / "metadata/dependencies/trace.json", json.dumps({"FR-02": ["FR-999"]}))
        commit(other, "dangling")
        dangling = identities.inventory(other, "HEAD")
        self.assertFalse(dangling["known"])
        self.assertTrue(any("FR-999" in item for item in dangling["diagnostics"]))

def write_ledger(root, allocations=None, project="Fixture"):
    data = {"version": 1, "project": project, "allocations": allocations or []}
    write(root / "metadata/identity-reservations.json", json.dumps(data, indent=2, sort_keys=True) + "\n")
    return data


def allocation(issue, base, ids, status="active"):
    return {"issue": issue, "base": base, "ids": sorted(ids), "status": status}


def run_cli(root, *args):
    return subprocess.run(
        [sys.executable, str(ROOT / "implementations/python/specmake.py"), "--project", str(root),
         "identities", *args],
        cwd=ROOT, text=True, capture_output=True,
    )


class Reservations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def fixture(self, name="Fixture"):
        root = init_repo(self.tmp / name, name)
        write(root / "specifications/base.md", "## BR-01 Base\n\nBase.\n")
        commit(root, "base")
        return root

    def test_reserve_preview_validates_authority_and_outputs_ledger(self):
        root = self.fixture()
        sha = git(root, "rev-parse", "HEAD")
        before_status = git(root, "status", "--porcelain")
        result = identities.reserve(root, "refs/heads/main", sha, 50, ["FR-03", "FR-02"])
        self.assertEqual(result["base"], sha)
        self.assertEqual(result["issue"], 50)
        self.assertEqual(result["available"], ["FR-02", "FR-03"])
        self.assertEqual(result["consumed"], [])
        local = identities.reserve(root, "refs/heads/main", sha, 50, ["FR-001"])
        self.assertEqual(local["available"], ["FR-001"])
        self.assertEqual(local["consumed"], [])
        self.assertEqual(result["ledger"], {
            "version": 1, "project": "Fixture",
            "allocations": [{"issue": 50, "base": sha, "ids": ["FR-02", "FR-03"], "status": "active"}],
        })
        self.assertFalse((root / "metadata/identity-reservations.json").exists())
        self.assertEqual(git(root, "rev-parse", "refs/heads/main"), sha)
        self.assertEqual(git(root, "status", "--porcelain"), before_status)
        with self.assertRaisesRegex(ValueError, "expected"):
            identities.reserve(root, "refs/heads/main", "0" * 40, 50, ["FR-02"])
        with self.assertRaisesRegex(ValueError, "issue"):
            identities.reserve(root, "refs/heads/main", sha, 0, ["FR-02"])

    def test_reserve_rejects_declared_reserved_retired_and_malformed(self):
        root = self.fixture()
        sha = git(root, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "BR-01"):
            identities.reserve(root, "refs/heads/main", sha, 50, ["BR-01"])
        write_ledger(root, [
            allocation(50, sha, ["FR-02"], "active"),
            allocation(49, sha, ["FR-04"], "retired"),
        ])
        commit(root, "ledger")
        sha2 = git(root, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "FR-02"):
            identities.reserve(root, "refs/heads/main", sha2, 51, ["FR-02"])
        with self.assertRaisesRegex(ValueError, "FR-04"):
            identities.reserve(root, "refs/heads/main", sha2, 51, ["FR-04"])
        for bad in ("fr-03", "FR-03x", "FR-", "-03", "FR 03", "not-an-id"):
            with self.assertRaises(ValueError):
                identities.reserve(root, "refs/heads/main", sha2, 51, [bad])
        valid = {"version": 1, "project": "Fixture", "allocations": []}
        for bad in (
            {"version": 2, "project": "Fixture", "allocations": []},
            {"version": 1, "project": "Fixture", "allocations": [], "extra": True},
            {"version": 1, "project": "Other", "allocations": []},
            {"version": 1, "project": "Fixture", "allocations": [{"issue": 1, "base": "abc", "ids": ["FR-03"], "status": "active"}]},
            {"version": 1, "project": "Fixture", "allocations": [{"issue": 1, "base": sha, "ids": ["FR-03"], "status": "cancelled"}]},
            {"version": 1, "project": "Fixture", "allocations": [{"issue": True, "base": sha, "ids": ["FR-03"], "status": "active"}]},
        ):
            with self.assertRaises(ValueError):
                identities.validate_ledger(bad, "Fixture")
        self.assertEqual(identities.validate_ledger(valid, "Fixture"), valid)
        history = self.fixture("History")
        write(history / "metadata/semantic.json", json.dumps({
            "version": "1", "nodes": {"TEST-901": {"kind": "Test", "properties": {}}}, "edges": []}))
        write(history / "metadata/obligations/OBL-901.json", json.dumps({
            "title": "Old", "kind": "decision", "question": "Old?", "cases": {"old": "Old."},
            "links": {"requirement": ["BR-01"]}, "targets": [], "blocked_by": [], "escalate": False}))
        commit(history, "publish prior declarations")
        write(history / "metadata/semantic.json", '{"version":"1"}\n')
        (history / "metadata/obligations/OBL-901.json").unlink()
        commit(history, "delete prior declarations")
        history_sha = git(history, "rev-parse", "HEAD")
        for old_id in ("TEST-901", "OBL-901"):
            with self.assertRaisesRegex(ValueError, "history"):
                identities.reserve(history, "refs/heads/main", history_sha, 50, [old_id])
        shallow = self.tmp / "shallow"
        subprocess.run(["git", "clone", "--depth", "1", "--branch", "main",
                        history.resolve().as_uri(), str(shallow)], check=True, capture_output=True)
        shallow_sha = git(shallow, "rev-parse", "HEAD")
        with self.assertRaisesRegex(ValueError, "uncertainty"):
            identities.reserve(shallow, "refs/heads/main", shallow_sha, 50, ["FR-02"])

    def test_ledger_transition_append_retire_and_negative_controls(self):
        sha = "a" * 40
        sha2 = "b" * 40
        empty = {"version": 1, "project": "Fixture", "allocations": []}
        old = {"version": 1, "project": "Fixture", "allocations": [allocation(50, sha, ["FR-03"], "active")]}
        appended = {"version": 1, "project": "Fixture", "allocations": [
            allocation(51, sha2, ["FR-04"], "active"), allocation(50, sha, ["FR-03"], "active")]}
        normalized = identities.validate_transition(old, appended, "Fixture", authority_base=sha2)
        self.assertEqual(normalized["allocations"][0]["issue"], 50)
        retired = {"version": 1, "project": "Fixture", "allocations": [allocation(50, sha, ["FR-03"], "retired")]}
        self.assertEqual(identities.validate_transition(old, retired, "Fixture")["allocations"][0]["status"], "retired")
        self.assertEqual(identities.validate_transition(empty, old, "Fixture", authority_base=sha)["allocations"][0]["ids"], ["FR-03"])
        with self.assertRaisesRegex(ValueError, "pinned|authority"):
            identities.validate_transition(empty, old, "Fixture")
        with self.assertRaisesRegex(ValueError, "match|authority"):
            identities.validate_transition(empty, old, "Fixture", authority_base=sha2)
        negatives = [
            {"version": 1, "project": "Fixture", "allocations": [allocation(52, sha, ["FR-03"], "active")]},
            {"version": 1, "project": "Fixture", "allocations": [allocation(50, sha2, ["FR-03"], "active")]},
            {"version": 1, "project": "Fixture", "allocations": [allocation(50, sha, ["FR-05"], "active")]},
            {"version": 1, "project": "Fixture", "allocations": []},
            {"version": 1, "project": "Fixture", "allocations": [
                allocation(50, sha, ["FR-03"], "active"), allocation(50, sha, ["FR-03"], "active")]},
            {"version": 1, "project": "Fixture", "allocations": [
                allocation(50, sha, ["FR-03"], "active"), allocation(51, sha2, ["FR-03"], "active")]},
            {"version": 1, "project": "Fixture", "allocations": [
                allocation(50, sha, ["FR-03"], "active"), allocation(51, sha2, ["FR-04"], "active")]},
        ]
        for new in negatives:
            with self.assertRaises(ValueError):
                identities.validate_transition(old, new, "Fixture", declared_ids={"FR-04"}, authority_base=sha2)
        with self.assertRaises(ValueError):
            identities.validate_transition(retired, old, "Fixture")
        with self.assertRaises(ValueError):
            identities.validate_transition(old, old, "Other")

    def test_reservation_race_cas_and_disjoint_union(self):
        root = self.fixture()
        tip = git(root, "rev-parse", "HEAD")
        empty = {"version": 1, "project": "Fixture", "allocations": []}
        first = identities.reserve(root, "refs/heads/main", tip, 50, ["FR-02"])
        second = identities.reserve(root, "refs/heads/main", tip, 51, ["FR-02"])
        self.assertEqual(first["ledger"]["allocations"][0]["ids"], ["FR-02"])
        self.assertEqual(second["ledger"]["allocations"][0]["ids"], ["FR-02"])
        # Land the first proposed ledger through a disposable Git CAS.
        def commit_ledger(ledger):
            git(root, "reset", "--hard", tip)
            write(root / "metadata/identity-reservations.json", json.dumps(ledger, indent=2, sort_keys=True) + "\n")
            git(root, "add", "-A")
            tree = git(root, "write-tree")
            return git(root, "commit-tree", tree, "-p", tip, "-m", "reserve")
        c1 = commit_ledger(first["ledger"])
        c2 = commit_ledger(second["ledger"])
        git(root, "update-ref", "refs/heads/reserved", tip)
        git(root, "update-ref", "refs/heads/reserved", c1, tip)
        failed = subprocess.run(["git", "update-ref", "refs/heads/reserved", c2, tip], cwd=root,
                                text=True, capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        retry = identities.reserve(root, "refs/heads/reserved", c1, 51, ["FR-03"])
        self.assertEqual(retry["ledger"]["allocations"], [
            allocation(50, tip, ["FR-02"], "active"),
            allocation(51, c1, ["FR-03"], "active"),
        ])
        self.assertEqual(retry["consumed"], [])
        self.assertEqual(retry["available"], ["FR-03"])
        self.assertEqual(
            identities.validate_transition(first["ledger"], retry["ledger"], "Fixture", authority_base=c1),
            retry["ledger"],
        )
        # Disjoint same-base additions compose to the same normalized ledger in either order.
        a = {"version": 1, "project": "Fixture", "allocations": [
            allocation(50, tip, ["FR-02"], "active"), allocation(51, tip, ["FR-03"], "active")]}
        b = {"version": 1, "project": "Fixture", "allocations": list(reversed(a["allocations"]))}
        self.assertEqual(identities.validate_ledger(a, "Fixture"), identities.validate_ledger(b, "Fixture"))
        self.assertEqual(
            identities.validate_transition(empty, a, "Fixture", authority_base=tip),
            identities.validate_transition(empty, b, "Fixture", authority_base=tip),
        )
        git(root, "reset", "--hard", tip)

    def test_check_correct_issue_passes_and_reports_consumed_remaining(self):
        root = self.fixture()
        tip = git(root, "rev-parse", "HEAD")
        write_ledger(root, [allocation(50, tip, ["FR-03", "FR-04", "FR-05"], "active")])
        commit(root, "ledger")
        authority = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-b", "candidate")
        write(root / "specifications/candidate.md", "## FR-03 Reserved\n\nNew.\n")
        commit(root, "candidate")
        result = identities.check(root, "main", "candidate", 50)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["consumed"], ["FR-03"])
        self.assertEqual(result["remaining"], ["FR-04", "FR-05"])
        self.assertEqual(result["new_ids"], ["FR-03"])
        self.assertEqual(result["diagnostics"], [])
        self.assertEqual(result["authority"], authority)

    def test_check_wrong_issue_nonreserved_exhausted_retired_fail(self):
        root = self.fixture()
        tip = git(root, "rev-parse", "HEAD")
        write_ledger(root, [
            allocation(50, tip, ["FR-03"], "active"),
            allocation(49, tip, ["FR-06"], "retired"),
        ])
        commit(root, "ledger")
        git(root, "checkout", "-b", "candidate")
        write(root / "specifications/candidate.md", "## FR-03 Reserved\n\nNew.\n")
        commit(root, "candidate")
        wrong = identities.check(root, "main", "candidate", 51)
        self.assertFalse(wrong["ok"])
        self.assertTrue(any("FR-03" in item and "issue" in item.lower() for item in wrong["diagnostics"]))
        git(root, "checkout", "main")
        git(root, "checkout", "-b", "nonreserved")
        write(root / "specifications/nonreserved.md", "## FR-04 Missing\n\nNew.\n")
        commit(root, "nonreserved")
        missing = identities.check(root, "main", "nonreserved", 50)
        self.assertFalse(missing["ok"])
        self.assertTrue(any("FR-04" in item and ("reserved" in item.lower() or "exhaust" in item.lower())
                            for item in missing["diagnostics"]))
        git(root, "checkout", "main")
        git(root, "checkout", "-b", "retired")
        write(root / "specifications/retired.md", "## FR-06 Retired\n\nNew.\n")
        commit(root, "retired")
        retired = identities.check(root, "main", "retired", 50)
        self.assertFalse(retired["ok"])
        self.assertTrue(any("FR-06" in item and "retired" in item.lower() for item in retired["diagnostics"]))

    def test_check_ledger_tampering_stale_ancestor_and_missing_ledger(self):
        root = self.fixture()
        tip = git(root, "rev-parse", "HEAD")
        # Legacy no ledger is advisory and not a gate.
        git(root, "checkout", "-b", "legacy")
        write(root / "specifications/legacy.md", "## FR-03 Legacy\n\nNew.\n")
        commit(root, "legacy")
        legacy = identities.check(root, "main", "legacy", 50)
        self.assertEqual(legacy["status"], "unavailable")
        self.assertTrue(legacy["advisory"])
        self.assertTrue(legacy["ok"])
        self.assertTrue(legacy["diagnostics"])
        # Ledger tampering in candidate fails.
        git(root, "checkout", "main")
        write_ledger(root, [allocation(50, tip, ["FR-03"], "active")])
        commit(root, "ledger")
        git(root, "checkout", "-b", "tampered")
        write(root / "specifications/tampered.md", "## FR-03 Reserved\n\nNew.\n")
        write_ledger(root, [allocation(50, tip, ["FR-03", "FR-04"], "active")])
        commit(root, "tampered")
        tampered = identities.check(root, "main", "tampered", 50)
        self.assertFalse(tampered["ok"])
        self.assertTrue(any("ledger" in item.lower() for item in tampered["diagnostics"]))
        # Candidate older than authority is rejected.
        git(root, "checkout", "main")
        git(root, "checkout", "-b", "old", tip)
        stale = identities.check(root, "main", "old", 50)
        self.assertFalse(stale["ok"])
        self.assertTrue(any("descendant" in item.lower() or "authority" in item.lower() for item in stale["diagnostics"]))

    def test_check_existing_move_edit_and_uncertain_lineage(self):
        root = self.fixture()
        write(root / "specifications/existing.md", "## FR-01 Existing\n\nOriginal body.\n")
        write_ledger(root, [])
        commit(root, "existing")
        git(root, "checkout", "-b", "moved")
        (root / "specifications/existing.md").unlink()
        write(root / "specifications/moved.md", "## FR-01 Existing\n\nEdited body.\n")
        commit(root, "move")
        moved = identities.check(root, "main", "moved", 50)
        self.assertTrue(moved["ok"], moved)
        self.assertEqual(moved["inherited"][0]["id"], "FR-01")
        self.assertEqual(moved["inherited"][0]["status"], "inherited_move")
        git(root, "checkout", "main")
        git(root, "checkout", "-b", "reuse")
        (root / "specifications/existing.md").unlink()
        commit(root, "delete")
        write(root / "specifications/existing.md", "## FR-01 Replacement\n\nNew meaning.\n")
        commit(root, "reintroduce")
        reused = identities.check(root, "main", "reuse", 50)
        self.assertFalse(reused["ok"])
        self.assertIn("FR-01", reused["uncertain"])
        self.assertTrue(any("FR-01" in item for item in reused["diagnostics"]))

    def test_read_only_no_tracked_writes_and_no_candidate_execution(self):
        root = self.fixture()
        tip = git(root, "rev-parse", "HEAD")
        write_ledger(root, [allocation(50, tip, ["FR-03"], "active")])
        write(root / "specifications/sentinel.py", "open('EXECUTED', 'w').write('bad')\n")
        commit(root, "ledger")
        authority = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-b", "candidate")
        write(root / "specifications/candidate.md", "## FR-03 Reserved\n\nNew.\n")
        commit(root, "candidate")
        before = git(root, "status", "--porcelain")
        identities.reserve(root, "main", authority, 51, ["FR-04"])
        identities.collisions(root, "main", "candidate")
        identities.check(root, "main", "candidate", 50)
        self.assertEqual(git(root, "status", "--porcelain"), before)
        self.assertFalse((root / "EXECUTED").exists())
        self.assertEqual(git(root, "rev-parse", "main"), authority)

    def test_cli_json_diagnostics_and_bootstrap_ledger(self):
        root = self.fixture()
        tip = git(root, "rev-parse", "HEAD")
        ok = run_cli(root, "reserve", "--authority-ref", "main", "--expect", tip,
                     "--issue", "50", "--ids", "FR-03")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        payload = json.loads(ok.stdout)
        self.assertEqual(payload["issue"], 50)
        self.assertEqual(payload["available"], ["FR-03"])
        bad = run_cli(root, "reserve", "--authority-ref", "main", "--expect", "0" * 40,
                      "--issue", "50", "--ids", "FR-03")
        self.assertNotEqual(bad.returncode, 0)
        self.assertTrue(bad.stdout.strip() or bad.stderr.strip())
        if bad.stdout.strip():
            self.assertTrue(json.loads(bad.stdout)["diagnostics"])
        # Fixed fixture preserves the #50 bootstrap assertions without binding the live ledger.
        # The live workspace ledger transition is checked separately by the advisory CI job
        # and coordinator review; this suite must not silently certify the live ledger.
        bootstrap_row = {
            "issue": 50,
            "base": "bb042a652c5158e64f35c3ad3ab3d53184953130",
            "ids": [
                "AC-77", "ADR-57", "FM-66", "FR-76", "OBL-60",
                "TEST-372", "TEST-373", "TEST-374", "TEST-375", "TEST-376",
                "TEST-377", "TEST-378", "TEST-379", "TEST-380", "TEST-381",
                "TEST-382", "TEST-383", "TEST-384", "TEST-385", "TEST-386",
                "TEST-387", "TEST-388", "TEST-389", "TEST-390",
            ],
            "status": "active",
        }
        cohorts = {
            "bootstrap": {
                "version": 1,
                "project": "SpecMake",
                "allocations": [bootstrap_row],
            },
            "later": {
                "version": 1,
                "project": "SpecMake",
                "allocations": [
                    bootstrap_row,
                    {
                        "issue": 51,
                        "base": "260a2e69a84743585b8edf8b4119734e477082b6",
                        "ids": ["FR-901"],
                        "status": "active",
                    },
                ],
            },
        }
        ledger = cohorts["bootstrap"]
        self.assertEqual(ledger["project"], "SpecMake")
        self.assertEqual(ledger["version"], 1)
        self.assertEqual(len(ledger["allocations"]), 1)
        rows = [row for row in ledger["allocations"] if row["issue"] == 50]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["base"], "bb042a652c5158e64f35c3ad3ab3d53184953130")
        expected = {"FR-76", "FM-66", "AC-77", "ADR-57", "OBL-60"} | {f"TEST-{n}" for n in range(372, 391)}
        self.assertEqual(set(rows[0]["ids"]), expected)
        identities.validate_ledger(ledger, "SpecMake")
        empty = {"version": 1, "project": "SpecMake", "allocations": []}
        identities.validate_transition(empty, ledger, "SpecMake", authority_base=rows[0]["base"])
        with self.assertRaises(ValueError):
            identities.validate_transition(empty, ledger, "SpecMake")
        later = cohorts["later"]
        later_row = next(row for row in later["allocations"] if row["issue"] == 51)
        later_base = "260a2e69a84743585b8edf8b4119734e477082b6"
        self.assertEqual(later_row["base"], later_base)
        self.assertEqual(later_row["ids"], ["FR-901"])
        self.assertEqual(
            identities.validate_transition(ledger, later, "SpecMake", authority_base=later_base),
            identities.validate_ledger(later, "SpecMake"),
        )
        with self.assertRaises(ValueError):
            identities.validate_transition(empty, later, "SpecMake", authority_base=rows[0]["base"])
