# Specification-driven comparison

## AC-25 Independent outcomes and replay

Generate boundary cases from the ledger contract with one required implementation. Check the oracle independently against the literal outcomes of EX-01. Map native status strings to Boolean results. Reject numeric zero as a substitute for false unless explicitly normalized.

Repeat with two implementations using the same one-sided predicate. Both accept 100 against 102 incorrectly. Require a failure for each despite agreement. Retain the single case and replay it after fixing the candidate. Mark the historical implementation as a reference and show its discrepancy without rejecting the correct candidate. Require failure again if both targets are mandatory. Where two outcomes are allowed, report different valid observations without a failure.

Reject an empty required target set and declared sharing of oracle code with an implementation. Treat oracle disagreement with approved examples, unknown status, malformed output and timeout as inconclusive. Changing an input during execution must leave no new receipt. Do not let a repair proposal edit the oracle.
