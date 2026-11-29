# Evidence and claims

The public presentation is intended to show what CrossCheck does, how its mechanisms work and which engineering judgments it exposes. This page is the evidence boundary for that presentation. The source core and prepared candidate are distinguished from user observations and future direction.

## What the candidate implements

| Claim | Grounding | Practical boundary |
|---|---|---|
| Resource-aware route selection | `discovery.routes` evaluates endpoint policy, model profiles, loaded state and context; optional loading uses capacity/headroom/contention checks | Information can be incomplete or stale; model profiles do not certify review quality |
| Proactive hybrid review allocation | `engine.split_packets` retains smaller whole-file groups locally and returns overflow for host delegation | Heuristic partition; host must actually run available subagents; not a general arbitrary-task scheduler |
| Shared request caps | `slots` supplies endpoint and machine leases to participating local processes | One machine's coordination, not global provider/GPU control |
| Bounded hierarchical review | Planner, packet prompts and T0/T1/T2 instructions separate file, seam and system questions | Relationship inference and context selection are incomplete; the head remains responsible for scope and judgment |
| Evidence tied to source and session | Review tickets, fingerprints and session baselines control credit for review records | Local writable records; no proof of model diligence or independent attestation |
| Current verification requirements | Gate evaluates required review, findings and verification for recognized scope | The verification API records supplied outcomes; it does not execute arbitrary submitted commands |
| Multiple host surfaces | CLI, stdio MCP server, instructions and host adapters exist | Full native-host lifecycle qualification is separate for each host |
| Cowork code/document procedure | Three skills and extraction/receipt helpers are present | Experimental workflow; no inherited local routing or external stop enforcement |

See [capabilities.json](capabilities.json) for the detailed capability-to-source mapping.

## What the demonstrations actually execute

### Resource mechanism fixture

[`demos/run_resource_demo.py`](../demos/run_resource_demo.py) invokes actual core planning/routing/delegation functions using synthetic endpoint and model snapshots. It also exercises operating-system-backed local slot leases. Its [recorded JSON](evidence/resource-demo.json) identifies inputs, observed outputs, assertions and source functions.

This fixture can establish that the selected scenarios produce the recorded route exclusions, workload partitions and capacity/fallback behavior. It does not probe the user's actual machine, send requests to a model service, measure inference speed, or prove a reviewer can solve the task assigned to it.

### Source/evidence lifecycle fixture

[`demos/run_demo.py`](../demos/run_demo.py) creates temporary checkout code, executes a small set of behavioral checks, supplies scripted review records and evaluates the actual engine. It covers missing evidence, a defect with failing checks, stale tickets, missing verification, passing current evidence, later edits, later failure and corrected verification.

The planted finding is scripted. Its textual correctness and the fixture's executed checks do not show that a live AI reviewer discovered the defect. The later negative-input failure deliberately shows that prior passing evidence can coexist with incomplete test coverage.

### Presentation media

The [browser presentation](https://methos801.github.io/crosscheck-public/) is a hosted static explanation, also available locally. Its selectors read recorded fixture results; they do not run inference or inspect a visitor's machine. The architecture video renders actual recorded fixture outputs alongside conceptual diagrams and explicitly labels its synthetic resources and scripted review inputs. The updated version is narrated, with visible chapter text and a separate on-screen chapter guide. The selectable screen-text track is not a verified verbatim narration transcript. Neither the page nor the video is a native-host screen recording or a live model benchmark.

## Candidate validation

The preparation record distinguishes the earlier 93-test candidate run from the dated prepublication MIT validation, which recorded 105 passing local tests including the clean-export boundary cases. See [preparation validation](preparation-validation.md) for exact results, environment and installed-package smoke outcomes. Its source and wheel hashes identify that preparation version; publication copy changes are not retroactively covered by the old README hash.

Only observed checks are credited. Inspect the [public CI workflow](https://github.com/Methos801/crosscheck-public/actions/workflows/ci.yml) for results on the public commit under review. Public CI, dependency installation and native-host qualification remain distinct evidence. See [preparation validation](preparation-validation.md) and [compatibility](compatibility.md).

## Author observations

During the first approximately 12–14 hours of development use, the author reported fewer initial coding errors, lower consumption of subscription-subsidized agentic usage and roughly comparable elapsed throughput while running work in parallel. These observations motivated the architecture and the evaluation plan.

They are uncontrolled observations across changing tasks and configurations. There is no defensible percentage saving, performance ranking, universal quality claim or claim that local execution is free. API charges, subscription allowances, local operating costs and human time are different measures.

## Direction, not current implementation

General-purpose task orchestration, broader recursive workflows, shared CoGen execution/context/evidence contracts and distributed resource coordination are development directions. The implemented Python workflow focuses on source-bound code review and verification. The repository can demonstrate those architectural ideas without claiming that every future task class or platform integration already exists.

## Public claims acceptance rule

Every public factual claim should be traceable to source behavior, a retained execution record, an explicitly attributed observation or a labeled proposal. A change to the source, demonstration, dependency environment or host behavior requires corresponding claim review. Measured comparative benefits belong with the [evaluation protocol](evaluation-methodology.md), not in a headline before the study is run.

## Release status

This is the public source demonstrator, core **0.2.2.dev0**, derived from core **0.2.1**. Cowork **1.2.0-Cowork** is a separate adapter lineage. MIT is adopted in the root [LICENSE](../LICENSE). Copyright (c) 2026 Jacob Davis. The [publication and maintenance guide](PUBLICATION.md) explains the reviewed snapshot origin, fresh public history and hosted static presentation. Source and presentation availability do not establish a final package release, an operating AI review service or a broader support claim.
