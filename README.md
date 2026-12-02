# CrossCheck

## Frontier-led hybrid orchestration for coding agents

**[Open the live CrossCheck presentation](https://methos801.github.io/crosscheck-public/)** — watch the narrated walkthrough, explore resource decisions and follow a finding from defective source to current verification. No installation, model account or API key is needed to view it.

CrossCheck gives a capable coding agent a practical way to use a mixed team of local models and host-provided specialists. It discovers eligible resources, divides source review into bounded tasks, delegates work across available lanes, and keeps the resulting evidence tied to the source supplied for review. The frontier agent remains responsible for interpretation, integration and system judgment.

Its concrete implementation is source-bound code review and verification. That implementation demonstrates a broader architectural idea: use economical, available inference for well-defined work while keeping difficult reasoning, adjudication and final acceptance with the appropriate lead. Local inference supplements the frontier workflow; host subagents provide another execution path under the host's own model and account configuration.

**Public source demonstrator:** core **0.3.0**, with the 0.3.0 review runtime. The separate Cowork adapter is **1.2.0-Cowork**. This advisory portfolio edition is available at [Methos801/crosscheck-public](https://github.com/Methos801/crosscheck-public). Reviews operate on a local working tree before it is pushed.

Created by **Jacob Davis through AI-assisted development**. The portfolio focus is architecture, bounded delegation, review judgment, failure handling and evidence design. The implementation, source examples and reproducible checks make those contributions open to technical inspection.

## What is new in public 0.3.0

Reviews belong to a session and turn. Cancelling one owner preserves its peers. An early correction can change which files and callers need review. A resumed session recovers pending packets and repair intent. Once verification passes, cleanup reads back its receipt before removing eligible temporary packets. The public defaults are advisory, local-first, and limited to models already loaded.

## Understand the project

- **Start with the reviewer route:** the [portfolio guide](docs/portfolio-guide.md) gives a three-to-five-minute introduction and a deeper source-reading path.
- **See the experience:** the [live interactive presentation](https://methos801.github.io/crosscheck-public/) presents the problem, worked example, resource decisions, architecture, evidence and repository. Its [page source](docs/index.html) is included here.
- **Watch the walkthrough:** the [architecture video](docs/assets/CrossCheck_Architecture_Walkthrough.mp4) follows resource selection, delegation and current evidence. Its [on-screen chapter guide](docs/walkthrough-transcript.md) is available separately.
- **Inspect the engineering:** the [case study](docs/engineering-case-study.md), [design decisions](docs/design-decisions.md) and [capability-to-source map](docs/capabilities.json) connect claims to code.
- **Run the mechanisms:** the [resource fixture](demos/run_resource_demo.py) and [evidence fixture](demos/run_demo.py) exercise actual core behavior with explicit synthetic inputs.

The hosted presentation uses recorded fixture results and an embedded source reader. It explains the mechanisms without running inference or inspecting your machine. Use the presentation URL when sharing the project with a hiring reviewer; this repository URL opens the source and documentation on GitHub.

### Optional: open the presentation locally

For a first checkout, with Git and Python installed:

```bash
git clone https://github.com/Methos801/crosscheck-public.git
cd crosscheck-public
python -m http.server 8765 --bind 127.0.0.1 --directory docs
```

If you already have the checkout, run the server command from its root:

```bash
python -m http.server 8765 --bind 127.0.0.1 --directory docs
```

Open **http://127.0.0.1:8765/** in a browser. This serves your checkout's copy of the presentation, including its media and selected complete source files. It needs no model account or API key.

The server keeps the terminal occupied while the page is available. In PowerShell or another terminal, press **Ctrl+C** to stop it and regain the prompt. To keep the preview running while using other commands, leave that window open and use a second terminal. Stopping this local server does not affect the live GitHub Pages presentation.

With Python 3.11 or newer and Git available, the two mechanism demonstrations can also run directly from the repository root:

```bash
python demos/run_resource_demo.py
python demos/run_demo.py
```

The first produces seven resource scenarios with actual core decisions and synthetic resource observations. The second executes checkout checks and supplies scripted reviews to show the evidence lifecycle. Neither contacts a model service.

## The problem CrossCheck tackles

A development environment may already contain a frontier coding agent, a local inference server, several loaded models and economical host reviewers. They differ in context capacity, request limits and ability. Coordinating them well requires more than choosing one default model: the work needs a bounded scope, an eligible route, an owner and a way to judge the returned result.

Review creates its own coordination burden. Two sessions can compete for one local server. A larger file can occupy several local windows. A finding can arrive after the source changed. A model can quote authentic text yet draw the wrong conclusion. CrossCheck makes those resource and evidence relationships visible so the lead agent can use parallel assistance without treating every returned answer as an accepted result.

The useful outcome is a completed task with appropriate review, current verification and a clear account of what remains untested. The project is designed to make that outcome inspectable and measurable.

## How a change moves through the system

| Stage | CrossCheck's role | What remains with the lead or host |
|---|---|---|
| Establish scope | Track eligible Git changes relative to a named session baseline, including relevant deleted content | Confirm that the recognized scope matches the actual assignment |
| Discover resources | Inspect configured/discoverable endpoints and rank eligible model routes by policy, role, loaded state and context | Choose approved services and realistic model profiles |
| Partition work | Create file/window and related-file packets; retain bounded local work and return host overflow early | Start the available host reviewers and grant their tools |
| Coordinate execution | Apply endpoint and machine request slots; retry eligible routes or delegate when capacity is unavailable | Handle the host's own provider limits and resources beyond this machine |
| Cross-check findings | Validate response structure and limited source correspondence; preserve findings and reviewer identities | Decide whether each finding is correct, relevant and proportionate |
| Review the system | Produce the required T2 brief and retain evidence for the current change | Perform system judgment, resolve issues and integrate corrections |
| Verify completion | Evaluate current coverage, open findings and recorded verification | Execute meaningful checks, disclose gaps and make the acceptance decision |

### Resource-aware work allocation

Loaded eligible models receive preference. Unapproved cloud endpoints and unsuitable model roles are excluded. Automatic loading is a separate policy, and the prepared public candidate leaves it disabled. Optional loading checks use known model size, free VRAM, reserved headroom and configured contention; they do not imply perfect remote telemetry.

By default reviews stay local. With explicit approval, the optional hybrid split is proactive. Smaller whole-file groups stay within local review lanes, while overflow is returned immediately for host subagents. Local inference and host review can therefore progress together. A file's chunks remain on the same side of the division, making its review ownership understandable. The split is a documented heuristic rather than an assertion that source size perfectly predicts reasoning difficulty.

OS-backed leases coordinate participating CrossCheck requests across sessions on one machine. A busy or unusable local path can become a specific host delegation rather than an invisible unfinished review. See [resource fixture results](docs/evidence/resource-demo.json) and [design tradeoffs](docs/design-decisions.md).

### A hierarchy of review questions

**T0** examines a file or bounded window. **T1** examines related files and their seams. **T2** asks the head agent to assess the integrated change and operational hazards when required. The tiers describe different questions and responsibilities; they do not make every review equally difficult or every model interchangeable.

A worker's finding includes a concrete source location, evidence, explanation and proposed fix. The head adjudicates it against the task's actual behavior. Independent model perspectives can help expose mistakes, but additional reviewers can also share a misconception. CrossCheck supplies the structure and records; it does not certify independence merely from the number of agents.

### Evidence belongs to a version of the work

Review tickets and fingerprints identify the source supplied to the reviewer. A later edit can invalidate the credit for that review. Current reviews without verification remain incomplete. A later failed verification cannot be silently replaced by an earlier pass.

The checkout fixture makes this tangible. A totals function ignores quantities; executed checks expose the wrong receipt total. The code is corrected, an old review ticket is rejected, and new evidence is required. A later negative-input check then fails despite an earlier pass, demonstrating why test coverage and evidence freshness are separate responsibilities. Read the [complete worked example](docs/engineering-case-study.md).

## Why these design choices matter

The engineering contribution is the combination of a frontier-led workflow, deterministic resource decisions and version-bound review evidence. It gives the lead a way to use available inference capacity while retaining an explicit account of who reviewed what, why work was delegated, which findings were adjudicated and which behavior was actually checked.

For a technical evaluator, the interesting questions are inspectable: Does the planner preserve the right scope? Does the partition avoid losing a file between reviewers? Do slot limits coordinate independent sessions? Does a stale response receive credit? Does the host receive actionable overflow? The repository provides source, regression cases and runnable fixtures with which to examine those questions.

CrossCheck also contributes to the broader CoGen direction: interchangeable providers and reusable execution, context and evidence contracts. It remains independently usable. General task scheduling, distributed resource control and additional workflow classes are future work, not capabilities inferred from that architectural direction.

### Relevance to professional AI work

Professional workflows often combine incomplete inputs, evolving source material, different reviewer roles and a final decision that requires human judgment. CrossCheck's engineering addresses that pattern through bounded assignments, explicit unfinished work, source-version awareness and adjudication of returned findings. Those concerns are relevant to legal and other evidence-sensitive work, even though the implemented Python fixture here is code review. The separate Cowork skills explore code and document review; their scope and integration limits are documented. All bundled worked examples are synthetic.

## Architecture at a glance

```mermaid
flowchart TD
    A["Frontier lead: intent and system judgment"] --> B["Git scope and bounded packets"]
    C["Resource discovery and policy"] --> D["Local and host partition"]
    B --> D
    D --> E["Local reviewers with request leases"]
    D --> F["Host specialist reviewers"]
    E --> G["Source-bound findings and tickets"]
    F --> G
    G --> H["Lead adjudication and current verification"]
    H --> I["Advisory evidence result and acceptance"]
```

The [architecture document](docs/architecture.md) and [design decision record](docs/design-decisions.md) explain trust boundaries, proportionality, failure handling and host responsibilities.

## Evidence you can examine now

Two demonstrations answer different questions. The resource fixture calls actual routing, partition and delegation functions with synthetic resource snapshots and real local slot leases. The checkout fixture executes behavioral checks and uses scripted reviews to exercise the actual evidence engine. The video explains both; it is not a live model or native-host recording.

The prepublication MIT candidate recorded **105 passing local tests** and an installed-wheel smoke on Linux, Python 3.12.14 and MCP 1.29.0. That dated baseline includes the twelve public-export boundary cases added after the earlier 93-test preparation. Its wheel and source hashes identify the prepublication files. Public-edition documentation changes do not retroactively change that evidence. See [preparation validation](docs/preparation-validation.md), follow the [local verification instructions](docs/local-verification.md).

The author reported fewer initial coding errors, lower premium-agent allowance consumption and broadly comparable elapsed throughput during early development use. Those observations motivate a [paired evaluation](docs/evaluation-methodology.md); they do not establish a measured savings rate or general quality advantage. See [evidence and claims](docs/evidence-and-claims.md) for the complete distinction between implementation, execution records, observations and plans.

## Host surfaces and current scope

| Surface | Role | Current boundary |
|---|---|---|
| CLI and stdio MCP | Programmatic planning, review, records and gate decisions | Source and local candidate evidence are available |
| Claude Code, Codex and Copilot adapters | Instructions, reviewers and host-specific hook configuration | Full native-host lifecycle qualification remains separate and pending |
| Cowork | Three skills for GitHub code, uploaded code and document review | Experimental procedure; no inherited local routing or native stop enforcement |
| Broader CoGen integration | Shared execution/context/evidence direction | Proposed interfaces and additional task classes require their own implementation |

The [compatibility matrix](docs/compatibility.md) separates implemented code, author-reported observations and verified host behavior. An exploratory pilot may precede qualification; verified support or enforcement claims require the corresponding [host protocol](docs/host-verification.md).

## Install the candidate locally

The public source is [Methos801/crosscheck-public](https://github.com/Methos801/crosscheck-public). Use the clone commands above, then continue from the repository root. This source installation does not assume that a CrossCheck package has been published to PyPI.

The Python core requires Python 3.11 or newer and Git. From the source checkout, create an isolated environment and install the package:

```bash
python -m venv .venv
```

On Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
python -m pip install -e '.[test]'
crosscheck --version
```

On macOS or Linux:

```bash
source .venv/bin/activate
python -m pip install -e '.[test]'
crosscheck --version
```

Creating a virtual environment and installing dependencies are separate from enabling endpoints or host hooks. Inspect and choose the user configuration before running discovery or review against any source repository.

### Advisory configuration

The public candidate defaults are advisory mode and no automatic model loading. The complete [configuration example](config.example.toml) also keeps discovery opt-in. Put these preferences in the **user** file at `~/.crosscheck/config.toml`, or in `config.toml` within a deliberately selected `CROSSCHECK_HOME` directory.

```toml
endpoints = []

[gate]
mode = "warn"
block_on = "claims"
require_verification = true
max_consecutive_blocks = 3

[routing]
allow_cloud_endpoints = false
env_credentials = false
scan_env = false
scan_ports = false
auto_load = "never"
hybrid = "local-first"
max_local_concurrent = 4
max_parallel_per_endpoint = 2
```

An empty endpoint list with discovery disabled deliberately provides no automatic local route. A host can still receive delegated packets. Add an endpoint only after deciding which service may receive the review content. Host subagents are governed by the host's own provider and account configuration; disabling CrossCheck's automatic cloud endpoints does not disable the host's cloud models.

A project configuration can tighten the gate and add contention rules. It cannot loosen user restrictions or add endpoints and credentials. Copying an advisory setting only into a project's `.crosscheck/config.toml` does not soften an existing user setting. `CROSSCHECK_GATE=warn` is an explicit session override.

### Optional explicit local endpoint

For an already running LM Studio service on loopback, the following user configuration entry is a concrete example. Remove the top-level `endpoints = []` line from the complete configuration before appending this table; TOML cannot define the same key as both an array value and an array of tables.

```toml
[[endpoints]]
name = "local-lmstudio"
base_url = "http://127.0.0.1:1234/v1"
kind = "lmstudio"
max_parallel = 2
```

`auto_load = "never"` avoids requesting a model load. It does not make HTTP discovery offline and does not unload a model. Review the service's own configuration and model residency before use.

### Host adapters

For setup by host, see the [desktop setup and recovery guide](docs/local-verification.md#desktop-setup). Keep the public wheel in its own environment if another edition is installed. The intended integrations are a stdio MCP server started with `crosscheck serve`, a skill, and, where the host supports them, session and stop hooks. Model names in supplied agent profiles are examples from the development environment; select models actually offered by the target account and host.

An exploratory installation in an isolated pilot environment is necessary to run the candidate's [host-verification protocol](docs/host-verification.md). Verified support or enforcement claims require that protocol to pass for the named surface. The public release must include both PowerShell and POSIX paths without overwriting existing user hooks or agent instructions.

The Cowork edition uses three skills: `crosscheck-cowork`, `crosscheck-documents`, and `crosscheck-verify`. It does not acquire the core's local routing or stop-hook enforcement merely by sharing the CrossCheck name. See [Cowork adapter](adapters/cowork/README.md).

## Interpreting a result

`PASS` means that the configured evidence conditions were satisfied for the scope the tool recognized. It does not prove that the code is correct or that no defects were missed.

In advisory mode, an unmet gate is reported as `WARN`. For explicit enforcement rehearsals, use `enforce` and inspect the structured decision and exit code. A hook that is disabled, unsupported, failing open, or released by its consecutive-block guard is not a continuous enforcement mechanism.

Quote checks establish limited correspondence to supplied text, not semantic support. The core normalizes whitespace and can accept multiline evidence when one part matches; the Cowork helper also normalizes some punctuation and emphasis. Inspect the complete quotation and its context rather than treating a confirmed finding as proof of exact whole-quote identity. Fingerprints and tickets help identify stale reviews. They are not a tamper-proof audit log, nor proof that a model actually performed an adequate review. The tool's records depend on the integrity of the working environment and the evidence submitted.

## Evaluation and contribution

The [evaluation protocol](docs/evaluation-methodology.md) defines paired baselines, real changes, clean controls, repeated runs, blinded adjudication where practical, and separate measurements for API cost and subscription usage. Initial results will be published only with their exact corpus, settings, and limitations.

Useful contributions include host qualification, public-safe regression cases, better extraction tests, resource coordination, provider adapters, and language-specific review checks. See [Contributing](CONTRIBUTING.md), [Support](SUPPORT.md), and [Security](SECURITY.md).

## License and public source

CrossCheck is licensed under the [MIT License](LICENSE). Copyright (c) 2026 Jacob Davis. The complete license is included in this candidate and its reviewed export.

This public edition starts from a reviewed snapshot with fresh history. The [publication and maintenance guide](docs/PUBLICATION.md) explains its origin, hosted presentation, local use and controlled updates. Future imports from private development must preserve that history boundary and the reviewed file selection. The [live presentation](https://methos801.github.io/crosscheck-public/) is hosted on GitHub Pages from the included source. Package publication remains a separate release decision. Experimental host adapters remain clearly labeled, and broader support or measured performance claims require their corresponding evidence.
