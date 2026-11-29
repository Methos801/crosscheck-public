# Design decisions and tradeoffs

CrossCheck is a frontier-led orchestration experiment with a concrete code-review implementation. This record explains the choices a prospective contributor, employer or collaborator should evaluate. The mechanisms are inspectable in the linked source; the proposed benefits still require the appropriate outcome measurements.

## Keep the coordinating agent responsible for system judgment

The head agent owns task intent, interpretation, integration and required T2 review. Local or host workers receive bounded T0/T1 questions. This arrangement permits useful parallel contributions without treating every worker as an equally informed project architect.

The tradeoff is deliberate coordination overhead. The head must collect results, judge their relevance and decide what to do. Adding reviewers can increase false-positive work or reproduce a shared assumption. Useful independence comes from different perspectives, task framing and adjudication, with model diversity as one possible contributor; the tool cannot guarantee it merely by running multiple agents.

**Inspect:** [`engine.py`](../src/crosscheck/engine.py), `t2_brief`; the canonical review instructions and [architecture](architecture.md).

## Make resource eligibility a visible deterministic decision

Reachability, endpoint scope, model roles, loaded state, context caps and configured limits determine eligible routes. The selected route and exclusions are inspectable. Loaded eligible models are preferred; local model loading is a separate opt-in decision subject to conservative checks.

This supports predictable resource use and diagnosis. It also leaves room for imperfect profiles, stale server information and incomplete remote telemetry. Automatic GPU telemetry currently comes from `nvidia-smi`; unknown capacity remains unknown rather than being inferred as free. A role profile is a policy hypothesis about model suitability, not proof of competence. Calibration can improve the choice, but its examples must be separated from a later evaluation corpus.

**Inspect:** [`discovery.py`](../src/crosscheck/discovery.py), `routes`; [`profiles.py`](../src/crosscheck/profiles.py); [`calibrate.py`](../src/crosscheck/calibrate.py).

## Delegate overflow early and preserve whole-file ownership

In split mode, local lanes keep bounded rounds of smaller review targets while overflow is returned immediately for host subagents. Every chunk belonging to one file stays on the same side of the local/host division. This creates understandable coverage and allows the two pools to work concurrently.

The partition is a size-and-packet heuristic. It is not a learned estimate of difficulty or completion time. Its first retained whole-file group can exceed the nominal packet budget, and a long file may deserve a host reviewer even when its local windows fit. Host delegation remains a host responsibility; suggested agent names are not proof that the account offers a particular model or tool.

**Inspect:** [`engine.py`](../src/crosscheck/engine.py), `split_packets`, `_whole_targets`, `_delegation` and the local-review job path.

## Coordinate request capacity across participating sessions

The core obtains an endpoint lease and a machine lease before a local request. Endpoint-first acquisition avoids occupying a global slot merely while waiting for one busy service. Operating-system locks release when their holder exits, reducing stale-lock management.

These caps apply to participating CrossCheck processes on the same machine. They do not coordinate every client on a LAN or enforce a remote server's true GPU utilization. Different endpoint URLs can identify the same service, and a timed-out client can release its lease before server generation stops. Broader distributed accounting would add complexity and requires separate design and evidence.

**Inspect:** [`slots.py`](../src/crosscheck/slots.py), `try_acquire`, `acquire`, `Lease`; [`engine.py`](../src/crosscheck/engine.py), `concurrency_report` and busy-route delegation.

## Bind review to the source that the reviewer received

Tickets and fingerprints connect a submitted review to specific source bytes and a selected session. Results that arrive after a relevant source change must not silently clear the new version. Session baselines also account for new scope relative to the pre-existing dirty snapshot.

This makes freshness an executable rule. It does not prove a reviewer read the material, authenticate the truth of the submitted review, or create an immutable audit log. The local environment and ledger remain trusted. Dependency completeness and context selection remain review questions.

**Inspect:** [`engine.py`](../src/crosscheck/engine.py), `_issue_ticket`, `packet_prompt`, `record_review`; [`planner.py`](../src/crosscheck/planner.py), `fingerprint`, `changed_files`; [`ledger.py`](../src/crosscheck/ledger.py).

## Separate source correspondence, semantic judgment and execution

CrossCheck checks review-envelope structure and limited correspondence between cited evidence and source. The head adjudicates the meaning and relevance of the finding. Verification records then capture commands, scenarios, results and unexercised behavior.

These are complementary obligations. A matching quotation can support a misleading interpretation. A passing check covers only what was exercised. The general verification API records supplied outcomes; it does not execute or authenticate arbitrary commands. The public fixture executes its own checks before submitting those records so readers can observe the distinction.

**Inspect:** [`findings.py`](../src/crosscheck/findings.py), `envelope_problems`, `locate`, `normalize`; [`engine.py`](../src/crosscheck/engine.py), `record_verification`; [worked example](engineering-case-study.md).

## Start with an advisory public pilot and explicit enforcement rehearsals

The prepared public candidate defaults to WARN and disables automatic model loading. Its conservative user configuration additionally disables endpoint discovery until the user chooses routes. Explicit enforce mode remains available for qualification. Project settings cannot loosen trusted user configuration in ordinary loading.

Advisory mode makes missing evidence visible while integration behavior is being qualified. Native stop enforcement depends on host invocation and the host's response. The implementation can fail open on hook errors and releases after the configured consecutive-block guard. Those exceptions belong in the compatibility record, so an advisory result is not sold as a universal stop mechanism.

**Inspect:** [`config.py`](../src/crosscheck/config.py), [`hooks.py`](../src/crosscheck/hooks.py), [host protocol](host-verification.md) and [compatibility](compatibility.md).

## Keep the core usable independently of a larger platform

The CLI, stdio MCP server, canonical instructions and host adapters expose the workflow through more than one surface. The separate Cowork procedure extends related review ideas to code and documents; it does not inherit the Python core's local routing or stop hooks.

This supports a future CoGen architecture built from replaceable components and shared evidence contracts. It also creates adapter maintenance and qualification work. A common name or interface is insufficient to claim behavior parity across hosts. The current source-bound code-review implementation must remain accurately described while more general orchestration develops.

**Inspect:** [`server.py`](../src/crosscheck/server.py), [`cli.py`](../src/crosscheck/cli.py), the [`adapters`](../adapters/cowork/README.md), and the [capability map](capabilities.json).

## Measure whether the additional structure earns its cost

The author's early development observations—fewer initial code errors, reduced premium-agent allowance consumption and broadly similar elapsed throughput—motivate evaluation. They do not establish a controlled effect or a general savings rate.

The proposed paired study separates the benefit of structured review from the incremental benefit of heterogeneous local/host capacity. It counts missed defects, false alarms, human adjudication, failed runs, latency and provider usage alongside successes. It treats existing multipurpose hardware separately from new dedicated investment. The design should be retained, simplified or changed in response to those measurements.

**Inspect:** [Evaluation methodology](evaluation-methodology.md) and [evidence and claims](evidence-and-claims.md).
