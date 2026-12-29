# Component and process views

Generated from metadata/relevance.json by `specmake relevance --views`.

## Components and data flow

```mermaid
flowchart LR
  subgraph n18["SpecMake"]
    subgraph n4["Context"]
      n3["Compiler"]
      n8["Graph"]
      n13["Queries"]
      n22["Workflows"]
    end
    subgraph n6["Delivery"]
      n0["Admission"]
      n9["Hooks"]
      n11["Obligations"]
      n15["Reports"]
      n19["Status"]
    end
    subgraph n7["Evidence"]
      n2["Audit"]
      n5["Coverage"]
      n14["Repair"]
      n16["Runner"]
      n20["Validators"]
    end
    subgraph n17["Sources"]
      n1["Anchors"]
      n10["Index"]
      n12["Python"]
      n21["Vocabulary"]
      n23["Workspace"]
    end
  end
  n23 -->|TOML / Project configuration| n10
  n10 -->|Python / Artifact rows| n8
  n21 -->|JSON / Kind registry| n8
  n1 -->|Python / Resolved regions| n8
  n12 -->|AST / Observations| n8
  n8 -->|Python / Snapshot| n13
  n8 -->|Python / Typed edges| n3
  n3 -->|CLI / Change brief| n22
  n3 -->|Python / Selected IDs| n16
  n16 -->|unittest / Test results| n20
  n14 -->|CLI / Candidate tree| n20
  n2 -->|JSON / Coverage| n19
  n11 -->|JSON / Decisions| n19
  n20 -->|JSON / Receipts| n19
  n19 -->|Python / Assessment| n15
  n9 -->|Git / Staged tree| n0
  n3 -->|Python / Scope diagnostics| n0
  n8 -->|Python / Declaration owners| n2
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
      n1["Assess / Admission, Audit, Coverage, Obligations, Status"]
      n3["Commit / Admission, Coverage, Hooks"]
      n9["Execute / Compiler, Runner"]
      n15["Protect / Repair, Reports"]
      n16["Publish / Coverage, Reports"]
      n19["Revalidate / Coverage, Validators"]
      n23["Verify / Audit, Coverage, Validators"]
    end
    subgraph n21["Understand"]
      n4["Compile / Compiler, Graph, Workflows"]
      n8["Discover / Coverage, Index, Python, Vocabulary, Workspace"]
      n10["Explore / Coverage, Graph, Queries"]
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
