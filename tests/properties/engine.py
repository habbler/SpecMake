"""Run production decisions on disposable projects. No generator dependency."""

import contextlib
import io
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from implementations.python import (
    controlled,
    development,
    observations,
    project,
    semantic,
    specmake,
    verification,
    vocabulary,
)
from tests.models import evidence, propagation, repair

MODELS = {"propagation": propagation, "evidence": evidence, "repair": repair}


def setup(root, semantic_check):
    root.mkdir()
    project.initialize(root, False)
    area = root / "specmake-data"
    (area / "specifications/rules.md").write_text(
        "## FR-01 Value\noriginal\n## AC-01 Check\nExact\n"
    )
    (root / "check.py").write_text("# stubbed external process\n")
    with (root / "specmake.toml").open("a") as out:
        out.write(
            '[validators.unit]\ncommand=["{python}", "check.py"]\n'
            'subjects=["FR-01", "AC-01"]\ninputs=["check.py"]\n'
        )
        if semantic_check:
            out.write(
                'kind="test"\nclaim="C"\ntarget="python"\nversion="1"\n'
                'assumptions=["fixed checker"]\n'
            )
    return area


def branch(name):
    return {
        "if": {"exists": name},
        "equals": True,
        "then": {"node": name, "property": "value@1"},
        "else": {"environment": "absent"},
    }


def selectors(items):
    return [
        "exists:" + a["selector"]["exists"]
        if "exists" in a["selector"]
        else a["selector"].get("environment", a["selector"].get("node"))
        for a in items
    ]


def propagate(root, history):
    area = setup(root, True)
    schema = vocabulary.registry()
    data = dict(
        version="1",
        nodes={"C": dict(kind="Claim", properties={"requirement": "FR-01"})},
        environment={"switch": True, "absent": "absent"},
        reads={
            "choice": dict(
                consumer="C",
                version="1",
                target="python",
                select={
                    "if": {"environment": "switch"},
                    "equals": True,
                    "then": branch("A"),
                    "else": branch("B"),
                },
            )
        },
    )
    for key in ("A", "B"):
        data["nodes"][key] = dict(kind="Requirement", properties={"value@1": 7})
    previous = None
    for edit in [None, *history]:
        if edit is not None:
            key, value = edit
            if key == "switch":
                data["environment"]["switch"] = value
            elif key == "complete":
                data["python"] = [] if value else ["unavailable/*.py"]
            elif value is None:
                data["nodes"].pop(key, None)
            else:
                data["nodes"][key] = dict(
                    kind="Requirement", properties={"value@1": value}
                )
        (area / "metadata/semantic.json").write_text(json.dumps(data))
        graph = semantic.snapshot(root, specmake.index(root))
        query = graph["reads"]["choice"]
        recheck = (
            previous is not None
            and "C" in observations.compare(previous, graph, schema)["recheck"]
        )
        previous = graph
        checker = subprocess.CompletedProcess([], 0, b'{"verdict":"pass"}')
        with patch.object(verification, "subprocess", wraps=subprocess) as process:
            process.run.return_value = checker
            rc = verification.verify(root, specmake.index, affected=True)
        receipt = json.loads(
            (area / "metadata/provenance/validators.json").read_text()
        )["unit"]
        yield dict(
            output=query["output"].get("value", "unknown"),
            reads=selectors(query["active"]),
            saved=selectors(receipt["active"]["choice"]),
            blocked=bool(rc),
            executed=process.run.called,
            diagnostic=bool(graph["diagnostics"]),
            recheck=recheck,
        )


def assess(root, history):
    area = setup(root, False)
    (area / "metadata/development.json").write_text(
        json.dumps({"requirements": {"FR-01": ["verified", "Value", ["AC-01"], []]}})
    )
    rules = area / "specifications/rules.md"
    original = rules.read_text()
    for action in [None, *history]:
        rejected = False
        if action in ("pass", "fail"):
            with patch.object(verification, "subprocess", wraps=subprocess) as process:
                process.run.return_value = subprocess.CompletedProcess(
                    [], int(action == "fail")
                )
                verification.verify(root, specmake.index)
        elif action in ("edit", "restore"):
            rules.write_text(
                original
                if action == "restore"
                else original.replace("original", "edited")
            )
        elif action == "approve":
            try:
                development.review(
                    root, specmake.index, "FR-01", claim["token"], "Checked"
                )
            except ValueError as exc:
                if "review requires acceptance cases" not in str(exc):
                    raise
                rejected = True
        claim = development.assess(root, specmake.index(root), {})["requirements"][
            "FR-01"
        ]
        yield dict(
            evidence=claim["evidence"],
            review=claim["review"],
            rejected=rejected,
            verified=claim["stage"] == "verified",
        )


