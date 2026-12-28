"""AC-44. Keep knowledge separate outside the exact reviewed scope."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from implementations.python.composition import compose


def ontology(owner, meaning, version="1", **imports):
    return dict(owner=owner, version=version, origin=owner + ".json", imports=imports,
                concepts={"Order": dict(type="Artifact", meaning=meaning)})


class Composition(unittest.TestCase):
    def setUp(self):
        self.modules = {"sales": ontology("Seller", "purchase request", "2", units="1"),
                        "units": ontology("Standards", "unit ordering"),
                        "plant": ontology("Factory", "production instruction")}
        self.link = dict(source="sales@2/Order", target="plant@1/Order", relation="equivalent",
                         origin="Policy 12", version="4", standing="proposed", when={"mode": "direct"})
        self.doc = dict(ontologies=self.modules, mappings={"direct": self.link})
        self.query = dict(source="sales@2/Order", destination="plant", context={"mode": "direct"})

    def accept(self, key="direct"):
        basis = compose(self.doc)["mappings"][key]["expected_basis"]
        self.doc["mappings"][key].update(basis=basis, standing="accepted")

    def test_identity(self):
        self.doc["mappings"].clear()
        result = compose(self.doc, find="Order")
        self.assertEqual(set(result["concepts"]), {"sales@2/Order", "plant@1/Order", "units@1/Order"})
        self.assertEqual(result["concepts"]["plant@1/Order"]["owner"], "Factory")
        self.assertEqual(compose(self.doc, **self.query)["status"], "unknown")

    def test_scoped_review(self):
        self.assertEqual(compose(self.doc, **self.query)["status"], "unknown")
        self.accept()
        result = compose(self.doc, **self.query)
        self.assertEqual(result["target"], "plant@1/Order")
        self.assertEqual(result["witness"]["origin"], "Policy 12")
        self.assertEqual(result["witness"]["when"], {"mode": "direct"})
        for context in ({}, {"mode": "stock"}):
            self.assertEqual(compose(self.doc, **dict(self.query, context=context))["status"], "unknown")
        self.assertEqual(compose(self.doc, source="plant@1/Order", destination="sales",
                                 context=self.query["context"])["status"], "unknown")
        for standing in ("rejected", "retired", "proposed"):
            self.link.update(standing=standing)
            self.assertEqual(compose(self.doc, **self.query)["status"], "unknown")

    def test_ambiguity(self):
        self.accept()
        other = self.doc["mappings"]["other"] = dict(self.link, when={"region": "west"}, standing="proposed")
        self.accept("other")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            compose(self.doc, find="Order")
        other.update(when={"mode": "stock"})
        self.accept("other")
        self.assertEqual(compose(self.doc, **self.query)["mapping"], "direct")
        self.assertEqual(compose(self.doc, **dict(self.query, context={}))["status"], "unknown")

    def test_imports(self):
        for imports, error in [({"sales": "2"}, "cycle"), ({"units": "2"}, "incompatible"),
                               ({"absent": "1"}, "missing"), ({"units": "*"}, "incompatible")]:
            with self.subTest(imports=imports), self.assertRaisesRegex(ValueError, error):
                self.modules["units"]["imports"] = imports
                compose(self.doc)

    def test_invalidation(self):
        self.accept()
        original = copy.deepcopy(self.link)
        self.modules["units"]["version"] = "2"
        with self.assertRaisesRegex(ValueError, "incompatible"):
            compose(self.doc)
        self.modules["sales"]["imports"]["units"] = "2"
        self.assertEqual(compose(self.doc, **self.query)["status"], "unknown")
        self.assertEqual(self.link, original)
        self.accept()
        self.modules["plant"]["version"] = "2"
        result = compose(self.doc, **self.query)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["gaps"]["direct"]["target"], "plant@1/Order")
        self.link["target"] = "plant@2/Order"
        self.assertEqual(compose(self.doc, **self.query)["status"], "unknown")

    def test_other_domain(self):
        self.accept()
        before = compose(self.doc, **self.query)
        self.modules.update(taxonomy=ontology("Museum", "taxonomic rank"),
                            botany=ontology("Herbarium", "plant rank"))
        self.doc["mappings"]["plants"] = dict(self.link, source="botany@1/Order",
                                              target="taxonomy@1/Order", when={"kingdom": "plants"})
        self.accept("plants")
        self.assertEqual(compose(self.doc, **self.query), before)
        answer = compose(self.doc, source="botany@1/Order", destination="taxonomy",
                         context={"kingdom": "plants"})
        self.assertEqual(answer["target"], "taxonomy@1/Order")
        self.modules["sales"]["concepts"]["Order"]["meaning"] = "cancelled order"
        self.assertEqual(compose(self.doc, **self.query)["status"], "unknown")

    def test_types(self):
        self.modules["sales"]["concepts"]["Order"]["type"] = "Requirement"
        with self.assertRaisesRegex(ValueError, "incompatible endpoint"):
            compose(self.doc)
        self.link["relation"] = "narrower"
        self.accept()
        self.assertEqual(compose(self.doc, **self.query)["status"], "mapped")
        self.link["when"] = {"mode": ["direct"]}
        with self.assertRaisesRegex(ValueError, "invalid mapping"):
            compose(self.doc)
        self.link.update(when={}, target="plant@1/Missing")
        with self.assertRaisesRegex(ValueError, "undefined"):
            compose(self.doc)

    def test_cli(self):
        root = Path(__file__).resolve().parents[2]
        cli = [sys.executable, "-B", str(root / "implementations/python/specmake.py")]
        with tempfile.TemporaryDirectory() as d:
            raw = json.dumps(self.doc)
            path = Path(d) / "manifest.json"
            path.write_text(raw)
            command = cli + ["compose", path.name]
            self.assertEqual(len(json.loads(subprocess.check_output(command + ["--find", "Order"],
                                                                    cwd=d))["concepts"]), 3)
            self.assertEqual(path.read_text(), raw)
            path.write_text('{"mappings":{},' + raw[1:])
            failed = subprocess.run(command, cwd=d, capture_output=True)
            self.assertEqual(failed.returncode, 2)
            self.assertIn(b"duplicate keys", failed.stderr)
            self.assertEqual(failed.stdout, b"")
        self.assertIn(b"verifies", subprocess.check_output(cli + ["graph", "schema"], cwd=root))
