"""Core operations shared by the MCP server, the CLI and the hooks."""
from __future__ import annotations

import contextlib
import json
import os
import queue
import threading
import time
import uuid
from pathlib import Path

from . import config as cfgmod
from . import claim_verification, discovery, endpoint_state, findings, ledger, planner, prompts, runs, slots
from .dispatch import CapacityError, Route, RouteError

PROMPT_OVERHEAD_TOKENS = 1400


# ---------------------------------------------------------------- scope

def resolve_root(root: str | Path | None) -> Path:
    base = Path(root) if root else Path.cwd()
    found = planner.repo_root(base)
    if found is None:
        raise planner.GitError(f"{base} is not inside a git repository")
    return found


def start_session(root: Path, cfg: dict, session_id: str | None, reset: bool = False) -> dict:
    """Record what was already dirty at session start, so pre-existing edits by the
    human are not charged to the agent, and the HEAD to diff against.

    Idempotent: a second start for an existing session (a resume, a /clear, a repeated
    hook) keeps the original baseline, so unfinished work cannot be reclassified as
    pre-existing. Only reset=True replaces it, and that is recorded in the ledger."""
    sid = session_id or f"anon-{uuid.uuid4().hex[:8]}"
    existing = ledger.load_state(root).get("sessions", {}).get(sid)
    if existing and not reset:
        return {"session_id": sid, "head": existing.get("head"), "resumed": True,
                "preexisting_dirty": len(existing.get("dirty", {}))}
    entry = None
    if not reset:
        entry = _inherit_unfinished(root, cfg, sid)
    if entry is None:
        dirty = {rel: meta["hash"] for rel, meta in planner.changed_files(root, cfg).items()}
        entry = {"started": time.time(), "head": planner.head(root), "dirty": dirty,
                 "blocks": 0}
    result = {"session_id": sid, "head": entry["head"],
              "preexisting_dirty": len(entry["dirty"])}
    if entry.get("inherited_from"):
        result["inherited_from"] = entry["inherited_from"]

    def mutate(state):
        sessions = state.setdefault("sessions", {})
        if sid in sessions and not reset:  # another process started it meanwhile
            result.update(resumed=True, head=sessions[sid].get("head"))
            return
        sessions[sid] = entry
        # Keep the state file small: drop sessions older than 14 days.
        cutoff = time.time() - 14 * 86400
        for k in [k for k, v in state["sessions"].items() if v.get("started", 0) < cutoff]:
            del state["sessions"][k]

    ledger.update_state(root, mutate)
    if reset and existing:
        ledger.append(root, {"kind": "session-reset", "session": sid,
                             "previous_head": existing.get("head"), "head": entry["head"]})
    return result


INHERIT_WINDOW_S = 24 * 3600


def _inherit_unfinished(root: Path, cfg: dict, sid: str) -> dict | None:
    """A new session id (Claude Code /clear, a new chat, another agent) must not turn the
    previous session's unreviewed work into "pre-existing" edits. If the most recent
    session in the last 24 h has work in scope and its gate has not passed, the new
    session starts from that session's baseline instead of a fresh one."""
    sessions = ledger.load_state(root).get("sessions", {})
    recent = [(k, v) for k, v in sessions.items()
              if k != sid and time.time() - v.get("started", 0) < INHERIT_WINDOW_S]
    if not recent:
        return None
    prev_id, prev = max(recent, key=lambda kv: kv[1].get("started", 0))
    try:
        verdict = gate(root, cfg, prev_id)
    except Exception:
        verdict = {"decision": "BLOCK"}  # cannot tell: keep the work in scope
    if verdict.get("decision") in ("PASS", "SKIP"):
        return None
    return {"started": time.time(), "head": prev.get("head"), "dirty": dict(prev.get("dirty", {})),
            "blocks": 0, "inherited_from": prev_id}


def scope(root: Path, cfg: dict, session_id: str | None = None) -> dict:
    state = ledger.load_state(root)
    sessions = state.get("sessions", {})
    if session_id:
        if session_id not in sessions:
            raise ValueError("unknown session baseline: " + session_id)
        sid, sess = session_id, sessions[session_id]
    else:
        sid, sess = ledger.latest_session(state)
    base_commit = sess.get("head") if sess else None
    warnings: list[str] = []
    files = planner.changed_files(root, cfg, base_commit=base_commit, warnings=warnings)
    dirty = sess.get("dirty", {}) if sess else {}
    excluded = sorted(rel for rel, meta in files.items() if dirty.get(rel) == meta["hash"])
    for rel in excluded:
        files.pop(rel)
    return {"session_id": sid, "base_commit": base_commit, "files": files,
            "preexisting_unchanged": excluded, "has_session": bool(sess),
            "warnings": warnings}


def requirements(root: Path, cfg: dict, sc: dict) -> dict:
    gate = cfg["gate"]
    files = sc["files"]
    n = len(files)
    total = sum(m["lines_changed"] for m in files.values())
    small = n == 1 and total <= int(gate["small_change_max_lines"])
    cl = []
    if n >= int(gate["t1_min_files"]) and not small:
        live = sorted(r for r, m in files.items() if m.get("status") != "deleted")
        for members in planner.clusters(root, live):
            sub = {m: files[m]["hash"] for m in members}
            cl.append({"id": planner.composite_hash(sub), "files": members})
    t2 = (not small) and (n >= int(gate["t2_min_files"])
                          or total >= int(gate["t2_min_changed_lines"]))
    return {
        "file_count": n, "lines_changed": total, "small_change": small,
        "t0_files": sorted(files), "t1_clusters": cl, "t2_required": t2,
        "verification_required": bool(gate.get("require_verification", True)) and n > 0,
        "scope_hash": planner.composite_hash({r: m["hash"] for r, m in files.items()}),
    }


# ---------------------------------------------------------------- status

def _waived(recs: list[dict]) -> dict[str, dict]:
    out = {}
    for r in recs:
        if r.get("kind") == "resolution":
            out[r["finding_id"]] = r
    return out


