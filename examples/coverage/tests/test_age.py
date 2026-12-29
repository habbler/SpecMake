import unittest

from src.age import adult


class AgeTests(unittest.TestCase):
    def test_adult(self):
        self.assertTrue(adult(19))
