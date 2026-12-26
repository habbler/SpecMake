from pathlib import Path
import json
import shutil
import tempfile
import unittest

from tools import selfhost


class SelfHosting(unittest.TestCase):
    def test_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            shutil.copytree(selfhost.ROOT, root, ignore=selfhost.controlled.ignore)
            original = selfhost.audit(root)
            self.assertEqual(original["errors"], [])
            self.assertEqual(original["linked"] + len(original["unlinked"]), original["total"])
            for name, requirement in selfhost.CORE.items():
                self.assertIn(requirement, original["functions"][name]["requirements"])
            helper = root / "implementations/python/new_helper.py"
            helper.write_text("def unmentioned():\n    return 42\n")
            extra = selfhost.audit(root)
            self.assertIn("new_helper.unmentioned", extra["unlinked"])
            self.assertEqual(original["linked"], extra["linked"])
            file = root / "metadata/semantic.json"
            data = json.loads(file.read_text())
            data["edges"] = [e for e in data["edges"] if e["source"] != "project.closure"]
            file.write_text(json.dumps(data))
            missing = selfhost.audit(root)
            self.assertIn("missing core link project.closure -> FR-03", missing["errors"])

    def test_drill(self):
        result = selfhost.drill(selfhost.ROOT)
        self.assertTrue(result["protected"])
        self.assertEqual(result["witness"]["expected"], ["stale"])
        self.assertEqual(result["witness"]["actual"], {"engine": "current"})
        self.assertEqual(result["checks"]["before"]["core"], "failed")
        self.assertEqual(result["checks"]["after"], {"bindings": "passed", "core": "passed"})
        self.assertEqual(result["second_writes"], [])

    def test_coverage(self):
        import re

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "project"
            shutil.copytree(selfhost.ROOT, root, ignore=selfhost.controlled.ignore)
            report = selfhost.audit(root)
            html = (root / "docs/coverage.html").read_text("utf8")
            self.assertIn('href="coverage.html"', (root / "docs/index.html").read_text("utf8"))
            rows = re.findall(r'<tr data-module="([^"]+)" data-status="([^"]+)">(.*?)</tr>', html)
            self.assertEqual(len(rows), report["total"])
            seen = set()
            for module, status, row in rows:
                name = module + "." + re.search(r"<code>(.*?)</code>", row)[1]
                seen.add(name)
                entry = report["functions"][name]
                self.assertEqual(status, "linked" if entry["requirements"] else "unlinked")
                self.assertIn(f'/blob/main/{entry["path"]}#L{entry["line"]}"', row)
                self.assertEqual(
                    re.findall(r"index.html#(FR-\d+)", row), sorted(entry["requirements"])
                )
            self.assertEqual(seen, set(report["functions"]))
            path = root / "implementations/python/private.py"
            path.write_text("def helper():\n    return 'secret-sentinel'\n")
            with self.assertRaisesRegex(ValueError, "review coverage publication"):
                selfhost.specmake.plan(root)
            target = root / "targets/coverage.json"
            settings = json.loads(target.read_text())
            settings["modules"].append("implementations/python/private.py")
            target.write_text(json.dumps(settings))
            page = selfhost.specmake.plan(root)[root / "docs/coverage.html"]
            self.assertIn(b"private.py:1", page)
            self.assertNotIn(b"secret-sentinel", page)