def status(root: Path, cfg: dict, session_id: str | None = None) -> dict:
    sc = scope(root, cfg, session_id)
    req = requirements(root, cfg, sc)
    recs = ledger.records(root)
    blocking = set(cfg["gate"].get("blocking_severities", ["blocker", "major"]))
    resolutions = _waived(recs)
    files = sc["files"]
    reviews = [r for r in recs if r.get("kind") == "review"]

    def latest(pred):
        found = [r for r in reviews if pred(r)]
        return max(found, key=lambda r: r.get("ts", 0)) if found else None

    def matching_t2_ids(rec):
        return {r["id"] for r in reviews if r["tier"] == "t2" and r["subject"] == rec["subject"]}

    def open_of(rec, tier):
        # A second reviewer can add evidence on the same bytes. A clean second
        # opinion cannot dispose of the first reviewer's unresolved finding.
        matching = (r for r in reviews if r["tier"] == tier and r["subject"] == rec["subject"])
        unique = {f["id"]: f for r in matching for f in r.get("findings", [])
                  if f.get("severity") in blocking}
        out = []
        for f in unique.values():
            res = resolutions.get(f.get("id"))
            if res and res.get("status") in ("waived", "dismissed"):
                continue
            if tier == "t2" and res and res.get("status") == "fixed":
                continue
            out.append({**f, "tier": tier})
        return out

    missing, open_findings, unconfirmed = [], [], []
    t0_state = {}
    for rel in req["t0_files"]:
        h = files[rel]["hash"]
        rec = latest(lambda r: r.get("tier") == "t0" and r.get("subject", {}).get(rel) == h)
        if rec is None:
            t0_state[rel] = "missing"
            missing.append({"tier": "t0", "target": rel})
            continue
        of = open_of(rec, "t0")
        t0_state[rel] = "open-findings" if of else "ok"
        open_findings += of
        unconfirmed += [f for f in rec.get("findings", []) if f.get("severity") == "unconfirmed"]
    t1_state = {}
    for c in req["t1_clusters"]:
        rec = latest(lambda r: r.get("tier") == "t1" and r.get("subject_hash") == c["id"])
        if rec is None:
            t1_state[c["id"]] = "missing"
            missing.append({"tier": "t1", "target": c["id"], "files": c["files"]})
            continue
        of = open_of(rec, "t1")
        t1_state[c["id"]] = "open-findings" if of else "ok"
        open_findings += of
    t2_state = "not-required"
    if req["t2_required"]:
        current = {r: m["hash"] for r, m in files.items()}
        rec = latest(lambda r: r.get("tier") == "t2"
                     and r.get("subject_hash") == req["scope_hash"])
        stale_detail = ""
        if rec is None:
            # Narrow exception: same file set, and every file that changed since T2 is the
            # file of a T2 finding marked fixed against that T2 record (those files need a
            # fresh T0, enforced above). Any other edit makes T2 stale.
            cand = latest(lambda r: r.get("tier") == "t2"
                          and set(r.get("subject", {})) == set(current))
            if cand is not None:
                changed = {f for f, h in current.items() if cand["subject"].get(f) != h}
                eligible = matching_t2_ids(cand)
                fixed_files = {res.get("file") for res in resolutions.values()
                               if res.get("status") == "fixed"
                               and res.get("t2_record") in eligible}
                if changed <= fixed_files:
                    rec = cand
                else:
                    stale_detail = ("changed since T2 without a T2 fix: "
                                    + ", ".join(sorted(changed - fixed_files)))
            else:
                prev = latest(lambda r: r.get("tier") == "t2")
                if prev is not None:
                    stale_detail = "files added or removed since T2"
        if rec is None:
            t2_state = "stale" if stale_detail else "missing"
            missing.append({"tier": "t2", "target": "system", "detail": stale_detail})
        else:
            of = open_of(rec, "t2")
            # A T2 finding marked fixed must point at a file that changed since T2.
            matching_reviews = matching_t2_ids(rec)
            for res in resolutions.values():
                if res.get("status") == "fixed" and res.get("t2_record") in matching_reviews:
                    f_file = res.get("file")
                    if f_file and rec.get("subject", {}).get(f_file) == files.get(f_file, {}).get("hash"):
                        of.append({"id": res["finding_id"], "tier": "t2", "severity": "major",
                                   "problem": "marked fixed but the file has not changed since T2",
                                   "file": f_file})
            t2_state = "open-findings" if of else "ok"
            open_findings += of
    ver_state = "not-required"
    if req["verification_required"]:
        vrec = sorted((r for r in recs if r.get("kind") == "verification"
                       and r.get("subject_hash") == req["scope_hash"]),
                      key=lambda r: r.get("ts", 0))
        if not vrec:
            ver_state = "missing"
            missing.append({"tier": "verify", "target": "after the last change"})
        elif vrec[-1].get("outcome") != "pass":
            # Failed attempts are kept as history; only a pass with no later failure counts.
            ver_state = f"latest-{vrec[-1].get('outcome') or 'unrecorded'}"
            missing.append({"tier": "verify", "target": "after the last change",
                            "detail": f"latest verification outcome is "
                                      f"{vrec[-1].get('outcome') or 'not recorded'}"})
        else:
            ver_state = "ok"
    counts = {"dismissed_by_head": 0, "waived_by_user": 0, "fixed": 0}
    for res in resolutions.values():
        key = {"dismissed": "dismissed_by_head", "waived": "waived_by_user",
               "fixed": "fixed"}.get(res.get("status"))
        if key:
            counts[key] += 1
    return {"scope": sc, "requirements": req, "t0": t0_state, "t1": t1_state, "t2": t2_state,
            "verification": ver_state, "missing": missing, "open_findings": open_findings,
            "unconfirmed": unconfirmed, "resolutions": counts,
            "ledger": ledger.integrity(root),
            "dismissals": [{"finding": r["finding_id"], "file": r.get("file"),
                            "note": r.get("note")} for r in resolutions.values()
                           if r.get("status") == "dismissed"]}


