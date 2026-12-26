"""AC-28 controls, independent of the optional example generator."""

import unittest
from itertools import product

from tests.properties.engine import check_graph, difference
from tools.property_checks import replay


class Histories(unittest.TestCase):
    def test_propagation(self):
        replay("P1")
        self.assertIsNone(
            difference(
                "propagation",
                [
                    ("switch", False),
                    ("A", 0),
                    ("B", 8),
                    ("B", None),
                    ("complete", False),
                    ("complete", True),
                    ("B", 7),
                    ("switch", 1),
                ],
            )
        )

    def test_evidence(self):
        replay("E1")
        self.assertIsNone(
            difference(
                "evidence",
                [
                    "approve",
                    "pass",
                    "approve",
                    "edit",
                    "pass",
                    "approve",
                    "fail",
                    "approve",
                    "restore",
                ],
            )
        )

    def test_repair(self):
        replay("R1")
        self.assertIsNone(
            difference(
                "repair", ["preview", "edit", "apply", "preview", "apply", "plan"]
            )
        )

    def test_graphs(self):
        pairs = list(product(range(3), repeat=2))
        for mask in range(1 << len(pairs)):
            check_graph(
                3, [(a, b, "*") for i, (a, b) in enumerate(pairs) if mask & (1 << i)]
            )
        check_graph(
            4, [(0, 1, "python"), (1, 2, "*"), (0, 3, "other"), (3, 0, "other")]
        )
