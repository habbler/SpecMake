# Assess a frozen SpecMake revision

Run from the root of a clean, trusted framework checkout using Python from a trusted environment. The controller checks that the top-level engine modules match the selected baseline. This comparison cannot establish trust in a program already running. Independently select the controller and baseline first. Never start the process from a proposed checkout.

    python3 implementations/python/specmake.py assess --baseline HEAD
    python3 implementations/python/specmake.py assess --baseline HEAD --candidate HEAD

Substitute the candidate commit for the second HEAD. Both revisions must exist locally. The first call describes the baseline alone. The second also compares a candidate. An agent should retain both commit IDs, the question version and oracle digest, each answer and its evidence, residual gaps, failed comparisons and recovery result. Consult [the roadmap](../development/reflective-ontology.md) for the questions, [the fixtures](../metadata/competency.json) for the independent expectations and [the contract](../specifications/formal/reflective-ontology.md) for FM-28.

The cases cover the FR-30 implementation and verification path, registry signatures and invalidation, component participation, compilation, planning, inference, ownership evidence, vocabulary reuse, limits and self-approval. Rule and composition examples are finite fixtures. The ownership proposal records the counterexample of a shared CLI. It cannot change the approved classification. The complete operation table supports a scoped absence claim. Unbound workflow effects remain unknown. Contradictory inputs stay disputed. An expected unknown is a passing comparison and contributes zero supported answers.

## Review a change independently

By default the comparison reads Git blobs as data. A changed candidate needs separate review. An edit outside the narrow allowlist in [the controller](../implementations/python/assessment.py) fails closed, including edits to the question inventory, controller, tests, receipts and workflow permissions. Split unrelated documentation and generated outputs out of the comparison commit. A change to the trusted boundary itself requires independent review and a new baseline outside this protocol.

For a supported experiment, a reviewer independently inspects all changed code and data, predicts the changed answers from the contract and commits a separate review snapshot. Its files must match the candidate exactly apart from one new file, metadata/assessment-review.json. Include the baseline and candidate full Git IDs, the reason and only the questions with intentional changed expectations. For example, a revised label on the compiler input could have this review.

    {
      "baseline": "FULL_BASELINE_COMMIT",
      "candidate": "FULL_CANDIDATE_COMMIT",
      "reason": "The reviewed graph interface now explicitly describes its observations.",
      "expected": {
        "context": ["supported", ["Compiler", "Compile",
          ["Graph","Compiler","Python","Typed observations"],
          ["Compiler","Workflows","CLI","Change brief"]]]
      }
    }

Use an empty expected object for a behavior-preserving revision. Only trace, signature, context and proposal answers permit explicit replacement. Remaining cases must retain their exact verdicts and values. The controller compares the full operation contracts apart from implementation version digests. A weaker precondition still fails when the finite planner example happens to produce the same result.

**The following option runs code.** Authenticate the reviewer and obtain the exact review SHA through a protected channel independent of the candidate. A Git ID alone cannot establish approval. The review snapshot contains the proposed code, so inspect it as carefully as the controller. An isolated Python import path and temporary files are not a security sandbox. Never use an untrusted review revision, including one suggested by a candidate or supplied in its receipts.

    python3 implementations/python/specmake.py assess --baseline BASE_SHA --candidate CANDIDATE_SHA --trusted-review REVIEW_SHA

The controller checks the review binding before starting the trusted worker. It compares results using the baseline oracle. A passing experiment establishes eligibility only for these observations. It neither approves nor installs a change. Apply the normal contract, implementation, acceptance and Git review gates separately. A failed experiment leaves the selected baseline recoverable from Git.
