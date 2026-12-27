"""Small billing checks for selective execution."""
import unittest

from posting import cancel, issue, reverse


class Billing(unittest.TestCase):
    def test_issue(self):
        self.assertNotEqual(issue(1)["id"], issue(2)["id"])

    def test_reference(self):
        self.assertEqual(cancel({"id": "A"}, 11, set())["id"], "A")

    def test_amount(self):
        self.assertEqual(reverse(11), -11)

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            cancel({"id": "A"}, 11, {"A"})

    def test_retention(self):
        original = {"id": "A"}
        cancel(original, 11, set())
        self.assertEqual(original, {"id": "A"})
