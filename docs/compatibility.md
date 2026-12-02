# Compatibility and evidence

This matrix describes the source core **0.2.1**, local candidate **0.2.2.dev0**, and Cowork adapter **1.2.0-Cowork**. The first public core release is proposed as **0.2.2**. Component version numbers are independent and must not be silently equated.

## Evidence labels

- **Implemented:** source or adapter definitions exist. This does not establish that a host executes them correctly.
- **Reported observation:** the development record says a specific run was performed. The published record must preserve its settings and limitations.
- **Verified for this release:** a reproducible record covers the exact release candidate and named environment.
- **Pending:** required evidence has not been produced for the public candidate.
- **Unavailable:** the adapter does not provide the capability.

The demonstrator builds on presentation revision **2**. Presentation and compatibility fixes do not equate the core and adapter versions. See [evidence and claims](evidence-and-claims.md) for the source-grounded resource fixture and the distinction between code-review implementation and broader orchestration direction.

## Python core and coding hosts

| Surface | Available implementation | Observed evidence | Public candidate status |
|---|---|---|---|
| Python CLI | Session baseline, planning, routing, review records, verification, gate | Current local validation records 105 tests on Linux/Python 3.12.14/MCP 1.29.0; both synthetic mechanisms have recorded results | Consult the local verification record for the exact commit across Windows/Linux, Python 3.11/3.13 and MCP 1.29.0/2.x. Native-host qualification remains separate. |
| MCP stdio server | Core operations exposed as tools | Protocol tests are present; native-host version response reported in Codex | Protocol and native host checks remain distinct |
| Claude Code | Skill, reviewer agents, session and stop adapters | Adapter documentation and tests | Full start, edit, block, resume, review, verify, pass record pending |
| Codex | Skill, agent profiles, session and stop adapters | Core version 0.2.1 read through a session is reported | Full start, edit, block, resume, review, verify, pass record pending |
| Copilot CLI | Skill, agents, session and stop adapters | Adapter documentation and tests | Full host protocol pending |
| Copilot application / VS Code | Skill, agent and MCP integration definitions | Hook behavior is not established by the source matrix | Experimental; do not claim stop enforcement |
| Generic skill or AGENTS.md host | Written procedure and MCP where offered by host | No universal host qualification | Advisory procedure only |

Host claims must be versioned. A provider changing its protocol, permission model, tools, or model identifiers can invalidate an old observation. The candidate's [host protocol](host-verification.md) supplies the acceptance criteria; raw JSON-RPC alone is insufficient.

## Cowork workflow adapter

| Capability | Source state and recorded observations | Limit |
|---|---|---|
| GitHub code review | Receipt-based fetch, file and seam reviews, final verification; a live code rehearsal is documented | Connector availability and byte fidelity vary by worker and environment |
| Uploaded code review | Upload hash or service receipt and helper-based review; a live CLI-file rehearsal is documented | No Git working tree or continuous scope tracking |
| Documents | DOCX, PDF, text and Markdown extraction paths; a live long-document rehearsal is documented | Extraction can lose formatting or omit unrecognized content; OCR fallback must be disclosed |
| Source-text correspondence | Helper compares quoted evidence with supplied text; false-quote rejection reported | Normalization and partial matching require inspection of the complete quotation; no semantic-support guarantee |
| Worker selection | Parallel workers and explicit model choices are documented in the run record | Tool access and allowed model values are account- and host-specific |
| Stop enforcement | Unavailable | Final verification is a workflow step in the session |
| Local MCP server and local routing | Unavailable in this adapter | It uses the models and connectors the host supplies |
| Automated adapter coverage | Historical core tests did not cover the adapter; the local candidate adds targeted offline helper regressions | Those checks do not establish live Cowork behavior or complete document extraction coverage |

The recorded document rehearsal used nonpublic material. Public evaluation must use a rights-cleared or synthetic substitute. No private document, finding text, or original transcript belongs in the demonstrator.

The local candidate corrects two deterministic helper issues: an empty or incompletely extracted manifest can no longer claim successful recheck, and extracted review text is written as the exact UTF-8 bytes used by its SHA-256 receipt. The latter correction addresses a failure observed in actual Windows CI, where implicit line-ending conversion made an untouched extraction appear changed. The targeted regressions and actual CI results remain separate from historical live Cowork rehearsals.

## Endpoints

| Endpoint family | Evidence available in the source record | Publication claim |
|---|---|---|
| LM Studio | Development use and mocked automated tests are documented | A development-tested route; public candidate smoke check still required |
| Generic OpenAI-compatible service | Development use of a configured remote service is documented | Requires user-selected endpoint and explicit availability configuration when load state is absent |
| Ollama | Implementation and discovery logic exist | Live endpoint qualification pending |
| llama.cpp / vLLM and other discovered families | Probe and generic compatibility paths exist | Live endpoint qualification pending |

The full public candidate must record actual endpoint version, model, context, timeout, and service topology used. Shared services, forwarded ports, and requests that continue after client timeout can make observed server concurrency differ from client slot counts.

## What will change a status

A maintainer may mark a host "verified for this release" only after attaching its exact versioned evidence and recording unexercised cases. A successful observation on one host does not upgrade another host's status. A public pilot may ship with a clearly experimental adapter, but it may not claim native enforcement on an unverified surface.
