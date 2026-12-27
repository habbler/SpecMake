# Acceptance observations for the billing example

## EX-05 Accounting cancellation selects two contexts

Running `specmake --project examples/relevance relevance change.json` selected post and record. The brief included FR-01, FR-02 and FM-01, located reverse in posting.py and flagged NFR-01 as unclassified. The highlighted components were Ledger and Journal. The gateway request, receipt, journal event and duplicate rejection remained visible. Expanding to all cancellation made FM-01 partial. The combined issuing and accounting selector excluded gateway cancellation.

These observations support AC-31 for the declared model. They do not establish completeness of a project's context declarations.

## EX-06 Select accounting tests independently of issuing

Running `specmake --project examples/relevance test --change change.json` selected test_amount, test_reference and test_retention once each. The shared reference check covered both FR-01 and FR-02. In a disposable copy, breaking issuing left this selection green and failed the explicit FR-03 run. Removing accepted Python coverage triggered full discovery. The no-tests control failed. Static listing tolerated a module that raises on import. The existing suite receipt was unchanged after passing and failing focused runs.

These observations support AC-32 for Python unittest declarations. A focused pass is not certification of the full suite.
