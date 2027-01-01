import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from implementations.python import development
from implementations.python.specmake import ROOT, index, plan


class Bootstrap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("specmake.toml", "pyproject.toml", "AGENTS.md", "CONTRIBUTING.md"):
            shutil.copy(ROOT / name, self.root)
        for folder in ("implementations/python", "ontology", "tools", "tests", "docs", "examples", ".githooks", ".github",
                       ".agents/skills", "metadata", "targets", "specifications", "architecture",
                       "rules", "documentation"):
            shutil.copytree(ROOT / folder, self.root / folder,
                            ignore=shutil.ignore_patterns(".git", ".build", "__pycache__"))
        self.source = self.root / "specifications/business/intent.md"

    def changes(self):
        return {p.name for p in plan(self.root)}

    def test_recover(self):
        config = json.loads((ROOT / "metadata/development.json").read_bytes())
        self.assertEqual(development.evidence_files(ROOT, config),
                         development.evidence_files(self.root, config))
        self.assertFalse(self.changes())
        shutil.rmtree(self.root / ".build")
        self.assertFalse(self.changes())

    def test_move(self):
        before = index(self.root)
        self.source.write_bytes("€\n".encode() + self.source.read_bytes())
        self.assertEqual(before, index(self.root))
        db = sqlite3.connect(self.root / ".build/index.sqlite")
        self.addCleanup(db.close)
        pos, line, text = db.execute(
            "SELECT start_byte,start_line,opening FROM artifact WHERE id='BR-01'").fetchone()
        self.assertEqual(line, 4)
        self.assertTrue(self.source.read_bytes()[pos:].startswith(text.encode()))

    def test_body(self):
        # Choose a non-prerequisite to isolate the report projections from test freshness.
        rule = self.root / "rules/generators/reports.md"
        rule.write_bytes(rule.read_bytes() + b"More detail.\n")
        self.assertEqual(self.changes(), {"rule.html", "inventory.json", "reports.json"})

    def test_title(self):
        rule = self.root / "rules/generators/reports.md"
        rule.write_bytes(rule.read_bytes().replace(b"## RULE-05 ", b"## RULE-05 New "))
        self.assertEqual(self.changes(), {"rule.html", "index.html", "inventory.json", "catalog.md", "reports.json"})

    def test_duplicate(self):
        self.source.write_bytes(self.source.read_bytes() + b"## BR-01 Collision\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            plan(self.root)

    def test_missing(self):
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, "unknown"):
            plan(self.root)

    def test_edited_report(self):
        (self.root / "documentation/catalog.md").write_bytes(b"edited")
        self.assertEqual(self.changes(), {"catalog.md"})

    def test_targets(self):
        other = self.root / "targets/other.json"
        other.write_text(json.dumps(dict(format="markdown", output="copy.md")))
        self.assertEqual(self.changes(), {"copy.md", "reports.json"})
        other.unlink()
        (self.root / "targets/catalog.json").unlink()
        self.assertEqual(self.changes(), {"reports.json"})
        self.assertTrue((self.root / "documentation/catalog.md").exists())

    def test_conflict(self):
        folder = self.root / "targets"
        shutil.copy(folder / "catalog.json", folder / "second.json")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            plan(self.root)

    def test_handbook(self):
        import posixpath
        import re
        docs = self.root / "docs"
        pages = [docs / "index.html", *sorted((docs / "handbook").glob("*.html"))]
        self.assertTrue((docs / "handbook/fr.html").exists())
        self.assertTrue((docs / "handbook/ontology.html").exists())
        self.assertTrue((docs / "handbook/usage.html").exists())
        self.assertTrue((docs / "handbook/development.html").exists())
        all_ids: dict[str, str] = {}
        for page_file in pages:
            rel = page_file.relative_to(docs).as_posix()
            text = page_file.read_text("utf8")
            ids = re.findall(r' id="([^"]+)"', text)
            self.assertEqual(len(ids), len(set(ids)), rel)
            for key in ids:
                self.assertNotIn(key, all_ids, f"duplicate ID {key}")
                all_ids[key] = rel
        for page_file in pages:
            rel = page_file.relative_to(docs).as_posix()
            text = page_file.read_text("utf8")
            for href in re.findall(r'href="([^"]+)"', text):
                if href.startswith(("http://", "https://")):
                    continue
                if href.startswith("#"):
                    self.assertEqual(all_ids.get(href[1:]), rel, f"{rel} -> {href}")
                else:
                    target, _, frag = href.partition("#")
                    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel), target))
                    self.assertTrue((docs / resolved).exists(), f"{rel} -> {href}")
                    if frag:
                        self.assertEqual(all_ids.get(frag), resolved, f"{rel} -> {href}")
        for row in index(self.root):
            group = row["id"].split("-")[0].lower()
            self.assertEqual(all_ids.get(row["id"]), f"handbook/{group}.html")
        fr_page = (docs / "handbook/fr.html").read_text("utf8")
        usage_page = (docs / "handbook/usage.html").read_text("utf8")
        stages = json.loads((self.root / "metadata/development.json").read_bytes())["requirements"]
        for key, (stage, *_) in stages.items():
            article = fr_page.split(f'<article id="{key}">')[1].split('</article>')[0]
            link = f'href="usage.html#use-{key}"'
            if stage in {"in progress", "implemented", "verified", "released"}:
                self.assertIn(link, article)
                guide = usage_page.split(f'<section id="use-{key}">')[1].split('</section>')[0]
                self.assertIn("<pre>", guide)
                self.assertIn(f'href="fr.html#{key}"', guide)
                if stage == "in progress":
                    self.assertIn("Partial", guide)
            else:
                self.assertNotIn(link, article)
        self.source.write_bytes(self.source.read_bytes() + b"<script>bad()</script>\n")
        planned = plan(self.root)
        expected = planned[docs / "handbook/br.html"]
        self.assertIn(b"&lt;script&gt;bad()", expected)
        self.assertNotIn(b"<script>bad()", expected)
        self.assertNotIn(docs / "handbook/fr.html", planned)
        # Protected writes apply to generated section subpages.
        (docs / "handbook/fr.html").write_bytes(b"hand edited")
        self.assertIn(docs / "handbook/fr.html", plan(self.root).conflicts)

    def test_handbook_only(self):
        example = self.root / "examples/posting/README.md"
        example.write_bytes(example.read_bytes() + b"\nAnother case.\n")
        self.assertEqual(self.changes(), {"index.html", "reports.json"})

    def test_pages_destination(self):
        target = self.root / "targets/github-pages.json"
        target.write_text(json.dumps(dict(format="github-pages", output="../index.html")))
        with self.assertRaisesRegex(ValueError, "invalid or conflicting"):
            plan(self.root)

    def test_project_handbook(self):
        target = self.root / "targets/github-pages.json"
        config = dict(format="github-pages", output="docs/index.html",
                      repository="owner/ledger", template="guide.html")
        target.write_text(json.dumps(config))
        shutil.rmtree(self.root / "examples")
        (self.root / "guide.html").write_text("<h1>Ledger</h1>$repo $articles $example")
        (self.root / "app.py").write_text("def first():\n    return 1 < 2\n")
        with (self.root / "specmake.toml").open("a") as out:
            out.write('[files]\nSRC-01 = "app.py"\n')
        page = plan(self.root)[self.root / "docs/index.html"]
        self.assertIn(b"<h1>Ledger</h1>https://github.com/owner/ledger", page)
        self.assertIn(b"def first():", page)
        self.assertIn(b"1 &lt; 2", page)
        self.assertNotIn(b"One cent becomes five", page)
        self.assertNotIn(b'href="#use-', page)
        (self.root / "example.md").write_text("# Case\n\nFirst example")
        target.write_text(json.dumps(dict(config, example="example.md")))
        self.assertIn(b"First example", plan(self.root)[self.root / "docs/index.html"])
        target.write_text(json.dumps(dict(config, template="../private.html")))
        with self.assertRaisesRegex(ValueError, "invalid project path"):
            plan(self.root)
