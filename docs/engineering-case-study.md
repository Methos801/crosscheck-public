# Engineering case study: a mixed model team with one accountable lead

CrossCheck explores a practical architecture question: how can a capable coding agent use the inference resources already available around it without surrendering responsibility for the result? Its concrete implementation organizes source-bound code review across local models and host subagents, then returns their work to a coordinating agent for adjudication and verification.

The frontier agent remains primary. It handles intent, ambiguous requirements, integration decisions and system judgment. CrossCheck supplies a repeatable way to discover eligible review capacity, bound the work given to each reviewer, coordinate concurrent requests, and determine whether the resulting evidence still describes the current code. Smaller or less expensive workers can contribute useful, narrow work inside that structure. Their adequacy is a question to measure, not something established by their price or parameter count.

This case study joins two complementary public fixtures. The resource fixture exercises actual routing, partition and slot functions with synthetic resource snapshots. The checkout fixture executes small behavioral checks and asks the actual engine to evaluate scripted review records. Together they expose mechanisms that a reviewer can inspect and rerun; they do not constitute one live, autonomous model-to-model session.

## The problem the architecture addresses

A coding session can have a strong head agent, local inference servers, several loaded models and host-provided reviewer agents available at once. These resources have different context limits, request capacities and capabilities. Giving every task to the head consumes its attention and provider allowance. Giving every task to an arbitrary local model can move difficult reasoning into an unsuitable context. Starting many reviewers without coordination can overwhelm the same endpoint or create a backlog that eliminates the expected benefit of parallel work.

Review itself introduces another problem. A correct observation about yesterday's bytes does not review today's edit. A plausible finding can quote real text and still misinterpret its meaning. A passing test can be superseded by a later failed case. CrossCheck makes these relationships explicit rather than leaving them entirely in conversational memory.

The proposed unit of value is therefore a completed, verified workflow outcome: useful review coverage, appropriate use of available capacity, clear escalation and inspectable evidence. Raw tokens per second or the count of agents is only part of that question. The [evaluation methodology](evaluation-methodology.md) describes how to measure the outcome.

## Walkthrough A: choose work the available resources can carry

The [resource demonstration](../demos/run_resource_demo.py) constructs a synthetic checkout/export change and a synthetic pool of model endpoints. It calls CrossCheck's real planning functions and uses real operating-system slot leases. No provider is contacted and no model response is generated.

### Discover and rank eligible routes

An endpoint listing is an input to a decision, not an instruction to send it source. `discovery.routes` checks reachability, allowed endpoint scope, model-role profiles, loaded state, context limits and loading policy. A loaded eligible model gets a ranking advantage. An endpoint that cannot serve the requested role is excluded with a reason.

Automatic loading is deliberate. With the public candidate's `auto_load = "never"`, an unloaded model is not made loadable just because its name appears in a server list. The optional `if-free` policy is narrower: for eligible loopback services it considers estimated model size, free VRAM, reserved headroom and configured contention rules, and avoids selecting several models to load on one endpoint. These are conservative heuristics, not complete knowledge of a remote machine's state. See [`discovery.py`](../src/crosscheck/discovery.py), particularly `routes`.

### Allocate bounded work before the local queue grows

The engine creates review packets from the changed source and computes the local request lanes. In split mode, `split_packets` keeps a limited amount of smaller work local and immediately returns overflow for host delegation. The host can begin those tasks while local requests run; it need not wait for a local model to fail first.

A file's chunks stay together. This makes the ownership and completion of a file review understandable: one local collection or one host target owns its coverage. The rule is heuristic, based on packet count and source size. It does not predict execution time, prove model suitability or guarantee a hard upper bound on the first retained whole-file group. See [`engine.py`](../src/crosscheck/engine.py), `split_packets` and `_delegation`.

The recorded fixture makes that partition concrete. Six changed files become thirteen source windows under the configured estimated source budget. One local lane, configured to retain two packets, retains two small file targets. Four whole-file targets are returned for host delegation:

| File target | Source windows | Actual allocation |
|---|---|---|
| `demo_shop/tax.py` | 1 | Local |
| `demo_shop/totals.py` | 1 | Local |
| `demo_shop/checkout.py` | 1 | Host target |
| `demo_shop/pricing.py` | 1 | Host target |
| `demo_shop/shipping.py` | 1 | Host target |
| `demo_shop/export_fields.py` | 8 overlapping windows | One host target; all windows remain together |

The core's complete delegation object for the large file is:

```json
{
  "tier": "t0",
  "file": "demo_shop/export_fields.py",
  "reason": "overflow: local review is at capacity; give this to a host subagent now",
  "suggested_agent": "crosscheck_unit"
}
```

These are actual outputs of the resource fixture, whose endpoint state is synthetic. They show a reason-bearing handoff and preserved file ownership, not a completed host review.

The returned delegation includes a specific target, tier, reason and suggested host agent. The host still has to select an available model, grant appropriate tools, run the reviewer and return its result. CrossCheck does not purchase a provider entitlement or spawn a remote service merely by naming a suggested agent.

### Coordinate contention and recover without losing work

Each local request acquires both an endpoint slot and a machine slot. The endpoint is acquired first, so a request waiting on one saturated service does not reserve capacity that another service could use. The leases use operating-system locks shared by CrossCheck processes on the same machine; a terminated holder releases its lock through the operating system.