def gate(root: Path, cfg: dict, session_id: str | None = None) -> dict:
    mode = cfg["gate"].get("mode", "enforce")
    if mode == "off":
        return {"decision": "SKIP", "reason": "gate mode is off"}
    st = status(root, cfg, session_id)
    problems = [f"scope: {w}" for w in st["scope"].get("warnings", [])]
    if not st["scope"]["files"] and not problems and not st["ledger"]["unreadable_lines"]:
        return {"decision": "PASS", "reason": "no code changed in scope", "status": st}
    for m in st["missing"]:
        if m["tier"] == "t0":
            problems.append(f"T0 unit review missing/stale: {m['target']}")
        elif m["tier"] == "t1":
            problems.append(f"T1 seam review missing: {', '.join(m['files'])}")
        elif m["tier"] == "t2":
            problems.append("T2 system review " + ("stale: " + m["detail"] if m.get("detail")
                                                   else "missing"))
        elif m.get("detail"):
            problems.append(f"verification: {m['detail']}; record a passing verification of "
                            "this exact code")
        else:
            problems.append("verification record missing after the last change "
                            "(what you ran, real-use scenarios, what was NOT exercised)")
    if st["ledger"]["unreadable_lines"]:
        problems.append(f"ledger has {st['ledger']['unreadable_lines']} unreadable line(s) in "
                        ".crosscheck/ledger.jsonl: records may be lost; preserve the file and "
                        "investigate before trusting this gate")
    for f in st["open_findings"][:25]:
        problems.append(f"open {f.get('tier')} {f.get('severity')} {f.get('file')}:"
                        f"{f.get('line')} [{f.get('id')}] {f.get('problem')}")
    decision = "PASS" if not problems else ("BLOCK" if mode == "enforce" else "WARN")
    return {"decision": decision, "problems": problems, "status": st,
            "next": next_actions(st) if problems else []}


def next_actions(st: dict) -> list[str]:
    acts = []
    tiers = {m["tier"] for m in st["missing"]}
    if "t0" in tiers:
        acts.append("Start T0 with the active session, run ID and owner token; for packets it delegates, run "
                    "cheap subagents with crosscheck_packet_prompt and record with "
                    "crosscheck_record_review.")
    if st["open_findings"]:
        acts.append("For each open finding: fix it (the file then needs a fresh T0), or "
                    "dismiss it with crosscheck_resolve(status='dismissed') and the concrete "
                    "reason it is wrong. Dismissals are listed in your final report. Only the "
                    "user can waive a real defect.")
    if "t1" in tiers:
        acts.append("Use the active session, run ID and owner token to start T1 for the missing seam groups.")
    if "t2" in tiers:
        acts.append("Do T2 yourself or with a strong subagent from crosscheck_t2_brief; "
                    "record with crosscheck_record_review(tier='t2').")
    if "verify" in tiers:
        acts.append("Run the real-use rehearsals, then crosscheck_record_verification with "
                    "commands, scenarios, results and not_exercised.")
    return acts


# ---------------------------------------------------------------- packets

def _budget(routes: list[dict], cfg: dict) -> int:
    share = float(cfg["routing"].get("packet_context_share", 0.4))
    cap = int(cfg["routing"].get("packet_max_tokens", 24000))
    if not routes:
        return min(cap, 12000)
    return max(min(min(int(r["context"] * share) - PROMPT_OVERHEAD_TOKENS for r in routes), cap),
               1500)


def t0_packets(root: Path, files: dict[str, dict], budget: int,
               ref: str | None = None) -> list[dict]:
    packets = []
    for rel in sorted(files):
        if files[rel].get("status") == "deleted":
            old = planner.old_text(root, ref, rel)
            for unit in planner.text_units(rel, old, budget):
                packets.append({"tier": "t0", "key": rel, "hash": files[rel]["hash"], "ref": ref,
                                "deleted": True, "unit": unit})
            continue
        for unit in planner.t0_units(root, rel, budget):
            packets.append({"tier": "t0", "key": rel, "unit": unit, "ref": ref,
                            "hash": files[rel]["hash"]})
    return packets


def _removal_messages(root: Path, packet: dict, style: str, budget: int):
    rel = packet["key"]
    lang = packet["unit"]["lang"]
    old = planner.old_text(root, packet.get("ref"), rel)
    old_lines = old.split("\n")
    start, end = packet["unit"]["start"], packet["unit"]["end"]
    refs, callers = planner.removal_references(root, rel, old, lang)
    if not packet["hash"].endswith(":" + planner.composite_hash(callers)):
        raise planner.StaleInput("callers changed before deletion packet was built")
    msgs = prompts.removal_messages(path=rel, lang=lang,
                                    numbered_old=planner.number_lines(old_lines[start - 1:end], start),
                                    references=refs, style=style)
    lines = {rel: old_lines}
    for f in callers:
        if f not in lines and len(lines) < 12:
            try:
                lines[f] = planner.read_text(planner.safe_path(root, f), callers[f]).split("\n")
            except (OSError, ValueError):
                pass
    return msgs, lines


def _t0_messages(root: Path, packet: dict, style: str) -> tuple[list[dict], dict[str, list[str]]]:
    u = packet["unit"]
    text = planner.read_text(planner.safe_path(root, u["file"]), packet["hash"])
    lines = text.split("\n")
    seg = lines[u["start"] - 1:u["end"]]
    msgs = prompts.t0_messages(
        path=u["file"], lang=u["lang"], numbered=planner.number_lines(seg, u["start"]),
        start=u["start"], end=u["end"], total=len(lines), chunk=u["chunk"],
        chunks=u["chunks"], interface=planner.interface(text, u["lang"]) if u["chunks"] > 1 else [],
        style=style)
    return msgs, {u["file"]: lines}


def _t1_messages(root: Path, members: list[str], budget: int, style: str, subject):
    texts = {m: planner.read_text(planner.safe_path(root, m), subject[m]) for m in members}
    langs = {m: planner.LANG.get(Path(m).suffix.lower(), "text") for m in members}
    full = sum(planner.tokens(t) for t in texts.values())
    sections = []
    if full <= budget:
        for m in members:
            sections.append(f"FILE: {m} ({langs[m]})\n" +
                            planner.number_lines(texts[m].split("\n")))
    else:
        raise ValueError("complete seam exceeds local context; delegate to a reviewer with sufficient capacity")
    msgs = prompts.t1_messages(cluster=members, sections=sections, style=style)
    return msgs, {m: texts[m].split("\n") for m in members}


