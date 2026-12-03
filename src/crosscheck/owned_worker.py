"""A separately cancellable review process with a durable progress cursor."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from . import engine, owned_http, runs, require_local_execution


def start(root, session, run_id, token, tier, files, inference="auto"):
    if tier not in ("t0", "t1"):
        raise ValueError("expected tier t0 or t1")
    jid, launch = runs.reserve(run_id, root, session, token, tier, files, inference)
    if launch:
        try:
            subprocess.Popen([sys.executable, "-m", "crosscheck.owned_worker", jid],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, close_fds=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError:
            runs.publish(jid, {"errors": ["worker launch failed"]}, "failed")
            raise
    return {"job_id": jid, "run_id": run_id, "tier": tier, "already_running": not launch}


def progress(jid, cursor=0, wait=0):
    deadline = time.monotonic() + min(max(0, wait), 50)
    while True:
        state = runs.worker_status(jid)
        report = dict(state["report"])
        delegated = report.get("delegated", [])
        done = state["state"] != "active"
        revoked = state["owner_status"] != "active"
        offset = runs.cursor(jid) if cursor is None else max(0, cursor)
        fresh = [] if revoked else delegated[offset:]
        if done or revoked or fresh or time.monotonic() >= deadline:
            if cursor is None and fresh:
                offset = runs.cursor(jid, len(delegated))
                fresh = delegated[offset:]
            return {**report, "job_id": jid, "done": done, "state": state["state"],
                    "owner_status": state["owner_status"], "new_delegated": fresh,
                    "next_cursor": len(delegated)}
        time.sleep(0.15)


def serve(jid):
    state = runs.worker_status(jid)
    tier, files, *options = json.loads(state["request"])
    inference = options[0] if options else "auto"
    job = engine.Job(tier)
    job.id = jid
    # Only this process and its threads inherit the request fence.
    os.environ["CROSSCHECK_WORKER_ID"] = jid
    root = Path(state["root"])
    with runs.guard(jid):
        cfg = engine.load_cfg(root)
    thread = threading.Thread(target=engine.run, args=(root, cfg, tier),
                              kwargs={"job": job, "session_id": state["session"], "only": files, "inference": inference},
                              daemon=True)
    thread.start()
    while True:
        current = runs.worker_status(jid)
        if current["owner_status"] != "active" or current["state"] != "active":
            # Keep OS capacity leases while an admitted HTTP call drains. The request
            # fence rejects every subsequent POST and the ledger fence rejects its result.
            requests = owned_http.interrupt()
            drain = max(1.0, float(cfg["routing"].get("request_timeout_s", 420)))
            deadline = time.monotonic() + drain
            while not job.done.is_set() and time.monotonic() < deadline:
                report = job.summary()
                report.update(done=False, new_delegated=[], provider_stop="draining")
                runs.publish(jid, report)
                job.done.wait(min(0.25, max(0.0, deadline - time.monotonic())))
            report = job.summary()
            confirmed = bool(requests) and all(owned_http.local_idle(url, model)
                                               for url, model, _ in requests)
            report.update(done=True, new_delegated=[],
                          provider_stop="observed-idle" if confirmed else "unconfirmed")
            runs.publish(jid, report, "stopped")
            return
        report = job.summary()
        if report["done"]:
            runs.publish(jid, report, "finished")
            return
        runs.publish(jid, report)
        job.done.wait(0.25)


if __name__ == "__main__":
    try:
        require_local_execution()
    except RuntimeError as exc:
        sys.exit(str(exc))
    try:
        serve(sys.argv[1])
    except Exception as exc:
        runs.publish(sys.argv[1], {"done": True, "errors": [str(exc)]}, "failed")
