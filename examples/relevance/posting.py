"""Illustrative posting function."""

def reverse(amount):
    return -amount


def issue(sequence):
    return {"id": f"INV-{sequence}"}


def cancel(document, amount, cancelled):
    if document["id"] in cancelled:
        raise ValueError("duplicate")
    return {"id": document["id"], "amount": reverse(amount)}
