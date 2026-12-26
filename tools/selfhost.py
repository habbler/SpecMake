"""Audit engine trace links or exercise controlled repair in disposable copies."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from implementations.python import controlled, function_coverage, semantic, specmake, verification


CORE = function_coverage.CORE


def audit(root):
    locations = {}
    rows = specmake.index(root, locations=locations)
    graph = semantic.snapshot(root, rows, locations=locations, audit=True)
    return function_coverage.audit(root, graph)


def drill(root):
    """The controller and its imports stay outside the mutated checkout."""
    original = controlled.snapshot(root)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        if work.is_relative_to(root):
            raise ValueError("use a temporary directory outside the checkout")
        copy = work / "engine"
        shutil.copytree(root, copy, ignore=controlled.ignore)
        rel = "implementations/python/development.py"
        source = copy / rel
        proposal = work / "patch"
        (proposal / rel).parent.mkdir(parents=True)
        shutil.copyfile(source, proposal / rel)
        text = source.read_text("utf8")
        condition = 'decision.get("inputs") == token'
        if text.count(condition) != 1:
            raise ValueError("review mutation no longer matches exactly once")
        source.write_text(text.replace(condition, "True"), encoding="utf8")

        def plan(token=None, execute=True):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                controlled.run(copy, specmake.index, proposal, token, execute)
            return json.loads(out.getvalue())

        with contextlib.redirect_stdout(io.StringIO()):
            failed = verification.verify(copy, specmake.index, "FR-26", capture=True)
        witness = json.loads((copy / "metadata/provenance/validators.json").read_bytes())["core"][
            "witness"
        ]
        if not failed or not witness or witness["id"] != "old-review":
            raise ValueError("mutation did not produce the expected counterexample")
        protected = proposal / "tools/core_contract.py"
        protected.parent.mkdir()
        protected.write_text("pass\n")
        try:
            plan(execute=False)
        except ValueError as exc:
            if "protected or undeclared" not in str(exc):
                raise
        else:
            raise ValueError("an oracle edit was allowed")
        protected.unlink()
        preview = plan()
        if set(preview["diffs"]) != {rel} or preview["checks"]["before"]["core"] != "failed":
            raise ValueError("unexpected repair scope")
        applied = plan(preview["accept"])
        second = plan(execute=False)
        if (
            not applied["applied"]
            or second["writes"]
            or source.read_bytes() != (root / rel).read_bytes()
        ):
            raise ValueError("repair did not converge")
        if controlled.snapshot(root) != original:
            raise ValueError("original checkout changed during drill")
        return dict(
            witness=witness,
            protected=True,
            checks=applied["checks"],
            second_writes=second["writes"],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["audit", "drill"])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    result = audit(ROOT) if args.operation == "audit" else drill(ROOT)
    if args.summary and "functions" in result:
        result.pop("functions")
        result["unlinked"] = len(result["unlinked"])
    print(json.dumps(result, sort_keys=True, indent=2))
    sys.exit(int(bool(result.get("errors"))))
