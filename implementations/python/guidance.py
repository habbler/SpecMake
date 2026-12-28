"""Check framework delivery against the instructions shipped to agents."""
from __future__ import annotations

import json
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


def section(source: str) -> str:
    """Return only the portable feature section, excluding local instructions."""
    marker = "\n## Feature guidance\n"
    body = source.partition(marker)[2].split("\n## ", 1)[0].strip()
    return marker + "\n" + body if body else ""


def violations(root: Path) -> list[str]:
    requirements = json.loads((root / "metadata/development.json").read_text("utf8"))["requirements"]
    missing = {key for key, row in requirements.items() if row[0] in ("implemented", "verified", "released")}
    pack = json.loads((root / "implementations/python/workflows.json").read_text("utf8"))["workflows"]
    data = tomllib.loads((root / "pyproject.toml").read_text("utf8"))
    packages = data["tool"]["setuptools"]["package-data"]
    special = {"specmake-explore": "specmake.exploration", "specmake-repair": "specmake.repairs"}
    errors = []
    skills = root / ".agents/skills"
    for path in sorted(skills.glob("*/contract.json")):
        name = path.parent.name
        contract = json.loads(path.read_text("utf8"))
        bindings = contract.get("guidance", {})
        if not isinstance(bindings, dict):
            errors.append(f"{name}: expected a guidance mapping")
            continue
        if not bindings:
            continue
        if name in special:
            shipped = "SKILL.md" in packages.get(special[name], [])
        else:
            guides = packages.get("specmake.guides", [])
            shipped = name in pack and ("*/SKILL.md" in guides or f"{name}/SKILL.md" in guides)
        if not shipped or "*/contract.json" not in packages.get("specmake.guides", []):
            errors.append(f"{name}: missing portable guide or contract in distribution")
        source = path.with_name("SKILL.md")
        lines = section(source.read_text("utf8")).splitlines() if source.is_file() else []
        for key, operation in bindings.items():
            label = f"{name} {key}"
            if key not in requirements or key not in contract["requires"]:
                errors.append(f"{label}: unknown requirement or missing prerequisite")
            elif not isinstance(operation, str) or not operation.strip() or not any(
                line.startswith("- ") and f"`{operation}`" in line
                and len(line[2:].replace(f"`{operation}`", "").split()) >= 5 for line in lines
            ):
                errors.append(f"{label}: missing instruction for {operation!r}")
            else:
                missing.discard(key)
    errors.extend(f"{key}: no agent guidance for delivered requirement" for key in sorted(missing))
    return errors