def repair_trial(root, history):
    posting = specmake.ROOT / "examples/posting"
    folder = root.parent / "candidate"
    shutil.copytree(posting / "project", root, ignore=controlled.ignore)
    shutil.copytree(posting / "candidate", folder, ignore=controlled.ignore)
    note = root / "notes.txt"
    token = "no-preview"

    def run(execute, accept=None):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            controlled.run(root, specmake.index, folder, accept, execute)
        return json.loads(out.getvalue())

    def checker(stage, index):
        # Only the external verdict is simulated. Both required outputs must agree.
        ok = all(
            (stage / rel).read_bytes() == (folder / rel).read_bytes()
            for rel in ("config/limit.json", "src/fixed.py")
        )
        return int(not ok), {"boundaries": "passed" if ok else "failed"}

    def workspace():
        return {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*")
            if p.is_file() and ".build" not in p.parts
        }

    for action in [None, *history]:
        if action == "edit":
            with note.open("a") as out:
                out.write("x")
        before = workspace()
        rejected = False
        with patch.object(controlled, "run_checks", checker):
            if action == "preview":
                token = run(True).get("accept", token)
            elif action == "apply":
                try:
                    run(True, token)
                except ValueError as exc:
                    if "stale repair preview" not in str(exc):
                        raise
                    rejected = True
        plan = run(False)
        after = workspace()
        changes = {
            key
            for key in before.keys() | after.keys()
            if before.get(key) != after.get(key)
        }
        if action != "apply" or rejected:
            if changes:
                raise AssertionError(("unexpected workspace change", changes))
        else:
            if changes != {
                "config/limit.json",
                "src/fixed.py",
                "metadata/provenance/implementations.json",
            }:
                raise AssertionError(("wrong write set", changes))
            for rel in ("config/limit.json", "src/fixed.py"):
                if after[rel] != (folder / rel).read_bytes():
                    raise AssertionError(("incorrect bytes", rel))
        yield dict(
            applied=not plan["diffs"],
            rejected=rejected,
            edits=len(note.read_text()) if note.exists() else 0,
            writes=sorted(plan["writes"]),
        )


ADAPTERS = {"propagation": propagate, "evidence": assess, "repair": repair_trial}


def difference(domain, actions):
    """Stop at the first discrepancy, including the empty prefix."""
    model = MODELS[domain]
    with (
        tempfile.TemporaryDirectory() as tmp,
        contextlib.redirect_stdout(io.StringIO()),
    ):
        actual = ADAPTERS[domain](Path(tmp) / "project", actions)
        expected = model.observe(actions)
        for step, (want, got) in enumerate(zip(expected, actual, strict=True)):
            if json.dumps(want, sort_keys=True) != json.dumps(got, sort_keys=True):
                return dict(
                    domain=domain,
                    initial=model.INITIAL,
                    actions=actions[:step],
                    step=step,
                    expected=want,
                    actual=got,
                )
    return None


def check_graph(size, edges):
    graph = dict(
        nodes={str(i): {} for i in range(size)},
        gaps=[],
        diagnostics=[],
        edges={
            str(i): dict(
                source=str(a),
                target=str(b),
                context={"target": scope},
                relation="depends_on",
                standing="accepted",
                property="whole@1",
            )
            for i, (a, b, scope) in enumerate(edges)
        },
    )
    for reverse in (False, True):
        for target in ("python", "other"):
            paths = semantic.query(graph, "0", reverse=reverse, target=target)["paths"]
            actual = {int(k): len(v) for k, v in paths.items()}
            expected = propagation.distances(size, edges, reverse, target)
            if actual != expected:
                raise AssertionError((size, edges, reverse, target, expected, actual))
