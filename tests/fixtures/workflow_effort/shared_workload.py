"""Fixed #35 shared-preservation workload for workflow effort replays and tests."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from implementations.python import development


def fixture(size: int, fault: str | None = None) -> tuple[dict[str, dict[str, object]], dict[str, dict[str, object]]]:
    claims: dict[str, dict[str, object]] = {}
    prior: dict[str, dict[str, object]] = {}
    for index in range(size):
        key = f"FR-{index:03d}"
        baseline = {
            "format:semantic-review": "1",
            "validator:bindings": "old",
            "validator:bindings:tool.py": "old-file",
            "contract:" + key: "rule",
        }
        prior[key] = dict(
            manifest=baseline,
            inputs=development.review_digest(baseline),
            reason="AC-10 validator:bindings",
        )
        candidate = {
            **baseline,
            "validator:bindings": "new",
            "validator:bindings:tool.py": "new-file",
        }
        if fault == "assertion-fr-000" and key == "FR-000":
            candidate["test:assertions.py"] = "changed-assertion"
        claims[key] = dict(
            manifest=candidate,
            token=development.review_digest(candidate),
            cases=["AC-10"],
            tests=["validator:bindings"],
            fallback=[],
            review="stale",
            evidence="passed",
            ready=True,
        )
    return claims, prior


def normalize_consumer(consumer: dict[str, object]) -> dict[str, object]:
    return {
        "changes": consumer.get("changes"),
        "residual": consumer.get("residual"),
        "support": consumer.get("support"),
        "review": consumer.get("review"),
        "evidence": consumer.get("evidence"),
        "ready": consumer.get("ready"),
        "cases": consumer.get("cases"),
        "checks": consumer.get("checks"),
        "fallback": consumer.get("fallback"),
        "blockers": consumer.get("blockers"),
        "individual": consumer.get("individual"),
        "joint_required": consumer.get("joint_required"),
    }


def run_workload(size: int, variant: str, fault: str | None = None) -> dict[str, object]:
    if variant not in ("repeated", "shared"):
        raise ValueError("unknown variant")
    if size < 1:
        raise ValueError("size must be positive")
    claims, prior = fixture(size, fault)
    keys = sorted(claims)
    results: dict[str, dict[str, object]] = {}
    calls = 0
    visits = 0
    groups_snapshot: dict[str, dict[str, object]] = {}
    if variant == "repeated":
        for key in keys:
            plan = development.preservation_plan(claims, prior, {})
            calls += 1
            visits += len(plan["consumers"])
            results[key] = normalize_consumer(plan["consumers"][key])
            if not groups_snapshot:
                groups_snapshot = plan["groups"]
    else:
        plan = development.preservation_plan(claims, prior, {})
        calls = 1
        visits = len(plan["consumers"])
        for key in keys:
            results[key] = normalize_consumer(plan["consumers"][key])
        groups_snapshot = plan["groups"]
    groups = [
        {"entries": group["entries"], "consumers": sorted(group["consumers"])}
        for group in sorted(
            groups_snapshot.values(),
            key=lambda item: json.dumps(item["entries"], sort_keys=True),
        )
    ]
    return {
        "size": size,
        "variant": variant,
        "fault": fault,
        "planner_calls": calls,
        "consumer_visits": visits,
        "consumer_ids": keys,
        "consumers": results,
        "groups": groups,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--variant", choices=("repeated", "shared"), required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--fault", choices=("assertion-fr-000",), default=None)
    args = parser.parse_args()
    result = run_workload(args.size, args.variant, args.fault)
    args.result.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
