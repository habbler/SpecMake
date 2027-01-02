"""AC-85. Independent controls for the target-neutral mapping selector."""
from __future__ import annotations

import copy
from dataclasses import FrozenInstanceError
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from implementations.python import composition, incremental, type_mapping

ROOT = Path(__file__).resolve().parents[2]


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _module(owner: str, concepts: dict[str, str], imports: dict[str, str] | None = None) -> dict:
    return {
        "version": "1", "owner": owner, "origin": owner.lower() + ".json",
        "imports": dict(imports or {}),
        "concepts": {name: {"type": "Artifact", "meaning": meaning}
                     for name, meaning in concepts.items()},
    }


def _base_modules() -> dict:
    return {
        "ledger": _module(
            "Accounting",
            {"Amount": "monetary amount", "Currency": "currency unit",
             "TaxCode": "tax classification", "CustomerId": "customer identity",
             "SupplierId": "supplier identity", "Label": "descriptive label",
             "Fee": "fee amount"},
            {"units": "1"},
        ),
        "units": _module("Standards", {"Unit": "measurement unit"}),
    }


def _billing_modules() -> dict:
    return {
        "billing": _module(
            "Billing",
            {"Amount": "billed amount", "Currency": "billed currency",
             "Label": "billing label", "Fee": "billing fee"},
            {"units": "1"},
        ),
        "units": _module("Standards", {"Unit": "measurement unit"}),
    }


def _both_modules() -> dict:
    modules = _base_modules()
    modules["billing"] = _billing_modules()["billing"]
    return modules


def _composed(modules: dict) -> dict:
    return composition.compose({"ontologies": modules, "mappings": {}})


def _import_pins(ontologies: dict, refs: list[str]) -> list:
    seen: set[str] = set()
    pending = [ref.split("@", 1)[0] for ref in refs]
    while pending:
        namespace = pending.pop()
        if namespace in seen:
            continue
        seen.add(namespace)
        pending.extend(dep for dep in ontologies[namespace]["imports"] if dep not in seen)
    return [
        [namespace, ontologies[namespace]["version"],
         sorted(ontologies[namespace]["imports"].items())]
        for namespace in sorted(seen)
    ]


def _registry_kinds(concepts: dict, refs: list[str],
                    parents: dict | None = None) -> list:
    parents = {"Artifact": "Entity", "Entity": None} if parents is None else parents
    kinds: set[str] = set()
    for ref in refs:
        kind = concepts[ref]["type"]
        while kind is not None and kind not in kinds:
            kinds.add(kind)
            kind = parents.get(kind)
    return [[kind, parents.get(kind)] for kind in sorted(kinds)]


def _binding_refs(row: dict) -> list[str]:
    refs = {row["source"]}
    for field in ("unit", "item"):
        if field in row["shape"]:
            refs.add(row["shape"][field])
    return sorted(refs)


def _when_satisfied(when: object, context: dict) -> bool:
    return isinstance(when, dict) and all(
        key in context and context[key] == value for key, value in when.items()
    )


def _bridge_witnesses(composed: dict, row: dict, context: dict) -> list:
    mappings = composed.get("mappings", {})
    source = row["source"]
    source_ns = source.split("@", 1)[0]
    witnesses = []
    for ref in sorted(set(_binding_refs(row)) - {source}):
        ref_ns = ref.split("@", 1)[0]
        if ref_ns == source_ns:
            continue
        candidates = []
        for key, mapping in sorted(mappings.items()):
            if mapping.get("source") != ref or mapping.get("relation") != "equivalent":
                continue
            target = mapping.get("target", "")
            if target.split("@", 1)[0] != source_ns:
                continue
            if not _when_satisfied(mapping.get("when"), context):
                continue
            candidates.append((key, mapping))
        if len(candidates) == 1:
            key, mapping = candidates[0]
            expected = mapping.get("expected_basis")
            if mapping.get("current") is True and isinstance(expected, str):
                witnesses.append([
                    ref, key, mapping["source"], mapping["target"], mapping["version"],
                    mapping["relation"], expected, mapping["when"],
                ])
    return sorted(witnesses, key=lambda item: (item[0], item[1]))


def _basis(modules: dict, key: str, row: dict, *, composed: dict | None = None,
           context: dict | None = None, schema: dict | None = None) -> str:
    composed = _composed(modules) if composed is None else composed
    concepts, ontologies = composed["concepts"], composed["ontologies"]
    refs = _binding_refs(row)
    semantic = {
        field: row[field]
        for field in ("source", "profile", "origin", "when", "symbol", "shape",
                      "relation", "preserves", "residual")
    }
    parents = schema.get("parents") if schema is not None else None
    parts: list[object] = [
        "type-mapping@1", key, semantic, row["source"],
        [[ref, concepts[ref]] for ref in refs],
        _import_pins(ontologies, refs), _registry_kinds(concepts, refs, parents),
    ]
    witnesses = _bridge_witnesses(composed, row, context) if context is not None else []
    if witnesses:
        parts.append(witnesses)
    return incremental.checksum("type-mapping@1", incremental.canonical(parts))


def _source_basis(modules: dict, source: str) -> str:
    composed = _composed(modules)
    concepts, ontologies = composed["concepts"], composed["ontologies"]
    return incremental.checksum(
        "type-source@1",
        incremental.canonical([
            "type-source@1", source, concepts[source],
            _import_pins(ontologies, [source]), _registry_kinds(concepts, [source]),
        ]),
    )


def _candidate_digest(use_name: str, use: dict, bindings: dict) -> str:
    roles = []
    for role in sorted(use["roles"]):
        source = use["roles"][role]["source"]
        rows = []
        for key, row in bindings.items():
            if row["source"] != source or row["profile"] != use["profile"]:
                continue
            shape = row["shape"]
            rows.append({
                "binding": key, "source": row["source"], "origin": row["origin"],
                "version": key.split("@", 1)[1],
                "scale": shape["scale"] if shape["kind"] == "indexed" else None,
                "standing": row["standing"], "when": row["when"],
            })
        rows.sort(key=incremental.canonical)
        roles.append([role, rows])
    return incremental.checksum(
        "type-candidates@1",
        incremental.canonical(["type-candidates@1", use_name, roles]),
    )


