"""Opt-in GitHub issue adapter. Only publish can make an external change."""

from __future__ import annotations

import json
import re
import subprocess
from urllib.parse import quote

if __package__:
    from . import contracts as t
    from .obligations import require
    from .project import local
else:
    import contracts as t
    from obligations import require
    from project import local


def settings(cfg: t.Record, area: t.Path, groups: t.Records) -> tuple[str, dict[str, int]]:
    repo = cfg.get("github", {}).get("repository", "")
    path = local(area, "metadata/github.json")
    bindings = json.loads(path.read_text("utf8")) if path.exists() else {}
    require(isinstance(repo, str) and (not repo or re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*", repo)), "invalid GitHub repository")
    require(isinstance(bindings, dict) and all(k in groups and type(n) is int and n > 0
            for k, n in bindings.items()) and len(set(bindings.values())) == len(bindings)
            and (repo or not bindings), "invalid or duplicate GitHub binding")
    return repo, bindings


def marker(key: str) -> str:
    return f"<!-- specmake:{key} -->"


def draft(repo: str, group: t.Record, rows: t.Rows) -> t.Strings:
    paths = {r["id"]: quote(r["path"]) for r in rows}
    key = group["id"]
    lines = [marker(key), "", group["question"], "", "### Cases to decide", ""]
    lines.extend(f"- {text}" for text in group["cases"].values())
    lines.extend(["", "### Trace", ""])
    for relation, ids in group["links"].items():
        links = [f"[{k}](https://github.com/{repo}/blob/main/{paths[k]})" for k in ids]
        lines.append("- " + relation.replace("_", " ").capitalize() + " · " + ", ".join(links))
    lines.extend(["", f"Record the decision for `{key}` in Git with the relevant acceptance cases.",
                  "Closing this thread alone leaves the obligation unresolved."])
    return {"title": group["title"], "body": "\n".join(lines)}


def api(repo: str, payload: t.Strings | None = None) -> t.Record | t.Rows:
    cmd = ["gh", "api", "--hostname", "github.com", f"repos/{repo}/issues"]
    if payload is None:
        cmd[-1] += "?state=all&per_page=100"
        cmd.extend(["--paginate", "--slurp"])
    else:
        cmd.extend(["--method", "POST", "--input", "-"])
    try:
        out = subprocess.run(cmd, input=None if payload is None else json.dumps(payload),
                             text=True, capture_output=True, timeout=90, check=True)
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError("GitHub request failed. Check gh authentication and reconcile before retrying.") from exc
    result = json.loads(out.stdout)
    if payload is None:
        require(isinstance(result, list) and result and all(isinstance(p, list) for p in result),
                "incomplete GitHub response")
        return [i for page in result for i in page if "pull_request" not in i]
    if not isinstance(result, dict):
        raise ValueError("invalid GitHub issue response")
    return result


def reconcile(group: t.Record, number: int | None, issues: t.Rows) -> tuple[str, int | None]:
    """A marker is a candidate identity, never an accepted engineering decision."""
    key = group["id"]
    marked = [i for i in issues if marker(key) in (i.get("body") or "")]
    matches = [i for i in issues if i["number"] == number] if number else marked
    if len(marked) > 1 or (number and marked and marked[0]["number"] != number):
        return "conflict", number
    if not matches:
        if number:
            return "missing", number
        if group["state"] == "resolved" or not group["escalate"]:
            return "internal", None
        return ("blocked" if group["state"] == "blocked" else "create"), None
    issue = matches[0]
    if not number:
        return "review-binding", issue["number"]
    if issue["state"] == "closed" and group["state"] != "resolved":
        return "closed-unresolved", number
    if issue["state"] == "open" and group["state"] == "resolved":
        return "review-closure", number
    return "linked", number


def run(
    args: t.Namespace,
    repo: str,
    bindings: dict[str, int],
    groups: t.Records,
    rows: t.Rows,
) -> int:
    require(repo, "set [github].repository in specmake.toml")
    if args.operation == "preview":
        for key, group in groups.items():
            if group["escalate"] and group["state"] != "resolved":
                print(json.dumps({"group": key, "number": bindings.get(key),
                                  **draft(repo, group, rows)}, ensure_ascii=False))
        return 0
    if args.operation == "publish":
        require(args.repo == repo and args.group in groups, "confirm the configured repository and group")
        issues = api(repo)
        assert isinstance(issues, list)
        group = groups[args.group]
        action, number = reconcile(group, bindings.get(args.group), issues)
        require(action == "create", f"refused publication: {action} {number}")
        issue = api(repo, draft(repo, group, rows))
        assert isinstance(issue, dict)
        print(f"Created {repo}#{issue['number']}. Record {args.group} in metadata/github.json")
        return 0
    if args.snapshot:
        snapshot = json.loads(args.snapshot.read_text("utf8"))
        require(isinstance(snapshot, dict) and snapshot.get("repository") == repo
                and isinstance(snapshot.get("issues"), list), "invalid snapshot or repository")
        issues = snapshot["issues"]
    else:
        issues = api(repo)
        assert isinstance(issues, list)
    require(all(isinstance(i, dict) and type(i.get("number")) is int and i["number"] > 0
                and i.get("state") in ("open", "closed") and isinstance(i.get("body") or "", str)
                and "pull_request" not in i for i in issues), "invalid issue record")
    for key, group in groups.items():
        action, number = reconcile(group, bindings.get(key), issues)
        print(key, action, f"{repo}#{number}" if number else "-")
    for issue in issues:
        if issue["number"] not in bindings.values() and not any(
                marker(k) in (issue.get("body") or "") for k in groups):
            print("triage", f"{repo}#{issue['number']}")
    return 0
