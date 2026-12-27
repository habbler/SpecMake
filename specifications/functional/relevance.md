# Applicability and focused verification

## FR-30 Compile the agent's context for a change

Maintain a relevancy attribute on indexed requirements and specifications. Given a change, identify the clauses applicable throughout or to part of it and show why. Preserve the pairing of requirements, processes and components. Include prerequisites separately from applicability, cite source locations and expose missing classifications and graph gaps. Produce Markdown and machine-readable output without running project code.

Use one model to draw nested components, directed communication with protocols and data types, and nested process steps with conditions and participating components. Highlight the selected scope. Reject invalid hierarchies, dangling references and impossible selectors.

## FR-31 Run focused Python checks

Allow a developer to preview and run Python unit tests by explicit artifact IDs or by the change context of FR-30. Include tests of partial matches and prerequisites for a change. Use accepted Python verification links. Explain uncovered selections and fallback to discovery. Propagate failure and never report an empty suite as successful. A focused run cannot renew a full test receipt, validator result or contract approval. Limit execution to explicit requests in trusted projects.
