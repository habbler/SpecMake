# Two independent properties

## BR-01 Balance tolerance

Use the approved tolerance in cents from the BR-01 property tolerance@1. Zero requires equality. One allows a difference of one cent in either direction.

## FR-01 Compare totals

The predicate and candidate must accept exactly the pairs of positive integer totals within the inclusive tolerance.

## AC-01 Independent witnesses

For debit 100 and credits 98 through 102, equality accepts only 100. A tolerance of one cent accepts 99, 100 and 101. Neither policy accepts 98 or 102.

## FR-02 Validate one amount

A line amount must be a positive built-in integer in cents.

## AC-02 Domain boundaries

Accept 1 and 100. Reject zero, negative amounts, booleans and floating-point values.
