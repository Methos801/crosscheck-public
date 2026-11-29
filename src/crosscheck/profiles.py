"""Model capability profiles.

A profile tells Crosscheck which review roles a model may take, how to prompt it,
and how much context to trust. User profiles (config `[[profiles]]`) are searched
before the built-ins below. Built-ins carry a `source`:

* owner-observation: the owner reported this from real use (not a benchmark).
* default-unverified: a conservative starting point. Run `crosscheck calibrate`.

Roles: t0 = single-file unit review, t1 = cross-file seam review, t2 = system review.
T2 defaults to the host (frontier) agent and is never assigned to a local model by
the built-ins.
"""
from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from . import config as cfgmod

BUILTIN_PROFILES: list[dict] = [
    {"match": ["*embed*", "*embedding*", "*rerank*", "*nomic*", "*whisper*", "*tts*"],
     "roles": [], "note": "not a chat model", "source": "default-unverified"},
    {"match": ["*bonsai*", "*ternary*", "*q1_0*", "*q2_0*", "*1bit*", "*1-bit*"],
     "roles": [], "note": "extreme quantization; enable only after calibration",
     "source": "default-unverified"},
    {"match": ["*ornith*35b*"], "tier": "mid", "roles": ["t0", "t1"], "priority": 85,
     "prompt_style": "structured", "context_cap": 65536,
     "note": "provisional developer-observed priority; calibrate on your own review corpus",
     "source": "owner-observation"},
    {"match": ["*qwen3.8*27b*"], "tier": "mid", "roles": ["t0", "t1"], "priority": 80,
     "prompt_style": "structured", "context_cap": 65536,
     "note": "provisional developer-observed priority; not a measured review-quality guarantee", "source": "owner-observation"},
    {"match": ["*coder*next*80b*", "*qwen3*coder*80b*"], "tier": "large", "roles": ["t0"],
     "priority": 70, "prompt_style": "structured", "context_cap": 65536,
     "note": "developer-observed finder profile; restrict to T0 until independently qualified",
     "source": "owner-observation"},
    {"match": ["*ornith*9b*"], "tier": "small", "roles": ["t0"], "priority": 60,
     "prompt_style": "compact", "context_cap": 32768,
     "note": "provisional small-model profile; independent review quality remains unmeasured",
     "source": "owner-observation"},
    {"match": ["*gemma-4*", "*gemma4*"], "tier": "small", "roles": ["t0"], "priority": 30,
     "prompt_style": "compact", "context_cap": 32768,
     "note": "provisional low-priority developer profile; recalibrate for the actual task",
     "source": "owner-observation"},
    {"match": ["*lfm2*a2b*"], "roles": [],
     "note": "~2B active parameters; enable only after calibration", "source": "default-unverified"},
    {"match": ["*coder*", "*devstral*", "*codestral*"], "tier": "mid", "roles": ["t0", "t1"],
     "priority": 65, "prompt_style": "structured", "context_cap": 65536,
     "source": "default-unverified"},
]

_PARAM = re.compile(r"(?<![a-z0-9])(?:a|e)?(\d+(?:\.\d+)?)b(?![a-z])", re.IGNORECASE)
_ACTIVE = re.compile(r"(?<![a-z0-9])a(\d+(?:\.\d+)?)b(?![a-z])", re.IGNORECASE)


def params_b(model_id: str) -> tuple[float | None, float | None]:
    """(total, active) billions inferred from the id, e.g. '35b-a3b' -> (35, 3)."""
    s = model_id.lower()
    active = _ACTIVE.search(s)
    totals = [float(m.group(1)) for m in _PARAM.finditer(s)
              if not m.group(0).lower().startswith("a")]
    total = max(totals) if totals else None
    return total, (float(active.group(1)) if active else None)


MIN_EFFECTIVE_B = 6.0  # below this a model gets no review roles unless a user profile says so


def _effective(total: float | None, active: float | None) -> float | None:
    return active * 3 if active else total  # MoE: weight active params up, not fully


def params_from_string(params: str | None) -> float | None:
    """LM Studio params_string: '4.2B', '27B', '64x1.3B' (experts x size -> unknown)."""
    if not params or "x" in params.lower():
        return None
    m = re.match(r"^\s*(\d+(?:\.\d+)?)\s*[bB]\s*$", params)
    return float(m.group(1)) if m else None


def _inferred(model_id: str, hint: float | None = None) -> dict:
    total, active = params_b(model_id)
    total = total if total is not None else hint
    effective = _effective(total, active)
    if effective is None:
        return {"tier": "unknown", "roles": ["t0"], "priority": 20, "prompt_style": "compact",
                "context_cap": 16384, "note": "size unknown from id", "source": "inferred"}
    if effective >= 20:
        return {"tier": "mid", "roles": ["t0", "t1"], "priority": 50,
                "prompt_style": "structured", "context_cap": 65536, "source": "inferred"}
    if effective >= 7:
        return {"tier": "small", "roles": ["t0"], "priority": 40, "prompt_style": "compact",
                "context_cap": 32768, "source": "inferred"}
    return {"tier": "micro", "roles": [], "priority": 0, "prompt_style": "compact",
            "context_cap": 16384, "note": "too small by inferred size", "source": "inferred"}


def calibration_path() -> Path:
    return cfgmod.home_dir() / "calibration.json"


def load_calibration() -> dict:
    path = calibration_path()
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def resolve(model_id: str, user_profiles: list[dict] | None = None,
            calibration: dict | None = None, params_hint: float | None = None) -> dict:
    mid = model_id.lower()
    base = {"tier": "unknown", "roles": [], "priority": 0, "prompt_style": "compact",
            "context_cap": 16384, "structured_output": "auto", "strip_thinking": True,
            "extra_body": {}, "note": "", "source": ""}
    chosen, from_user = None, False
    for prof in list(user_profiles or []) + BUILTIN_PROFILES:
        pats = prof.get("match", [])
        if isinstance(pats, str):
            pats = [pats]
        if any(fnmatch.fnmatch(mid, p.lower()) for p in pats):
            chosen = dict(prof)
            from_user = any(prof is u for u in (user_profiles or []))
            if from_user:
                chosen.setdefault("source", "user")
            break
    if chosen is None:
        chosen = _inferred(model_id, params_hint)
    if not from_user and chosen.get("roles"):
        # Size guard by parsed parameter count (never by substring: "-4bit" is not 4B).
        total, active = params_b(model_id)
        eff = _effective(total if total is not None else params_hint, active)
        if eff is not None and eff < MIN_EFFECTIVE_B:
            chosen["roles"] = []
            chosen["note"] = f"too small for review by default (~{eff:g}B effective)"
    merged = {**base, **{k: v for k, v in chosen.items() if k != "match"}}
    cal = (calibration or {}).get(model_id)
    if cal:
        merged["calibration"] = cal
        recall = cal.get("recall")
        if isinstance(recall, (int, float)) and not isinstance(recall, bool):
            merged["priority"] = int(merged.get("priority", 0) + round((recall - 0.5) * 40))
        noise = cal.get("false_alarms_on_clean")
        if isinstance(noise, int) and not isinstance(noise, bool):
            merged["priority"] = int(merged["priority"] - 8 * min(noise, 5))
    return merged