def packet_messages(root: Path, packet: dict, style: str, budget: int):
    if packet["tier"] == "t0" and packet.get("deleted"):
        return _removal_messages(root, packet, style, budget)
    if packet["tier"] == "t0":
        return _t0_messages(root, packet, style)
    return _t1_messages(root, packet["files"], budget, style, packet["subject"])


# ---------------------------------------------------------------- running

class Job:
    def __init__(self, tier: str):
        self.id = uuid.uuid4().hex[:10]
        self.tier = tier
        self.started = time.time()
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.events: list[str] = []
        self.recorded: list[dict] = []
        self.delegated: list[dict] = []
        self.waiting: dict[str, list[str]] = {}
        self.stale: list[str] = []
        self.errors: list[str] = []
        self.waiting = {}
        self.total = 0
        self.finished = 0
        self.permission_requests = []
        self.routes: list[str] = []
        self.changed = threading.Condition(self.lock)
        self.announced = 0  # delegations already returned by a status poll

    def delegate(self, item: dict):
        with self.changed:
            self.delegated.append(item)
            self.changed.notify_all()

    def wait(self, timeout: float) -> None:
        """Wait until the job is done or delegates packets not yet announced, so the host
        can start its subagents while local review is still running."""
        deadline = time.monotonic() + max(0.0, timeout)
        with self.changed:
            while not self.done.is_set() and len(self.delegated) <= self.announced:
                left = deadline - time.monotonic()
                if left <= 0:
                    return
                self.changed.wait(min(left, 0.5))

    def finish_job(self):
        with self.changed:
            self.done.set()
            self.changed.notify_all()

    def log(self, msg: str):
        with self.lock:
            self.events.append(f"{time.time() - self.started:6.1f}s {msg}")

    def summary(self) -> dict:
        with self.lock:
            new = self.delegated[self.announced:]
            self.announced = len(self.delegated)
            return {
                "job_id": self.id, "tier": self.tier, "done": self.done.is_set(),
                "packets_total": self.total, "packets_finished": self.finished,
                "routes": list(self.routes), "permission_requests": list(self.permission_requests),
                "recorded": [{"target": r["target"], "verdict": r["verdict"],
                              "findings": [{k: f[k] for k in ("id", "severity", "file", "line",
                                                               "hazard", "problem", "fix",
                                                               "verification") if k in f}
                                           for f in r["findings"]]}
                             for r in self.recorded],
                "delegated": list(self.delegated), "new_delegated": list(new),
                "billing": {"default": "existing host usage pool", "api_authorized": False,
                            "if_unknown_or_metered": "ask_user", "scope": "this job only",
                            "required_quote": ["provider", "exact model and effort", "packet list",
                                               "maximum total charge including retries", "credential names"]} if self.delegated else None,
                "waiting": dict(self.waiting), "stale": list(self.stale),
                "errors": list(self.errors[-10:]), "events": list(self.events[-15:]),
                "elapsed_s": round(time.time() - self.started, 1),
            }


def _targets(root: Path, st: dict, tier: str,
             only: list[str] | None, job: Job) -> tuple[dict, list[dict], str | None]:
    files = st["scope"]["files"]
    ref = planner.base_ref(root, st["scope"]["base_commit"])
    if tier == "t0":
        if only:  # explicit request: review these even if already reviewed
            wanted = [w.replace("\\", "/") for w in only if w.replace("\\", "/") in files]
        else:
            wanted = [m["target"] for m in st["missing"] if m["tier"] == "t0"]
        return files, [{"file": w} for w in sorted(set(wanted))], ref
    clusters = st["requirements"]["t1_clusters"]
    if only:
        clusters = [c for c in clusters if set(only) & set(c["files"])]
    else:
        clusters = [c for c in clusters if st["t1"].get(c["id"]) == "missing"]
    ready = []
    for cluster in clusters:
        missing = [f for f in cluster["files"] if st["t0"].get(f) != "ok"]
        if missing:
            job.waiting[cluster["id"]] = missing
        else:
            ready.append(cluster)
    return files, ready, ref


def run(root: Path, cfg: dict, tier: str, *, session_id: str | None = None,
        only: list[str] | None = None, job: Job | None = None,
        report: dict | None = None, env: dict | None = None, inference: str = "auto") -> Job:
    job = job or Job(tier)
    try:
        state = status(root, cfg, session_id)
        session_id = state["scope"]["session_id"]
        if not os.environ.get("CROSSCHECK_WORKER_ID"):
            from . import runs
            if os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID") or runs.has_turn(session_id):
                raise ValueError("host-managed review needs an active owned worker")
        _run(root, cfg, state, tier, session_id, only, job, report, env, inference)
    except Exception as exc:  # never leave a job hanging
        job.errors.append(f"{type(exc).__name__}: {exc}")
    finally:
        job.finish_job()
    return job


