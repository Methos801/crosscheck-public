"""MCP server (stdio). Works with the MCP Python SDK 1.x (FastMCP) and 2.x (MCPServer).

Long reviews run as background jobs: review_start returns at once, review_status
long-polls for up to 50 s. Codex's default MCP tool timeout is short, so no tool call
here blocks for minutes.
"""
from __future__ import annotations

import functools

import anyio

from . import __version__, discovery, engine, owned_worker, runs, require_local_execution

try:  # MCP SDK 2.x
    from mcp.server import MCPServer as _Server
except ImportError:  # MCP SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

INSTRUCTIONS = (
    "Crosscheck coordinates tiered review for coding work: T0 per file, T1 per seam (related "
    "files), T2 system, then a verification record. Call crosscheck_gate before saying "
    "any coding work is done or working. Respect the selected gate mode: disclose WARN and its unresolved evidence; do not call WARN a PASS. In enforcement mode resolve BLOCK before claiming completion. Local models do T0/T1 when available; packets "
    "they cannot take stay pending for a local retry. Ask before sending a packet to a "
    "hosted reviewer. If billing is unknown or metered, present a priced batch and obtain explicit "
    "consent before looking up a credential or dispatching. Run verification locally. Load the crosscheck skill for the "
    "full procedure."
)

mcp = _Server("crosscheck", instructions=INSTRUCTIONS)


def offload(fn):
    """Run a blocking tool body in a worker thread. MCP SDK 1.x calls sync tools directly
    on the event loop, so a git call or a status long-poll would freeze every other
    request (pings, cancels, other tools) for its duration."""
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        if fn.__name__ != "crosscheck_version":
            require_local_execution()
        return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs))
    return wrapper



def _root(root: str | None):
    r = engine.resolve_root(root)
    return r, engine.load_cfg(r)


@mcp.tool()
@offload
def crosscheck_worklist(root: str, session_id: str, ticket: str | None = None) -> dict:
    """Recover outstanding actions or the exact original delegated packet after compaction."""
    from . import recovery
    r, cfg = _root(root)
    if ticket:
        return {"prompt": recovery.packet(r, session_id, ticket)}
    return recovery.worklist(r, cfg, session_id)


@mcp.tool()
@offload
def crosscheck_repair_intent(root: str, session_id: str, target: str, before: str,
                             after: str, action: str) -> dict:
    """Save an edit description and expected fingerprints before making the edit."""
    from . import recovery
    return recovery.repair(_root(root)[0], session_id, target, before, after, action)


@mcp.tool()
@offload
def crosscheck_finalize(root: str, session_id: str, apply: bool = False) -> dict:
    """Preview eligible temporary material or checkpoint verification and remove it."""
    from . import recovery
    r, cfg = _root(root)
    return recovery.finalize(r, cfg, session_id, apply)


@mcp.tool()
@offload
def crosscheck_scan(root: str | None = None) -> dict:
    """Find local/LAN/tailnet model endpoints, loaded models, free VRAM/RAM, contending
    processes (ComfyUI etc.), and the T0/T1 routes Crosscheck would use. Never returns
    key values."""
    r, cfg = _root(root)
    report = discovery.scan(cfg)
    out = discovery.public_report(report)
    for role in ("t0", "t1"):
        ri = discovery.routes(report, cfg, role)
        out[f"routes_{role}"] = [{k: v for k, v in x.items() if k != "profile"} |
                                 {"profile_source": x["profile"].get("source"),
                                  "profile_note": x["profile"].get("note")}
                                 for x in ri["routes"]]
        out[f"excluded_{role}"] = ri["excluded"][:40]
    out["concurrency"] = engine.concurrency_report(cfg)
    return out


@mcp.tool()
@offload
def crosscheck_plan(root: str | None = None, session_id: str | None = None) -> dict:
    """What is in review scope (code changed this session), which tiers are required,
    and what is already satisfied. Cheap; call it any time."""
    r, cfg = _root(root)
    st = engine.status(r, cfg, session_id)
    return {k: st[k] for k in ("requirements", "t0", "t1", "t2", "verification", "missing",
                               "open_findings", "resolutions", "dismissals", "ledger")} | {
                                   "scope_files": st["scope"]["files"],
                                   "scope_warnings": st["scope"]["warnings"],
                                                    "session_id": st["scope"]["session_id"]}


@mcp.tool()
@offload
def crosscheck_session_start(root: str | None = None, session_id: str | None = None,
                             reset: bool = False) -> dict:
    """Record a baseline (HEAD + files already dirty) so only this session's changes are
    reviewed. Idempotent: calling it again for the same session keeps the original
    baseline. reset=true replaces it (recorded in the ledger); use only when the user asks
    to start over. Hooks call this automatically; call it yourself on surfaces without hooks."""
    r, cfg = _root(root)
    return engine.start_session(r, cfg, session_id, reset=reset)


