"""An approval belongs to a contract revision, independently of execution."""

INITIAL = {"revision": "original", "receipt": None, "approval": None}
ACTIONS = ("pass", "fail", "approve", "edit", "restore")


def observe(history):
    revision = INITIAL["revision"]
    receipt = approval = None
    for action in [None, *history]:
        rejected = False
        if action in ("edit", "restore"):
            revision = "edited" if action == "edit" else "original"
        elif action in ("pass", "fail"):
            receipt = (revision, action)
        elif action == "approve":
            if receipt == (revision, "pass"):
                approval = revision
            else:
                rejected = True
        evidence = "missing"
        if receipt:
            evidence = (
                "stale"
                if receipt[0] != revision
                else {"pass": "passed", "fail": "failed"}[receipt[1]]
            )
        review = (
            "missing"
            if approval is None
            else "current"
            if approval == revision
            else "stale"
        )
        yield dict(
            evidence=evidence,
            review=review,
            rejected=rejected,
            verified=review == "current" and evidence == "passed",
        )