def _run(root, cfg, state, tier, session_id, only, job, report, env, inference):
    files, targets, ref = _targets(root, state, tier, only, job)
    limit = max(1, int(cfg["routing"].get("review_batch_size", 12)))
    if len(targets) > limit:
        job.waiting["next_batch"] = [t.get("file") or t["id"] for t in targets[limit:]]
        targets = targets[:limit]
    if not targets:
        job.log("nothing to review")
        return
    if inference not in ("auto", "host"):
        raise ValueError("inference must be auto or host")
    specs = []
    if inference == "auto":
        env = discovery.env_snapshot(cfg) if env is None else env
        report = discovery.scan(cfg, env=env) if report is None else report
        job.permission_requests = [e["permission_request"] for e in report.get("endpoints", [])
                                   if e.get("permission_request")]
        specs = discovery.routes(report, cfg, tier)["routes"]
    budget = _budget(specs, cfg)
    if tier == "t0":
        packets = t0_packets(root, {t["file"]: files[t["file"]] for t in targets}, budget, ref)
    else:
        packets = [{"tier": "t1", "session": session_id, "key": c["id"], "files": c["files"], "ref": ref,
                    "hash": c["id"], "subject": {f: files[f]["hash"] for f in c["files"]}} for c in targets]
    job.total = len(packets)
    if not specs:
        for p in _whole_targets(packets):
            job.delegate(_delegation(p, "user requested host inference" if inference == "host"
                                         else "no local route for " + tier))
        job.finished = job.total
        job.log("review packets handed to the host")
        return
    timeout = float(cfg["routing"].get("request_timeout_s", 420))
    max_tokens = int(cfg["routing"].get("max_output_tokens", 2048))
    routing = cfg["routing"]
    machine_cap = max(1, int(routing.get("max_local_concurrent", 4)))
    # Threads per route, best route first, never more in total than the machine cap: this
    # job's own threads then never wait on each other for a slot.
    lanes, left = [], machine_cap
    for s in specs:
        n = min(max(1, int(s.get("max_parallel", 1))), left)
        if n <= 0:
            break
        lanes.append((Route(s, env, timeout, max_tokens), n))
        left -= n
    routes = [r for r, _ in lanes]
    job.routes = [f"{r.name} ({r.spec['status']}, ctx {r.spec['context']}, x{n})"
                  for r, n in lanes]
    job.log("routes: " + "; ".join(job.routes))
    packets, overflow = split_packets(packets, sum(n for _, n in lanes), routing)
    if overflow:
        for p in _whole_targets(overflow):
            job.delegate(_delegation(p, "overflow: local review is at capacity; "
                                        "give this to a host subagent now"))
        with job.lock:
            job.finished += len(overflow)
        job.log(f"{len(_whole_targets(overflow))} target(s) delegated up front; "
                f"{len(_whole_targets(packets))} kept local")
    if not packets:
        return
    normal_wait = float(routing.get("slot_wait_s", 45))

    work: queue.Queue = queue.Queue()
    for p in packets:
        p["tried"] = set()
        work.put(p)
    outstanding = [len(packets)]
    olock = job.lock
    partial: dict[str, list] = {}
    plock = threading.Lock()
    given_up: set[str] = set()

    def finish(packet, result=None, reason=None):
        with olock:
            outstanding[0] -= 1
            job.finished += 1
        if result is None:
            with plock:  # one delegation per target, even if several chunks fail
                first = packet["key"] not in given_up
                given_up.add(packet["key"])
                partial.pop(packet["key"], None)
            if first:
                job.delegate(_delegation(packet, reason or "failed"))
            return
        with plock:
            if packet["key"] in given_up:
                return  # another chunk of this file was handed to the host
            partial.setdefault(packet["key"], []).append((packet, result))
            group = partial[packet["key"]]
            need = packet["unit"]["chunks"] if packet["tier"] == "t0" else 1
            if len(group) < need:
                return
            del partial[packet["key"]]
        try:
            _record_local(root, cfg, tier, packet, group, files, job)
        except Exception as exc:  # noqa: BLE001 - e.g. ledger lock timeout; keep the job alive
            job.errors.append(f"could not record {packet['key']}: {type(exc).__name__}: {exc}")
            job.delegate(_delegation(packet, "local review done but could not be recorded: "
                                             f"{type(exc).__name__}"))

    def worker(route: Route):
        slot_wait = normal_wait
        while True:
            with olock:
                if outstanding[0] <= 0:
                    return
            try:
                packet = work.get(timeout=0.5)
            except queue.Empty:
                continue
            if route.dead or route.name in packet["tried"]:
                live = [r for r in routes if not r.dead and r.name not in packet["tried"]]
                if live:
                    work.put(packet)
                    if route.dead:
                        return
                    time.sleep(0.2)
                    continue
                finish(packet, reason="every local route failed or was tried")
                continue
            packet["tried"].add(route.name)
            try:
                lease = slots.acquire(route.spec["base_url"],
                                      max(1, int(route.spec.get("max_parallel", 1))),
                                      machine_cap, slot_wait)
            except (OSError, TimeoutError, ValueError) as exc:
                finish(packet, reason=f"slot acquisition failed: {type(exc).__name__}")
                continue
            if lease is None:
                slot_wait = min(slot_wait, 2.0)  # don't make every packet wait
                job.log(f"{route.name}: no free local slot (other sessions are reviewing)")
                if any(not r.dead and r.name not in packet["tried"] for r in routes):
                    work.put(packet)
                else:
                    finish(packet, reason="local review slots busy (other sessions); "
                                          "give this to a host subagent")
                continue
            slot_wait = normal_wait
            reviewed = None
            try:
                style = route.spec["profile"].get("prompt_style", "compact")
                try:
                    if packet.get("unit", {}).get("oversized_line"):
                        raise ValueError("one source line exceeds the local packet budget; delegate the whole file")
                    msgs, lines = packet_messages(root, packet, style, budget)
                    if _fresh_subject(root, packet, cfg) is None:
                        with olock:
                            outstanding[0] -= 1
                            job.finished += 1
                        with job.lock:
                            job.stale.append(packet["key"])
                        continue
                    text = route.chat(msgs)
                    parsed = findings.extract_json(text)
                    if parsed is None or findings.envelope_problems(parsed):
                        parsed = findings.extract_json(route.chat(prompts.repair_messages(text)))
                    if parsed is None:
                        raise ValueError("unparseable output after one repair")
                    bad = findings.envelope_problems(parsed)
                    if bad:
                        raise ValueError("invalid review: " + "; ".join(bad))
                    default = (packet["unit"]["file"] if packet["tier"] == "t0"
                               and not packet.get("deleted") else None)
                    result = findings.normalize(parsed, lines, default)
                    if result["dropped"]:
                        raise ValueError(f"invalid review: {result['dropped']} malformed finding(s)")
                    if (route.spec["profile"].get("verify_findings") is True and default
                            and packet["unit"]["chunks"] == 1):
                        claim_verification.annotate(result["findings"], lines)
                    result["reviewer"] = route.name
                    with job.lock:
                        route.failures = 0
                    job.log(f"{route.name} finished {packet['key']}"
                            + (f" part {packet['unit']['chunk']}" if packet["tier"] == "t0"
                               and packet["unit"]["chunks"] > 1 else ""))
                    reviewed = result
                except planner.StaleInput:
                    with job.lock:
                        outstanding[0] -= 1
                        job.finished += 1
                        job.stale.append(packet["key"])
                except CapacityError as exc:
                    with job.lock:
                        route.dead = True
                        job.errors.append(str(exc)[:300])
                    job.log(f"route {route.name} has no memory for this model; dropped")
                    endpoint_state.remember(route.spec["endpoint"], route.spec["model"], False, str(exc))
                    work.put(packet)
                except RouteError as exc:
                    with job.lock:
                        route.failures += 1
                        job.errors.append(str(exc)[:300])
                        if route.failures >= 2:
                            route.dead = True
                    if route.dead:
                        job.log(f"route {route.name} marked dead")
                    work.put(packet)
                except Exception as exc:  # noqa: BLE001 - any failure must not lose the packet
                    # Bad output (ValueError), I/O, or anything a strange reply triggers. A
                    # worker that died here would leave its packet unfinished and the job
                    # waiting for it forever.
                    with job.lock:
                        job.errors.append(f"{route.name} {packet['key']}: "
                                          f"{type(exc).__name__}: {exc}")
                    if any(not r.dead and r.name not in packet["tried"] for r in routes):
                        work.put(packet)
                    else:
                        finish(packet, reason=f"bad output: {type(exc).__name__}: {exc}")
            finally:
                lease.release()
            if reviewed is not None:  # record after the slot is free; never inside the try
                finish(packet, reviewed)

    threads = []
    for r, n in lanes:
        for _ in range(n):
            t = threading.Thread(target=worker, args=(r,), daemon=True)
            t.start()
            threads.append(t)
    for t in threads:
        t.join()
    used = {m for rec in job.recorded for m in rec.get("reviewer", {}).get("models", [])}
    for r in routes:
        if r.name in used:
            endpoint_state.remember(r.spec["endpoint"], r.spec["model"], True)


