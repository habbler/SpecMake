"""Reproduce the file links and conflict trials in an isolated StrictDoc project."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

repo = Path(sys.argv[1]).resolve()
edges = json.loads((repo / "specmake-data/metadata/dependencies/trace.json").read_text())
links = {"FM-01": "src/ledger.py", "AC-01": "tests/test_ledger.py"}
document = "[DOCUMENT]\nTITLE: Ledger\nOPTIONS:\n  MARKUP: Text\n"
for path in ("specifications/ledger.md", "tests/abstract/examples.md"):
    for section in (repo / path).read_text().split("\n## ")[1:]:
        header, body = section.split("\n", 1)
        uid, title = header.split(" ", 1)
        document += f"\n[REQUIREMENT]\nUID: {uid}\nTITLE: {title}\nSTATEMENT: >>>\n{body.strip(chr(10))}\n<<<\n"
        relations = [("Parent", parent) for parent in edges.get(uid, [])]
        if uid in links:
            relations.append(("File", links[uid]))
        if relations:
            document += "RELATIONS:\n"
            for kind, value in relations:
                document += f"- TYPE: {kind}\n  VALUE: {value}\n"

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "trials"
    html = Path(tmp) / "out/html"
    for path in links.values():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(repo / path, root / path)
    (root / "strictdoc_config.py").write_text("""
from strictdoc.core.project_config import ProjectConfig

def create_config():
    return ProjectConfig(
        project_title="Ledger",
        project_features=["TRACEABILITY_SCREEN", "TRACEABILITY_MATRIX_SCREEN",
                          "REQUIREMENT_TO_SOURCE_TRACEABILITY"],
        include_doc_paths=["/ledger.sdoc"],
        include_source_paths=["/src/**", "/tests/*.py"],
    )
""")
    source = root / "ledger.sdoc"
    page = html / "trials/ledger.sdoc.html"
    command = ["strictdoc", "export", ".", "--output-dir", "../out"]

    def export():
        result = subprocess.run(command, cwd=root, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        print("Updated rule present:", "Accept a single journal entry" in page.read_text(),
              "manual marker present:", "<!-- manual -->" in page.read_text())

    source.write_text(document)
    export()
    for uid, path in links.items():
        assert f'data-reqid="{uid}"' in (html / "_source_files" / (path + ".html")).read_text()
    changed = document.replace("Accept a journal entry", "Accept a single journal entry")
    assert changed != document
    source.write_text(changed)
    time.sleep(1.1)
    with page.open("a") as out:
        out.write("<!-- manual -->")
    export()
    time.sleep(1.1)
    source.touch()
    export()
    source.write_text(changed.replace("src/ledger.py", "src/missing.py"))
    result = subprocess.run(command, cwd=root, capture_output=True, text=True)
    assert result.returncode and "src/missing.py" in result.stdout + result.stderr
    print("Missing file rejected")
