"""Review prompts per tier and per model style, plus the shared hazard lens.

The hazard ids here are the vocabulary for every finding. The skill's
references/hazard-lens.md explains each one at more length; a test keeps the two in step.
"""
from __future__ import annotations

import json

HAZARDS: list[tuple[str, str]] = [
    ("concurrency", "races on shared state across threads/async tasks/processes; missing locks; "
                    "check-then-act (TOCTOU); re-entrancy; the same event handled twice"),
    ("ordering-timing", "use before init; missing await; callbacks firing before ready; "
                        "sleep-based sync; timers/debounce; frame or tick order; startup order"),
    ("lifecycle-resources", "handles, files, sockets, subprocesses, subscriptions, GPU/model "
                            "memory not released, or released twice; cleanup skipped on error"),
    ("references-identity", "wrong object; stale or dangling reference; aliasing a mutable "
                            "default or shared list; loop-variable capture; recursive or "
                            "circular reference; shadowing; copy vs reference; freed node"),
    ("context-limits", "LLM token/context budget: silent truncation, unbounded history or "
                       "prompt growth, output caps, a context limit mistaken for an output limit"),
    ("io-filesystem", "partial or non-atomic writes; Windows file locks; OneDrive/sync "
                      "folders; watchers seeing their own writes; path separators; encoding, "
                      "BOM, CRLF; long paths; case sensitivity"),
    ("network", "missing timeouts; retries without backoff or idempotency; proxies; "
                "LAN/tailnet reachability; warm-up/preload not awaited; offline behaviour; "
                "partial or streamed reads"),
    ("state-persistence", "schema/version migration; stale cache; half-written state after a "
                          "crash; config precedence; state shared between sessions"),
    ("error-paths", "swallowed or bare exceptions; error values never checked; retries hiding "
                    "failures; wrong fallback; misleading messages"),
    ("bounds-scale", "unbounded input/loops/lists/recursion; O(n^2) on real-size data; memory "
                     "growth; empty/null/zero cases; off-by-one"),
    ("contracts", "call site disagrees with the definition (args, order, types, units, return "
                  "shape, None/undefined, sync vs async); wrong assumption about an external API "
                  "or file format"),
    ("platform-env", "Windows vs POSIX; shell quoting; env vars or PATH missing in the real "
                     "launch context; permissions; locale; time zones/DST"),
    ("security", "injection; secrets in logs or output; path traversal; unsafe "
                 "deserialization; missing auth check"),
    ("test-honesty", "tests that cannot fail; mocks that hide the real integration; asserting "
                     "on the mock; a smoke test presented as verification"),
]
HAZARD_IDS = [h for h, _ in HAZARDS]
SEVERITIES = ["blocker", "major", "minor"]

FINDING_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["clean", "issues"]},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": SEVERITIES},
                    "hazard": {"type": "string", "enum": HAZARD_IDS},
                    "file": {"type": "string"},
                    "line": {"type": "integer"},
                    "evidence": {"type": "string"},
                    "problem": {"type": "string"},
                    "fix": {"type": "string"},
                },
                "required": ["severity", "hazard", "line", "evidence", "problem", "fix"],
            },
        },
        "not_checked": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "findings"],
}

_SEVERITY_RULES = (
    "blocker = will crash, corrupt data, hang, or give wrong results in normal use. "
    "major = will fail under realistic conditions (load, timing, a second run, Windows, "
    "network loss, a large input), AND you can state the concrete scenario. "
    "minor = real but low impact, or a robustness concern that needs unusual input, a "
    "caller breaking the contract, or a theoretical race. When unsure between two "
    "severities, choose the lower. Before reporting, check that the code shown does not "
    "already handle it (a guard, a try/except, a default). "
    "Do not report style, naming, formatting, performance of small inputs, or missing comments."
)


def _hazard_block(compact: bool) -> str:
    if compact:
        return "Hazards to check: " + ", ".join(HAZARD_IDS) + "."
    return "Hazards to check, one by one:\n" + "\n".join(f"- {h}: {d}" for h, d in HAZARDS)


def _output_rules(compact: bool, multi_file: bool) -> str:
    example = {
        "verdict": "issues",
        "findings": [{
            "severity": "major", "hazard": "network",
            **({"file": "src/client.py"} if multi_file else {}),
            "line": 42, "evidence": "resp = requests.get(url)",
            "problem": "No timeout; a dead peer hangs this worker forever.",
            "fix": "Pass timeout=(5, 60) and handle requests.Timeout."}],
        "not_checked": ["behaviour of the caller in main.py (not shown)"],
    }
    rules = [
        "Reply with ONE JSON object and nothing else. No markdown, no prose.",
        "evidence must be copied exactly from ONE numbered line, without the line number.",
        "line is that line's number.",
        "Report only defects you can point to in the code shown. If unsure, leave it out.",
        "At most 12 findings, most severe first. If there are none: "
        '{"verdict": "clean", "findings": [], "not_checked": [...]}.',
        "not_checked lists what you could not judge from this code alone.",
    ]
    if multi_file:
        rules.insert(2, "file is the path exactly as shown in the FILE header.")
    text = "\n".join(f"{i}. {r}" for i, r in enumerate(rules, 1))
    return f"{text}\nShape:\n{json.dumps(example, indent=None if compact else 1)}"


