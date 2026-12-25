# Proposed ontology profile

M0 proposal for review. The examples describe expected behavior.

## ONT-01 Kinds and inheritance

Proposed. The project profile in ontology/semantic-index.json is draft data. Entity is the root. Artifact includes intent, specification, design, implementation, checks, documents and rules. Claim, evidence, property, obligation, provider and target have their own identities. An entity inherits the permitted endpoints of its ancestors. Prefixes like FR are locators in this repository. A type comes from an explicit declaration or a reviewed mapping.

Describe kind and relation definitions as inspectable records with stable names. Stop at a small built-in vocabulary for interpreting these records. Do not require a self-interpreter or a general inference language for the first iteration.

## ONT-02 Relationship signatures

Proposed. Read the table from source to target. A read goes from consumer to prerequisite. Calls initiate investigation. Support links require evidence validation. Context, history and conflicts never grant validity. A constraint that must invalidate a calculation needs an explicit read from that calculation. No transitive semantic relation follows merely from a path.

| Relation | From | To | Role | Meaning |
|---|---|---|---|---|
| depends_on | Entity | Entity | read | Coarse prerequisite during migration |
| refines | Artifact | Artifact | read | Specializes a broader statement |
| formalizes | Specification | Intent | read | Gives intent precise semantics |
| implements | Implementation | Artifact | read | Realizes a specified property |
| verifies | Check | Artifact | read | Targets a claim about a subject |
| assumes | Entity | Claim | read | Requires a premise to hold |
| documents | Documentation | Entity | read | Describes selected observations |
| derived_from | Artifact | Artifact | read | Uses an input during generation |
| calls | Implementation | Implementation | candidate | Suggests a possible runtime dependency |
| constrains | Constraint | Entity | context | Restricts the target's allowed states |
| justifies | Evidence | Claim | support | Offers evidence for a claim |
| conflicts_with | Entity | Entity | symmetric | Records a witnessed disagreement |
| supersedes | Entity | Entity | history | New identity replaces an earlier one |
| has_property | Entity | Property | context | Names an observable of the subject |

## ONT-03 Provenance and decisions

Proposed. Record ID, endpoints, relation, property selector, target context, origin, standing and basis. Origin is authored, extracted or inferred. Standing is proposed, accepted, rejected or superseded. These axes are independent. An accepted inference retains its original provider, version, revision, locations and premises. Rejection survives rescans of identical inputs. A changed basis reopens review without erasing history.

For example, a test may verify exact balance. Its assertion can still be wrong. Only a separate result and an applicable review support the scoped claim. A conflict needs both locators and a distinguishing witness. Store a symmetric conflict once using ordered endpoints.

Example of a proposed assertion in an external project. IDs are local to the Greenfield checkout. This example expresses a suggested observation and confers no approval.

    {
      "id": "EDGE-01",
      "source": "TEST-01",
      "relation": "verifies",
      "target": "FM-01",
      "property": "balance_condition@1",
      "context": {"target": "python", "currency_unit": "cent"},
      "origin": "authored",
      "standing": "proposed",
      "basis": {"case": "AC-01", "witness": [[100], [99], false]}
    }
