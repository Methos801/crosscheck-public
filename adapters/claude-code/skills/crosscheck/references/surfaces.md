# Surfaces

The core coding integration has three pieces: this skill (the procedure), the Crosscheck MCP server
(local routing, ledger, gate), and a stop hook (enforcement). Surface support varies; consult the compatibility matrix before making a support claim. Install steps are in the repository README.

## Claude Code

- Plugin `crosscheck` provides the skill, the MCP server, `SessionStart` and `Stop` hooks,
  and three subagents: `crosscheck-unit-reviewer` (Haiku), `crosscheck-seam-reviewer`
  (Sonnet), `crosscheck-system-reviewer` (inherits your model).
- Delegate T0 packets to `crosscheck-unit-reviewer` in parallel, one file each, pasting
  the packet prompt (`suggested_agent` names the Codex agents; on Claude Code use the
  unit reviewer for every T0 packet and the seam reviewer for T1). Record each answer with `crosscheck_record_review` and the packet's
  ticket.
- The Stop hook blocks the turn from ending while the gate is BLOCK, at most three times in
  a row, then lets you stop and tells the user.

## Codex (CLI and app)

- Skill in `~/.agents/skills/crosscheck`; MCP server via `codex mcp add`; hooks in
  `~/.codex/hooks.json` (`SessionStart`, `Stop`).
- Custom agents in `~/.codex/agents/`: `crosscheck_unit_luna` (GPT-6 Luna, small files),
  `crosscheck_unit` (GPT-6.1 Terra, larger files) and `crosscheck_seam` (Sol, T1 groups).
  Each delegated packet names its `suggested_agent`. Codex spawns subagents only when
  asked, so ask: "spawn the suggested crosscheck agents for these packets, in parallel".
- Codex custom agents cannot change `model_provider`. Local models are reached only
  through the MCP server's `crosscheck_review_start`.
- MCP tool calls have a short default timeout. Crosscheck reviews run as background jobs;
  poll `crosscheck_review_status`.

## GitHub Copilot (CLI, app, VS Code)

- Plugin `crosscheck` in the agent-plugin format: skill, agents
  `crosscheck-unit-reviewer` / `crosscheck-seam-reviewer`, and hooks (`sessionStart`,
  `agentStop`). Copilot CLI documents hook support; check `docs/compatibility.md` for what
  is verified on the app and VS Code.
- Add the MCP server in the app's or VS Code's MCP settings.
- Copilot CLI also reads `.claude/settings.json` hooks in a repository.
- Copilot Fusion and local auto-routing choose models per request. Crosscheck's local
  routing is separate: it runs through the MCP server against your own endpoints.

## Antigravity

`/swarm` already runs workers and a verifier on a shared board. Give the coordinator this
skill's tree and hazard lens as the brief: one worker per changed file for T0, the
verifier for T1/T2, and require the review summary before the swarm reports done. Add the
MCP server if your Antigravity build supports MCP, so the gate and the ledger apply.

## Hermes Agent

Add the MCP server. Use `delegate_task` (or `delegate_task_async`) with a local or cheap
profile for each delegated packet, then record the results. Leaf subagents cannot
delegate further, which suits T0.

## Microsoft 365 Copilot Cowork

The experimental Cowork adapter has three separate skills: `crosscheck-cowork` for
GitHub-backed or uploaded code, `crosscheck-documents` for uploaded or connector-read
Word/PDF/text sources, and `crosscheck-verify` for source receipts and the Review Record.
It does not provide the core's native stop-hook gate or local MCP routing. Connector
access and worker capabilities depend on the active host and must be rechecked. See
`adapters/cowork/README.md` for the observed qualifications and remaining limits. Do
not infer a coding-agent enforcement result from a Cowork review record.

## Microsoft 365 Copilot Chat

No worker spawning (tested on Sol 6.2 and Auto). Use the procedure manually: per-file review
passes and a seam pass before the final answer, and keep the review summary. Treat code
produced there as unreviewed until it passes Crosscheck on a coding surface.