If the request cannot obtain a slot within its wait, the engine tries another eligible route or produces an explicit host delegation. No local route similarly produces host work. This is graceful capacity handling: unavailable local capacity is recorded as a routing condition, while the review obligation remains visible. See [`slots.py`](../src/crosscheck/slots.py) and the worker path in [`engine.py`](../src/crosscheck/engine.py).

The limits have scope. They are shared among participating processes on one machine, not a distributed lock across every client of an inference server. Different URLs can still name the same physical service. A client timeout can release a slot while generation continues on the server. These details are reasons to inspect the design, not evidence of a global scheduler.

## Walkthrough B: a finding must survive source, context and execution

The [evidence fixture](../demos/run_demo.py) adds three related files: `demo_shop/totals.py`, `demo_shop/pricing.py` and `demo_shop/checkout.py`. Totals feed pricing; pricing feeds the receipt. The structure creates file-level, seam-level and system-level questions.

The initial totals function is complete but wrong:

```python
def total_cents(lines):
    return sum(price for price, quantity in lines)
```

The quantity-and-delivery fixture expects 3,500 cents and actually obtains 1,750. The zero-quantity case also fails. Those are executed results from the fixture, not a model's assertion about a hypothetical run.

### Give each review tier a useful question

| Tier | Question in this example | Responsibility |
|---|---|---|
| T0: file or window | Does `total_cents` apply each quantity? What boundaries are visible in the function? | A bounded worker can inspect the local logic and report a source-supported finding. |
| T1: related files | Does `quote` preserve the intended cents contract, and does the receipt expose the value expected by callers? | A reviewer sees relationships that a file-only packet can miss. |
| T2: system change | Which behavior should the checkout guarantee? What scenarios are still untested? Could a fix introduce an integration or operational problem? | The head/frontier agent retains system judgment and integration responsibility. |

The source planner derives candidate relationships from imports, declarations and references. It does not understand every runtime dependency. A head agent can expand the review when the task's actual behavior requires it. The automated thresholds are proportional defaults, not a substitute for recognizing a high-risk boundary in a small edit.

### Inspect the finding before acting on it

The fixture supplies this complete, deliberately scripted finding record:

```json
{
  "verdict": "issues",
  "findings": [
    {
      "severity": "major",
      "hazard": "contracts",
      "file": "demo_shop/totals.py",
      "line": 2,
      "evidence": "return sum(price for price, quantity in lines)",
      "problem": "The quantity is ignored: the fixture undercharges a multi-item basket.",
      "fix": "Multiply each unit price by its quantity before summing."
    }
  ],
  "not_checked": [
    "Scripted finding; not discovered by a model."
  ]
}
```

CrossCheck validates the record's structure and checks its source correspondence. The head then needs to determine whether the finding describes a real requirement violation and whether the proposed fix is appropriate. A quoted line is evidence to inspect. It is not semantic proof: matching can normalize content or accept partial correspondence, and two models can share the same mistaken assumption.

The quantity correction is:

```python
def total_cents(lines):
    return sum(price * quantity for price, quantity in lines)
```

An old review ticket issued before that edit is rejected as stale. New review records still do not substitute for verification. The fixture reruns its checks, records what happened and only then obtains a PASS for the current evidence.

### Expand the test question, then respond to the new evidence

The demonstration deliberately adds a negative-quantity check after a prior pass. That check fails on the corrected multiplication function. The later failure supersedes the earlier passing verification. This is the distinction between evidence freshness and test completeness: an accurate ledger cannot discover a scenario nobody exercised.

The final function rejects negative values and passes the expanded fixture:

```python
def total_cents(lines):
    if any(price < 0 or quantity < 0 for price, quantity in lines):
        raise ValueError('price and quantity must be nonnegative')
    return sum(price * quantity for price, quantity in lines)
```

A later byte change separately invalidates prior review coverage. The fixture therefore demonstrates stale-ticket rejection, missing verification, changed-source invalidation and a later failed result. It measures these mechanisms. Scripted findings do not establish AI defect-detection quality.

## What a technical evaluator can inspect

CrossCheck's contribution is the combination of resource decisions and evidence decisions in a usable host-facing workflow. A reviewer can trace an eligibility decision to `discovery.routes`, a local/host division to `split_packets`, request contention to slot leases, a bounded prompt to packet construction, and acceptance of review evidence to tickets, source fingerprints and verification records.

That makes several engineering judgments visible: where deterministic code should control execution; where model judgment remains necessary; how to preserve task ownership across concurrency; how to fail over without declaring unfinished work complete; and how to present limits without disguising them as success.

The work also illustrates a broader CoGen direction: shared execution, context and evidence contracts around interchangeable model providers. CrossCheck can remain independently useful while those interfaces develop. General-purpose task scheduling, distributed capacity coordination and deeper cross-project orchestration remain future work, each requiring its own implementation and evidence.

## Read and reproduce

- [Design decisions and tradeoffs](design-decisions.md)
- [Evidence and claims](evidence-and-claims.md)
- [Capability-to-source map](capabilities.json)
- [Actual resource fixture output](evidence/resource-demo.json)
- [Architecture and trust boundaries](architecture.md)
- [Evaluation methodology](evaluation-methodology.md)

From the approved source directory, with Python 3.11 or later and Git available:

```bash
python demos/run_resource_demo.py
python demos/run_demo.py
```

Both fixtures are explicit about synthetic inputs and run boundaries. Their exact output belongs to the candidate version that executed them.
