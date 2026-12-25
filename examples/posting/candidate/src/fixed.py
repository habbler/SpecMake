"""Hand-maintained posting adapter."""


def accepts(delta):
    # begin comparison
    return abs(delta) <= 5
    # end comparison
