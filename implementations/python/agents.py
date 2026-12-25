"""Install portable SpecMake procedures without replacing project guidance."""
import json
from pathlib import Path

if __package__:
    from . import outputs, project
else:
    import outputs, project


def run(root, operation):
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
    for key, (description, procedure) in pack["workflows"].items():
        name = "specmake-" + key
        path = project.local(root, f".agents/skills/{name}/SKILL.md")
        raw = (f"---\nname: {name}\ndescription: {description}\n---\n\n"
               f"{pack['common']}\n\n{advice}\n\n{procedure}\n").encode()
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
