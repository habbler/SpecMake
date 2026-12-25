# Worked histories and expected observations

M0 proposal for review. The examples describe expected behavior.

## EX-01 Greenfield changes a one-cent boundary

Proposed. The ledger labels here belong to the separate Greenfield repository. Start with TEST-01 reading AC-01 and SRC-01, both linked to FM-01, which reads BR-01 and FR-01. Split the observations into exact balance and valid amounts. Change only BR-01 from exact equality to an absolute tolerance of one cent. The dependency topology is unchanged.

| Debit | Credit | Old oracle | New oracle |
|---|---|---|---|
| 100 | 98 | reject | reject |
| 100 | 99 | reject | accept |
| 100 | 100 | accept | accept |
| 100 | 101 | reject | accept |
| 100 | 102 | reject | reject |

Revisit the equality predicate, related examples, comparison, tests and handbook. A distinct positivity claim may survive only with separate support. The current coarse validator must rerun. Passing it cannot renew the previous review. Include zero lines as a negative control. No ledger policy change is proposed by this experiment.

## EX-02 Brownfield keeps intent open

Proposed. Before adoption, the README requires exact balance and positive amounts. The legacy comparison tests whether the debit sum minus the credit sum is at most one. A debit of 99 against 102 passes, while 102 against 99 fails. Two empty lists and a Boolean true against integer one also pass in the observed implementation. These witnesses expose separate questions about balance, domain and emptiness.

After extraction add observation nodes and proposed conflict links with the witnesses. Preserve both source files and the original tests. Do not invent a reviewed rejection rule for empty lists. Keep the three decision groups independent. Resolving balance alone leaves the other questions open.

## EX-03 SpecMake indexes its own design

Proposed. Read the framework's existing trace for FR-12 to BR-01 and BR-03. Preserve both prerequisites without inferring an implements relationship. Clarify a sentence in BR-01. Its digest, inventory, handbook and dependent evidence need review. The title-only catalog should retain identical bytes. Add a proposed relation describing the affected property. Until accepted, it cannot narrow either generic dependency. Remove SQLite and expect the same reviewed graph and open decisions.

## EX-04 Synthetic diamond, cycles and missing reads

Proposed. Store consumer first. Begin with B reading A.title, C reading A.body and D reading both B and C. E reads the sorted members of an initially empty collection. F and G call each other. H is isolated.

| Edit | Expected result | Incorrect shortcut |
|---|---|---|
| Change A.body and C result | C and D reconsidered, B retained | Dropping incoming edges on replacing A |
| Replace C's read by X.body of equal value | Update edge, D can stop with evidence | Retaining the old read set |
| Change X.body | C reached from X | Reading only A |
| Add first member | E reconsidered | Ignoring negative reads |
| Remove X | C unresolved, D cannot rely on stale result | Dropping the missing edge |
| Traverse F and G | Both reached, traversal terminates | Treating mutual calls as a proof |
| Query H | Complete empty neighbor set | Treating unknown IDs as isolated |

For the scale trial repeat disjoint copies with unique prefixes, then add a chain joining their D nodes and measure the same leaf edit. A separate pair of mutually justified claims must remain unsupported.