def t0_messages(*, path: str, lang: str, numbered: str, start: int, end: int, total: int,
                chunk: int, chunks: int, interface: list[str], style: str) -> list[dict]:
    compact = style == "compact"
    scope = (f"lines {start}-{end} of {total} (part {chunk} of {chunks}; neighbouring parts are "
             f"reviewed separately, so do not report code you cannot see)"
             if chunks > 1 else f"the whole file ({total} lines)")
    system = (
        "You are a senior code reviewer doing a narrow, single-file defect review. You find "
        "bugs that a quick run would not show: timing, state, resource and edge-case defects. "
        "You never invent code that is not shown. " + _SEVERITY_RULES
    )
    parts = [f"FILE: {path}  (language: {lang}; showing {scope})"]
    if chunks > 1 and interface:
        parts.append("Signatures elsewhere in this file, for context only:\n" +
                     "\n".join(interface[:80]))
    parts.append("CODE:\n" + numbered)
    parts.append(_hazard_block(compact))
    parts.append(_output_rules(compact, multi_file=False))
    return [{"role": "system", "content": system}, {"role": "user", "content": "\n\n".join(parts)}]


def removal_messages(*, path: str, lang: str, numbered_old: str, references: list[str],
                     style: str) -> list[dict]:
    """T0 for a deleted file: what breaks now that it is gone."""
    compact = style == "compact"
    system = (
        "You are a senior code reviewer. A file was DELETED in this change. Decide what "
        "the deletion breaks: imports, calls, registrations, config or build entries, "
        "tests, and behaviour that other code relied on. " + _SEVERITY_RULES
    )
    refs = "\n".join(references) if references else "(no remaining references found by text search)"
    user = "\n\n".join([
        f"DELETED FILE: {path}  (language: {lang}; content before deletion, numbered)",
        numbered_old,
        "REMAINING REFERENCES in the repository (path:line| text):\n" + refs,
        "Report a finding for each remaining reference that is now broken. evidence is "
        "copied exactly from the referencing line and file is that referencing file; or, "
        "for lost behaviour, from a line of the deleted file with file set to the deleted "
        "path.",
        _hazard_block(compact),
        _output_rules(compact, multi_file=True),
    ])
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def t1_messages(*, cluster: list[str], sections: list[str], style: str) -> list[dict]:
    compact = style == "compact"
    system = (
        "You are a senior code reviewer checking the SEAMS between a few related files: how "
        "they call each other, share state, and depend on order. Single-file bugs were "
        "reviewed separately; report them only if they break another file. " + _SEVERITY_RULES
    )
    focus = (
        "Check especially: call sites vs definitions (arguments, return shape, None, units, "
        "sync/async), shared mutable state and who owns it, initialization and shutdown "
        "order, event/message names and payloads, file formats or paths one side writes and "
        "the other reads, error propagation across the boundary, and duplicated logic that "
        "has drifted apart."
    )
    user = "\n\n".join([
        "FILES IN THIS GROUP: " + ", ".join(cluster),
        *sections,
        focus,
        _hazard_block(compact),
        _output_rules(compact, multi_file=True),
    ])
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def repair_messages(previous: str) -> list[dict]:
    return [
        {"role": "system", "content": "You convert text into one valid JSON object."},
        {"role": "user", "content": (
            "Rewrite the review below as ONE valid JSON object with keys verdict, findings, "
            "not_checked. Keep only findings that have severity, hazard, line, evidence, "
            "problem, fix. Output JSON only.\n\n" + previous[:12000])},
    ]


def t2_brief(*, files: dict[str, dict], cluster_list: list[list[str]], open_findings: list[dict],
             interfaces: dict[str, list[str]]) -> str:
    """Instructions for the host (frontier) agent or a strong subagent doing T2."""
    lines = [
        "# Crosscheck T2: system review",
        "",
        "You are the systems integrator. T0 (per file) and T1 (per seam) reviews have run; "
        "their open findings are below. Do not repeat them. Look for what only shows up "
        "when the whole thing runs for real: startup and shutdown, a second run, real-size "
        "input, concurrent use, slow or absent network, another process holding the GPU or "
        "a file, Windows paths, a context window filling up, and recovery after a crash.",
        "",
        "## Changed files",
    ]
    for rel, meta in sorted(files.items()):
        lines.append(f"- {rel} ({meta.get('lines_changed', '?')} lines changed)")
    lines += ["", "## Related groups (T1 clusters)"]
    lines += [f"- {', '.join(c)}" for c in cluster_list] or ["- none"]
    lines += ["", "## Open findings from T0/T1"]
    if open_findings:
        for f in open_findings[:60]:
            lines.append(f"- [{f.get('severity')}] {f.get('file')}:{f.get('line')} "
                         f"{f.get('hazard')}: {f.get('problem')} (id {f.get('id')})")
    else:
        lines.append("- none")
    lines += ["", "## Interfaces (signatures)"]
    for rel, sigs in sorted(interfaces.items()):
        lines.append(f"### {rel}")
        lines += [f"    {s}" for s in sigs[:40]]
    lines += [
        "",
        "## Hazard lens",
        *[f"- {h}: {d}" for h, d in HAZARDS],
        "",
        "## What to return",
        "Open the files you need. Then produce ONE JSON object:",
        '{"verdict": "clean|issues", "findings": [{"severity", "hazard", "file", "line", '
        '"evidence", "problem", "fix"}], "rehearsals": ["a concrete real-use scenario to run '
        'before calling this done, e.g. two clients at once, cold start with the model not '
        'loaded, 10x input size, network drop mid-request"], "not_checked": [...]}',
        "Record it with crosscheck_record_review(tier='t2', ...). Then run the rehearsals and "
        "record them with crosscheck_record_verification.",
    ]
    return "\n".join(lines)
