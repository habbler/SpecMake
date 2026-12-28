# Guidance for agents

## ADR-44 Keep operational instructions with their owners

Each guide owns its feature instructions. Its contract binds a requirement to an inline operation. Compact procedures reuse that section, while full procedures already include it. This keeps local links and framework IDs out of portable bindings and avoids maintaining a second copy of the instructions. Check delivery status, prerequisite, source and distribution together. A simple search for IDs would count boilerplate and miss packaging failures. People still review the choice of operation and the interpretation of its result.

The published candidate c7ea6b5a025a38d9d91d5d900f36500982884ab9 passed the scoped checks for AC-46, AC-47 and AC-48. A wheel built from the matching Git tree upgraded a clean 17-procedure consumer to 19. Its managed instructions matched a fresh install and included every declared operation. A staged change that broke only the triage instruction failed admission even with a clean working copy of that file. These checks cover distribution and routing. They cannot establish that an agent will reason correctly on a new domain.
