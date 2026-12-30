def adult(age: int) -> bool:
    return age >= 18


def classify(outcome: str) -> str:
    return "detected" if outcome == "killed" else "open"
