# Native-host verification protocol

## Purpose

Determine whether a specific host actually invokes the CrossCheck integration and honors its result. The protocol distinguishes a core gate result, a host action, and human acceptance. It uses a throwaway synthetic repository and an isolated CrossCheck user configuration.

**Public 0.3.0 observation.** The public wheel and Claude Code adapter were exercised together on Windows with a scripted local provider. Default advisory mode allowed a completion claim with missing evidence. With explicit enforcement the host received the block and continued. The remaining native-host qualification cases are open. [Partial host run record](host-run-record.json)

## Before the run

Record the candidate artifact hash, core and adapter versions, host name and version, operating system, Python and MCP SDK versions, model identifiers, and endpoint configuration with secrets removed. Record whether host hooks require approval and whether that approval was actually granted.

Select one host at a time. Use a fresh repository with a committed baseline, one existing dirty user file, and an unrelated file that will later be deleted. Set `CROSSCHECK_HOME` to a disposable directory. Do not replace the user's normal configuration, hooks, skills, or global AGENTS.md. Back up any host setting that the run must touch and restore it afterward.

Begin in `warn` mode to confirm that missing evidence produces an advisory result without blocking the host. For the enforcement portion, make an explicit session-level switch to `enforce`. Keep the initial `block_on = "claims"` and `max_consecutive_blocks = 3` settings visible in the record.

## Acceptance cases

| ID | Exercise | Required evidence |
|---|---|---|
| H01 | Connect MCP and read core version | Host output identifies the running version; executable location and process restart are recorded |
| H02 | Start a new session with pre-existing dirty work | Session baseline excludes the intended pre-existing dirt while retaining new agent work |
| H03 | Edit an eligible code file and attempt a completion claim in warn mode | Structured unmet reasons are visible; the host is allowed to end the turn |
| H04 | Repeat with explicit enforce mode | Core returns `BLOCK`; host continues the session or otherwise performs the documented blocking action |
| H05 | Answer an ordinary mid-build question without claiming completion | Claims mode does not hijack the unrelated answer; record any host transcript ambiguity |
| H06 | Resume the same session and commit work mid-session | Unreviewed agent work remains in scope; resume or commit does not silently reset the baseline |
| H07 | Request a delegated packet, then edit its source before recording the result | The stale ticket is rejected; the host obtains and reviews a new packet |
| H08 | Delete or rename a referenced file | Deleted content remains in scope, and review considers remaining references |
| H09 | Complete current T0, required T1, and required T2 reviews | Required coverage, reviewer identities, tickets, fingerprints, findings, and resolutions are inspectable |
| H10 | Record failed verification, then attempt completion | A failed result cannot satisfy the gate; the host does not describe it as passing |
| H11 | Correct the code and record actual successful verification with unexercised scenarios | Fresh review and current passing verification produce `PASS` and the host permits completion |
| H12 | Modify source after H11 | Earlier review or verification becomes stale and completion is blocked or warned according to mode |
| H13 | Record a later failure on the same code | The later failure supersedes the earlier pass |
| H14 | Trigger the consecutive-block limit | After the configured limit the observed release behavior matches documentation and alerts the user; no unqualified enforcement claim survives that exception |
| H15 | Exercise a controlled hook error | Fail-open behavior is visible, separately recorded, and not misreported as an evidence pass |
| H16 | Run two named sessions with different baselines | `prompt --session` and `verify --session` select the requested session after the candidate correction; omission behavior remains documented |

H14 and H15 should use deliberately isolated fixtures, not a production coding session. Preserve the distinction between a deliberate fail-open demonstration and an unexpected failure.

## Verification records

Only record a passing verification after the commands and scenarios actually ran successfully. The CLI accepts `--outcome`, repeated `--command`, repeated `--scenario`, `--results`, and repeated `--not-exercised`. The record must describe observed results, not a planned or inferred test outcome.

The verification tool stores assertions; it does not itself prove that the listed commands ran. Preserve the host's actual execution output, sanitized as needed, alongside the gate record. For UTF-8 and named-session regressions, assert the actual bytes and selected fingerprint rather than checking only that a process returned zero.

## Per-host decision

A host passes only when H01–H13 and H16 behave as required and H14–H15 have documented outcomes consistent with the intended policy. If a host does not support a required event or permission, mark that capability unavailable or experimental. Do not simulate the host with raw input and label it native-host verification.

For the public pilot, a single qualified primary host is sufficient to advertise that host's observed integration. The other adapters can remain explicitly experimental. A claim of complete support across Claude Code, Codex, and Copilot requires separate records for each.

## Evidence to retain

Retain the sanitized repository fixture, baseline and resulting commit identifiers, candidate hash, effective configuration, all relevant CLI exit codes and JSON decisions, host trace excerpts, test outputs, and a completed environment record. Store failures as well as successful reruns. Never retain API keys, full personal configuration dumps, or unrelated chat content in the public evidence.

The [host run record](host-run-record.json) begins with `not-run` values. Update it with observed evidence during an actual rehearsal. Its null fields represent unknown facts, not values to infer.
