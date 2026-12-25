# Exploring a SpecMake project

## ADR-25 Use the existing query engine for agent questions

Prioritize a local read-only procedure and bounded evidence over expanding the M8 user interface. Keep the existing public trace and its disclosure rules. Leave FR-22, AC-20 and OBL-14 open. A conversation does not test keyboard navigation, offline public links or safe export. Revisit the graphical interface when repeated visual navigation or publication needs justify it. M9 can proceed independently.

Use the same graph traversal and evidence assessment as the CLI. Let the model select questions and explain results. It must not infer missing edges or grant approvals. The local brief includes paths, test names and obligation titles and is unsuitable for public export. A skill is guidance, so an operator who needs enforced isolation must also restrict the agent's tools.
