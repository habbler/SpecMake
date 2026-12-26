"""One fixed two-file proposal. An edit changes only an unrelated note."""

INITIAL = {"applied": False, "edits": 0, "preview": None}
ACTIONS = ("preview", "edit", "apply", "plan")


def observe(history):
    applied, edits, preview = False, 0, None
    for action in [None, *history]:
        rejected = False
        if action == "preview" and not applied:
            preview = edits
        elif action == "edit":
            edits += 1
        elif action == "apply":
            if applied or preview != edits:
                rejected = True
            else:
                applied = True
        yield dict(
            applied=applied,
            rejected=rejected,
            edits=edits,
            writes=[]
            if applied
            else [
                "config/limit.json",
                "metadata/provenance/implementations.json",
                "src/fixed.py",
            ],
        )