@mcp.tool()
@offload
def crosscheck_review_open(root: str, session_id: str, turn_id: str,
                           background_seconds: int = 0) -> dict:
    """Open an attached review using the actual session and turn IDs. Background requires
    an explicit user request and a finite stop time. Keep the owner token private."""
    r, cfg = _root(root)
    if session_id not in engine.ledger.load_state(r).get("sessions", {}):
        raise ValueError("start the review session baseline before opening a run")
    return runs.create(r, session_id, turn_id, background_seconds)


@mcp.tool()
@offload
def crosscheck_review_heartbeat(root: str, session_id: str, run_id: str, owner_token: str) -> dict:
    """Renew from the active owning turn. Never put this call in a queued shell."""
    runs.authorize(run_id, engine.resolve_root(root), session_id, owner_token, renew=True)
    return runs.status(run_id)


@mcp.tool()
@offload
def crosscheck_review_runs(run_id: str | None = None) -> dict:
    """List recent runs, or recover one owner's progress and all outstanding delegations."""
    if run_id:
        return {"run": runs.status(run_id), "jobs": runs.jobs(run_id)}
    return {"runs": runs.list_runs()}


@mcp.tool()
@offload
def crosscheck_review_cancel(run_id: str) -> dict:
    """Revoke one run. Inspect jobs for worker stop and provider confirmation."""
    return runs.cancel(run_id)


@mcp.tool()
@offload
def crosscheck_review_start(tier: str = "t0", root: str | None = None,
                            files: list[str] | None = None,
                            session_id: str | None = None, run_id: str | None = None,
                            owner_token: str | None = None, inference: str = "auto") -> dict:
    """By default prefer local review. Use inference=host only at the user's request.
    Start local-model review of missing T0 files or T1 seam groups in the background.
    Returns job_id. Poll crosscheck_review_status. Packets no local route can take come
    back as 'delegated'."""
    if tier not in ("t0", "t1"):
        return {"error": "tier must be t0 or t1 (T2 is yours: use crosscheck_t2_brief)"}
    r, cfg = _root(root)
    if run_id:
        return owned_worker.start(r, session_id, run_id, owner_token or "", tier, files, inference)
    return {"error": "open a turn-owned run and supply its run_id and owner_token"}


@mcp.tool()
@offload
def crosscheck_review_status(job_id: str, wait_seconds: int = 40, cursor: int | None = None) -> dict:
    """Progress and results of a review job. Waits up to wait_seconds (max 50) for it to
    finish, but answers as soon as it delegates packets you have not seen yet
    (`new_delegated`): keep them for a local retry unless the user explicitly approves delegation."""
    try:
        return owned_worker.progress(job_id, cursor, wait_seconds)
    except ValueError as exc:
        return {"error": str(exc)}


@mcp.tool()
@offload
def crosscheck_paid_review_proposal(job_id: str, targets: list[str], provider: str, model: str,
                                    effort: str, maximum_usd: float, max_attempts: int,
                                    credential_names: list[str]) -> dict:
    """Prepare the native user question for an optional metered fallback. No authority to spend.
    Only call when a metered route is being considered. Use the actual provider quote and a
    host-enforceable total including all retries. Never accept credential values."""
    import math
    import re
    state = runs.worker_status(job_id)
    if state["owner_status"] != "active":
        raise ValueError("the owning turn has ended")
    packets = state["report"].get("delegated", [])
    available = {p.get("file") or p.get("cluster_id"): p for p in packets}
    if (not targets or len(set(targets)) != len(targets) or not set(targets) <= available.keys()
            or max_attempts < len(targets) or not math.isfinite(maximum_usd) or maximum_usd <= 0):
        raise ValueError("choose outstanding packets, a positive total ceiling and a bounded attempt count")
    if not all(isinstance(name, str) and re.fullmatch(r"[A-Z_][A-Z0-9_]*", name)
               for name in credential_names):
        raise ValueError("supply credential variable names only")
    root, cfg = _root(state["root"])
    current = engine.status(root, cfg, state["session"])
    for target in targets:
        packet = available[target]
        if packet["tier"] == "t0":
            revision = current["scope"]["files"].get(target, {}).get("hash")
            pending = current["t0"].get(target) == "missing"
        else:
            revision = target
            pending = current["t1"].get(target) == "missing" and all(
                current["t0"].get(f) == "ok" for f in packet["files"])
        if not revision or revision != packet.get("fingerprint") or not pending:
            raise ValueError("rebuild the batch: review is stale, blocked or already completed")
    tiers = {available[t]["tier"] for t in targets}
    if not all(x.strip() for x in (provider, model, effort)) or len(tiers) != 1:
        raise ValueError("select one provider, model, effort and tier per batch")
    tier = tiers.pop()
    if tier != "t0" and any(name in model.casefold() for name in ("luna", "haiku")):
        raise ValueError("select an integration reviewer for this tier")
    question = (f"Allow {provider} to review {len(targets)} {tier.upper()} packets on {model} "
                f"at {effort} effort, with at most {max_attempts} requests and US${maximum_usd:g} "
                f"total including retries? Packets: {', '.join(targets)}. Credential variables: "
                f"{', '.join(credential_names) or 'none'}. Approval ends with this job and batch.")
    return {"action": "ask_user", "api_authorized": False, "job_id": job_id, "targets": targets,
            "tier": tier, "provider": provider, "model": model, "effort": effort,
            "maximum_usd": maximum_usd, "max_attempts": max_attempts, "question": question,
            "choices": ["Keep pending", "Use ordinary host pool if available", "Approve this batch"]}