def _amount_row(source: str = "ledger@1/Amount", unit: str = "ledger@1/Currency",
                scale: int = 2, origin: str = "policy-2026",
                symbol: str = "Amount", relation: dict | None = None,
                preserves: list[str] | None = None, residual: list[str] | None = None,
                standing: str = "accepted", when: dict | None = None) -> dict:
    return {
        "source": source, "profile": "python-mypy@1", "origin": origin,
        "when": {"mode": "post"} if when is None else when, "standing": standing,
        "symbol": symbol,
        "shape": {"kind": "indexed", "unit": unit, "scale": scale},
        "relation": {"kind": "exact"} if relation is None else relation,
        "preserves": ["unit", "minor-units"] if preserves is None else preserves,
        "residual": ["balance"] if residual is None else residual,
    }


def _currency_row(**changes: object) -> dict:
    row = {
        "source": "ledger@1/Currency", "profile": "python-mypy@1",
        "origin": "policy-2026", "when": {"mode": "post"}, "standing": "accepted",
        "symbol": "Currency",
        "shape": {"kind": "finite", "members": ["EUR", "USD"]},
        "relation": {"kind": "exact"}, "preserves": ["member-identity"], "residual": [],
    }
    row.update(changes)
    return row


def _label_row(**changes: object) -> dict:
    row = {
        "source": "ledger@1/Label", "profile": "python-mypy@1",
        "origin": "policy-2026", "when": {"mode": "post"}, "standing": "accepted",
        "symbol": "Label", "shape": {"kind": "nominal", "carrier": "int"},
        "relation": {"kind": "exact"}, "preserves": ["identity"], "residual": [],
    }
    row.update(changes)
    return row


def _fee_row(symbol: str = "Amount", shape: dict | None = None,
             preserves: list[str] | None = None, residual: list[str] | None = None,
             relation: dict | None = None) -> dict:
    return {
        "source": "ledger@1/Fee", "profile": "python-mypy@1",
        "origin": "policy-2026", "when": {"mode": "post"}, "standing": "accepted",
        "symbol": symbol,
        "shape": {"kind": "nominal", "carrier": "int"} if shape is None else shape,
        "relation": {"kind": "exact"} if relation is None else relation,
        "preserves": ["identity"] if preserves is None else preserves,
        "residual": [] if residual is None else residual,
    }


class MappingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.modules = _base_modules()
        self.billing = _billing_modules()
        self.both = _both_modules()

    def base_bindings(self) -> dict:
        return {
            "money@1": _amount_row(),
            "money@0": _amount_row(origin="draft-2025", symbol="AmountDraft",
                                   standing="proposed", residual=[]),
            "currency@1": _currency_row(),
            "label@1": _label_row(),
        }

    def catalog(self, bindings: dict | None = None, *, modules: dict | None = None,
                roles: dict | None = None, context: dict | None = None,
                ontology: str = "ontology.json", fill_bases: bool = True) -> dict:
        chosen_modules = self.modules if modules is None else modules
        chosen_bindings = copy.deepcopy(self.base_bindings() if bindings is None else bindings)
        if roles is None:
            roles = {
                "total": {"source": "ledger@1/Amount", "pin": "money@1"},
                "currency": {"source": "ledger@1/Currency"},
            }
        catalog = {
            "schema": 1, "ontology": ontology,
            "uses": {"invoice": {
                "profile": "python-mypy@1",
                "context": {"mode": "post"} if context is None else context,
                "roles": roles,
            }},
            "bindings": chosen_bindings,
        }
        if fill_bases:
            for key, row in chosen_bindings.items():
                if row.get("standing") == "accepted" and "basis" not in row:
                    row["basis"] = _basis(chosen_modules, key, row)
        return catalog

    def select(self, catalog: dict, modules: dict | None = None) -> object:
        chosen = self.modules if modules is None else modules
        return type_mapping.select(catalog, _composed(chosen), "invoice")

    def compose_with_bridges(self, bridges: dict[str, dict]) -> dict:
        document = {"ontologies": copy.deepcopy(self.both), "mappings": copy.deepcopy(bridges)}
        pre = composition.compose(document)
        for key, row in document["mappings"].items():
            row["basis"] = pre["mappings"][key]["expected_basis"]
        return composition.compose(document)

    def test_structural_validation_rejects_malformed_catalog(self) -> None:
        """TEST-460 / AC-85: Whole-catalog validation rejects malformed input."""
        valid = self.catalog()
        invalid: list[tuple[str, dict]] = []

        unknown = copy.deepcopy(valid)
        unknown["unexpected"] = 1
        invalid.append(("unknown top-level field", unknown))
        bool_scale = copy.deepcopy(valid)
        bool_scale["bindings"]["money@1"]["shape"]["scale"] = True
        invalid.append(("boolean scale", bool_scale))
        scale = copy.deepcopy(valid)
        scale["bindings"]["money@1"]["shape"]["scale"] = 10
        invalid.append(("out-of-range scale", scale))
        duplicate_members = copy.deepcopy(valid)
        duplicate_members["bindings"]["currency@1"]["shape"]["members"] = ["EUR", "EUR"]
        invalid.append(("duplicate finite member", duplicate_members))
        bad_sequence = copy.deepcopy(valid)
        bad_sequence["bindings"]["label@1"]["shape"] = {
            "kind": "sequence", "item": "ledger@1/Amount", "min": 2, "max": 1,
        }
        invalid.append(("reversed sequence bounds", bad_sequence))
        bad_claim = copy.deepcopy(valid)
        bad_claim["bindings"]["currency@1"]["preserves"] = ["unit"]
        invalid.append(("shape-incompatible preservation claim", bad_claim))
        presence_unknown = copy.deepcopy(valid)
        presence_unknown["bindings"]["label@1"]["shape"] = {
            "kind": "presence", "item": "ledger@1/Amount", "supports_unknown": False,
        }
        presence_unknown["bindings"]["label@1"]["preserves"] = ["payload", "unknown"]
        invalid.append(("unknown claim without unknown support", presence_unknown))
        conflicting_lossy = copy.deepcopy(valid)
        conflicting_lossy["bindings"]["money@1"]["relation"] = {
            "kind": "lossy", "policy": "rounding", "lost": ["unit"],
        }
        invalid.append(("lost property also preserved", conflicting_lossy))
        bad_key = copy.deepcopy(valid)
        bad_key["bindings"]["money"] = bad_key["bindings"].pop("money@1")
        invalid.append(("malformed binding key", bad_key))
        bad_profile = copy.deepcopy(valid)
        bad_profile["uses"]["invoice"]["profile"] = "python-mypy"
        invalid.append(("malformed profile", bad_profile))
        bad_ref = copy.deepcopy(valid)
        bad_ref["uses"]["invoice"]["roles"]["total"]["source"] = "ledger/Amount"
        invalid.append(("malformed reference", bad_ref))
        bad_context = copy.deepcopy(valid)
        bad_context["uses"]["invoice"]["context"] = {"mode": 1}
        invalid.append(("non-string context", bad_context))

        for label, catalog in invalid:
            with self.subTest(label=label), self.assertRaises(ValueError):
                self.select(catalog)
        with self.assertRaisesRegex(ValueError, "unknown use"):
            type_mapping.select(valid, _composed(self.modules), "missing")

    def test_current_selection_rows_basis_provenance_and_excluded_witnesses(self) -> None:
        """TEST-461 / AC-85: Current selection reports rows, bases, provenance and exclusions."""
        catalog = self.catalog()
        result = self.select(catalog)
        self.assertIsInstance(result, type_mapping.Selection)
        assert isinstance(result, type_mapping.Selection)
        self.assertEqual([role.role for role in result.roles], ["currency", "total"])
        currency, total = result.roles
        self.assertEqual(currency.binding, "currency@1")
        self.assertEqual(currency.shape, type_mapping.FiniteShape("finite", ("EUR", "USD")))
        self.assertEqual(currency.relation, type_mapping.ExactRelation("exact"))
        self.assertEqual(currency.preserves, ("member-identity",))
        self.assertEqual(currency.residuals, ())
        self.assertEqual(total.binding, "money@1")
        self.assertEqual(total.shape, type_mapping.IndexedShape("indexed", "ledger@1/Currency", 2))
        self.assertEqual(total.relation, type_mapping.ExactRelation("exact"))
        self.assertEqual(total.preserves, ("minor-units", "unit"))
        self.assertEqual(total.residuals, ("balance",))
        self.assertEqual(total.origin, "policy-2026")
        self.assertEqual(dict(result.symbols), {"Amount": "total", "Currency": "currency"})
        self.assertEqual(result.obligations, ("balance",))
        self.assertEqual(len(result.excluded), 1)
        witness = result.excluded[0]
        self.assertEqual((witness.role, witness.binding, witness.reason),
                         ("total", "money@0", "unaccepted_standing"))
        self.assertEqual((witness.source, witness.origin, witness.version, witness.scale,
                          witness.standing),
                         ("ledger@1/Amount", "draft-2025", "0", 2, "proposed"))
        composed = _composed(self.modules)
        self.assertEqual(dict(result.provenance.revisions), composed["revisions"])
        self.assertEqual(
            result.provenance.catalog,
            incremental.checksum("type-catalog@1", incremental.canonical(catalog)),
        )
        self.assertEqual(result.candidate_set_digest,
                         _candidate_digest("invoice", catalog["uses"]["invoice"],
                                           catalog["bindings"]))
        self.assertEqual(total.binding_basis, _basis(self.modules, "money@1", catalog["bindings"]["money@1"]))
        self.assertEqual(total.source_basis, _source_basis(self.modules, "ledger@1/Amount"))
        self.assertEqual(currency.binding_basis,
                         _basis(self.modules, "currency@1", catalog["bindings"]["currency@1"]))
        self.assertEqual(currency.source_basis, _source_basis(self.modules, "ledger@1/Currency"))

    def test_ambiguity_witnesses_and_exact_pins_first_and_second(self) -> None:
        """TEST-462 / AC-85: Ambiguity lists both witnesses and pins select their exact scale."""
        bindings = self.base_bindings()
        bindings["money@2"] = _amount_row(scale=3, origin="policy-2027")
        unpinned = self.catalog(copy.deepcopy(bindings), roles={
            "total": {"source": "ledger@1/Amount"},
            "currency": {"source": "ledger@1/Currency"},
        })
        result = self.select(unpinned)
        self.assertIsInstance(result, type_mapping.Gaps)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"ambiguous_mapping"})
        gap = next(gap for gap in result.gaps if gap.code == "ambiguous_mapping")
        self.assertEqual(
            [(item.binding, item.source, item.origin, item.version, item.scale, item.standing)
             for item in gap.candidates],
            [
                ("money@1", "ledger@1/Amount", "policy-2026", "1", 2, "accepted"),
                ("money@2", "ledger@1/Amount", "policy-2027", "2", 3, "accepted"),
            ],
        )
        self.assertEqual(result.excluded[0].binding, "money@0")
        self.assertEqual(result.excluded[0].reason, "unaccepted_standing")

        first = self.catalog(copy.deepcopy(bindings), roles={
            "total": {"source": "ledger@1/Amount", "pin": "money@1"},
            "currency": {"source": "ledger@1/Currency"},
        })
        first_result = self.select(first)
        assert isinstance(first_result, type_mapping.Selection)
        self.assertEqual(first_result.roles[1].binding, "money@1")
        self.assertEqual(first_result.roles[1].shape, type_mapping.IndexedShape("indexed", "ledger@1/Currency", 2))
        self.assertEqual([(item.binding, item.reason) for item in first_result.excluded],
                         [("money@0", "unaccepted_standing"), ("money@2", "not_pinned")])

        second = self.catalog(copy.deepcopy(bindings), roles={
            "total": {"source": "ledger@1/Amount", "pin": "money@2"},
            "currency": {"source": "ledger@1/Currency"},
        })
        second_result = self.select(second)
        assert isinstance(second_result, type_mapping.Selection)
        self.assertEqual(second_result.roles[1].binding, "money@2")
        self.assertEqual(second_result.roles[1].shape, type_mapping.IndexedShape("indexed", "ledger@1/Currency", 3))
        self.assertEqual([(item.binding, item.reason) for item in second_result.excluded],
                         [("money@0", "unaccepted_standing"), ("money@1", "not_pinned")])

    def test_context_basis_standing_and_version_gaps(self) -> None:
        """TEST-463 / AC-85: Context, basis, standing and version failures report exact gaps."""
        cases: list[tuple[str, dict, dict, set[str]]] = []
        cases.append(("unknown context", self.catalog(context={}), self.modules, {"unknown_context"}))
        cases.append(("mismatched context", self.catalog(context={"mode": "draft"}),
                      self.modules, {"context_mismatch"}))
        stale = self.catalog()
        stale["bindings"]["money@1"]["basis"] = "0" * 64
        cases.append(("stale basis", stale, self.modules, {"stale_basis"}))
        altered = _base_modules()
        altered["ledger"]["concepts"]["Amount"]["meaning"] = "tax amount"
        cases.append(("altered meaning", self.catalog(), altered, {"stale_basis"}))
        unaccepted_bindings = {
            "money@1": _amount_row(standing="proposed"),
            "currency@1": _currency_row(),
        }
        unaccepted = self.catalog(unaccepted_bindings)
        unaccepted["bindings"]["money@1"]["basis"] = _basis(
            self.modules, "money@1", unaccepted["bindings"]["money@1"]
        )
        cases.append(("unaccepted standing", unaccepted, self.modules, {"unaccepted_mapping"}))
        version = self.catalog(roles={
            "total": {"source": "ledger@2/Amount", "pin": "money@1"},
            "currency": {"source": "ledger@1/Currency"},
        })
        cases.append(("version mismatch", version, self.modules, {"version_mismatch"}))
        for label, catalog, modules, codes in cases:
            with self.subTest(label=label):
                result = self.select(catalog, modules)
                self.assertIsInstance(result, type_mapping.Gaps)
                assert isinstance(result, type_mapping.Gaps)
                self.assertEqual({gap.code for gap in result.gaps}, codes)

        masked = self.catalog({
            "money_draft@1": _amount_row(when={"mode": "draft"}, symbol="AmountDraft"),
            "money_post@1": _amount_row(when={"mode": "post"}),
        }, roles={"total": {"source": "ledger@1/Amount"}}, fill_bases=False)
        masked["bindings"]["money_draft@1"]["basis"] = _basis(
            self.modules, "money_draft@1", masked["bindings"]["money_draft@1"]
        )
        masked["bindings"]["money_post@1"]["basis"] = "0" * 64
        result = self.select(masked)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"stale_basis"})
        self.assertEqual(
            [(item.binding, item.reason) for item in result.excluded],
            [("money_draft@1", "context_mismatch"), ("money_post@1", "stale_basis")],
        )

        self.assertEqual(
            type_mapping._context_state({"mode": "draft", "region": "EU"}, {"mode": "post"}),
            "context_mismatch",
        )
        conjunction = self.catalog({
            "money@1": _amount_row(when={"mode": "draft", "region": "EU"}),
        }, roles={"total": {"source": "ledger@1/Amount"}}, context={"mode": "post"})
        result = self.select(conjunction)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"context_mismatch"})

    def test_absent_pin_missing_mapping_unit_and_reference_gaps(self) -> None:
        """TEST-464 / AC-85: Absent pins, missing mappings and unresolved references stay gaps."""
        bindings = self.base_bindings()
        bindings["money@2"] = _amount_row(scale=3, origin="policy-2027")
        absent = self.catalog(copy.deepcopy(bindings), roles={
            "total": {"source": "ledger@1/Amount", "pin": "money@9"},
            "currency": {"source": "ledger@1/Currency"},
        })
        result = self.select(absent)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unmet_pin"})

        missing = self.catalog(roles={
            "total": {"source": "ledger@1/Fee"},
            "currency": {"source": "ledger@1/Currency"},
        })
        result = self.select(missing)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"missing_mapping"})

        no_unit = self.catalog(roles={"total": {"source": "ledger@1/Amount", "pin": "money@1"}})
        result = self.select(no_unit)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unresolved_reference"})

        missing_concept = self.catalog(roles={
            "total": {"source": "ledger@1/Absent"},
            "currency": {"source": "ledger@1/Currency"},
        })
        result = self.select(missing_concept)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unresolved_reference"})

        for code, unit in (("version_mismatch", "ledger@2/Currency"),
                           ("unresolved_reference", "ledger@1/Absent")):
            with self.subTest(pinned_reference=code):
                pinned_ref = self.catalog({
                    "money@1": _amount_row(unit=unit),
                    "currency@1": _currency_row(),
                }, fill_bases=False)
                pinned_ref["bindings"]["money@1"]["basis"] = "0" * 64
                pinned_ref["bindings"]["currency@1"]["basis"] = _basis(
                    self.modules, "currency@1", pinned_ref["bindings"]["currency@1"]
                )
                result = self.select(pinned_ref)
                assert isinstance(result, type_mapping.Gaps)
                self.assertEqual({gap.code for gap in result.gaps}, {code})
                gap = next(gap for gap in result.gaps if gap.code == code)
                self.assertTrue(any(code in premise for premise in gap.premises), gap.premises)

        sibling = self.catalog({
            "money@1": _amount_row(),
            "money_old@0": _amount_row(unit="ledger@0/Currency"),
            "currency@1": _currency_row(),
        }, roles={
            "total": {"source": "ledger@1/Amount", "pin": "money@1"},
            "currency": {"source": "ledger@1/Currency"},
        }, fill_bases=False)
        for key in ("money@1", "currency@1"):
            sibling["bindings"][key]["basis"] = _basis(
                self.modules, key, sibling["bindings"][key]
            )
        result = self.select(sibling)
        assert isinstance(result, type_mapping.Selection)
        self.assertEqual(
            [(item.binding, item.reason) for item in result.excluded],
            [("money_old@0", "not_pinned")],
        )

    def test_cycles_collisions_lossy_and_partial_conversions(self) -> None:
        """TEST-465 / AC-85: Cycles, collisions, lossy and partial relations behave explicitly."""
        cycle_bindings = {
            "money@1": _amount_row(),
            "currency@1": _currency_row(
                shape={"kind": "presence", "item": "ledger@1/Amount",
                       "supports_unknown": True},
                preserves=["payload", "presence-tag", "unknown"],
            ),
        }
        result = self.select(self.catalog(cycle_bindings))
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cyclic_shape"})

        collision_bindings = {
            "money@1": _amount_row(),
            "fee@1": _fee_row(),
            "currency@1": _currency_row(),
        }
        collision = self.catalog(collision_bindings, roles={
            "total": {"source": "ledger@1/Amount", "pin": "money@1"},
            "fee": {"source": "ledger@1/Fee", "pin": "fee@1"},
            "currency": {"source": "ledger@1/Currency"},
        })
        result = self.select(collision)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"symbol_collision"})

        lossy_bindings = {
            "money@1": _amount_row(
                relation={"kind": "lossy", "policy": "rounding-policy", "lost": ["balance"]},
            ),
            "currency@1": _currency_row(),
        }
        result = self.select(self.catalog(lossy_bindings))
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"lossy_conversion"})

        unsupported_bindings = {
            "money@1": _amount_row(
                relation={"kind": "partial", "predicate": "scaleEquals", "member": "2",
                          "failure": "WrongCurrency"},
                residual=[],
            ),
            "currency@1": _currency_row(),
        }
        result = self.select(self.catalog(unsupported_bindings))
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unsupported_conversion"})
        gap = next(gap for gap in result.gaps if gap.code == "unsupported_conversion")
        self.assertTrue(any("predicate" in item and "scaleEquals" in item
                            for item in gap.premises), gap.premises)

        wrong_failure_bindings = copy.deepcopy(unsupported_bindings)
        wrong_failure_bindings["money@1"]["relation"] = {
            "kind": "partial", "predicate": "unitEquals", "member": "EUR",
            "failure": "WrongUnit",
        }
        result = self.select(self.catalog(wrong_failure_bindings))
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unsupported_conversion"})
        gap = next(gap for gap in result.gaps if gap.code == "unsupported_conversion")
        self.assertTrue(any("failure" in item and "WrongUnit" in item
                            for item in gap.premises), gap.premises)
        self.assertFalse(any("predicate" in item for item in gap.premises), gap.premises)
        self.assertIsNone(type_mapping._relation_object(
            wrong_failure_bindings["money@1"]["relation"]
        ))

        partial_bindings = {
            "money@1": _amount_row(
                relation={"kind": "partial", "predicate": "unitEquals", "member": "EUR",
                          "failure": "WrongCurrency"},
                residual=["partial-domain"],
            ),
            "currency@1": _currency_row(),
        }
        result = self.select(self.catalog(partial_bindings))
        assert isinstance(result, type_mapping.Selection)
        self.assertEqual(result.roles[1].relation, type_mapping.PartialRelation(
            "partial", "unitEquals", "EUR", "WrongCurrency",
        ))
        self.assertEqual(result.roles[1].residuals, ("partial-domain",))
        self.assertEqual(result.obligations, ("partial-domain",))

        bad_member_bindings = copy.deepcopy(partial_bindings)
        bad_member_bindings["money@1"]["relation"]["member"] = "GBP"
        result = self.select(self.catalog(bad_member_bindings))
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unsupported_conversion"})

        no_ref_bindings = copy.deepcopy(partial_bindings)
        no_ref_bindings["money@1"].update(
            shape={"kind": "nominal", "carrier": "int"}, preserves=["identity"],
        )
        result = self.select(self.catalog(no_ref_bindings))
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unsupported_conversion"})

        cycle_extra = copy.deepcopy(cycle_bindings)
        cycle_extra["fee@1"] = _fee_row(
            symbol="Fee",
            shape={"kind": "presence", "item": "ledger@1/Label", "supports_unknown": False},
            preserves=["presence-tag"],
        )
        cycle_with_extra = self.catalog(cycle_extra, roles={
            "total": {"source": "ledger@1/Amount", "pin": "money@1"},
            "currency": {"source": "ledger@1/Currency"},
            "fee": {"source": "ledger@1/Fee", "pin": "fee@1"},
        })
        result = self.select(cycle_with_extra)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps},
                         {"cyclic_shape", "unresolved_reference"})

    def test_reversed_enumeration_and_unrelated_label_removal_invariance(self) -> None:
        """TEST-466 / AC-85: Order and unrelated label changes preserve selected facts."""
        current = self.catalog()
        reversed_catalog = copy.deepcopy(current)
        reversed_catalog["bindings"] = dict(reversed(list(current["bindings"].items())))
        reversed_catalog["uses"]["invoice"]["roles"] = dict(
            reversed(list(current["uses"]["invoice"]["roles"].items()))
        )
        self.assertEqual(self.select(current), self.select(reversed_catalog))

        bindings = self.base_bindings()
        bindings["money@2"] = _amount_row(scale=3, origin="policy-2027")
        unpinned_roles = {
            "total": {"source": "ledger@1/Amount"},
            "currency": {"source": "ledger@1/Currency"},
        }
        ambiguous = self.catalog(copy.deepcopy(bindings), roles=unpinned_roles)
        reversed_ambiguous = copy.deepcopy(ambiguous)
        reversed_ambiguous["bindings"] = dict(reversed(list(ambiguous["bindings"].items())))
        reversed_ambiguous["uses"]["invoice"]["roles"] = dict(
            reversed(list(ambiguous["uses"]["invoice"]["roles"].items()))
        )
        self.assertEqual(self.select(ambiguous), self.select(reversed_ambiguous))

        removed = copy.deepcopy(current)
        del removed["bindings"]["label@1"]
        current_result = self.select(current)
        removed_result = self.select(removed)
        assert isinstance(current_result, type_mapping.Selection)
        assert isinstance(removed_result, type_mapping.Selection)
        self.assertEqual(current_result.roles, removed_result.roles)
        self.assertEqual(current_result.symbols, removed_result.symbols)
        self.assertEqual(current_result.obligations, removed_result.obligations)
        self.assertEqual(current_result.excluded, removed_result.excluded)
        self.assertEqual(current_result.candidate_set_digest, removed_result.candidate_set_digest)
        self.assertNotEqual(current_result.provenance.catalog, removed_result.provenance.catalog)

        removed_ambiguous = copy.deepcopy(ambiguous)
        del removed_ambiguous["bindings"]["label@1"]
        ambiguous_result = self.select(ambiguous)
        removed_ambiguous_result = self.select(removed_ambiguous)
        assert isinstance(ambiguous_result, type_mapping.Gaps)
        assert isinstance(removed_ambiguous_result, type_mapping.Gaps)
        self.assertEqual(ambiguous_result.gaps, removed_ambiguous_result.gaps)
        self.assertEqual(ambiguous_result.excluded, removed_ambiguous_result.excluded)
        self.assertEqual(ambiguous_result.candidate_set_digest,
                         removed_ambiguous_result.candidate_set_digest)
        self.assertNotEqual(ambiguous_result.provenance.catalog,
                            removed_ambiguous_result.provenance.catalog)

    def test_renamed_second_ontology_and_cross_namespace_rejection(self) -> None:
        """TEST-467 / AC-85: Renamed namespaces work without hardcoded accounting names."""
        renamed = self.catalog({
            "charge@1": _amount_row(
                source="billing@1/Amount", unit="billing@1/Currency", origin="billing-2026",
            ),
            "currency_b@1": _currency_row(
                source="billing@1/Currency", origin="billing-2026",
            ),
        }, modules=self.billing, ontology="ontology_billing.json", roles={
            "total": {"source": "billing@1/Amount", "pin": "charge@1"},
            "currency": {"source": "billing@1/Currency"},
        })
        result = self.select(renamed, self.billing)
        assert isinstance(result, type_mapping.Selection)
        self.assertEqual([role.binding for role in result.roles], ["currency_b@1", "charge@1"])
        self.assertEqual(result.roles[1].source, "billing@1/Amount")
        self.assertEqual(result.roles[0].source, "billing@1/Currency")

        cross = self.catalog({
            "charge@1": _amount_row(
                source="billing@1/Amount", unit="ledger@1/Currency", origin="billing-2026",
            ),
            "currency@1": _currency_row(),
        }, modules=self.both, ontology="ontology_both.json", roles={
            "total": {"source": "billing@1/Amount", "pin": "charge@1"},
            "currency": {"source": "ledger@1/Currency"},
        })
        result = self.select(cross, self.both)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cross_namespace_conversion"})

        bridge = {
            "source": "ledger@1/Currency", "target": "billing@1/Currency",
            "relation": "equivalent", "version": "1", "origin": "policy-2026",
            "standing": "accepted", "when": {"mode": "post"},
        }
        comp_bridge = self.compose_with_bridges({"currency_equiv": bridge})
        self.assertTrue(comp_bridge["mappings"]["currency_equiv"]["current"])
        bridged_bindings = {
            "charge@1": _amount_row(
                source="billing@1/Amount", unit="ledger@1/Currency", origin="billing-2026",
            ),
            "currency_b@1": _currency_row(
                source="billing@1/Currency", origin="billing-2026",
            ),
        }
        bridged_roles = {
            "total": {"source": "billing@1/Amount", "pin": "charge@1"},
            "currency": {"source": "billing@1/Currency", "pin": "currency_b@1"},
        }
        bridged = self.catalog(
            bridged_bindings, modules=self.both, ontology="ontology_both.json",
            roles=bridged_roles, fill_bases=False,
        )
        for key, row in bridged["bindings"].items():
            bridged["bindings"][key]["basis"] = _basis(
                self.both, key, row, composed=comp_bridge, context={"mode": "post"},
            )
        result = type_mapping.select(bridged, comp_bridge, "invoice")
        assert isinstance(result, type_mapping.Selection)
        self.assertEqual([role.binding for role in result.roles],
                         ["currency_b@1", "charge@1"])
        self.assertEqual(result.roles[1].binding_basis, _basis(
            self.both, "charge@1", bridged["bindings"]["charge@1"],
            composed=comp_bridge, context={"mode": "post"},
        ))
        self.assertNotEqual(result.roles[1].binding_basis, _basis(
            self.both, "charge@1", bridged["bindings"]["charge@1"],
            composed=_composed(self.both), context={"mode": "post"},
        ))
        self.assertEqual(result.roles[1].shape,
                         type_mapping.IndexedShape("indexed", "ledger@1/Currency", 2))

        reviewed_unpinned = copy.deepcopy(bridged)
        for role in reviewed_unpinned["uses"]["invoice"]["roles"].values():
            role.pop("pin", None)
        reviewed_catalogs = [("pinned", bridged), ("unpinned", reviewed_unpinned)]
        transition_comps = [
            ("proposed", self.compose_with_bridges({
                "currency_equiv": dict(bridge, standing="proposed"),
            })),
            ("removed", self.compose_with_bridges({})),
            ("context-mismatch", self.compose_with_bridges({
                "currency_equiv": dict(bridge, when={"mode": "draft"}),
            })),
        ]
        for catalog_name, reviewed in reviewed_catalogs:
            before = copy.deepcopy(reviewed)
            for transition, comp_transition in transition_comps:
                with self.subTest(catalog=catalog_name, transition=transition):
                    result = type_mapping.select(reviewed, comp_transition, "invoice")
                    assert isinstance(result, type_mapping.Gaps)
                    self.assertEqual(
                        {gap.code for gap in result.gaps}, {"cross_namespace_conversion"},
                    )
                    self.assertIn(
                        ("charge@1", "stale_basis"),
                        [(item.binding, item.reason) for item in result.excluded],
                    )
            self.assertEqual(reviewed, before)

        changed_bridge = dict(bridge, origin="policy-2027")
        comp_changed = self.compose_with_bridges({"currency_equiv": changed_bridge})
        self.assertTrue(comp_changed["mappings"]["currency_equiv"]["current"])
        for catalog_name, reviewed in reviewed_catalogs:
            with self.subTest(catalog=catalog_name, transition="changed-witness"):
                result = type_mapping.select(reviewed, comp_changed, "invoice")
                assert isinstance(result, type_mapping.Gaps)
                self.assertEqual({gap.code for gap in result.gaps}, {"stale_basis"})
                self.assertIn(
                    ("charge@1", "stale_basis"),
                    [(item.binding, item.reason) for item in result.excluded],
                )

        comp_no_bridge = self.compose_with_bridges({})
        no_bridge_catalog = self.catalog(
            copy.deepcopy(bridged_bindings), modules=self.both,
            ontology="ontology_both.json", roles=bridged_roles, fill_bases=False,
        )
        for key, row in no_bridge_catalog["bindings"].items():
            no_bridge_catalog["bindings"][key]["basis"] = _basis(
                self.both, key, row, composed=comp_no_bridge, context={"mode": "post"},
            )
        result = type_mapping.select(no_bridge_catalog, comp_no_bridge, "invoice")
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cross_namespace_conversion"})
        self.assertEqual(no_bridge_catalog["bindings"]["charge@1"]["basis"], _basis(
            self.both, "charge@1", no_bridge_catalog["bindings"]["charge@1"],
            composed=_composed(self.both), context={"mode": "post"},
        ))

        narrower_bridge = dict(bridge, relation="narrower")
        comp_narrower = self.compose_with_bridges({"currency_equiv": narrower_bridge})
        self.assertTrue(comp_narrower["mappings"]["currency_equiv"]["current"])
        narrower_catalog = self.catalog(
            copy.deepcopy(bridged_bindings), modules=self.both,
            ontology="ontology_both.json", roles=bridged_roles, fill_bases=False,
        )
        for key, row in narrower_catalog["bindings"].items():
            narrower_catalog["bindings"][key]["basis"] = _basis(
                self.both, key, row, composed=comp_narrower, context={"mode": "post"},
            )
        result = type_mapping.select(narrower_catalog, comp_narrower, "invoice")
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cross_namespace_conversion"})

        no_currency = self.catalog(
            {"charge@1": bridged_bindings["charge@1"]}, modules=self.both,
            ontology="ontology_both.json", roles={
                "total": {"source": "billing@1/Amount", "pin": "charge@1"},
            }, fill_bases=False,
        )
        no_currency["bindings"]["charge@1"]["basis"] = _basis(
            self.both, "charge@1", no_currency["bindings"]["charge@1"],
            composed=comp_bridge, context={"mode": "post"},
        )
        result = type_mapping.select(no_currency, comp_bridge, "invoice")
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"unresolved_reference"})

        stale_bridge = copy.deepcopy(bridge)
        stale_bridge["standing"] = "proposed"
        comp_stale = self.compose_with_bridges({"currency_equiv": stale_bridge})
        self.assertFalse(comp_stale["mappings"]["currency_equiv"]["current"])
        stale_catalog = self.catalog(
            copy.deepcopy(bridged_bindings), modules=self.both,
            ontology="ontology_both.json", roles=bridged_roles, fill_bases=False,
        )
        for key, row in stale_catalog["bindings"].items():
            stale_catalog["bindings"][key]["basis"] = _basis(
                self.both, key, row, composed=comp_stale, context={"mode": "post"},
            )
        result = type_mapping.select(stale_catalog, comp_stale, "invoice")
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cross_namespace_conversion"})
        self.assertEqual(stale_catalog["bindings"]["charge@1"]["basis"], _basis(
            self.both, "charge@1", stale_catalog["bindings"]["charge@1"],
            composed=comp_stale, context={"mode": "post"},
        ))

        ambiguous_bridges = {
            "currency_equiv": copy.deepcopy(bridge),
            "amount_equiv": {
                "source": "ledger@1/Currency", "target": "billing@1/Amount",
                "relation": "equivalent", "version": "1", "origin": "policy-2026",
                "standing": "proposed", "when": {"mode": "post"},
            },
        }
        comp_ambiguous = self.compose_with_bridges(ambiguous_bridges)
        ambiguous_catalog = self.catalog(
            copy.deepcopy(bridged_bindings), modules=self.both,
            ontology="ontology_both.json", roles=bridged_roles, fill_bases=False,
        )
        for key, row in ambiguous_catalog["bindings"].items():
            ambiguous_catalog["bindings"][key]["basis"] = _basis(
                self.both, key, row, composed=comp_ambiguous, context={"mode": "post"},
            )
        result = type_mapping.select(ambiguous_catalog, comp_ambiguous, "invoice")
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cross_namespace_conversion"})

        reverse_bridge = dict(bridge, source="billing@1/Currency",
                              target="ledger@1/Currency")
        comp_reverse = self.compose_with_bridges({"currency_equiv": reverse_bridge})
        reverse_catalog = self.catalog(
            copy.deepcopy(bridged_bindings), modules=self.both,
            ontology="ontology_both.json", roles=bridged_roles, fill_bases=False,
        )
        for key, row in reverse_catalog["bindings"].items():
            reverse_catalog["bindings"][key]["basis"] = _basis(
                self.both, key, row, composed=comp_reverse, context={"mode": "post"},
            )
        result = type_mapping.select(reverse_catalog, comp_reverse, "invoice")
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cross_namespace_conversion"})

        context_bridge = dict(bridge, when={"mode": "draft"})
        comp_context = self.compose_with_bridges({"currency_equiv": context_bridge})
        context_catalog = self.catalog(
            copy.deepcopy(bridged_bindings), modules=self.both,
            ontology="ontology_both.json", roles=bridged_roles, fill_bases=False,
        )
        for key, row in context_catalog["bindings"].items():
            context_catalog["bindings"][key]["basis"] = _basis(
                self.both, key, row, composed=comp_context, context={"mode": "post"},
            )
        result = type_mapping.select(context_catalog, comp_context, "invoice")
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps}, {"cross_namespace_conversion"})

        a_row = _amount_row(source="billing@1/Amount", origin="billing-2026")
        a_row.update(
            shape={"kind": "presence", "item": "ledger@1/Currency", "supports_unknown": False},
            preserves=["presence-tag", "payload"], residual=[], symbol="BilledAmount",
        )
        b_row = _currency_row(source="ledger@1/Currency")
        b_row.update(
            shape={"kind": "presence", "item": "billing@1/Amount", "supports_unknown": False},
            preserves=["presence-tag", "payload"],
        )
        cross_cycle = self.catalog({"a@1": a_row, "b@1": b_row}, modules=self.both,
                                   ontology="ontology_both.json", roles={
                                       "a": {"source": "billing@1/Amount"},
                                       "b": {"source": "ledger@1/Currency"},
                                   })
        result = self.select(cross_cycle, self.both)
        assert isinstance(result, type_mapping.Gaps)
        self.assertEqual({gap.code for gap in result.gaps},
                         {"cyclic_shape", "cross_namespace_conversion"})

    def test_cli_exit_codes_determinism_and_no_writes(self) -> None:
        """TEST-468 / AC-85: CLI exits 0/1/2, is deterministic and writes nothing."""
        cli = [sys.executable, "-B", str(ROOT / "implementations/python/specmake.py")]
        example_dir = ROOT / "examples/typed-accounting"
        before = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(example_dir.iterdir()) if path.is_file()
        }
        first = subprocess.run(
            cli + ["--project", str(ROOT), "types",
                   "examples/typed-accounting/types.json", "--use", "invoice"],
            capture_output=True, text=True, check=False,
        )
        second = subprocess.run(
            cli + ["--project", str(ROOT), "types",
                   "examples/typed-accounting/types.json", "--use", "invoice"],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(json.loads(first.stdout)["status"], "complete")
        after = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(example_dir.iterdir()) if path.is_file()
        }
        self.assertEqual(before, after)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ontology = _base_modules()
            _write_json(root / "ontology.json", {"ontologies": ontology, "mappings": {}})
            base_bindings = self.base_bindings()
            for key, row in base_bindings.items():
                if row["standing"] == "accepted":
                    row["basis"] = _basis(ontology, key, row)
            gap_catalog = self.catalog(base_bindings, modules=ontology, context={})
            _write_json(root / "gap.json", gap_catalog)
            malformed = copy.deepcopy(self.catalog(modules=ontology))
            malformed["unexpected"] = 1
            _write_json(root / "malformed.json", malformed)
            raw = json.dumps(self.catalog(modules=ontology))
            (root / "duplicate.json").write_text(
                '{"schema": 1, "schema": 1, ' + raw[1:], encoding="utf-8",
            )
            tree_before = sorted(path.name for path in root.iterdir())
            gap = subprocess.run(
                cli + ["--project", str(root), "types", "gap.json", "--use", "invoice"],
                cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(gap.returncode, 1)
            self.assertEqual(json.loads(gap.stdout)["status"], "gaps")
            for name in ("malformed.json", "duplicate.json"):
                failed = subprocess.run(
                    cli + ["--project", str(root), "types", name, "--use", "invoice"],
                    cwd=root, capture_output=True, text=True, check=False,
                )
                self.assertEqual(failed.returncode, 2, name)
                self.assertEqual(failed.stdout, "")
                self.assertTrue(failed.stderr)
                self.assertNotIn(str(root), failed.stderr)
            missing_file = subprocess.run(
                cli + ["--project", str(root), "types", "missing.json", "--use", "invoice"],
                cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(missing_file.returncode, 2)
            self.assertEqual(missing_file.stdout, "")
            self.assertTrue(missing_file.stderr)
            self.assertNotIn(str(root), missing_file.stderr)
            self.assertEqual(tree_before, sorted(path.name for path in root.iterdir()))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            schema = json.loads((ROOT / "ontology/semantic-index.json").read_text("utf-8"))
            schema["parents"]["billing.Kind"] = "Artifact"
            (root / "ontology").mkdir()
            _write_json(root / "ontology/semantic-index.json", schema)
            modules = {
                "ledger": {
                    "version": "1", "owner": "Accounting", "origin": "accounting.json",
                    "imports": {},
                    "concepts": {"Amount": {"type": "billing.Kind", "meaning": "amount"}},
                },
            }
            _write_json(root / "ontology.json", {"ontologies": modules, "mappings": {}})
            row = {
                "source": "ledger@1/Amount", "profile": "python-mypy@1",
                "origin": "policy-2026", "when": {"mode": "post"},
                "standing": "accepted", "symbol": "Amount",
                "shape": {"kind": "nominal", "carrier": "int"},
                "relation": {"kind": "exact"}, "preserves": ["identity"], "residual": [],
            }
            concepts = {
                "ledger@1/Amount": {
                    "type": "billing.Kind", "meaning": "amount", "namespace": "ledger",
                    "version": "1", "local": "Amount", "origin": "accounting.json",
                    "owner": "Accounting",
                },
            }
            expected_composed = {
                "ontologies": modules, "concepts": concepts,
                "revisions": {"ledger": "0" * 64}, "mappings": {},
            }
            row["basis"] = _basis(
                modules, "money@1", row, composed=expected_composed, schema=schema,
            )
            _write_json(root / "types.json", {
                "schema": 1, "ontology": "ontology.json",
                "uses": {"invoice": {
                    "profile": "python-mypy@1", "context": {"mode": "post"},
                    "roles": {"total": {"source": "ledger@1/Amount", "pin": "money@1"}},
                }},
                "bindings": {"money@1": row},
            })
            profile_run = subprocess.run(
                cli + ["--project", str(root), "types", "types.json", "--use", "invoice"],
                cwd=root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(profile_run.returncode, 0, profile_run.stderr)
            self.assertEqual(json.loads(profile_run.stdout)["status"], "complete")
            with self.assertRaises(ValueError):
                composition.compose({"ontologies": modules, "mappings": {}})
            custom_composed = composition.compose(
                {"ontologies": modules, "mappings": {}}, schema=schema,
            )
            self.assertIn("ledger@1/Amount", custom_composed["concepts"])

    def test_pure_select_api_reuses_composition_and_frozen_records(self) -> None:
        """TEST-469 / AC-85: select is pure over composed input and returns frozen records."""
        catalog = self.catalog()
        composed = _composed(self.modules)
        catalog_before = copy.deepcopy(catalog)
        composed_before = copy.deepcopy(composed)
        with mock.patch.object(type_mapping.composition, "compose",
                               side_effect=AssertionError("select must reuse composed input")):
            result = type_mapping.select(catalog, composed, "invoice")
        self.assertEqual(catalog, catalog_before)
        self.assertEqual(composed, composed_before)
        with mock.patch.object(type_mapping.vocabulary, "load",
                               side_effect=AssertionError("select must not read the vocabulary profile")):
            pure = type_mapping.select(catalog, composed, "invoice")
        self.assertEqual(pure, result)
        proxy_result = type_mapping.select(
            types.MappingProxyType(copy.deepcopy(catalog)),
            types.MappingProxyType(copy.deepcopy(composed)),
            "invoice",
        )
        self.assertEqual(proxy_result, result)
        assert isinstance(result, type_mapping.Selection)
        with self.assertRaises(FrozenInstanceError):
            result.use = "other"  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            result.roles[0].symbol = "Other"  # type: ignore[misc]
        self.assertIsInstance(result.roles[0].shape, type_mapping.FiniteShape)
        self.assertIsInstance(result.roles[1].shape, type_mapping.IndexedShape)
        payload = type_mapping.payload(result)
        self.assertEqual(set(payload), {
            "schema", "status", "use", "profile", "context", "roles", "symbols",
            "obligations", "excluded", "candidate_set_digest", "gaps", "provenance",
        })
        repeated = type_mapping.select(catalog, composed, "invoice")
        self.assertEqual(type_mapping.payload(repeated), payload)
