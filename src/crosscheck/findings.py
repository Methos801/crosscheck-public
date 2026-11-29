"""Parse and check review output.

Models (especially small local ones) wrap JSON in prose, add <think> blocks, use code
fences, leave trailing commas, and sometimes quote code that is not in the file. Every
finding's evidence is checked against the real file text. Evidence that cannot be found
downgrades the finding to "unconfirmed": it is kept for the host to look at, but it never
holds the gate closed on its own.
"""
from __future__ import annotations

import hashlib
import json
import re

from .prompts import HAZARD_IDS, SEVERITIES

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)
_TRAILING_COMMA = re.compile(r",\s*([}\]])")


def _first_object(text: str) -> str | None:
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        start = text.find("{", start + 1)
    return None


def _objects(text: str, limit: int = 200):
    """Candidate top-level {...} spans that parse as JSON objects, in order. A span that
    does not parse (prose such as "{ see below") is skipped one character at a time, so
    a stray brace cannot hide a later object."""
    pos, tried = 0, 0
    while tried < limit:
        start = text.find("{", pos)
        if start == -1:
            return
        tried += 1
        span = _first_object(text[start:])
        if span is None:
            pos = start + 1
            continue
        parsed = None
        for attempt in (span, _TRAILING_COMMA.sub(r"\1", span)):
            try:
                parsed = json.loads(attempt)
                break
            except json.JSONDecodeError:
                continue
        if isinstance(parsed, dict):
            yield parsed
            pos = start + len(span)
        else:
            pos = start + 1


def _salvage(text: str) -> dict | None:
    """Truncated output (a thinking model ran out of tokens mid-JSON): keep every
    complete finding object that was already written."""
    if '"findings"' not in text:
        return None
    tail = text[text.find('"findings"'):]
    items, i = [], tail.find("{")
    while i != -1:
        obj = _first_object(tail[i:])
        if obj is None:
            break
        try:
            parsed = json.loads(_TRAILING_COMMA.sub(r"\1", obj))
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict) and "severity" in parsed:
            items.append(parsed)
        i = tail.find("{", i + len(obj))
    if not items:
        return None
    return {"verdict": "issues", "findings": items, "not_checked": [], "truncated": True}


def _review_like(obj: dict) -> bool:
    return "findings" in obj or "verdict" in obj


def extract_json(text: str) -> dict | None:
    """The review object in a model reply.

    Scans the raw reply first and takes the LAST review-shaped object: reasoning drafts
    come before the final answer, and stripping <think> blocks first would cut through
    any JSON string that quotes think tags (as a review of think-handling code does).
    Only if nothing is found are think blocks stripped and the scan repeated, then
    truncated output salvaged."""
    if not text:
        return None
    firsts: dict[str, dict] = {}
    stripped = _THINK.sub("", text)
    for name, source in (("raw", text), ("stripped", stripped)):
        review = None
        for obj in _objects(source):
            if _review_like(obj):
                review = obj
            else:
                firsts.setdefault(name, obj)
        if review is not None:
            return review
    # A complete inner object (one finding) inside an unclosed review means truncation.
    # Otherwise prefer a non-review object from outside the reasoning.
    return (_salvage(stripped) or _salvage(text)
            or firsts.get("stripped") or firsts.get("raw"))


def envelope_problems(raw) -> list[str]:
    """Structural checks on a reply before it can count as a review. A schema requested
    from the model is not validation; an incomplete answer is not a clean review."""
    if not isinstance(raw, dict):
        return ["reply is not a JSON object"]
    problems = []
    if raw.get("truncated"):
        problems.append("reply was cut off before the JSON closed")
    verdict = raw.get("verdict")
    if verdict not in ("clean", "issues"):
        problems.append("verdict must be 'clean' or 'issues'")
    items = raw.get("findings")
    if not isinstance(items, list):
        problems.append("findings must be a list")
        return problems
    if any(not isinstance(x, dict) for x in items):
        problems.append("every finding must be an object")
    if verdict == "issues" and not items:
        problems.append("verdict 'issues' but no findings")
    if verdict == "clean" and any(
            isinstance(x, dict) and str(x.get("severity", "")).lower()
            in ("blocker", "major", "critical", "high") for x in items):
        problems.append("verdict 'clean' but blocker/major findings listed")
    if raw.get("not_checked") is not None and not isinstance(raw.get("not_checked"), list):
        problems.append("not_checked must be a list")
    return problems


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def finding_id(file: str, hazard: str, evidence: str) -> str:
    raw = f"{file}|{hazard}|{_norm(evidence)}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:10]


