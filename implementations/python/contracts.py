"""Static interfaces shared by the package and standalone CLI."""

from argparse import Namespace as Namespace
from collections import Counter as Counter
from collections.abc import Callable as Callable
from collections.abc import Iterable as Iterable
from collections.abc import Iterator as Iterator
from collections.abc import Sequence as Sequence
from pathlib import Path as Path
from sqlite3 import Connection as Connection
from subprocess import CompletedProcess as CompletedProcess
from typing import Any, Literal, NewType, Protocol, TypedDict

# Open JSON objects carry project-defined attributes. Validate them in their adapters.
Record = dict[str, Any]
Records = dict[str, Record]
Rows = list[Record]
Strings = dict[str, str]
Patch = dict[str, bytes]
Fragment = tuple[str, str, str, int, int, int, str, str, str, str, str]
ReviewToken = NewType("ReviewToken", str)
RepairToken = NewType("RepairToken", str)
Review = Literal["missing", "stale", "current"]
EffectiveReview = Review | Literal["retained", "—"]
Receipt = Literal["missing", "stale", "unknown", "passed", "failed"]
Verdict = Literal["unknown", "passed", "failed"]


class Index(Protocol):
    def __call__(
        self,
        root: Path,
        texts: Strings | None = None,
        interventions: Records | None = None,
        locations: Records | None = None,
    ) -> Rows: ...


class Known(TypedDict):
    state: Literal["known"]
    value: object


class Unknown(TypedDict):
    state: Literal["unknown"]
    reason: str


Observation = Known | Unknown


class ActiveRead(TypedDict):
    selector: Record
    observation: Observation


class Query(TypedDict):
    definition: Record
    active: list[ActiveRead]
    output: Observation


class Status(TypedDict):
    state: Receipt | Literal["blocked"]


class Command(Status):
    scope: Records
    fingerprint: str
    cmd: list[str]
    timeout: int
    spec: Record
    unmatched: list[str]


class Check(Command, total=False):
    """Binding a semantic claim or comparison adds these fields."""

    claim: str
    claim_fingerprint: str
    recorded_runtime: list[str] | None
    runtime_note: str
    requirement: str
    premises: Strings
    problems: list[str]
    basis: Record
    values: Record
    active: dict[str, Rows]
    own: Receipt | Literal["blocked"]
    comparison: Record
    protected: list[str]
    observed: list[str]
    input_files: Strings


Checks = dict[str, Check]
