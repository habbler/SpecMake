"""Static negative fixtures only. Never import or execute this module."""

from implementations.python import contracts, development, receipts

development.review_state(None, contracts.RepairToken("stale"))
receipts.decide("other", "passed", 0)
