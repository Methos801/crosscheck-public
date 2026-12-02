"""Stop/session hooks for Claude Code, Codex and GitHub Copilot CLI.

All three accept the same JSON on stdout, exit 0:
  {"decision": "block", "reason": "..."}  keep working, with reason as the next prompt
  {"systemMessage": "..."}                  let the turn end, show a note
The hook never fails closed on its own errors: an internal error lets the turn end and
says so, because a broken gate must not trap the user in a loop.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from . import config as cfgmod
from . import engine, ledger, planner


def _payload(text: str) -> dict:
    try:
        data = json.loads(text) if text and text.strip() else {}
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _reason(res: dict) -> str:
    lines = ["Crosscheck gate: this coding work is not done yet. Do not report it as "
             "done or working. Resolve these first:"]
    lines += [f"- {p}" for p in res.get("problems", [])[:20]]
    if res.get("next"):
        lines.append("Next:")
        lines += [f"- {a}" for a in res["next"]]
    lines.append("If the user told you to stop or skip review, say so plainly in your reply "
                 "instead of claiming the work is verified.")
    return "\n".join(lines)


_CLAIM = re.compile(
    r"\b(done|completed?|finished|works|working( now| correctly| as expected)?|fixed|"
    r"resolved|ready( to (ship|use|go|merge))?|passing|passes|all (the )?tests pass(ed)?|"
    r"(all )?green|shipp?ed|implemented|verified|good to go|should work)\b",
    re.IGNORECASE)
_HONEST = re.compile(r"(not (been )?(reviewed|verified)|unreviewed|crosscheck gate|"
                     r"gate (is )?(block|blocked|failing)|review (was )?skipped)", re.IGNORECASE)


def _texts(obj, out: list[str]):
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, list):
        for x in obj:
            _texts(x, out)
    elif isinstance(obj, dict):
        for k in ("text", "content", "message"):
            if k in obj:
                _texts(obj[k], out)


def last_assistant_message(data: dict) -> str | None:
    """Codex and some Copilot builds pass it directly; Claude Code and Copilot CLI give a
    JSONL transcript path. None means it could not be read."""
    for key in ("last_assistant_message", "lastAssistantMessage"):
        if isinstance(data.get(key), str):
            return data[key]
    path = data.get("transcript_path") or data.get("transcriptPath")
    if not path:
        return None
    try:
        with open(Path(path), "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 400_000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines[-400:]):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        role = (entry.get("type") or entry.get("role")
                or (entry.get("message") or {}).get("role") if isinstance(entry, dict) else None)
        if role != "assistant":
            continue
        parts: list[str] = []
        _texts(entry.get("message", entry), parts)
        text = "\n".join(p for p in parts if p.strip())
        if text.strip():
            return text
    return None


def claims_completion(text: str | None) -> bool | None:
    if text is None:
        return None
    if _HONEST.search(text):
        return False
    return bool(_CLAIM.search(text))


def handle(event: str, stdin_text: str, cwd: str | None = None) -> tuple[int, str]:
    from . import runs
    data = _payload(stdin_text)
    session = data.get("session_id") or data.get("sessionId")
    turn = data.get("turn_id") or data.get("turnId")
    if event == "post-compact" and session:
        owned = [r["id"] for r in runs.list_runs() if r["session"] == session]
        if not owned:
            return 0, ""
        return 0, json.dumps({"systemMessage": "Crosscheck recovery: " + ", ".join(owned[:5])
            + ". Use crosscheck_review_runs and crosscheck_worklist with the original session. "
              "Check pending repairs before taking another packet."})
    if event == "turn-start" and session and turn:
        root = planner.repo_root(data.get("cwd") or cwd or os.getcwd())
        if cfgmod.load(root)["gate"].get("mode") == "off":
            return 0, ""
        runs.opened_turn(session, turn)
        return 0, json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
            "additionalContext": f"Use Crosscheck review_open with session_id={session}, turn_id={turn}. "
                                 "After compaction inspect review_runs to recover outstanding work."}})
    if event == "interrupt":
        runs.close_turn(session, turn)
        return 0, ""
    try:
        code, output = _gate_event(event, stdin_text, cwd)
    except Exception:
        if event == "stop":
            runs.close_turn(session, turn)
        raise
    if event == "stop" and _payload(output).get("decision") != "block":
        runs.close_turn(session, turn)
    return code, output


def _gate_event(event: str, stdin_text: str, cwd: str | None = None) -> tuple[int, str]:
    data = _payload(stdin_text)
    cwd = data.get("cwd") or cwd or os.getcwd()
    sid = data.get("session_id") or data.get("sessionId")
    root = planner.repo_root(cwd)
    if root is None:
        return 0, ""
    cfg = cfgmod.load(root)
    if cfg["gate"].get("mode") == "off":
        return 0, ""
    if event == "session-start":
        engine.start_session(root, cfg, sid)
        return 0, ""
    if event != "stop":
        return 0, ""
    state = ledger.load_state(root)
    if not sid or sid not in state.get("sessions", {}):
        # No baseline for this session: we cannot tell the agent's edits from the
        # human's, so do not block. Start one now so the next stop is judged.
        engine.start_session(root, cfg, sid)
        return 0, json.dumps({"systemMessage": "Crosscheck: no session baseline was "
                              "recorded (SessionStart hook not run); gate starts now."})
    res = engine.gate(root, cfg, sid)
    if res["decision"] == "BLOCK" and cfg["gate"].get("block_on", "claims") == "claims":
        claimed = claims_completion(last_assistant_message(data))
        if claimed is False:
            # A question answered or a progress note mid-build: do not hijack the turn.
            return 0, ""
    if res["decision"] in ("PASS", "SKIP"):
        def reset(s):
            s["sessions"].get(sid, {})["blocks"] = 0
        ledger.update_state(root, reset)
        return 0, ""
    if res["decision"] == "WARN":
        return 0, json.dumps({"systemMessage": "Crosscheck (warn mode): " +
                              "; ".join(res["problems"][:6])})
    limit = int(cfg["gate"].get("max_consecutive_blocks", 3))
    count = {"n": 0}

    def bump(s):
        sess = s["sessions"].setdefault(sid, {})
        sess["blocks"] = int(sess.get("blocks", 0)) + 1
        count["n"] = sess["blocks"]
        if sess["blocks"] > limit:
            sess["blocks"] = 0

    ledger.update_state(root, bump)
    if count["n"] > limit:
        return 0, json.dumps({"systemMessage": (
            f"Crosscheck: the review gate is still failing after {limit} attempts, so the "
            "turn is ending for you to decide. Open items: " + "; ".join(res["problems"][:6]))})
    return 0, json.dumps({"decision": "block", "reason": _reason(res)})


def main(event: str) -> int:
    try:
        code, out = handle(event, sys.stdin.read() if not sys.stdin.isatty() else "")
    except Exception as exc:  # fail open, loudly
        print(json.dumps({"systemMessage": f"Crosscheck hook error (gate skipped): "
                          f"{type(exc).__name__}: {exc}"}))
        return 0
    if out:
        print(out)
    return code
