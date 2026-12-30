import unittest

from src.adult import adult, classify


class ClassifierTests(unittest.TestCase):
    def test_supplied_killed(self) -> None:
        self.assertEqual(classify("killed"), "detected")


class AdultBoundaryTests(unittest.TestCase):
    def test_boundary_eighteen(self) -> None:
        self.assertTrue(adult(19))
        self.assertTrue(adult(18))
        self.assertFalse(adult(17))
