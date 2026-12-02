"""MCP server (stdio). Works with the MCP Python SDK 1.x (FastMCP) and 2.x (MCPServer).

Long reviews run as background jobs: review_start returns at once, review_status
long-polls for up to 50 s. Codex's default MCP tool timeout is short, so no tool call
here blocks for minutes.
"""
from __future__ import annotations

import functools
import threading
import time

import anyio

from . import __version__, discovery, engine, require_local_execution

try:  # MCP SDK 2.x
    from mcp.server import MCPServer as _Server
except ImportError:  # MCP SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

INSTRUCTIONS = (
    "Crosscheck coordinates tiered review for coding work: T0 per file, T1 per seam (related "
    "files), T2 system, then a verification record. Call crosscheck_gate before saying "
    "any coding work is done or working. Respect the selected gate mode: disclose WARN and its unresolved evidence; do not call WARN a PASS. In enforcement mode resolve BLOCK before claiming completion. Local models do T0/T1 when available; packets "
    "they cannot take stay pending for a local retry. Ask before sending a packet to a "
    "hosted reviewer. Run tests and verification locally. Load the crosscheck skill for the "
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
_JOBS: dict[str, engine.Job] = {}
_JOBS_LOCK = threading.Lock()


def _root(root: str | None):
    r = engine.resolve_root(root)
    return r, engine.load_cfg(r)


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
def crosscheck_review_start(tier: str = "t0", root: str | None = None,
                            files: list[str] | None = None,
                            session_id: str | None = None) -> dict:
    """Start local-model review of missing T0 files or T1 seam groups in the background.
    Returns job_id. Poll crosscheck_review_status. Packets no local route can take come
    back as 'delegated'."""
    if tier not in ("t0", "t1"):
        return {"error": "tier must be t0 or t1 (T2 is yours: use crosscheck_t2_brief)"}
    r, cfg = _root(root)
    key = (str(r), tier, tuple(sorted(files or ())), session_id)
    with _JOBS_LOCK:
        for jid in [j for j, v in _JOBS.items() if v.done.is_set()
                    and time.time() - v.started > 3600]:
            del _JOBS[jid]
        for jid, v in _JOBS.items():  # same request while one runs: join it, don't double up
            if getattr(v, "key", None) == key and not v.done.is_set():
                return {"job_id": jid, "tier": tier, "already_running": True}
        job = engine.Job(tier)
        job.key = key
        _JOBS[job.id] = job
    threading.Thread(target=engine.run, args=(r, cfg, tier),
                     kwargs={"session_id": session_id, "only": files, "job": job},
                     daemon=True).start()
    return {"job_id": job.id, "tier": tier}


@mcp.tool()
@offload
def crosscheck_review_status(job_id: str, wait_seconds: int = 40) -> dict:
    """Progress and results of a review job. Waits up to wait_seconds (max 50) for it to
    finish, but answers as soon as it delegates packets you have not seen yet
    (`new_delegated`). Keep packets pending until local capacity or explicit host approval."""
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        return {"error": f"unknown job {job_id} (the server may have restarted)"}
    job.wait(max(0, min(int(wait_seconds), 50)))
    return job.summary()


@mcp.tool()
@offload
def crosscheck_packet_prompt(tier: str, target: str, root: str | None = None) -> dict:
    """Prompt and ticket for one delegated packet (t0: a file path, deleted files included;
    t1: a cluster id or any file in it). Give `prompt` verbatim to a cheap subagent, then
    record its JSON answer with crosscheck_record_review(ticket=...). If any file changes
    before you record, the ticket is stale and the review must be redone."""
    r, cfg = _root(root)
    return engine.packet_prompt(r, cfg, tier, target)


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
def crosscheck_t2_brief(root: str | None = None) -> dict:
    """Brief and ticket for the T2 system review: changed files, seams, open T0/T1 findings,
    signatures, the hazard lens, and the JSON to return (including real-use rehearsals).
    The ticket pins the exact code; edits before recording make it stale."""
    r, cfg = _root(root)
    return engine.t2_brief(r, cfg)


@mcp.tool()
@offload
def crosscheck_record_verification(outcome: str, commands: list[str], scenarios: list[str],
                                   results: str, not_exercised: list[str],
                                   root: str | None = None) -> dict:
    """Record what you actually ran after the last change. outcome: pass | fail | not-run.
    Record failures honestly: they are kept as history, and only a pass for the exact
    current code with no later failure satisfies the gate. All fields must be non-blank;
    not_exercised must name something."""
    r, cfg = _root(root)
    return engine.record_verification(r, cfg, outcome=outcome, commands=commands,
                                      scenarios=scenarios, results=results,
                                      not_exercised=not_exercised)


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
