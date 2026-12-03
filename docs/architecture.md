# Architecture and trust boundaries

## Scope

The Python core coordinates review of a Git working tree. It exposes a CLI and stdio MCP server and supplies host-specific skills, reviewer definitions, and hook adapters. It divides review into file, seam, and system tiers and tracks review and verification against source fingerprints.

The Cowork adapter is a separate workflow implementation. Its skills can review pushed GitHub content, uploaded code, and supported documents. Its receipts, helper scripts, and final review record do not inherit the Python core's persistent ledger, local routing, or stop hooks.

## Components

| Component | Responsibility | Boundary |
|---|---|---|
| Planner and session state | Identify eligible changes relative to the selected baseline, including deletions | Scope depends on Git state, configuration, and correct session selection |
| Discovery and profiles | Describe configured or discoverable endpoints, model context, and capacity | Discovery may make network requests; address locality is not a security guarantee |
| Dispatcher and slots | Split work, route bounded packets, apply machine and endpoint concurrency limits | Limits are not distributed across unrelated machines; URL aliases may represent one server |
| Review envelope and evidence validation | Reject malformed records and check source-text correspondence | Normalization and partial matches do not guarantee exact whole-quote identity or semantic correctness |
| Tickets and fingerprints | Bind recorded review to the source that was supplied | They detect stale content under a trusted environment; they do not attest model behavior |
| Ledger | Store review, resolution, and verification records | Local writable evidence, not a tamper-proof external audit service |
| Gate | Evaluate required coverage, unresolved findings, freshness, and verification | A policy result, distinct from host enforcement and release approval |
| Hooks | Translate host events into session or stop behavior | Host support and permission are required; fail-open and loop-guard behavior remain relevant |

## Review flow

```mermaid
flowchart TD
    A["Session baseline and Git changes"] --> B["T0 file packets"]
    A --> C["T1 seam packets"]
    B --> D["Local routes or host subagents"]
    C --> D
    D --> E["Validate evidence and freshness"]
    E --> F["Head adjudication"]
    F --> G["T2 system review when required"]
    G --> H["Verification on current code"]
    H --> I["Advisory gate and decision record"]
    I --> J["Independent human or CI approval"]
```

T0 is the smallest review unit. T1 checks relationships that can be missed when individual files are read in isolation. T2 examines the whole change through operational hazards and rehearsals. Additional reviewers do not guarantee independence; the same model family, prompt framing, source omissions, or environment assumptions can produce correlated mistakes.

## Proportionality

The reviewed core has a small-change threshold of exactly one eligible code file and at most 40 changed lines. It requires T1 once the file-count threshold of two is reached, and T2 once either three files or 150 changed lines is reached. These are configured heuristics, not risk scores. A small change to a critical boundary can require deeper human review even when the automatic threshold is not reached.

The final acceptance condition includes current required reviews, resolution of blocking findings, and a passing verification record for the current code. A later failed verification for that code must supersede an earlier pass. A T2 exception exists for edits to files carrying findings marked fixed against that T2; the exception must be explained and covered by tests rather than advertised as universal immutable approval.

## Local and host capacity

The optional split strategy reserves local lanes for bounded packets and offers the remaining packets for separate host approval. The default keeps the review queue local. The head remains responsible for assigning and collecting delegated work. CrossCheck does not itself grant tools to a host subagent or establish its provider entitlements.

The reviewed defaults permit four local requests per machine and two per endpoint. OS-held slots release when a holder exits. A client timeout can release its slot while the model server continues generating. A server exposed under two URLs may be counted as two endpoints. A process on another machine does not share this machine's slot state. The public wording must therefore say "per-machine request coordination" rather than promise a global provider-wide cap.

The proposed public user configuration disables automatic model loading and automatic endpoint discovery until the user chooses a route. Local first remains available through deliberate configuration. It is a capacity strategy, not a claim that local inference can replace frontier judgment or enterprise controls.

## Gate versus enforcement

The gate evaluates records. A stop hook may enforce its result only if the host invokes and honors the hook. The current design can fail open on its own errors and releases the stop after a configured number of consecutive blocks. In advisory mode, it warns. In a skill-only Cowork workflow, no external stop hook blocks a premature completion claim.

A release should therefore expose three separate facts: the gate decision, the host action actually observed, and the independent decision to accept or release the work. A successful demonstration of one is not evidence of all three.

## Future direction

Additional task classes, distributed capacity coordination, richer model calibration, and common interfaces with other agent systems can be evaluated independently. Each new capability requires a concrete task, explicit trust boundary, meaningful test corpus, and evidence that its complexity earns its cost. The current public candidate should remain usable without a larger platform.


## Review ownership and recovery in the public runtime

The desktop host opens a run for one session and turn. The worker reserves a stage, checks its owner before dispatch and checks the same authority before recording a reply. Cancellation closes that owner's authority and preserves independent peers. The transport reports the stop evidence it can observe.

A seam can start once its member files have current file reviews. The next worklist reflects edits, affected callers, unresolved findings and repair intent. Resumption compares the recorded source fingerprints to the working tree. Finalization rechecks the scope and verification, reads back a durable receipt and removes only eligible temporary packets for that session. A later call can retry interrupted cleanup. The public default reports missing review as WARN.
