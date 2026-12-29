"""Run only in a trusted checkout. All receipts are disposable."""
import json
from pathlib import Path
import shutil
import tempfile

from implementations.python import evidence_guidance, specmake


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "example"
        shutil.copytree(Path(__file__).resolve().parents[1], root)
        ledger = root.parent / "ledger.json"
        claim = json.loads((root / "metadata/claims.json").read_text())["claims"][0]
        mutation = next(o for o in claim["observations"] if o["kind"] == "mutation_execution")
        campaign = dict(mutation, observation_id=mutation["id"], claim_id=claim["id"], target=claim["target"])
        record = evidence_guidance.run_reference_campaign(root, campaign, ledger_path=ledger)
        report = evidence_guidance.inspect_requirement(root, specmake.index, "FR-01", ledger_path=ledger)
        print(json.dumps({"counts": record["counts"], "claims": report["claims"], "acceptance": report["acceptance"]}, indent=2))
        if report["claims"][0]["status"] != "supported":
            raise SystemExit(1)
