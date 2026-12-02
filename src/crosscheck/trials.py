"""Run one synthetic review packet using the normal prompts and validation."""
from __future__ import annotations

import time
from pathlib import Path

from . import findings, planner, prompts


def review_case(route, sources: dict[str, str], style: str) -> dict:
    lines = {name: text.splitlines() for name, text in sources.items()}
    if len(lines) == 1:
        name, code = next(iter(lines.items()))
        messages = prompts.t0_messages(path=name, lang=planner.LANG.get(Path(name).suffix, "text"),
                                       numbered=planner.number_lines(code), start=1,
                                       end=len(code), total=len(code), chunk=1, chunks=1,
                                       interface=[], style=style)
        default = name
    else:
        sections = [f"FILE: {name}\n{planner.number_lines(code)}" for name, code in lines.items()]
        messages = prompts.t1_messages(cluster=list(lines), sections=sections, style=style)
        default = None

    started = time.monotonic()
    # A truncation retry is useful in production but would conceal a failed first reply.
    text, finish = route._chat(messages, route.max_tokens)
    parsed = findings.extract_json(text)
    problems = findings.envelope_problems(parsed) if parsed is not None else ["invalid JSON"]
    result = None if problems else findings.normalize(parsed, lines, default)
    normalized = result["findings"] if result else []
    valid = bool(result is not None and not result["dropped"] and finish != "length"
                 and all(f["evidence_ok"] for f in normalized))
    return {"seconds": round(time.monotonic() - started, 2), "first_valid": valid,
            "finish": finish, "findings": normalized, "errors": problems}


def summarize(rows: list[dict], expected_cases: set[str], repetitions: int) -> dict:
    """Count every expected trial, including skipped and invalid responses."""
    if repetitions < 1 or not expected_cases:
        raise ValueError("a nonempty suite and positive repetition count are required")
    expected = {(name, faulty, rep) for name in expected_cases for faulty in (True, False)
                for rep in range(1, repetitions + 1)}
    seen = set()
    hits = {name: 0 for name in sorted(expected_cases)}
    first_valid = critical_alarms = major_alarms = 0
    for row in rows:
        key = (row["case"], row["faulty"], row["repeat"])
        if key in seen or key not in expected:
            raise ValueError("duplicate or unknown trial")
        seen.add(key)
        if not row["faulty"]:
            confirmed = [f for f in row.get("findings", []) if f.get("evidence_ok")]
            critical_alarms += sum(f["severity"] == "blocker" for f in confirmed)
            major_alarms += sum(f["severity"] == "major" for f in confirmed)
        if row.get("first_valid"):
            first_valid += 1
            if row["faulty"] and row.get("adjudicated_hit") is True:
                hits[row["case"]] += 1
    return {"expected": len(expected), "observed": len(seen), "first_valid": first_valid,
            "critical_alarms": critical_alarms, "major_alarms": major_alarms,
            "adjudicated_hits": hits, "missing": len(expected - seen)}
