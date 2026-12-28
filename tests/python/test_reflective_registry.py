"""Independent acceptance tests for FR-38 / FM-22 / AC-39 reflective registry."""

import contextlib
import copy
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import (
    observations,
    project,
    revalidation,
    semantic,
    specmake,
    vocabulary,
)


def edge(key, source, target, relation="depends_on", prop="whole@1"):
    return dict(
        id=key,
        source=source,
        target=target,
        relation=relation,
        property=prop,
        context={},
        standing="accepted",
        origin="authored",
        basis={"rule": "ac39"},
    )


class ReflectiveRegistry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        project.initialize(self.root, False)
        self.area = self.root / "specmake-data"
        self.path = self.area / "metadata/semantic.json"
        self.db = self.area / ".build/semantic.sqlite"
        (self.area / "specifications/ledger.md").write_text(
            "## BR-01 Exact balance\nRequire exact balance.\n## FR-01 Posting\nValidate currency.\n"
        )
        (self.area / "metadata/dependencies/trace.json").write_text('{"FR-01":["BR-01"]}')
        self.data = {
            "version": "1",
            "vocabulary": {
                "version": "1",
                "parents": {"money.Currency": "Constraint"},
                "relations": {
                    "money.denominated_in": {
                        "source": "Artifact",
                        "target": "money.Currency",
                        "role": "context",
                    }
                },
            },
            "nodes": {"EUR": {"kind": "money.Currency", "title": "Euro"}},
            "edges": [edge("uses-eur", "FR-01", "EUR", "money.denominated_in")],
        }

    def snapshot(self, **kwargs):
        self.path.write_text(json.dumps(self.data))
        return semantic.snapshot(self.root, specmake.index(self.root), **kwargs)

    def cli(self, *args, fail=False):
        self.path.write_text(json.dumps(self.data))
        with patch.object(sys, "argv", ["specmake", "--project", str(self.root), *args]):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                if fail:
                    with self.assertRaises((SystemExit, ValueError)):
                        code = specmake.main()
                        if code != 0:
                            raise SystemExit(code)
                    return err.getvalue() + out.getvalue()
                self.assertEqual(specmake.main(), 0, err.getvalue())
                return json.loads(out.getvalue())

    def test_roundtrip_and_query_interface(self):
        graph = self.snapshot(audit=True)
        self.assertIn("registry", graph)
        reg = graph["registry"]
        self.assertEqual(reg["ontology"], "specmake")
        self.assertEqual(reg["version"], "1")
        self.assertTrue(reg["digest"])
        self.assertEqual(reg["profile"]["origin"], "installed")
        self.assertFalse(reg["profile"]["reinterpreted"])
        self.assertTrue(reg["profile"]["digest"])
        self.assertTrue(reg["profile"]["interpreter"])

        # Independent parse of the authoritative profile plus extension.
        base = json.loads(vocabulary.PROFILE.read_text("utf8"))
        expected_parents = dict(base["parents"], **self.data["vocabulary"]["parents"])
        expected_relations = dict(base["relations"], **self.data["vocabulary"]["relations"])

        # Independent edge derivation for every parent and ordered endpoint link.
        expected_links = {}
        for k, parent in expected_parents.items():
            if parent is not None:
                expected_links[f"ontology:parent:{k}"] = (
                    vocabulary.kind_id(k),
                    vocabulary.kind_id(parent),
                )
        for r, sig in expected_relations.items():
            expected_links[f"ontology:source:{r}"] = (
                vocabulary.relation_id(r),
                vocabulary.kind_id(sig["source"]),
            )
            expected_links[f"ontology:target:{r}"] = (
                vocabulary.relation_id(r),
                vocabulary.kind_id(sig["target"]),
            )
        actual_links = {eid: (e["source"], e["target"]) for eid, e in reg["edges"].items()}
        self.assertEqual(actual_links, expected_links)

        # Decode round-trip: decode(R(S)) == normalize(S).
        schema = vocabulary.registry(self.data["vocabulary"])
        decoded = vocabulary.decode(reg)
        self.assertEqual(decoded, vocabulary.normalize(schema))
        self.assertEqual(decoded["parents"], expected_parents)
        self.assertEqual(decoded["relations"], expected_relations)

        # Mutation: swapping two distinct endpoint links while keeping definition@1 intact must fail.
        mutated = copy.deepcopy(reg)
        src_edge = mutated["edges"]["ontology:source:money.denominated_in"]
        tgt_edge = mutated["edges"]["ontology:target:money.denominated_in"]
        src_edge["target"], tgt_edge["target"] = tgt_edge["target"], src_edge["target"]
        with self.assertRaisesRegex(ValueError, "endpoint link"):
            vocabulary.decode(mutated)

        # Inspect projected kinds and relations through ordinary graph queries.
        currency_id = vocabulary.kind_id("money.Currency")
        rel_id = vocabulary.relation_id("money.denominated_in")
        shown_kind = self.cli("graph", "show", currency_id)
        self.assertEqual(shown_kind["node"]["kind"], "EntityKind")
        self.assertEqual(shown_kind["node"]["properties"]["parent@1"], "Constraint")
        self.assertEqual(
            shown_kind["node"]["location"],
            {"path": "specmake-data/metadata/semantic.json", "pointer": "/vocabulary/parents/money.Currency"},
        )

        shown_builtin = self.cli("graph", "show", vocabulary.kind_id("Requirement"))
        self.assertEqual(shown_builtin["node"]["properties"]["parent@1"], "Intent")
        self.assertEqual(
            shown_builtin["node"]["location"],
            {"path": "ontology/semantic-index.json", "pointer": "/parents/Requirement"},
        )

        shown_rel = self.cli("graph", "show", rel_id)
        self.assertEqual(shown_rel["node"]["kind"], "RelationKind")
        self.assertEqual(shown_rel["node"]["properties"]["endpoint_roles@1"], ["source", "target"])
        self.assertEqual(
            shown_rel["node"]["properties"]["endpoints@1"],
            {"source": "Artifact", "target": "money.Currency"},
        )
        self.assertEqual(shown_rel["node"]["properties"]["role@1"], "context")

        # Inheritance and endpoint traversal in ordinary explain/impact/why/find/brief.
        chain = self.cli("graph", "explain", currency_id)
        self.assertTrue(
            {
                vocabulary.kind_id("Constraint"),
                vocabulary.kind_id("Intent"),
                vocabulary.kind_id("Artifact"),
                vocabulary.kind_id("Entity"),
            }
            <= set(chain["paths"])
        )
        why = self.cli("graph", "why", rel_id, vocabulary.kind_id("Constraint"))
        self.assertTrue(why["found"])
        impact = self.cli("graph", "impact", currency_id)
        self.assertIn(rel_id, impact["paths"])
        found = self.cli("graph", "find", "money.Currency")
        self.assertIn(currency_id, found["matches"])
        brief = self.cli("graph", "brief", rel_id)
        self.assertIn(currency_id, brief["prerequisites"]["paths"])

        # Missing definitions are explicitly invalid/unknown, never silently invented.
        missing_id = vocabulary.kind_id("money.Missing")
        self.cli("graph", "show", missing_id, fail=True)
        self.data["reads"] = {
            "missing_def": {
                "consumer": "FR-01",
                "target": "*",
                "version": "1",
                "select": {"node": missing_id, "property": "parent@1"},
            }
        }
        partial = self.snapshot()
        self.assertEqual(partial["reads"]["missing_def"]["output"]["state"], "unknown")

    def test_reorder_invariance(self):
        self.data["vocabulary"]["parents"] = {
            "money.Currency": "Constraint",
            "money.Account": "Entity",
        }
        self.data["vocabulary"]["relations"] = {
            "money.denominated_in": {
                "source": "Artifact",
                "target": "money.Currency",
                "role": "context",
            },
            "money.posts_to": {
                "source": "Artifact",
                "target": "money.Account",
                "role": "read",
            },
        }
        first = self.snapshot(cold=True)
        self.data["vocabulary"]["parents"] = {
            "money.Account": "Entity",
            "money.Currency": "Constraint",
        }
        self.data["vocabulary"]["relations"] = {
            "money.posts_to": {
                "source": "Artifact",
                "target": "money.Account",
                "role": "read",
            },
            "money.denominated_in": {
                "source": "Artifact",
                "target": "money.Currency",
                "role": "context",
            },
        }
        second = self.snapshot(cold=True)
        self.assertEqual(first["registry"], second["registry"])
        self.assertEqual(first["vocabulary"], second["vocabulary"])
        self.assertEqual(first, second)

    def test_targeted_invalidation_on_endpoint_change(self):
        self.data["vocabulary"]["parents"]["money.Stablecoin"] = "money.Currency"
        self.data["vocabulary"]["relations"]["money.approved_by"] = {
            "source": "Artifact",
            "target": "Decision",
            "role": "read",
        }
        self.data["nodes"].update(
            {
                "ReadConsumer": {"kind": "Artifact", "title": "Tracked read consumer"},
                "EdgeConsumer": {"kind": "Artifact", "title": "Explicit edge consumer"},
                "RoleReader": {"kind": "Artifact", "title": "Role-only consumer"},
                "Unrelated": {"kind": "Artifact", "title": "Unrelated consumer"},
                "ADR-01": {"kind": "Decision", "title": "Approval"},
                "USDC": {"kind": "money.Stablecoin", "title": "USD Coin"},
            }
        )
        rel_changed = vocabulary.relation_id("money.denominated_in")
        rel_kept = vocabulary.relation_id("money.approved_by")
        self.data["edges"].extend(
            [
                edge("kept-rel", "Unrelated", "ADR-01", "money.approved_by", "title@1"),
                edge("reads-changed-rel", "EdgeConsumer", rel_changed, "depends_on", "endpoints@1"),
                edge("reads-role-only", "RoleReader", rel_changed, "depends_on", "role@1"),
                edge("reads-kept-rel", "Unrelated", rel_kept, "depends_on", "endpoints@1"),
            ]
        )
        self.data["reads"] = {
            "affected_read": {
                "consumer": "ReadConsumer",
                "target": "*",
                "version": "1",
                "select": {"node": rel_changed, "property": "target_type@1"},
            },
            "unrelated_read": {
                "consumer": "Unrelated",
                "target": "*",
                "version": "1",
                "select": {"node": rel_kept, "property": "target_type@1"},
            },
            "ordinary_read": {
                "consumer": "Unrelated",
                "target": "*",
                "version": "1",
                "select": {"node": "BR-01", "property": "title@1"},
            },
        }
        before = self.snapshot(audit=True)

        # 1. Endpoint type change: ReadConsumer, EdgeConsumer, FR-01 affected; Unrelated and RoleReader untouched.
        self.data["vocabulary"]["relations"]["money.denominated_in"]["target"] = "Constraint"
        after_endpoint = self.snapshot(audit=True)
        plan = observations.compare(
            before, after_endpoint, vocabulary.registry(self.data["vocabulary"])
        )
        self.assertIn(rel_changed, plan["changed"])
        self.assertIn("ReadConsumer", plan["recheck"])
        self.assertIn("EdgeConsumer", plan["recheck"])
        self.assertIn("FR-01", plan["recheck"])
        self.assertNotIn("RoleReader", plan["recheck"])
        self.assertNotIn("Unrelated", plan["recheck"])
        self.assertFalse(plan["wider_check_required"])

        # 2. Relation role change: RoleReader and FR-01 affected; Unrelated untouched.
        self.data["vocabulary"]["relations"]["money.denominated_in"]["role"] = "read"
        after_role = self.snapshot(audit=True)
        role_plan = observations.compare(
            after_endpoint, after_role, vocabulary.registry(self.data["vocabulary"])
        )
        self.assertIn("RoleReader", role_plan["recheck"])
        self.assertIn("FR-01", role_plan["recheck"])
        self.assertNotIn("Unrelated", role_plan["recheck"])

        # 3. Ancestor kind change: changing money.Currency parent affects assertion using its subtype.
        self.data["edges"].append(edge("uses-usdc", "FR-01", "USDC", "depends_on", "title@1"))
        before_ancestor = self.snapshot(audit=True)
        self.data["vocabulary"]["relations"]["money.denominated_in"]["target"] = "Entity"
        self.data["vocabulary"]["parents"]["money.Currency"] = "Entity"
        after_ancestor = self.snapshot(audit=True)
        anc_plan = observations.compare(
            before_ancestor, after_ancestor, vocabulary.registry(self.data["vocabulary"])
        )
        self.assertIn("FR-01", anc_plan["recheck"])
        self.assertTrue(any(item["edge"] == "uses-usdc" for item in anc_plan["recheck"]["FR-01"]))
        self.assertNotIn("Unrelated", anc_plan["recheck"])

    def test_invalid_candidate_preserves_prior_generation(self):
        valid = self.snapshot(audit=True)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            meta_before = dict(db.execute("SELECT id, value FROM meta"))
            nodes_before = dict(db.execute("SELECT id, value FROM nodes"))
            edges_before = dict(db.execute("SELECT id, value FROM edges"))

        for bad_parents in (
            {"Entity": "Constraint"},
            {"money.A": "money.B", "money.B": "money.A"},
        ):
            self.data["vocabulary"]["parents"] = bad_parents
            with self.assertRaises(ValueError):
                self.snapshot()
            with contextlib.closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(dict(db.execute("SELECT id, value FROM meta")), meta_before)
                self.assertEqual(dict(db.execute("SELECT id, value FROM nodes")), nodes_before)
                self.assertEqual(dict(db.execute("SELECT id, value FROM edges")), edges_before)

        self.data["vocabulary"]["parents"] = {"money.Currency": "Constraint"}
        self.assertEqual(self.snapshot(audit=True), valid)

    def test_authority_boundary_instances_cannot_modify_registry(self):
        valid = self.snapshot()
        self.data["nodes"][vocabulary.kind_id("money.Currency")] = {
            "kind": "EntityKind",
            "title": "Hijacked",
            "properties": {"parent@1": "Entity"},
        }
        with self.assertRaisesRegex(ValueError, "ontology:"):
            self.snapshot()
        del self.data["nodes"][vocabulary.kind_id("money.Currency")]

        self.data["edges"].append(edge("ontology:fake", "FR-01", "BR-01"))
        with self.assertRaisesRegex(ValueError, "ontology:"):
            self.snapshot()
        self.data["edges"].pop()

        self.data["nodes"]["SpoofKind"] = {
            "kind": "EntityKind",
            "title": "money.Currency",
            "properties": {"parent@1": "Entity"},
        }
        after = self.snapshot()
        self.assertEqual(after["registry"], valid["registry"])
        self.assertEqual(
            after["registry"]["nodes"][vocabulary.kind_id("money.Currency")]["properties"]["parent@1"],
            "Constraint",
        )

    def test_collection_scopes_preserve_legacy_members(self):
        self.data["nodes"]["SpoofKind"] = {"kind": "EntityKind", "title": "Ordinary node"}
        self.data["reads"] = {
            "default_entities": {
                "consumer": "FR-01",
                "target": "*",
                "version": "1",
                "select": {"members": {"kind": "Entity"}},
            },
            "path_entities": {
                "consumer": "FR-01",
                "target": "*",
                "version": "1",
                "select": {"members": {"kind": "Entity", "path": "specmake-data/specifications/*"}},
            },
            "def_kinds": {
                "consumer": "FR-01",
                "target": "*",
                "version": "1",
                "select": {"members": {"kind": "EntityKind", "scope": "definitions"}},
            },
            "all_kinds": {
                "consumer": "FR-01",
                "target": "*",
                "version": "1",
                "select": {"members": {"kind": "EntityKind", "scope": "all"}},
            },
        }
        graph = self.snapshot(audit=True)
        # Default scope preserves legacy instance universe without built-in definitions.
        self.assertEqual(
            graph["reads"]["default_entities"]["output"]["value"],
            ["BR-01", "EUR", "FR-01", "SpoofKind"],
        )
        self.assertEqual(
            graph["reads"]["path_entities"]["output"]["value"],
            ["BR-01", "FR-01"],
        )
        # Definition scope returns exactly projected EntityKind definitions, excluding SpoofKind.
        expected_def_kinds = sorted(
            k for k, n in graph["registry"]["nodes"].items() if n["kind"] == "EntityKind"
        )
        self.assertEqual(graph["reads"]["def_kinds"]["output"]["value"], expected_def_kinds)
        self.assertNotIn("SpoofKind", graph["reads"]["def_kinds"]["output"]["value"])
        self.assertEqual(
            graph["reads"]["all_kinds"]["output"]["value"],
            sorted(expected_def_kinds + ["SpoofKind"]),
        )

    def test_schema_aware_queries_and_invalidation(self):
        req_id = vocabulary.kind_id("Requirement")
        rel_id = vocabulary.relation_id("money.denominated_in")

        # Legacy queries preserve existing paths without implicit schema links.
        legacy_why = self.cli("graph", "why", "FR-01", req_id)
        self.assertFalse(legacy_why["found"])
        legacy_impact = self.cli("graph", "impact", rel_id)
        self.assertNotIn("uses-eur", legacy_impact["paths"])

        # Explicit --schema traversal exposes instance -> kind and injective assertion -> relation links.
        virt_id = vocabulary.assertion_id("uses-eur")
        schema_why = self.cli("graph", "why", "FR-01", req_id, "--schema")
        self.assertTrue(schema_why["found"])
        schema_impact = self.cli("graph", "impact", rel_id, "--schema")
        self.assertIn(virt_id, schema_impact["paths"])
        self.assertIn("FR-01", schema_impact["paths"])
        schema_brief = self.cli("graph", "brief", rel_id, "--schema")
        self.assertIn(virt_id, schema_brief["impact"]["paths"])

    def test_historical_profile_interpretation(self):
        # Place a versioned profile in the project tree and commit two revisions with different signatures.
        profile_dest = self.root / "ontology/semantic-index.json"
        profile_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(vocabulary.PROFILE, profile_dest)
        self.data["nodes"]["DOC-01"] = {"kind": "Documentation", "title": "Guide"}
        self.data["edges"].append(edge("doc-link", "DOC-01", "FR-01", "documents", "title@1"))
        self.path.write_text(json.dumps(self.data))

        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

        git("init", "-q")
        git("add", ".")
        git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "rev1")

        # Rev 2 changes built-in relation `documents` target from Entity to Artifact; facts stay unchanged.
        profile_data = json.loads(profile_dest.read_text("utf8"))
        profile_data["relations"]["documents"]["target"] = "Artifact"
        profile_dest.write_text(json.dumps(profile_data, indent=2) + "\n", "utf8")
        git("add", "ontology/semantic-index.json")
        git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "rev2")

        rev1 = self.cli("graph", "snapshot", "--at", "HEAD~1")
        rev2 = self.cli("graph", "snapshot", "--at", "HEAD")
        doc_rel = vocabulary.relation_id("documents")
        self.assertEqual(rev1["registry"]["profile"]["origin"], "tree")
        self.assertFalse(rev1["registry"]["profile"]["reinterpreted"])
        self.assertEqual(rev2["registry"]["profile"]["origin"], "tree")
        self.assertFalse(rev2["registry"]["profile"]["reinterpreted"])
        self.assertNotEqual(rev1["registry"]["profile"]["digest"], rev2["registry"]["profile"]["digest"])
        self.assertEqual(rev1["registry"]["nodes"][doc_rel]["properties"]["target_type@1"], "Entity")
        self.assertEqual(rev2["registry"]["nodes"][doc_rel]["properties"]["target_type@1"], "Artifact")

        diff = self.cli("graph", "changes", "--since", "HEAD~1", "--at", "HEAD")
        self.assertIn(doc_rel, diff["changed"])
        self.assertIn("DOC-01", diff["recheck"])
        self.assertNotIn("FR-01", diff["recheck"])

    def test_assertion_identity_does_not_collide_with_ordinary_node(self):
        # Unrelated requirement named "uses" alongside an assertion edge also named "uses".
        self.data["nodes"]["uses"] = {"kind": "Requirement", "title": "Unrelated requirement"}
        self.data["edges"] = [edge("uses", "FR-01", "EUR", "money.denominated_in")]
        rel_id = vocabulary.relation_id("money.denominated_in")

        # Legacy query is unchanged.
        self.assertNotIn("uses", self.cli("graph", "impact", rel_id)["paths"])

        # Schema impact identifies the injective virtual assertion and consumer FR-01, NOT the requirement "uses".
        impact = self.cli("graph", "impact", rel_id, "--schema")
        virt_id = vocabulary.assertion_id("uses")
        self.assertIn(virt_id, impact["paths"])
        self.assertIn("FR-01", impact["paths"])
        self.assertNotIn("uses", impact["paths"])
        self.assertFalse(self.cli("graph", "why", "uses", rel_id, "--schema")["found"])

    def test_every_schema_recheck_has_schema_traversal_witness(self):
        # Isolate pure ancestor-parent edits (no relation signature changes) for context and read roles.
        self.data["vocabulary"]["parents"].update(
            {
                "money.RootA": "Entity",
                "money.ChildA": "money.RootA",
                "money.RootB": "Entity",
                "money.ChildB": "money.RootB",
            }
        )
        self.data["vocabulary"]["relations"].update(
            {
                "money.ctx": {"source": "Entity", "target": "Entity", "role": "context"},
                "money.rd": {"source": "Entity", "target": "Entity", "role": "read"},
            }
        )
        self.data["nodes"] = {
            "A": {"kind": "money.ChildA", "title": "A"},
            "B": {"kind": "money.ChildB", "title": "B"},
            "C": {"kind": "money.ChildA", "title": "C"},
            "D": {"kind": "money.ChildB", "title": "D"},
            "Unrelated": {"kind": "Artifact", "title": "Unrelated"},
        }
        self.data["edges"] = [
            edge("ctx-ab", "A", "B", "money.ctx", "title@1"),
            edge("rd-cd", "C", "D", "money.rd", "title@1"),
            edge("unrel", "Unrelated", "BR-01", "depends_on", "title@1"),
        ]

        def assert_all_rechecks_witnessed(before, after, changed_def):
            schema_after = vocabulary.registry(self.data["vocabulary"])
            plan = observations.compare(before, after, schema_after)
            self.assertNotIn("Unrelated", plan["recheck"])
            witnessed = set(
                semantic.query(before, changed_def, reverse=True, include_schema=True)["paths"]
            ) | set(
                semantic.query(after, changed_def, reverse=True, include_schema=True)["paths"]
            )
            for consumer in plan["recheck"]:
                self.assertIn(
                    consumer,
                    witnessed,
                    f"recheck for {consumer} has no schema traversal witness from {changed_def}",
                )
            return plan

        # 1. Source ancestor edit: money.RootA parent Entity -> Artifact.
        b1 = self.snapshot(audit=True)
        self.data["vocabulary"]["parents"]["money.RootA"] = "Artifact"
        a1 = self.snapshot(audit=True)
        p1 = assert_all_rechecks_witnessed(b1, a1, vocabulary.kind_id("money.RootA"))
        self.assertTrue({"A", "B", "C"} <= set(p1["recheck"]))
        self.assertNotIn("D", p1["recheck"])

        # 2. Target ancestor edit: money.RootB parent Entity -> Artifact.
        self.data["vocabulary"]["parents"]["money.RootB"] = "Artifact"
        a2 = self.snapshot(audit=True)
        p2 = assert_all_rechecks_witnessed(a1, a2, vocabulary.kind_id("money.RootB"))
        self.assertTrue({"A", "B", "C"} <= set(p2["recheck"]))
        self.assertNotIn("D", p2["recheck"])

    def test_unsupported_builtin_role_rejected_preserving_prior_generation(self):
        profile_dest = self.root / "ontology/semantic-index.json"
        profile_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(vocabulary.PROFILE, profile_dest)
        valid = self.snapshot(audit=True)
        self.assertEqual(valid["registry"]["profile"]["semantic_version"], semantic.VERSION)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            meta_before = dict(db.execute("SELECT id, value FROM meta"))

        # Unsupported role "typo" on built-in relation must fail with relation name and offending role.
        bad_profile = json.loads(profile_dest.read_text("utf8"))
        bad_profile["relations"]["implements"]["role"] = "typo"
        profile_dest.write_text(json.dumps(bad_profile, indent=2) + "\n", "utf8")
        with self.assertRaisesRegex(ValueError, r"implements.*typo"):
            self.snapshot()
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(dict(db.execute("SELECT id, value FROM meta")), meta_before)

        # Positive control: supported role change on built-in relation succeeds.
        good_profile = json.loads(profile_dest.read_text("utf8"))
        good_profile["relations"]["implements"]["role"] = "context"
        profile_dest.write_text(json.dumps(good_profile, indent=2) + "\n", "utf8")
        updated = self.snapshot(audit=True)
        self.assertEqual(
            updated["registry"]["nodes"][vocabulary.relation_id("implements")]["properties"]["role@1"],
            "context",
        )

    def test_tracked_reads_and_generalized_schema_recheck_property(self):
        # Set up context and read relations, inheritance, direct & indirect reads, and conditional branch.
        self.data["vocabulary"]["parents"].update(
            {
                "money.RootA": "Artifact",
                "money.ChildA": "money.RootA",
                "money.RootB": "Entity",
                "money.ChildB": "money.RootB",
            }
        )
        self.data["vocabulary"]["relations"].update(
            {
                "money.ctx": {"source": "Entity", "target": "Entity", "role": "context"},
                "money.rd": {"source": "Entity", "target": "Entity", "role": "read"},
                "money.alt": {"source": "Entity", "target": "Entity", "role": "read"},
            }
        )
        ctx_rel = vocabulary.relation_id("money.ctx")
        alt_rel = vocabulary.relation_id("money.alt")
        self.data["nodes"] = {
            "A": {"kind": "money.ChildA", "title": "A"},
            "B": {"kind": "money.ChildB", "title": "B"},
            "C": {"kind": "money.ChildA", "title": "C"},
            "D": {"kind": "money.ChildB", "title": "D"},
            "DirectReader": {"kind": "Artifact", "title": "Direct tracked reader"},
            "IndirectReader": {"kind": "Artifact", "title": "Indirect tracked reader"},
            "BranchReader": {"kind": "Artifact", "title": "Conditional branch reader"},
            "ScopedReader": {"kind": "Artifact", "title": "Python-only reader"},
            "MemberReader": {"kind": "Artifact", "title": "Instance membership reader"},
            "DefReader": {"kind": "Artifact", "title": "Definition membership reader"},
            "AllReader": {"kind": "Artifact", "title": "Combined membership reader"},
            "Unrelated": {"kind": "Artifact", "title": "Unrelated control"},
        }
        self.data["edges"] = [
            edge("ctx-ab", "A", "B", "money.ctx", "title@1"),
            edge("rd-cd", "C", "D", "money.rd", "title@1"),
            edge("unrel", "Unrelated", "BR-01", "depends_on", "title@1"),
        ]
        self.data["environment"] = {"use_ctx": True}
        self.data["reads"] = {
            "direct_ctx": {
                "consumer": "DirectReader",
                "target": "*",
                "version": "1",
                "select": {"node": ctx_rel, "property": "source_type@1"},
            },
            "indirect_ctx": {
                "consumer": "IndirectReader",
                "target": "*",
                "version": "1",
                "select": {"query": "direct_ctx"},
            },
            "branch_read": {
                "consumer": "BranchReader",
                "target": "*",
                "version": "1",
                "select": {
                    "if": {"environment": "use_ctx"},
                    "equals": True,
                    "then": {"node": ctx_rel, "property": "source_type@1"},
                    "else": {"node": alt_rel, "property": "source_type@1"},
                },
            },
            "scoped_ctx": {
                "consumer": "ScopedReader",
                "target": "python",
                "version": "1",
                "select": {"node": ctx_rel, "property": "source_type@1"},
            },
            "art_members": {
                "consumer": "MemberReader",
                "target": "*",
                "version": "1",
                "select": {"members": {"kind": "Artifact"}},
            },
            "def_kinds": {
                "consumer": "DefReader",
                "target": "*",
                "version": "1",
                "select": {"members": {"kind": "EntityKind", "scope": "definitions"}},
            },
            "all_kinds": {
                "consumer": "AllReader",
                "target": "*",
                "version": "1",
                "select": {"members": {"kind": "EntityKind", "scope": "all"}},
            },
        }

        def check_property(before, after, changed_def, expected_recheck, target=None):
            schema_after = vocabulary.registry(self.data["vocabulary"])
            plan = observations.compare(before, after, schema_after, target=target)
            self.assertEqual(set(plan["recheck"]), expected_recheck)
            self.assertNotIn("Unrelated", plan["recheck"])
            present = [
                g for g in (before, after) if changed_def in semantic.all_nodes(g, include_schema=True)
            ]
            self.assertTrue(present)
            witnessed = set()
            for g in present:
                witnessed |= set(
                    semantic.query(
                        g, changed_def, reverse=True, target=target, include_schema=True
                    )["paths"]
                )
            self.assertNotIn("Unrelated", witnessed)
            for consumer in plan["recheck"]:
                self.assertIn(
                    consumer,
                    witnessed,
                    f"recheck for {consumer} (target={target}) has no witness from {changed_def}",
                )

        # 1. Endpoint edit on money.ctx (use_ctx=True): BranchReader active on ctx, not alt.
        b0 = self.snapshot(audit=True)
        self.assertNotIn(
            "BranchReader",
            semantic.query(b0, alt_rel, reverse=True, include_schema=True)["paths"],
        )
        self.data["vocabulary"]["relations"]["money.ctx"]["source"] = "Artifact"
        a0 = self.snapshot(audit=True)
        # Matching target (python) includes ScopedReader; disjoint target (other) excludes it.
        check_property(
            b0,
            a0,
            ctx_rel,
            {"A", "B", "DirectReader", "IndirectReader", "BranchReader", "ScopedReader"},
            target="python",
        )
        check_property(
            b0,
            a0,
            ctx_rel,
            {"A", "B", "DirectReader", "IndirectReader", "BranchReader"},
            target="other",
        )

        # 2. Flip active branch to alt: BranchReader moves from ctx to alt.
        self.data["environment"]["use_ctx"] = False
        b1 = self.snapshot(audit=True)
        self.assertNotIn(
            "BranchReader",
            semantic.query(b1, ctx_rel, reverse=True, include_schema=True)["paths"],
        )
        self.assertIn(
            "BranchReader",
            semantic.query(b1, alt_rel, reverse=True, include_schema=True)["paths"],
        )
        self.data["vocabulary"]["relations"]["money.alt"]["source"] = "Artifact"
        a1 = self.snapshot(audit=True)
        check_property(b1, a1, alt_rel, {"BranchReader"})

        # 3. Child-kind parent edit affecting tracked instance-membership read on ancestor kind.
        self.data["vocabulary"]["relations"]["money.ctx"]["source"] = "Entity"
        self.data["vocabulary"]["relations"]["money.alt"]["source"] = "Entity"
        b2 = self.snapshot(audit=True)
        self.data["vocabulary"]["parents"]["money.RootA"] = "Entity"
        a2 = self.snapshot(audit=True)
        check_property(
            b2,
            a2,
            vocabulary.kind_id("money.RootA"),
            {"A", "B", "C", "MemberReader"},
        )
        self.data["vocabulary"]["parents"]["money.RootA"] = "Artifact"
        a2_back = self.snapshot(audit=True)
        check_property(
            a2,
            a2_back,
            vocabulary.kind_id("money.RootA"),
            {"A", "B", "C", "MemberReader"},
        )

        # 4. Definition addition/removal affecting definition-scoped and combined membership reads.
        self.data["vocabulary"]["parents"]["money.Account"] = "Entity"
        a3 = self.snapshot(audit=True)
        check_property(
            a2_back,
            a3,
            vocabulary.kind_id("money.Account"),
            {"DefReader", "AllReader"},
        )
        del self.data["vocabulary"]["parents"]["money.Account"]
        a3_removed = self.snapshot(audit=True)
        check_property(
            a3,
            a3_removed,
            vocabulary.kind_id("money.Account"),
            {"DefReader", "AllReader"},
        )

    def test_partial_snapshot_gaps_preserved_in_schema_inspection(self):
        self.data["vocabulary"]["relations"]["money.ctx"] = {
            "source": "Entity",
            "target": "Entity",
            "role": "context",
        }
        ctx_rel = vocabulary.relation_id("money.ctx")
        virt_id = vocabulary.assertion_id("uses-gap")

        for missing_side, src, dst, existing in (
            ("source", "Missing", "B", "B"),
            ("target", "A", "Missing", "A"),
        ):
            with self.subTest(missing_side=missing_side):
                self.data["nodes"] = {existing: {"kind": "Artifact", "title": existing}}
                self.data["edges"] = [edge("uses-gap", src, dst, "money.ctx", "title@1")]
                partial = self.snapshot()
                self.assertEqual(partial["generation"], "partial")

                # General property: every returned path resolves to displayable nodes across
                # brief, impact, explain, why (with and without --schema), with explicit gap diagnostics.
                for use_schema in (False, True):
                    args_extra = ("--schema",) if use_schema else ()
                    br = self.cli("graph", "brief", ctx_rel, "--depth", "2", *args_extra)
                    self.assertEqual(br["status"], "partial")
                    self.assertNotIn("Missing", br["nodes"])
                    self.assertNotIn("Missing", br["impact"]["paths"])

                    imp = self.cli("graph", "impact", ctx_rel, "--depth", "2", *args_extra)
                    if use_schema:
                        self.assertEqual(imp["status"], "partial")
                    self.assertNotIn("Missing", imp["paths"])

                    exp = self.cli("graph", "explain", existing, "--depth", "2", *args_extra)
                    self.assertNotIn("Missing", exp["paths"])

                    why = self.cli("graph", "why", existing, ctx_rel, *args_extra)
                    self.assertIsInstance(why["found"], bool)

                    if use_schema:
                        self.assertIn(virt_id, br["impact"]["paths"])
                        self.assertIn(existing, br["impact"]["paths"])
                        self.assertTrue(
                            any("uses-gap" in r and "Missing" in r for r in br["reasons"]),
                            f"expected gap reason mentioning uses-gap and Missing, got {br['reasons']}",
                        )
                        self.assertTrue(why["found"])

                # Restoring the missing entity makes the path available and clears the gap.
                self.data["nodes"]["Missing"] = {"kind": "Artifact", "title": "Restored"}
                restored = self.snapshot()
                self.assertEqual(restored["generation"], "complete")
                br_ok = self.cli("graph", "brief", ctx_rel, "--schema", "--depth", "2")
                self.assertEqual(br_ok["status"], "complete")
                self.assertIn("Missing", br_ok["impact"]["paths"])
                self.assertIn(existing, br_ok["impact"]["paths"])

        # Clean snapshot with a retired tombstone remains complete and excludes retired instance links.
        self.data["nodes"] = {"OldNode": {"kind": "Requirement", "retired": True}}
        self.data["edges"] = []
        self.data["reads"] = {}
        clean_retired = self.snapshot()
        self.assertEqual(clean_retired["generation"], "complete")
        imp_req = self.cli("graph", "impact", vocabulary.kind_id("Requirement"), "--schema")
        self.assertEqual(imp_req["status"], "complete")
        self.assertNotIn("OldNode", imp_req["paths"])

        # Partial snapshots from unresolved tracked reads must surface gaps in --schema queries.
        missing_def = vocabulary.kind_id("money.Missing")
        req_kind = vocabulary.kind_id("Requirement")
        for label, select, absent in (
            ("missing_def", {"node": missing_def, "property": "parent@1"}, missing_def),
            ("retired_target", {"node": "OldNode", "property": "title@1"}, "OldNode"),
            ("bad_prop", {"node": req_kind, "property": "typo@1"}, None),
            ("missing_env", {"environment": "UNSET_VAR"}, None),
        ):
            with self.subTest(read_gap=label):
                self.data["reads"] = {
                    label: {
                        "consumer": "FR-01",
                        "target": "*",
                        "version": "1",
                        "select": select,
                    }
                }
                part_read = self.snapshot()
                self.assertEqual(part_read["generation"], "partial")
                exp_read = self.cli("graph", "explain", "FR-01", "--depth", "3", "--schema")
                self.assertEqual(exp_read["status"], "partial")
                self.assertTrue(
                    any(label in r for r in exp_read["reasons"]),
                    f"expected unresolved read reason for {label}, got {exp_read['reasons']}",
                )
                if absent is not None:
                    self.assertNotIn(absent, exp_read["paths"])
                br_read = self.cli("graph", "brief", "FR-01", "--depth", "2", "--schema")
                self.assertEqual(br_read["status"], "partial")
                if absent is not None:
                    self.assertNotIn(absent, br_read["nodes"])
                if label == "bad_prop":
                    imp_bad = self.cli("graph", "impact", req_kind, "--depth", "3", "--schema")
                    self.assertEqual(imp_bad["status"], "partial")
                    self.assertIn("FR-01", imp_bad["paths"])
                    self.assertTrue(any(label in r for r in imp_bad["reasons"]))

    def test_claim_revalidation_with_projected_definitions(self):
        profile_dest = self.root / "ontology/semantic-index.json"
        profile_dest.parent.mkdir(parents=True, exist_ok=True)
        profile_data = json.loads(vocabulary.PROFILE.read_text("utf8"))
        # Distinguish tree-pinned profile from installed PROFILE by changing `documents` role to `context`.
        profile_data["relations"]["documents"]["role"] = "context"
        profile_dest.write_text(json.dumps(profile_data, indent=2) + "\n", "utf8")

        doc_rel = vocabulary.relation_id("documents")
        self.data["nodes"]["CLM-01"] = {
            "kind": "Claim",
            "title": "Schema-bound claim",
            "properties": {"requirement": "FR-01"},
        }
        self.data["edges"].append(
            {
                "id": "claim-reads-doc",
                "source": "CLM-01",
                "target": doc_rel,
                "relation": "depends_on",
                "property": "endpoints@1",
                "context": {"target": "python"},
                "standing": "accepted",
                "origin": "authored",
                "basis": {"rule": "ac39"},
            }
        )
        self.data["reads"] = {
            "claim_role": {
                "consumer": "CLM-01",
                "target": "python",
                "version": "1",
                "select": {"node": doc_rel, "property": "role@1"},
            }
        }
        self.path.write_text(json.dumps(self.data))

        def make_checks():
            return {
                "chk": {
                    "spec": {
                        "claim": "CLM-01",
                        "target": "python",
                        "kind": "test",
                        "version": "1",
                        "inputs": ["specmake-data/specifications/*.md"],
                        "assumptions": ["Pinned ontology profile"],
                        "subjects": ["FR-01"],
                        "command": ["true"],
                    },
                    "scope": ["FR-01", "BR-01"],
                    "unmatched": [],
                    "fingerprint": "validator-v1",
                }
            }

        rows = specmake.index(self.root)
        bound = revalidation.bind(self.root, rows, make_checks(), {})
        self.assertEqual(bound["chk"]["problems"], [])
        self.assertEqual(bound["chk"]["state"], "missing")
        self.assertEqual(bound["chk"]["values"]["claim_role"], "context")

        saved = {
            "chk": {
                "inputs": bound["chk"]["fingerprint"],
                "basis": copy.deepcopy(bound["chk"]["basis"]),
                "validator": copy.deepcopy(bound["chk"]["spec"]),
                "active": copy.deepcopy(bound["chk"]["active"]),
                "result": "passed",
                "exit_code": 0,
            }
        }
        current = revalidation.bind(self.root, rows, make_checks(), saved)
        self.assertEqual(current["chk"]["state"], "passed")

        # Edit only the endpoint signature in the tree-pinned profile; receipt must go stale via links & vocabulary.
        profile_data["relations"]["documents"]["target"] = "Artifact"
        profile_dest.write_text(json.dumps(profile_data, indent=2) + "\n", "utf8")
        after = revalidation.bind(self.root, rows, make_checks(), saved)
        self.assertEqual(after["chk"]["problems"], [])
        self.assertEqual(after["chk"]["state"], "stale")
        self.assertNotEqual(after["chk"]["basis"]["links"], saved["chk"]["basis"]["links"])
        self.assertNotEqual(after["chk"]["basis"]["vocabulary"], saved["chk"]["basis"]["vocabulary"])


    def test_claim_scope_follows_active_schema_witnesses(self):
        path = self.root / "ontology/semantic-index.json"
        path.parent.mkdir(exist_ok=True)
        profile = json.loads(vocabulary.PROFILE.read_text())
        checks = {}
        for key in ("documents", "implements"):
            claim = "claim-" + key
            self.data.setdefault("reads", {})["read-" + key] = dict(consumer=claim, target="python",
                version="1", select=dict(node=vocabulary.relation_id(key), property="role@1"))
            self.data["nodes"][claim] = dict(kind="Claim", title=key, properties={"requirement": "FR-01"})
            self.data["edges"].append(edge("uses-" + key, claim, vocabulary.relation_id(key)))
            spec = dict(claim=claim, target="python", kind="test", version="1", command=["true"],
                        inputs=["specmake-data/specifications/*.md"], assumptions=["Pinned profile"],
                        subjects=["FR-01"])
            checks[key] = dict(spec=spec, scope=["FR-01", "BR-01"], unmatched=[], fingerprint="v1")
        other = edge("foreign", "claim-implements", vocabulary.relation_id("documents"))
        other["context"] = {"target": "other"}
        self.data["edges"].append(other)
        path.write_text(json.dumps(profile))
        self.path.write_text(json.dumps(self.data))
        rows = specmake.index(self.root)
        before = revalidation.bind(self.root, rows, copy.deepcopy(checks), {})
        saved = {k: dict(inputs=c["fingerprint"], basis=c["basis"], validator=c["spec"],
                         active=c["active"], result="passed", exit_code=0) for k, c in before.items()}
        profile["relations"]["documents"]["target"] = "Artifact"
        path.write_text(json.dumps(profile))
        after = revalidation.bind(self.root, rows, copy.deepcopy(checks), saved)
        self.assertEqual({k: c["state"] for k, c in after.items()},
                         {"documents": "stale", "implements": "passed"})
        graph = self.snapshot()
        for key in checks:
            trace = semantic.query(graph, "claim-" + key, target="python", include_schema=True)
            self.assertEqual(vocabulary.relation_id("documents") in trace["paths"], key == "documents")
        graph["generation"] = "partial"
        self.assertNotEqual(revalidation.claim_vocabulary(graph, profile, "claim-implements", "python"),
                            before["implements"]["basis"]["vocabulary"])


if __name__ == "__main__":
    unittest.main()
