# Component and process views

Generated from metadata/relevance.json by `specmake relevance --views`.

## Components and data flow

```mermaid
flowchart LR
  subgraph n19["SpecMake"]
    subgraph n4["Context"]
      n3["Compiler"]
      n8["Graph"]
      n14["Queries"]
      n23["Workflows"]
    end
    subgraph n6["Delivery"]
      n0["Admission"]
      n10["Hooks"]
      n12["Obligations"]
      n16["Reports"]
      n20["Status"]
    end
    subgraph n7["Evidence"]
      n2["Audit"]
      n5["Coverage"]
      n9["Guidance"]
      n15["Repair"]
      n17["Runner"]
      n21["Validators"]
    end
    subgraph n18["Sources"]
      n1["Anchors"]
      n11["Index"]
      n13["Python"]
      n22["Vocabulary"]
      n24["Workspace"]
    end
  end
  n24 -->|TOML / Project configuration| n11
  n11 -->|Python / Artifact rows| n8
  n22 -->|JSON / Kind registry| n8
  n1 -->|Python / Resolved regions| n8
  n13 -->|AST / Observations| n8
  n8 -->|Python / Snapshot| n14
  n8 -->|Python / Typed edges| n3
  n3 -->|CLI / Change brief| n23
  n3 -->|Python / Selected IDs| n17
  n17 -->|unittest / Test results| n21
  n15 -->|CLI / Candidate tree| n21
  n2 -->|JSON / Coverage| n20
  n12 -->|JSON / Decisions| n20
  n21 -->|JSON / Receipts| n20
  n20 -->|Python / Assessment| n16
  n10 -->|Git / Staged tree| n0
  n3 -->|Python / Scope diagnostics| n0
  n8 -->|Python / Declaration owners| n2
  n2 -->|Python / Relevance findings| n0
  n21 -->|JSON / Claim observations| n9
  n9 -->|Python / Claim verdicts| n20
  n9 -->|CLI / Next actions| n23
```

## Processes and participants

```mermaid
flowchart TD
  subgraph n7["Development"]
    subgraph n0["Adopt"]
      n5["Configure / Hooks, Workspace"]
      n11["Guide / Queries, Workflows"]
      n17["Recover / Graph, Index, Obligations, Reports, Validators, Workspace"]
    end
    subgraph n2["Change"]
      n6["Decide / Audit, Obligations"]
      n14["Project / Compiler, Graph, Workspace"]
      n18["Repair / Repair"]
      n22["Validate / Repair, Validators"]
    end
    subgraph n20["Review"]
      n1["Assess / Admission, Audit, Coverage, Guidance, Obligations, Reports, Status"]
      n3["Commit / Admission, Coverage, Hooks"]
      n9["Execute / Compiler, Runner"]
      n15["Protect / Repair, Reports"]
      n16["Publish / Coverage, Reports"]
      n19["Revalidate / Coverage, Validators"]
      n23["Verify / Admission, Audit, Coverage, Guidance, Python, Validators"]
    end
    subgraph n21["Understand"]
      n4["Compile / Compiler, Graph, Workflows"]
      n8["Discover / Coverage, Index, Python, Vocabulary, Workspace"]
      n10["Explore / Coverage, Graph, Guidance, Queries"]
      n12["Link / Coverage, Graph, Vocabulary"]
      n13["Locate / Anchors, Index"]
    end
  end
  n5 -->|Ready| n11
  n11 -->|Request| n8
  n8 -->|Regions| n13
  n13 -->|Resolved| n12
  n12 -->|Question| n10
  n12 -->|Change| n4
  n4 -->|Unclear| n6
  n6 -->|Scope revised| n4
  n4 -->|Selected| n14
  n14 -->|Candidate| n22
  n22 -->|Violation| n18
  n18 -->|Recheck| n22
  n22 -->|Trusted| n9
  n9 -->|Selected checks| n23
  n23 -->|Evidence| n19
  n19 -->|Current| n1
  n1 -->|Reports| n15
  n15 -->|Clean| n16
  n16 -->|Staged| n3
  n1 -->|Scope discrepancy| n6
  n6 -->|Exclusion reviewed| n1
  n8 -->|Revision changed| n17
  n17 -->|Restored| n13
```
