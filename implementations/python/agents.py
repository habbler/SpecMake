"""Install portable SpecMake procedures without replacing project guidance."""

from __future__ import annotations

import json
from pathlib import Path

if __package__:
    from . import contracts as t
    from . import guidance, outputs, project
else:
    import contracts as t
    import guidance
    import outputs
    import project


def run(root: t.Path, operation: str) -> int:
    if operation == "coverage":
        errors = guidance.violations(root)
        for error in errors:
            print(error)
        print(len(errors), "agent guidance gaps")
        return int(bool(errors))
    cfg, area = project.config(root)
    options = cfg.get("agents", {})
    pack = json.loads(Path(__file__).with_name("workflows.json").read_text("utf8"))
    language = options.get("language", "generic")
    advice = pack["languages"].get(language)
    if not advice:
        raise ValueError(f"unknown language profile {language}")
    config = options.get("guidance", "")
    if config:
        if not project.local(root, config).is_file():
            raise ValueError(f"missing project guidance {config}")
        advice += f" Read the project's guidance in {config}."
    manifest = project.local(area, "metadata/provenance/agents.json")
    original = outputs.read(manifest)
    prior = json.loads(original) if original is not None else {}
    if operation == "init" and original is not None:
        raise ValueError("agent files already initialized, use sync or check")
    if operation == "sync" and original is None:
        raise ValueError("run agents init first")
    batch = outputs.Batch()
    hashes = {}
    for name, raw in procedures(pack, advice, language, config):
        path = project.local(root, f".agents/skills/{name}/SKILL.md")
        before = outputs.read(path)
        edited = before is not None and prior.get(name) != outputs.sha(before)
        batch.add(path, raw, before, edited)
        hashes[name] = outputs.sha(raw)
    for name in sorted(prior.keys() - hashes.keys()):
        print("retired workflow retained for review:", name)
    batch.add(manifest, (json.dumps(hashes, sort_keys=True, indent=2) + "\n").encode(), original)
    for path in batch:
        print("conflict" if path in batch.conflicts else "pending", path.relative_to(root))
    if operation == "check":
        return int(bool(batch))
    batch.apply()
    print(len(hashes), "workflows current")
    return 0


def portable_contract(key: str) -> str:
    """Expose the operational contract without installing foreign graph IDs."""
    folder = Path(__file__).with_name("guides")
    if not folder.exists():
        folder = Path(__file__).resolve().parents[2] / ".agents/skills"
    data = json.loads((folder / key / "contract.json").read_text("utf8"))
    fields = ("inputs", "outputs", "validators", "preserves")
    return "\n".join(f"- **{field.title()}** — {', '.join(data[field])}" for field in fields)


def procedures(
    pack: t.Record,
    advice: str,
    language: str,
    config: str,
) -> t.Iterator[tuple[str, bytes]]:
    """A null entry uses the reviewed repository guide in both distributions."""
    for key, entry in pack["workflows"].items():
        name = "specmake-" + key
        source = Path(__file__).with_name("guides") / key / "SKILL.md"
        if not source.exists():
            source = Path(__file__).resolve().parents[2] / ".agents/skills" / key / "SKILL.md"
        if entry is None:
            header, separator, procedure = source.read_text("utf8").partition("\n---\n")
            prefix = f"---\nname: {key}\ndescription: "
            if not separator or not header.startswith(prefix) or not procedure.strip():
                raise ValueError(f"invalid workflow guide {key}")
            description, procedure = header[len(prefix):], procedure.strip()
        else:
            description, procedure = entry
            procedure += "\n" + guidance.section(source.read_text("utf8"))
        raw = (
            f"---\nname: {name}\ndescription: {description}\n---\n\n"
            f"{pack['common']}\n\n{advice}\n\n{pack['relevance']}\n\n"
            f"{portable_contract(key)}\n\n{procedure}\n"
        ).encode()
        yield name, raw
    for folder, name in (("exploration", "specmake-explore"), ("repairs", "specmake-repair")):
        source = Path(__file__).with_name(folder) / "SKILL.md"
        if not source.exists():
            source = Path(__file__).resolve().parents[2] / ".agents/skills" / name / "SKILL.md"
        context = f"Project profile is {language}."
        if config:
            context += f" Read local guidance in {config}."
        context += "\n\n" + pack["relevance"] + "\n\n" + portable_contract(name)
        yield name, (source.read_text("utf8") + "\n" + context + "\n").encode()
