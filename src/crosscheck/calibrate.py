"""Planted-defect calibration for a local model, in the spirit of "validate with planted
errors before trusting a worker".

The fixture has eight known defects. A model's T0 review is scored on recall (planted
defects found within 2 lines) and on confirmed findings that match no planted defect
(possible false positives; some may be real, so read them). Results go to
~/.crosscheck/calibration.json and raise or lower that model's routing priority.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from . import discovery, endpoint_state, findings, planner, profiles, slots
from .dispatch import CapacityError, Route
from .prompts import t0_messages, repair_messages

FIXTURE = '''import json
import threading
import urllib.request

_counter = 0
_history = []


def fetch(url):
    with urllib.request.urlopen(url) as resp:
        return json.loads(resp.read())


def add_tag(tag, tags=[]):
    tags.append(tag)
    return tags


def worker(n):
    global _counter
    for _ in range(n):
        _counter += 1


def run_workers(count, n):
    threads = [threading.Thread(target=worker, args=(n,)) for _ in range(count)]
    for t in threads:
        t.start()
    return _counter


def make_callbacks(names):
    callbacks = []
    for name in names:
        callbacks.append(lambda: print(name))
    return callbacks


def total(items):
    s = 0
    for i in range(len(items) - 1):
        s += items[i]
    return s


def save_state(path, state):
    try:
        with open(path, "w") as fh:
            json.dump(state, fh)
    except Exception:
        pass


def ask_model(client, question):
    _history.append({"role": "user", "content": question})
    reply = client.chat(messages=_history)
    _history.append({"role": "assistant", "content": reply})
    return reply
'''

# Careful code with no real defects. Confirmed blocker/major findings here are false
# alarms: a model that cries wolf on clean code makes the head adjudicate noise.
CLEAN_FIXTURE = '''import json
import os
import tempfile
import threading
import urllib.request

_lock = threading.Lock()
_counter = 0


def fetch(url, timeout=10):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read())


def add_tag(tag, tags=None):
    tags = [] if tags is None else list(tags)
    tags.append(tag)
    return tags


def bump(n):
    global _counter
    for _ in range(n):
        with _lock:
            _counter += 1


def run_workers(count, n):
    threads = [threading.Thread(target=bump, args=(n,)) for _ in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with _lock:
        return _counter


def total(items):
    return sum(items)


def save_state(path, state):
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
'''

# (primary hazard, line snippet, hazard ids that count as naming this defect). A hit needs
# the right line AND a matching hazard: "right place, wrong defect" is not recall.
PLANTED = [
    ("network", "with urllib.request.urlopen(url) as resp:", {"network"}),
    ("references-identity", "def add_tag(tag, tags=[]):",
     {"references-identity", "state-persistence"}),
    ("concurrency", "_counter += 1", {"concurrency"}),
    ("ordering-timing", "return _counter", {"ordering-timing", "concurrency"}),
    ("references-identity", "callbacks.append(lambda: print(name))", {"references-identity"}),
    ("bounds-scale", "for i in range(len(items) - 1):", {"bounds-scale"}),
    ("error-paths", "except Exception:", {"error-paths"}),
    ("context-limits", "reply = client.chat(messages=_history)",
     {"context-limits", "bounds-scale"}),
]


def _expected_lines() -> list[tuple[str, int]]:
    lines = FIXTURE.split("\n")
    out = []
    for hazard, snippet, _ in PLANTED:
        n = next(i for i, line in enumerate(lines, 1) if snippet in line)
        out.append((hazard, n))
    return out


def score(result: dict) -> dict:
    expected = _expected_lines()
    confirmed = [f for f in result["findings"] if f["severity"] != "unconfirmed"]
    hit = set()
    unmatched = []
    for f in confirmed:
        match = next((i for i, (_, line) in enumerate(expected)
                      if f.get("line") and abs(f["line"] - line) <= 2 and i not in hit
                      and f.get("hazard") in PLANTED[i][2]), None)
        if match is None:
            unmatched.append(f)
        else:
            hit.add(match)
    return {"recall": round(len(hit) / len(expected), 2), "found": len(hit),
            "planted": len(expected), "unmatched_confirmed": len(unmatched),
            "unconfirmed": sum(1 for f in result["findings"] if f["severity"] == "unconfirmed"),
            "missed": [PLANTED[i][0] + f" (line {expected[i][1]})"
                       for i in range(len(expected)) if i not in hit]}


def score_control(parsed: dict | None, lines: list[str] | None = None) -> dict:
    """Score the clean control. A reply that is not a valid review makes the trial
    invalid; it is never counted as "zero false alarms"."""
    lines = lines if lines is not None else CLEAN_FIXTURE.split("\n")
    if parsed is None or findings.envelope_problems(parsed):
        return {"false_alarms_on_clean": None, "control_valid": False}
    res = findings.normalize(parsed, {"clean.py": lines}, "clean.py")
    if res["dropped"]:
        return {"false_alarms_on_clean": None, "control_valid": False}
    return {"false_alarms_on_clean": sum(1 for f in res["findings"]
                                         if f["severity"] in ("blocker", "major")),
            "control_valid": True}


def run(cfg: dict, model: str | None = None, endpoint: str | None = None,
        thinking: str | None = None) -> list[dict]:
    env = discovery.env_snapshot()
    report = discovery.scan(cfg, env=env)
    ri = discovery.routes(report, cfg, "t0")
    candidates = ri["routes"]
    if model:
        # Allow calibrating a model the profiles exclude: that is the point of calibrating.
        # Only the named model is relaxed; every other model keeps its own profile.
        base = profiles.resolve(model, cfg.get("profiles", []))
        relaxed = {**cfg, "profiles": [{**base, "match": [model.lower()],
                                        "roles": sorted(set(base.get("roles", [])) | {"t0"}),
                                        "priority": max(int(base.get("priority", 0)), 1000)}]
                   + list(cfg.get("profiles", []))}
        candidates = [r for r in discovery.routes(report, relaxed, "t0")["routes"]
                      if r["model"] == model and (not endpoint or r["endpoint"] == endpoint)]
    elif endpoint:
        candidates = [r for r in candidates if r["endpoint"] == endpoint]
    results = []
    lines = FIXTURE.split("\n")
    for spec in candidates:
        if thinking:
            spec = {**spec, "thinking": thinking}
        route = Route(spec, env, float(cfg["routing"]["request_timeout_s"]),
                      int(cfg["routing"]["max_output_tokens"]))
        style = spec["profile"].get("prompt_style", "compact")
        msgs = t0_messages(path="fixture.py", lang="python",
                           numbered=planner.number_lines(lines), start=1, end=len(lines),
                           total=len(lines), chunk=1, chunks=1, interface=[], style=style)
        lease = slots.acquire(spec["base_url"], max(1, int(spec.get("max_parallel", 1))),
                              max(1, int(cfg["routing"].get("max_local_concurrent", 4))),
                              float(cfg["routing"].get("slot_wait_s", 45)) * 4)
        if lease is None:
            results.append({"model": spec["model"], "endpoint": spec["endpoint"],
                            "when": time.strftime("%Y-%m-%d %H:%M"),
                            "error": "no free local slot: other sessions are using the "
                                     "local models; calibrate later"})
            continue
        t = time.time()
        try:
            text = route.chat(msgs)
            parsed = findings.extract_json(text) or findings.extract_json(
                route.chat(repair_messages(text)))
            if parsed is None:
                raise ValueError("unparseable output")
            res = findings.normalize(parsed, {"fixture.py": lines}, "fixture.py")
            seconds = round(time.time() - t, 1)
            clean_lines = CLEAN_FIXTURE.split("\n")
            cmsgs = t0_messages(path="clean.py", lang="python",
                                numbered=planner.number_lines(clean_lines), start=1,
                                end=len(clean_lines), total=len(clean_lines), chunk=1,
                                chunks=1, interface=[], style=style)
            ctext = route.chat(cmsgs)
            control = score_control(findings.extract_json(ctext), clean_lines)
            sc = score(res) | {"seconds": seconds, "style": style, "thinking": route.thinking,
                               "planted_reply_valid": not findings.envelope_problems(parsed)}
            sc |= control
            endpoint_state.remember(spec["endpoint"], spec["model"], True)
        except CapacityError as exc:
            endpoint_state.remember(spec["endpoint"], spec["model"], False, str(exc))
            sc = {"error": f"no memory for this model: {exc}"}
        except Exception as exc:
            sc = {"error": f"{type(exc).__name__}: {exc}"}
        finally:
            lease.release()
        sc["model"], sc["endpoint"] = spec["model"], spec["endpoint"]
        sc["when"] = time.strftime("%Y-%m-%d %H:%M")
        results.append(sc)
    store = profiles.load_calibration()
    for sc in results:
        if "recall" in sc:
            store[sc["model"]] = {k: sc.get(k) for k in ("recall", "unmatched_confirmed",
                                                         "false_alarms_on_clean", "control_valid",
                                                         "planted_reply_valid", "unconfirmed",
                                                         "seconds", "when", "endpoint", "style",
                                                         "thinking")}
    path = profiles.calibration_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # mkstemp returns an OPEN handle; it must be closed before the rename, or Windows
        # refuses the replace with WinError 32.
        fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(store, fh, indent=2)
        for attempt in range(20):
            try:
                os.replace(name, path)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)
    except OSError as exc:
        for sc in results:
            sc["saved"] = f"not saved: {exc}"
    return results