def _size(packet: dict) -> int:
    if packet["tier"] == "t0":
        u = packet["unit"]
        return max(1, int(u.get("end", 0)) - int(u.get("start", 1)) + 1)
    return 400 * max(1, len(packet["files"]))


def concurrency_report(cfg: dict) -> dict:
    """The machine-wide caps and how many slots are held right now, by any process."""
    r = cfg["routing"]
    cap = max(1, int(r.get("max_local_concurrent", 4)))
    return {"max_local_concurrent": cap,
            "max_parallel_per_endpoint": int(r.get("max_parallel_per_endpoint", 2)),
            "hybrid": r.get("hybrid", "split"),
            "slots_in_use": slots.in_use(total=cap)["machine"]}


def _whole_targets(packets: list[dict]) -> list[dict]:
    """First packet of each target (a file's chunks share one key)."""
    seen, out = set(), []
    for p in packets:
        if p["key"] not in seen:
            seen.add(p["key"])
            out.append(p)
    return out


def split_packets(packets: list[dict], lanes: int, routing: dict) -> tuple[list, list]:
    """Hybrid split. Local review keeps what its lanes can clear in about
    local_packets_per_slot rounds; the rest goes to host subagents at once, so cloud
    subagents (Codex Terra/Luna, Claude haiku) work in parallel with the local models
    instead of only after they fail. Smallest targets stay local (local context is
    small and big files need several chunks); a file's chunks are never split up."""
    if routing.get("hybrid", "split") != "split" or lanes <= 0:
        return packets, []
    keep = lanes * max(1, int(routing.get("local_packets_per_slot", 2)))
    if len(packets) <= keep:
        return packets, []
    groups: dict[str, list[dict]] = {}
    for p in packets:
        groups.setdefault(p["key"], []).append(p)
    order = sorted(groups, key=lambda k: (sum(_size(p) for p in groups[k]), k))
    local, over = [], []
    for k in order:
        if not local or len(local) + len(groups[k]) <= keep:
            local += groups[k]
        else:
            over += groups[k]
    return local, over


def _delegation(packet: dict, reason: str) -> dict:
    """What the host needs to hand one target to a subagent. The host's packet prompt
    always carries the whole file, so chunk ranges are not reported."""
    if packet["tier"] == "t0":
        u = packet["unit"]
        small = int(u.get("chunks", 1)) == 1 and int(u.get("end", 0)) <= 250
        return {"tier": "t0", "file": u["file"], "reason": reason, "fingerprint": packet.get("hash"),
                "suggested_agent": "crosscheck_unit_luna" if small else "crosscheck_unit"}
    return {"tier": "t1", "cluster_id": packet["key"], "files": packet["files"],
            "reason": reason, "fingerprint": packet.get("hash"), "suggested_agent": "crosscheck_seam"}


def _fresh_subject(root, packet, cfg):
    tier = packet["tier"]
    ref = packet.get("ref")
    try:
        if tier == "t0":
            rel = packet["unit"]["file"]
            now = planner.fingerprint(root, rel, ref)
            subject = {rel: now}
            target = rel
            fresh = now == packet["hash"]
        else:
            subject = {m: planner.fingerprint(root, m, ref) for m in packet["files"]}
            target = packet["key"]
            states = status(root, cfg, packet.get("session"))["t0"]
            fresh = (planner.composite_hash(subject) == packet["hash"]
                     and all(states.get(f) == "ok" for f in subject))
    except ValueError:
        fresh = False
    if not fresh:
        return None
    return subject


def _record_local(root, cfg, tier, packet, group, files, job):
    target = packet["key"]
    subject = _fresh_subject(root, packet, cfg)
    if subject is None:
        with job.lock:
            job.stale.append(packet["key"])
        job.log(f"{packet['key']} changed during review; result discarded")
        return
    merged_findings, not_checked, reviewers = [], [], []
    for _, res in group:
        merged_findings += res["findings"]
        not_checked += res.get("not_checked", [])
        reviewers.append(res["reviewer"])
    dedup = {f["id"]: f for f in merged_findings}
    confirmed = [f for f in dedup.values() if f["severity"] != "unconfirmed"]
    rec = ledger.append(root, {
        "kind": "review", "tier": tier, "subject": subject,
        "subject_hash": planner.composite_hash(subject) if tier == "t1" else subject[target],
        "target": target, "verdict": "issues" if confirmed else "clean",
        "findings": list(dedup.values()), "not_checked": not_checked[:20],
        "reviewer": {"type": "local", "models": sorted(set(reviewers))},
    })
    with job.lock:
        job.recorded.append(rec)


# ---------------------------------------------------------------- host-side records