def locate(evidence: str, lines: list[str], hint: int | None) -> int | None:
    """1-based line where the evidence appears, nearest to the hint."""
    ev = _norm(re.sub(r"^\s*\d+\|\s?", "", evidence or ""))
    if len(ev) < 4:
        return None
    hits = [i + 1 for i, line in enumerate(lines) if ev in _norm(line)]
    if not hits:
        # Multi-line evidence: try each line of it.
        parts = [p for p in (_norm(x) for x in (evidence or "").split("\n")) if len(p) >= 6]
        for part in parts:
            hits = [i + 1 for i, line in enumerate(lines) if part in _norm(line)]
            if hits:
                break
    if not hits:
        return None
    if hint is None:
        return hits[0]
    return min(hits, key=lambda n: abs(n - hint))


def normalize(raw: dict, files: dict[str, list[str]], default_file: str | None) -> dict:
    """Validate a parsed review against the real file lines.

    files: {path: lines}. Returns {verdict, findings, not_checked, dropped}.
    """
    findings, dropped = [], 0
    items = raw.get("findings") if isinstance(raw.get("findings"), list) else []
    if len(items) > 200:
        dropped += len(items) - 200  # counted, so an oversized reply is not silently cut
    for item in items[:200]:
        if not isinstance(item, dict):
            dropped += 1
            continue
        sev = str(item.get("severity", "")).lower().strip()
        sev = {"critical": "blocker", "high": "major", "medium": "minor", "low": "minor"}.get(sev, sev)
        hazard = str(item.get("hazard", "")).lower().strip()
        if sev not in SEVERITIES:
            dropped += 1
            continue
        if hazard not in HAZARD_IDS:
            hazard = "contracts" if "contract" in hazard else (
                hazard if hazard else "error-paths")
            if hazard not in HAZARD_IDS:
                hazard = "error-paths"
        path = str(item.get("file") or default_file or "")
        if path not in files and default_file and len(files) == 1:
            path = default_file
        if path not in files:
            # Accept a basename match when unique.
            matches = [p for p in files if p.endswith("/" + path) or p.split("/")[-1] == path]
            path = matches[0] if len(matches) == 1 else path
        evidence = str(item.get("evidence", ""))[:400]
        try:
            hint = int(item.get("line")) if item.get("line") is not None else None
        except (TypeError, ValueError):
            hint = None
        found_line = locate(evidence, files[path], hint) if path in files else None
        ok = found_line is not None
        findings.append({
            "id": finding_id(path, hazard, evidence),
            "file": path,
            "line": found_line if ok else hint,
            "severity": sev if ok else "unconfirmed",
            "claimed_severity": sev,
            "hazard": hazard,
            "evidence": evidence,
            "evidence_ok": ok,
            "problem": str(item.get("problem", ""))[:600],
            "fix": str(item.get("fix", ""))[:600],
        })
    # One finding per id; keep the most severe.
    rank = {s: i for i, s in enumerate(SEVERITIES + ["unconfirmed"])}
    unique: dict[str, dict] = {}
    for f in findings:
        if f["id"] not in unique or rank[f["severity"]] < rank[unique[f["id"]]["severity"]]:
            unique[f["id"]] = f
    final = sorted(unique.values(), key=lambda f: (rank[f["severity"]], f["file"], f["line"] or 0))
    not_checked = raw.get("not_checked") if isinstance(raw.get("not_checked"), list) else []
    rehearsals = raw.get("rehearsals") if isinstance(raw.get("rehearsals"), list) else []
    confirmed = [f for f in final if f["severity"] != "unconfirmed"]
    return {
        "verdict": "issues" if confirmed else "clean",
        "findings": final,
        "not_checked": [str(x)[:300] for x in not_checked[:20]],
        "rehearsals": [str(x)[:300] for x in rehearsals[:20]],
        "dropped": dropped,
        "truncated": bool(raw.get("truncated")),
    }
