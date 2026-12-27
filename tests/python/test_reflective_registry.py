"""Independent acceptance tests for FR-38 / FM-22 / AC-39 reflective registry."""

import contextlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from implementations.python import (
    observations,
    project,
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

        # Independent parse of the authoritative profile plus extension.
        base = json.loads(vocabulary.PROFILE.read_text("utf8"))
        expected_parents = dict(base["parents"], **self.data["vocabulary"]["parents"])
        expected_relations = dict(base["relations"], **self.data["vocabulary"]["relations"])

        # Decode round-trip: decode(R(S)) == normalize(S).
        schema = vocabulary.registry(self.data["vocabulary"])
        decoded = vocabulary.decode(reg)
        self.assertEqual(decoded, vocabulary.normalize(schema))
        self.assertEqual(decoded["parents"], expected_parents)
        self.assertEqual(decoded["relations"], expected_relations)

        # Inspect every projected kind and relation through ordinary graph queries.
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
        self.data["vocabulary"]["relations"]["money.approved_by"] = {
            "source": "Artifact",
            "target": "Decision",
            "role": "read",
        }
        self.data["nodes"].update(
            {
                "Affected": {"kind": "Artifact", "title": "Affected consumer"},
                "Unrelated": {"kind": "Artifact", "title": "Unrelated consumer"},
                "ADR-01": {"kind": "Decision", "title": "Approval"},
            }
        )
        rel_changed = vocabulary.relation_id("money.denominated_in")
        rel_kept = vocabulary.relation_id("money.approved_by")
        self.data["edges"].extend(
            [
                edge("kept-rel", "Unrelated", "ADR-01", "money.approved_by", "title@1"),
                edge("reads-changed-rel", "Affected", rel_changed, "depends_on", "endpoints@1"),
                edge("reads-kept-rel", "Unrelated", rel_kept, "depends_on", "endpoints@1"),
            ]
        )
        self.data["reads"] = {
            "affected_read": {
                "consumer": "Affected",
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
        # Change only money.denominated_in's target type from money.Currency to Constraint.
        self.data["vocabulary"]["relations"]["money.denominated_in"]["target"] = "Constraint"
        after = self.snapshot(audit=True)
        schema_after = vocabulary.registry(self.data["vocabulary"])
        plan = observations.compare(before, after, schema_after)

        self.assertIn(rel_changed, plan["changed"])
        self.assertIn("Affected", plan["recheck"])
        self.assertIn("FR-01", plan["recheck"])
        self.assertNotIn("Unrelated", plan["recheck"])
        self.assertFalse(plan["wider_check_required"])

    def test_invalid_candidate_preserves_prior_generation(self):
        valid = self.snapshot(audit=True)
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            meta_before = dict(db.execute("SELECT id, value FROM meta"))
            nodes_before = dict(db.execute("SELECT id, value FROM nodes"))
            edges_before = dict(db.execute("SELECT id, value FROM edges"))

        # Duplicate kind and inheritance cycle must both fail without replacing prior generation.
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

        # Restoring valid schema reproduces the exact valid snapshot.
        self.data["vocabulary"]["parents"] = {"money.Currency": "Constraint"}
        self.assertEqual(self.snapshot(audit=True), valid)

    def test_authority_boundary_instances_cannot_modify_registry(self):
        valid = self.snapshot()
        # Ordinary instance attempting to shadow a registry ID is rejected.
        self.data["nodes"][vocabulary.kind_id("money.Currency")] = {
            "kind": "EntityKind",
            "title": "Hijacked",
            "properties": {"parent@1": "Entity"},
        }
        with self.assertRaisesRegex(ValueError, "ontology:"):
            self.snapshot()
        del self.data["nodes"][vocabulary.kind_id("money.Currency")]

        # Ordinary edge attempting to use reserved ontology: prefix is rejected.
        self.data["edges"].append(edge("ontology:fake", "FR-01", "BR-01"))
        with self.assertRaisesRegex(ValueError, "ontology:"):
            self.snapshot()
        self.data["edges"].pop()

        # Ordinary instance of EntityKind cannot alter the registry or subtype hierarchy.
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


if __name__ == "__main__":
    unittest.main()