@mcp.tool()
@offload
def crosscheck_packet_prompt(tier: str, target: str, root: str | None = None,
                             session_id: str | None = None, run_id: str | None = None,
                             owner_token: str | None = None) -> dict:
    """For a managed run supply its session_id, run_id and owner_token.
    Prompt and ticket for one delegated packet (t0: a file path, deleted files included;
    t1: a cluster id or any file in it). Give `prompt` verbatim to a cheap subagent, then
    record its JSON answer with crosscheck_record_review(ticket=...). If any file changes
    before you record, the ticket is stale and the review must be redone."""
    r, cfg = _root(root)
    return engine.packet_prompt(r, cfg, tier, target, session_id=session_id,
                                run_id=run_id, owner_token=owner_token)


@mcp.tool()
@offload
def crosscheck_record_review(tier: str, result_json: str, reviewer: str, ticket: str,
                             root: str | None = None) -> dict:
    """Record a review done by you or your subagent, under the ticket from
    crosscheck_packet_prompt (t0/t1) or crosscheck_t2_brief (t2). Rejected if a file changed
    since the ticket was issued, or if the reply is not a complete review (verdict,
    findings list, well-formed findings). Evidence is checked against the real file;
    unmatched evidence is marked unconfirmed."""
    r, cfg = _root(root)
    return engine.record_review(r, cfg, tier, result_json, reviewer, ticket=ticket)


@mcp.tool()
@offload
def crosscheck_t2_brief(root: str | None = None, session_id: str | None = None,
                        run_id: str | None = None, owner_token: str | None = None) -> dict:
    """Brief and ticket for the T2 system review: changed files, seams, open T0/T1 findings,
    signatures, the hazard lens, and the JSON to return (including real-use rehearsals).
    A managed turn supplies its run ID and owner token. The ticket pins the exact code
    and expires with its owner."""
    r, cfg = _root(root)
    return engine.t2_brief(r, cfg, session_id, run_id, owner_token)


@mcp.tool()
@offload
def crosscheck_record_verification(outcome: str, commands: list[str], scenarios: list[str],
                                   results: str, not_exercised: list[str],
                                   root: str | None = None, session_id: str | None = None) -> dict:
    """Record what you actually ran after the last change. outcome: pass | fail | not-run.
    Record failures honestly: they are kept as history, and only a pass for the exact
    current code with no later failure satisfies the gate. All fields must be non-blank;
    not_exercised must name something."""
    r, cfg = _root(root)
    return engine.record_verification(r, cfg, outcome=outcome, commands=commands,
                                      scenarios=scenarios, results=results,
                                      not_exercised=not_exercised, session_id=session_id)


@mcp.tool()
@offload
def crosscheck_resolve(finding_id: str, status: str, note: str, user_approved: bool = False,
                       root: str | None = None) -> dict:
    """status: 'fixed' (T2 findings; the file must have changed since T2), 'dismissed' (you
    checked the code and the finding is wrong: give the concrete reason; listed in your
    final report), or 'waived' (a real defect the user accepts: user_approved=true and
    quote the user)."""
    r, cfg = _root(root)
    return engine.resolve(r, cfg, finding_id, status, note, user_approved)


@mcp.tool()
@offload
def crosscheck_gate(root: str | None = None, session_id: str | None = None) -> dict:
    """PASS / BLOCK / WARN for the current change, with the exact problems and next steps.
    Call before saying coding work is done, fixed, working or ready."""
    r, cfg = _root(root)
    res = engine.gate(r, cfg, session_id)
    res.pop("status", None)
    return res


@mcp.tool()
@offload
def crosscheck_version() -> dict:
    """Server version."""
    return {"version": __version__}


def main() -> None:
    mcp.run()
