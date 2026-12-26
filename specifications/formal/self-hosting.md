# Engine contracts

## FM-10 Observable engine decisions

On a finite graph with unique IDs and defined prerequisites, closure is the least set containing the roots and closed under prerequisite edges. Its observable ID sequence is sorted and duplicate free. Cycles terminate and disconnected nodes remain absent.

For a well-formed current token, no decision means missing. A decision is current exactly when it carries that token and a nonblank textual reason. Otherwise it is stale.

For a unique local binding and one matching issue without competing markers, linked means that the discussion is closed exactly when the obligation is resolved. A closed discussion with unresolved work yields closed-unresolved. A resolved obligation with an open discussion yields review-closure.

The independent executable cases are in tools/core_contract.py. Test results establish these observations only for the exercised inputs.