def _issue_ticket(root: Path, tier: str, subject: dict[str, str], session: str | None,
                  evidence_files: list[str] | None = None, run_id: str | None = None) -> str:
    """A review ticket pins what the reviewer is shown. Results are credited only if every
    file still has the fingerprint it had when the ticket was issued."""
    ticket = uuid.uuid4().hex[:12]
    ledger.append(root, {"kind": "ticket", "ticket": ticket, "tier": tier,
                         "subject": subject, "subject_hash": planner.composite_hash(subject),
                         "session": session, "run_id": run_id, "evidence_files": evidence_files or []})
    return ticket


def _authorize_ticket(root, session, run_id, owner_token):
    if run_id:
        runs.authorize(run_id, root, session, owner_token or "")
    elif runs.has_turn(session):
        raise ValueError("managed delegation requires its active run and owner credential")


def packet_prompt(root: Path, cfg: dict, tier: str, target: str, style: str = "structured",
                  session_id: str | None = None, run_id: str | None = None,
                  owner_token: str | None = None) -> dict:
    """The exact prompt a host subagent should answer for a delegated packet, with the
    ticket to record its answer under."""
    sc = scope(root, cfg, session_id)
    _authorize_ticket(root, sc["session_id"], run_id, owner_token)
    files = sc["files"]
    ref = planner.base_ref(root, sc["base_commit"])
    budget = int(cfg["routing"].get("packet_max_tokens", 24000))
    target = (target or "").replace("\\", "/")
    if tier == "t0":
        planner.safe_path(root, target)  # rejects escapes and symlinks before anything else
        if target not in files:
            raise ValueError(f"{target} is not a changed file in scope")
        packets = t0_packets(root, {target: files[target]}, budget, ref)
        packet = packets[0]
        if len(packets) > 1:  # host subagents get the whole file in one packet
            packet["unit"] = {**packet["unit"], "end": packets[-1]["unit"]["end"],
                              "chunks": 1, "chunk": 1}
        msgs, lines = packet_messages(root, packet, style, budget)
        subject = {target: files[target]["hash"]}
    elif tier == "t1":
        req = requirements(root, cfg, sc)
        match = [c for c in req["t1_clusters"] if c["id"] == target or target in c["files"]]
        if not match:
            raise ValueError(f"no T1 cluster matches {target}")
        states = status(root, cfg, sc["session_id"])["t0"]
        waiting = [f for f in match[0]["files"] if states.get(f) != "ok"]
        if waiting:
            raise ValueError("T1 waiting on current T0 review: " + ", ".join(waiting))
        packet = {"tier": "t1", "files": match[0]["files"], "key": match[0]["id"], "ref": ref,
                  "subject": {f: files[f]["hash"] for f in match[0]["files"]}}
        full_budget = sum(planner.tokens(planner.read_text(planner.safe_path(root, f), h))
                          for f, h in packet["subject"].items())
        msgs, lines = packet_messages(root, packet, style, max(budget, full_budget))
        subject = {m: files[m]["hash"] for m in match[0]["files"]}
    else:
        raise ValueError("packets are t0 or t1; use t2_brief for T2")
    extra = sorted(set(lines) - set(subject))
    with (runs.active_owner(run_id) if run_id else contextlib.nullcontext()):
        ticket = _issue_ticket(root, tier, subject, sc["session_id"], extra, run_id)
        prompt = "\n\n".join(f"[{m['role'].upper()}]\n{m['content']}" for m in msgs)
        from . import recovery
        recovery.retain_packet(root, sc["session_id"], ticket, prompt)
        return {"ticket": ticket, "tier": tier, "files": sorted(subject), "prompt": prompt}


def _evidence_lines(root: Path, subject: dict[str, str], ref: str | None,
                    extra: list[str]) -> dict[str, list[str]]:
    lines = {}
    for f, fp in subject.items():
        if str(fp).startswith("deleted:"):
            lines[f] = planner.old_text(root, ref, f).split("\n")
        else:
            lines[f] = planner.read_text(planner.safe_path(root, f), fp).split("\n")
    for f in extra:
        try:
            lines.setdefault(f, planner.read_text(planner.safe_path(root, f)).split("\n"))
        except (OSError, ValueError):
            pass
    return lines


def record_review(root: Path, cfg: dict, tier: str, result: str | dict, reviewer: str,
                  ticket: str | None = None, files: list[str] | None = None,
                  session_id: str | None = None) -> dict:
    if tier not in ("t0", "t1", "t2"):
        raise ValueError("tier must be t0, t1 or t2")
    if not ticket:
        raise ValueError("a ticket is required: get one from packet_prompt (t0/t1) or "
                         "t2_brief (t2) before the review starts")
    recs = ledger.records(root)
    issued = next((r for r in recs if r.get("kind") == "ticket" and r.get("ticket") == ticket),
                  None)
    if issued is None:
        raise ValueError(f"unknown ticket {ticket}")
    if issued.get("tier") != tier:
        raise ValueError(f"ticket {ticket} was issued for {issued.get('tier')}, not {tier}")
    if tier == "t1":
        state = status(root, cfg, issued.get("session"))["t0"]
        if any(state.get(f) != "ok" for f in issued["subject"]):
            raise ValueError("T1 waiting on current member reviews")
    if any(r.get("kind") == "review" and r.get("ticket") == ticket for r in recs):
        raise ValueError(f"ticket {ticket} was already used; get a new packet")
    subject = issued["subject"]
    if files is not None and sorted(f.replace("\\", "/") for f in files) != sorted(subject):
        raise ValueError("files do not match the ticket")
    sc = scope(root, cfg, session_id or issued.get("session"))
    ref = planner.base_ref(root, sc["base_commit"])
    changed = []
    for f, fp in subject.items():
        try:
            if planner.fingerprint(root, f, ref) != fp:
                changed.append(f)
        except ValueError:
            changed.append(f)
    if tier == "t2":
        current = {r: m["hash"] for r, m in sc["files"].items()}
        if current != subject:
            changed = sorted(set(changed) | (set(current) ^ set(subject)))
    if changed:
        raise ValueError(f"stale ticket: {', '.join(sorted(changed))} changed since the "
                         "review was issued; get a new packet and review again")
    raw = result if isinstance(result, dict) else findings.extract_json(result)
    bad = findings.envelope_problems(raw)
    if bad:
        raise ValueError("not a valid review: " + "; ".join(bad))
    lines = _evidence_lines(root, subject, ref, issued.get("evidence_files", []))
    default = next(iter(subject)) if tier == "t0" and not str(
        next(iter(subject.values()))).startswith("deleted:") else None
    norm = findings.normalize(raw, lines, default)
    if norm["dropped"]:
        raise ValueError(f"not a valid review: {norm['dropped']} malformed finding(s) "
                         "(each needs severity, hazard, line, evidence, problem, fix)")
    target = next(iter(subject)) if tier == "t0" else (
        "system" if tier == "t2" else planner.composite_hash(subject))
    owner = issued.get("run_id")
    if not owner and tier == "t2" and runs.has_turn(issued.get("session")):
        raise ValueError("this system ticket has no owner; request a new brief with the active run and owner credential")
    with (runs.active_owner(owner) if owner else contextlib.nullcontext()):
        rec = ledger.append(root, {
            "kind": "review", "tier": tier, "subject": subject, "ticket": ticket,
            "subject_hash": (planner.composite_hash(subject) if tier != "t0" else subject[target]),
            "target": target, "verdict": norm["verdict"], "findings": norm["findings"],
            "not_checked": norm["not_checked"], "rehearsals": norm.get("rehearsals", []),
            "reviewer": {"type": "host", "name": reviewer},
        })
    return {"recorded": rec["id"], "tier": tier, "target": target, "verdict": norm["verdict"],
            "findings": len(norm["findings"]),
            "unconfirmed": sum(1 for f in norm["findings"] if f["severity"] == "unconfirmed"),
            "rehearsals": norm.get("rehearsals", [])}


