# Component and process views

Generated from metadata/relevance.json by `specmake relevance --views`.

## Components and data flow

```mermaid
flowchart LR
  subgraph n17["SpecMake"]
    subgraph n4["Context"]
      n3["Compiler"]
      n7["Graph"]
      n12["Queries"]
      n21["Workflows"]
    end
    subgraph n5["Delivery"]
      n0["Admission"]
      n8["Hooks"]
      n10["Obligations"]
      n14["Reports"]
      n18["Status"]
    end
    subgraph n6["Evidence"]
      n2["Audit"]
      n13["Repair"]
      n15["Runner"]
      n19["Validators"]
    end
    subgraph n16["Sources"]
      n1["Anchors"]
      n9["Index"]
      n11["Python"]
      n20["Vocabulary"]
      n22["Workspace"]
    end
  end
  n22 -->|TOML / Project configuration| n9
  n9 -->|Python / Artifact rows| n7
  n20 -->|JSON / Kind registry| n7
  n1 -->|Python / Resolved regions| n7
  n11 -->|AST / Observations| n7
  n7 -->|Python / Snapshot| n12
  n7 -->|Python / Typed edges| n3
  n3 -->|CLI / Change brief| n21
  n3 -->|Python / Selected IDs| n15
  n15 -->|unittest / Test results| n19
  n13 -->|CLI / Candidate tree| n19
  n2 -->|JSON / Coverage| n18
  n10 -->|JSON / Decisions| n18
  n19 -->|JSON / Receipts| n18
  n18 -->|Python / Assessment| n14
  n8 -->|Git / Staged tree| n0
  n3 -->|Python / Scope diagnostics| n0
  n7 -->|Python / Declaration owners| n2
  n2 -->|Python / Relevance findings| n0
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
      n1["Assess / Admission, Audit, Obligations, Status"]
      n3["Commit / Admission, Hooks"]
      n9["Execute / Compiler, Runner"]
      n15["Protect / Repair, Reports"]
      n16["Publish / Reports"]
      n19["Revalidate / Validators"]
      n23["Verify / Audit, Validators"]
    end
    subgraph n21["Understand"]
      n4["Compile / Compiler, Graph, Workflows"]
      n8["Discover / Index, Python, Vocabulary, Workspace"]
      n10["Explore / Graph, Queries"]
      n12["Link / Graph, Vocabulary"]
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
