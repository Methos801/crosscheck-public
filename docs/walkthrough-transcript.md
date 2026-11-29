# CrossCheck architecture walkthrough — on-screen chapter guide

The 2 minute 20 second narrated walkthrough uses original graphics to present recorded fixture outputs and conceptual architecture. This guide reproduces and explains the on-screen chapter text; it is not a word-for-word transcript of the added narration. The resource and evidence fixtures are separate runs. Synthetic resource observations and scripted reviewers are labeled throughout; no live model or native host is shown.

## Chapters

### 00:00–00:12 — Keep the strongest agent on the hardest work.

The lead keeps intent, integration and system judgment. CrossCheck supplies resource decisions, bounded review work and evidence that can be inspected.

The architecture treats local inference and host specialists as resources in one frontier-led workflow. The current concrete implementation is source-bound code review. This walkthrough joins two complementary fixtures: resource allocation and the review-evidence lifecycle.

### 00:12–00:26 — Discover an eligible worker.

A loaded model with the right profile is eligible for T0. Its context and request limit are explicit. Availability is evaluated before source is assigned.

The fixture describes an endpoint with a loaded T0 worker, an unloaded larger model and a loaded seam-only model. The core selects demo-local-small with an 8,192-token context and one request lane. These are synthetic inputs and actual routing outputs; no provider was probed.

### 00:26–00:40 — Policy explains the routes not taken.

Unloaded, unsuitable and unapproved routes have different reasons for exclusion. Optional loading also respects known capacity, headroom and contention rules.

With automatic loading disabled, the larger unloaded model is not selected. The seam-only profile is not eligible for T0 under this policy. The unapproved cloud endpoint is excluded. In a separate explicit if-free case, a synthetic competing render job changes a model from loadable to excluded. No load request is sent.

### 00:40–00:54 — Delegate overflow before a backlog forms.

One local lane keeps two small file groups. Four file targets go to host delegation immediately. All eight windows of the large export file stay together.

The actual split keeps tax.py and totals.py local. Checkout, pricing, shipping and export_fields.py become host targets. The large file accounts for eight overlapping source windows; it remains one owned file target. The split is a bounded heuristic, not a measured duration prediction, and the host must still run its reviewers.

### 00:54–01:08 — Busy capacity becomes an explicit handoff.

With the lane occupied, the actual engine returns six host targets and records no completed review. Releasing the lease frees capacity; review work has not disappeared.

Operating-system-backed leases coordinate participating CrossCheck processes on this machine. The busy fixture uses a zero wait to expose the fallback immediately; the candidate's normal configured wait is longer. The same review obligations can be delegated when there is no eligible local route. These are not global GPU locks.

### 01:08–01:22 — Give the reviewer a source-bound question.

T0 examines a file or window; T1 examines seams; T2 preserves system judgment for the lead. A ticket binds a returned review to the source that was supplied.

The displayed totals function is the complete corrected source used by the allocation fixture. Its packet includes an actual ticket and source fingerprint. The planner also identifies a five-file seam cluster and requires T2. The next chapter uses a separate three-file defect fixture, so these are not presented as one continuous live run.

### 01:22–01:36 — Adjudicate the finding against behavior.

The function ignores quantities. A real fixture run returns 1,750 cents where 3,500 are expected. The lead must connect the source, intended contract and failure before accepting a fix.

The complete defective function is shown. A scripted major finding points to the ignored quantity. The fixture's quantity-and-delivery and zero-quantity checks actually fail. Source correspondence helps inspect the report, but it cannot establish the meaning of a requirement or guarantee that a model independently found the problem.

### 01:36–01:52 — Completion depends on current evidence.

An edit rejects an old ticket. Fresh reviews still need verification. Later edits and a newly failing boundary case overturn earlier evidence until the work is corrected and rechecked.

The nine events include missing reviews, a defect with failing checks, stale-ticket rejection, missing verification, a current-evidence pass, a later edit, refreshed evidence, a new negative-input failure and corrected verification. A prior pass describes the evidence and scenarios available then; it is not proof of complete test coverage.

### 01:52–02:08 — Separate mechanism evidence from measured benefit.

These fixtures exercise real mechanisms. Early reports of fewer errors and lower premium usage motivate a paired study. They do not establish a general quality, speed or cost advantage.

The resource fixture passes its assertions and the evidence fixture records nine expected events. The earlier preparation of this runtime reported 93 local passing tests. The current branch validation adds the public-export boundary cases and records 105 passing tests; see the validation record for its exact environment and scope. Native-host qualification and comparative model evaluation are separate. The evaluation plan measures missed defects, false alarms, latency, provider consumption and human effort.

### 02:08–02:20 — Inspect the decisions. Reproduce the evidence.

Discovery, partitioning, leases, packets and evidence each have a concrete implementation. CrossCheck is independently usable while broader CoGen execution and evidence contracts develop.

The public draft includes source, runnable fixtures, recorded outputs, a capability map, design decisions, host protocols and evaluation methodology. General-purpose task orchestration and distributed resource coordination remain development directions. The prepared package is an unpublished advisory candidate, not an approved release.

## Inspect the complete evidence

- [Resource fixture and actual outputs](evidence/resource-demo.json)
- [Resource demonstration source](../demos/run_resource_demo.py)
- [Evidence demonstration source](../demos/run_demo.py)
- [Engineering case study](engineering-case-study.md)
- [Design decisions](design-decisions.md)
- [Evidence and claims](evidence-and-claims.md)

The video makes no comparative quality, latency, cost-saving or adoption claim. Its source hashes and output hashes are retained in the preparation package.
