# Engineering plan

## PLAN-11 Practical correctness of the Python engine

Planned under FR-27 and OBL-17. Use the existing Python implementation. Deliver in small changes with measurable outcomes. No language migration or mandatory verification service is proposed.

1. Map decision owners and interactions. Start with reads.evaluate, revalidation.receipt_state, development.review_state and controlled.inspect. Trace their callers through execution and recovery. Identify which operations should remain adapters. Capture the existing results and run the fault cases against today's checks before changing them.
2. Move one decision at a time behind an explicit typed boundary. Use simple immutable values, distinct IDs where interchange is dangerous, and exhaustive outcomes. Try one development checker such as Pyright on the selected modules. Document the command, version, scope and any exceptions. Retain the original external representation through adapters.
3. Extend the independent cases behind FM-10 and the comparison runner where practical. Implement the ARCH-14 branch-switch experiment first. Add evidence and repair histories. Start with small exhaustive domains. Evaluate Hypothesis for generation and shrinking where it saves work. Keep saved regressions runnable with the standard library.
4. Extend the AC-26 drill with isolated faults in all three domains. Compare detection before and after, explain each surviving fault and report the maintenance cost. Consider an SMT-assisted search only for a specific deterministic branch that simpler checks cannot reach. Larger verification backends remain separate experiments.

Exit when AC-28 has reproducible evidence, the reviewed coverage scope is documented, the unchanged engine passes and the deliberate faults are detected. Check for an empty second repair plan and unchanged original files. Keep the implementation and test mappings open until reviewed code exists.
