"""Classify stored outcomes after the adapter establishes input freshness."""

from typing import Literal, NamedTuple

Protocol = Literal["command", "claim"]
State = Literal["passed", "failed", "unknown"]


class Decision(NamedTuple):
    state: State
    reason: str


def decide(protocol: Protocol, result: object, exit_code: object) -> Decision:
    """JSON fields are untrusted. A Boolean is never a process exit code."""
    if protocol not in ("command", "claim"):
        raise ValueError("unknown validator protocol")
    if type(exit_code) is not int:
        return Decision("unknown", "missing or invalid exit code")
    if type(result) is not str:
        return Decision("unknown", "missing or invalid result")
    if result == "passed" and exit_code == 0:
        return Decision("passed", "successful exit")
    if result == "failed" and (exit_code == 1 or (protocol == "command" and exit_code != 0)):
        return Decision("failed", "failure exit")
    return Decision("unknown", "inconclusive or inconsistent result and exit code")