OUTCOMES = ("pass", "fail", "not-run")


def _nonblank(items) -> list[str]:
    return [str(x).strip() for x in (items or []) if str(x).strip()]


def record_verification(root: Path, cfg: dict, *, outcome: str, commands: list[str],
                        scenarios: list[str], results: str, not_exercised: list[str],
                        session_id: str | None = None) -> dict:
    """Failed and not-run attempts are kept as history. Only the latest record for the
    exact current code counts, and only if its outcome is pass."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {', '.join(OUTCOMES)}")
    commands, scenarios, not_exercised = (_nonblank(commands), _nonblank(scenarios),
                                          _nonblank(not_exercised))
    if not commands:
        raise ValueError("commands: list what you actually ran")
    if not scenarios:
        raise ValueError("scenarios: name the real-use scenarios you exercised")
    if not (results or "").strip():
        raise ValueError("results: say what happened")
    if not not_exercised:
        raise ValueError("not_exercised: say what you did NOT exercise (there is always "
                         "something); 'nothing' is not accepted")
    if any(x.lower() in ("nothing", "none", "n/a") for x in not_exercised):
        raise ValueError("not_exercised cannot be 'nothing'")
    sc = scope(root, cfg, session_id)
    subject = {r: m["hash"] for r, m in sc["files"].items()}
    rec = ledger.append(root, {
        "kind": "verification", "outcome": outcome, "subject": subject,
        "subject_hash": planner.composite_hash(subject), "commands": commands[:40],
        "scenarios": scenarios[:40], "results": results.strip()[:4000],
        "not_exercised": not_exercised[:40],
    })
    return {"recorded": rec["id"], "outcome": outcome, "covers_files": len(subject)}


def resolve(root: Path, cfg: dict, finding_id: str, status_: str, note: str,
            user_approved: bool = False) -> dict:
    if status_ not in ("fixed", "waived", "dismissed"):
        raise ValueError("status must be fixed, dismissed or waived")
    if status_ == "waived" and not user_approved:
        raise ValueError("only the user can waive a real defect: pass user_approved=true and "
                         "quote the user's instruction in note")
    if status_ == "dismissed" and len(note.strip()) < 25:
        raise ValueError("dismissing a finding needs the concrete reason it is wrong "
                         "(what in the code already prevents it), at least 25 characters")
    recs = ledger.records(root)
    hit = None
    for r in reversed(recs):
        for f in r.get("findings", []) if r.get("kind") == "review" else []:
            if f.get("id") == finding_id:
                hit = (r, f)
                break
        if hit:
            break
    if not hit:
        raise ValueError(f"finding {finding_id} not found")
    rec, f = hit
    out = ledger.append(root, {"kind": "resolution", "finding_id": finding_id,
                               "status": status_, "note": note[:1000], "file": f.get("file"),
                               "t2_record": rec.get("id") if rec.get("tier") == "t2" else None,
                               "user_approved": bool(user_approved)})
    return {"recorded": out["id"], "finding": finding_id, "status": status_}


def t2_brief(root: Path, cfg: dict, session_id: str | None = None,
             run_id: str | None = None, owner_token: str | None = None) -> dict:
    st = status(root, cfg, session_id)
    session = st["scope"]["session_id"]
    _authorize_ticket(root, session, run_id, owner_token)
    files = st["scope"]["files"]
    ifaces = {}
    for rel, meta in files.items():
        if meta.get("status") == "deleted":
            ifaces[rel] = ["(deleted in this change)"]
            continue
        lang = planner.LANG.get(Path(rel).suffix.lower(), "text")
        try:
            ifaces[rel] = planner.interface(planner.read_text(planner.safe_path(root, rel)), lang)
        except (OSError, ValueError):
            ifaces[rel] = []
    subject = {r: m["hash"] for r, m in files.items()}
    with (runs.active_owner(run_id) if run_id else contextlib.nullcontext()):
        ticket = _issue_ticket(root, "t2", subject, session, run_id=run_id)
    brief = prompts.t2_brief(files=files, cluster_list=[c["files"] for c in
                                                        st["requirements"]["t1_clusters"]],
                             open_findings=st["open_findings"], interfaces=ifaces)
    brief += (f"\n\nTicket: {ticket}. Record with crosscheck_record_review(tier='t2', "
              f"ticket='{ticket}'). Any edit to the changed files before then makes it stale.")
    return {"ticket": ticket, "brief": brief}


def load_cfg(root: Path | None) -> dict:
    return cfgmod.load(root)


def dumps(obj) -> str:
    return json.dumps(obj, indent=2, default=str, ensure_ascii=False)
