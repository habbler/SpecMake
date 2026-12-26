"""Generator-only entry points. Ordinary regression tests never import Hypothesis."""

import json

from hypothesis import find, given, settings
from hypothesis import strategies as st

from tests.properties.engine import MODELS, check_graph, difference


def histories(domain):
    if domain == "propagation":
        action = st.one_of(
            st.tuples(st.just("switch"), st.sampled_from([False, True, 1])),
            st.tuples(
                st.sampled_from(["A", "B"]), st.one_of(st.none(), st.integers(-2, 8))
            ),
            st.tuples(st.just("complete"), st.booleans()),
        )
    else:
        action = st.sampled_from(MODELS[domain].ACTIONS)
    return st.lists(action, max_size=8)


@st.composite
def graphs(draw):
    size = draw(st.integers(1, 8))
    node = st.integers(0, size - 1)
    edges = draw(
        st.lists(
            st.tuples(node, node, st.sampled_from(["*", "python", "other"])),
            max_size=24,
        )
    )
    return size, edges


def generate(domain, budget):
    @settings(max_examples=budget, deadline=None, database=None)
    @given(graphs() if domain == "graph" else histories(domain))
    def compare(case):
        if domain == "graph":
            check_graph(*case)
        else:
            mismatch = difference(domain, case)
            if mismatch:
                raise AssertionError(json.dumps(mismatch, sort_keys=True))

    compare()


def minimize(domain):
    """Search a faulty copy for the intended discrepancy, excluding other failures."""

    def distinguishes(actions):
        # R1 requires a real preview and a later base edit. Do not shrink it to a missing token.
        if domain == "repair" and (
            "apply" not in actions or "preview" not in actions[: actions.index("apply")]
        ):
            return False
        mismatch = difference(domain, actions)
        if not mismatch:
            return False
        key = {"propagation": "saved", "evidence": "review", "repair": "rejected"}[
            domain
        ]
        return mismatch["expected"][key] != mismatch["actual"][key]

    strategy = histories(domain)
    if domain != "propagation":
        choices = (
            ["preview", "edit", "apply"]
            if domain == "repair"
            else ["pass", "approve", "edit"]
        )
        strategy = st.lists(st.sampled_from(choices), max_size=8)
    actions = find(
        strategy,
        distinguishes,
        settings=settings(
            max_examples=400, derandomize=True, deadline=None, database=None
        ),
    )
    return difference(domain, actions)
