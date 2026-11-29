# CrossCheck: a technical review route

CrossCheck is a portfolio demonstrator of professional AI workflow engineering by Jacob Davis, developed with AI coding assistance. Its concrete workload is code review. The broader engineering problem is how a capable lead can use a mixed group of available models and host specialists while retaining responsibility for scope, integration and acceptance.

The [live presentation](https://methos801.github.io/crosscheck-public/) is the starting point for the walkthrough and interactive examples. No installation or model account is needed. The repository provides source, complete worked examples and reproducible mechanism checks. All worked examples are synthetic. The public-facing narrative distinguishes implemented behavior, observed test results, early author observations and future work.

## Three to five minutes

### Watch the architecture

Open the [live presentation](https://methos801.github.io/crosscheck-public/) and watch its two-minute-twenty-second architecture walkthrough. It follows resource selection, proactive delegation, shared request capacity, the review hierarchy and current evidence. The [video file](assets/CrossCheck_Architecture_Walkthrough.mp4) and [on-screen chapter guide](walkthrough-transcript.md) are also available separately.

To view the same presentation from a local checkout instead, run this command from the repository root and open http://127.0.0.1:8765/:

```bash
python -m http.server 8765 --bind 127.0.0.1 --directory docs
```

Press **Ctrl+C** to stop the local server and regain the terminal prompt. The hosted presentation remains available independently.

### Inspect one allocation decision

In **Explore the work**, select **Split before local failure**. Six changed files become thirteen review windows. Two small file targets stay local; four other file targets are returned as host assignments. The eight windows from the large exporter remain together.

Then select **A shared slot is busy**. An actual occupied local lease causes explicit host handoffs and zero recorded reviews. The important design question is how the coordinator accounts for unfinished work when an otherwise suitable resource cannot accept it.

### Inspect one evidence decision

Follow the separate checkout example from a concrete quantity defect to a correction, a rejected stale ticket and fresh verification. A later negative-input test fails after an earlier pass. This exposes two separate questions: whether evidence still belongs to the current source, and whether the exercised checks cover the relevant behavior.

The supplied reviewer finding is scripted. The fixture's behavioral checks and engine outcomes are executed. That distinction is visible in the page and retained JSON.

## What this work demonstrates

| Engineering concern | Concrete design choice | Useful place to inspect |
|---|---|---|
| Different resources have different capabilities and availability | Filter routes by policy, role, loaded state and usable context before dispatch | [Resource discovery](../src/crosscheck/discovery.py) and [design decisions](design-decisions.md) |
| A lead should retain difficult integration judgment | Separate file/window, seam and system review questions; generate bounded worker assignments | [Planner](../src/crosscheck/planner.py), [prompts](../src/crosscheck/prompts.py) and [architecture](architecture.md) |
| Capacity limits should not hide unfinished work | Use shared leases and return explicit host delegation when local capacity is unavailable | [Request slots](../src/crosscheck/slots.py) and [resource fixture](../demos/run_resource_demo.py) |
| A returned answer requires adjudication | Retain concrete findings and limited source correspondence while leaving semantic judgment with the lead | [Findings](../src/crosscheck/findings.py) and [worked case study](engineering-case-study.md) |
| Work changes after review | Bind credit to source tickets and fingerprints; invalidate stale evidence | [Engine](../src/crosscheck/engine.py), [ledger](../src/crosscheck/ledger.py) and [evidence fixture](../demos/run_demo.py) |
| A demonstrator should expose its limits | Separate actual implementation and execution records from reported benefits and future direction | [Evidence and claims](evidence-and-claims.md) and [validation record](preparation-validation.md) |

These choices are relevant to professional AI systems because real assignments change, reviewers need bounded responsibilities, and source identity alone does not establish the correctness of an interpretation. The separate Cowork procedures extend the project into code and document review. The current code-review demonstration does not claim to qualify a legal workflow or every native host.

## Reproduce the mechanisms

With Python 3.11 or newer and Git available, run from the repository root:

```bash
python demos/run_resource_demo.py
python demos/run_demo.py
```

The demonstrations use temporary synthetic source and do not require a provider key or model service. The resource fixture records seven scenarios and twenty-eight assertions. The evidence fixture records nine lifecycle outcomes. For runtime regressions, install the test dependency and run the repository suite as described in [Contributing](../CONTRIBUTING.md).

## Questions worth discussing

- How should a task's actual reasoning difficulty influence allocation beyond file size and configured roles?
- How should independent reviewers disagree, and what evidence should the lead require before accepting a finding?
- Which guarantees belong in deterministic code, and which decisions remain contextual judgments?
- How can provider and host interfaces remain replaceable as the broader CoGen architecture develops?
- What paired study would establish a quality or cost benefit for the intended workload?

The project is independently usable as a review harness. Broader task orchestration and CoGen integration remain development directions with their own implementation and evaluation work.
