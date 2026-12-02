"""Bounded foreground qualification. Run with python -m crosscheck.qualify --help."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import threading
import time

from . import config, discovery, profiles, runs, slots, require_local_execution
from .dispatch import Route, RouteError
from .qualification_cases import SEAMS, UNITS
from .trials import review_case, summarize


def _watch_parent():
    parent = mp.parent_process()
    if parent is not None:
        parent.join()
        os._exit(2)


def _trial(conn, spec, sources, limits):
    threading.Thread(target=_watch_parent, daemon=True).start()
    try:
        if limits.get("job"):
            # Only this spawned process inherits the qualification request fence.
            os.environ["CROSSCHECK_WORKER_ID"] = limits["job"]
        lease = slots.try_acquire(spec["base_url"], limits["endpoint"], limits["machine"])
        if lease is None:
            conn.send({"first_valid": False, "reason": "capacity busy"})
            return
        with lease:
            route = Route(spec, discovery.env_snapshot(), limits["seconds"], limits["tokens"])
            result = review_case(route, sources, spec["profile"].get("prompt_style", "compact"))
        conn.send(result)
    except RouteError:
        conn.send({"first_valid": False, "reason": "transport error; provider stop unconfirmed"})
    except Exception as exc:
        conn.send({"first_valid": False, "reason": type(exc).__name__})
    finally:
        conn.close()


def _bounded(spec, sources, limits):
    ctx = mp.get_context("spawn")
    recv, send = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_trial, args=(send, spec, sources, limits), daemon=True)
    try:
        child.start()
        send.close()
        deadline = time.monotonic() + limits["seconds"]
        while (left := deadline - time.monotonic()) > 0:
            if limits.get("job"):
                with runs.guard(limits["job"]):
                    pass
                runs.publish(limits["job"])
            if recv.poll(min(1, left) if limits.get("job") else left):
                try:
                    return recv.recv()
                except EOFError:
                    return {"first_valid": False, "reason": "worker exited"}
        return {"first_valid": False, "reason": "deadline; provider stop unconfirmed"}
    finally:
        if not send.closed:
            send.close()
        recv.close()
        if child.pid is not None:
            child.join(0.1)
            if child.is_alive():
                child.kill()
                child.join()
            child.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--role", choices=["t0", "t1"], required=True)
    parser.add_argument("--out", required=True, type=Path, help="local SQLite result file")
    parser.add_argument("--deployment", required=True, help="artifact/quant/runtime/hardware label")
    parser.add_argument("--run", help="existing owner run for a chat-launched qualification")
    parser.add_argument("--session", help="session that owns the run")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="owner's repository")
    parser.add_argument("--repeat", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--limit", type=int, choices=range(1, 7), default=6)
    parser.add_argument("--budget-seconds", type=int, default=1800)
    parser.add_argument("--case-seconds", type=int, default=120)
    args = parser.parse_args(argv)
    try:
        require_local_execution()
    except RuntimeError as exc:
        parser.error(str(exc))
    if min(args.budget_seconds, args.case_seconds) <= 0:
        parser.error("deadlines must be positive")
    session = args.session or os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID")
    if not args.run:
        if (os.getenv("CODEX_THREAD_ID") or os.getenv("CODEX_SESSION_ID") or os.getenv("CLAUDECODE")
                or os.getenv("CROSSCHECK_OWNER_TOKEN") or runs.has_turn(session)):
            parser.error("chat qualification needs --run, --session and CROSSCHECK_OWNER_TOKEN from the active owner")
        return qualify(args)
    try:
        job, launch = runs.reserve(args.run, args.root, session, os.getenv("CROSSCHECK_OWNER_TOKEN", ""),
                                   "qualify", [str(args.out.resolve()), args.endpoint, args.model, args.role])
    except ValueError as exc:
        parser.error(str(exc))
    if not launch:
        print(f"Qualification already running under job {job}", flush=True)
        return 2
    state = "failed"
    try:
        result = qualify(args, job)
        state = "finished" if result == 0 else "failed"
        return result
    except (ValueError, KeyboardInterrupt) as exc:
        state = "stopped"
        print(f"Qualification stopped: {exc}; provider stop unconfirmed", flush=True)
        return 2
    finally:
        runs.publish(job, {"done": True, "state": state}, state)


def qualify(args, job=None):
    deadline = time.monotonic() + args.budget_seconds
    cfg = config.load()
    env = discovery.env_snapshot()
    report = discovery.scan(cfg, env=env)
    profile = profiles.resolve(args.model, cfg.get("profiles", []))
    cfg = {**cfg, "profiles": [{**profile, "match": [args.model.lower()], "roles": [args.role],
                                "priority": 10000}] + cfg.get("profiles", [])}
    specs = discovery.routes(report, cfg, args.role)["routes"]
    selected = [s for s in specs if s["endpoint"] == args.endpoint and s["model"] == args.model]
    if len(selected) != 1:
        print("Specified deployment unavailable under current capacity and load policy", flush=True)
        return 2
    spec = selected[0]
    routing = cfg["routing"]
    cases = (SEAMS if args.role == "t1" else UNITS)[:args.limit]
    metadata = {"endpoint": args.endpoint, "model": args.model, "role": args.role,
                "deployment": args.deployment, "suite": 1, "context": spec["context"],
                "thinking": spec.get("thinking"), "style": spec["profile"].get("prompt_style"),
                "tokens": routing["max_output_tokens"], "case_seconds": args.case_seconds,
                "repeat": args.repeat, "limit": args.limit}
    identity = hashlib.sha256(json.dumps(metadata, sort_keys=True).encode()).hexdigest()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(args.out)
    try:
        db.execute("CREATE TABLE IF NOT EXISTS trials (suite TEXT, name TEXT, faulty INTEGER, "
                   "rep INTEGER, result TEXT, PRIMARY KEY(suite,name,faulty,rep))")
        db.execute("CREATE TABLE IF NOT EXISTS deployments (suite TEXT PRIMARY KEY, metadata TEXT)")
        db.execute("INSERT OR IGNORE INTO deployments VALUES (?,?)", (identity, json.dumps(metadata)))
        db.commit()
        for rep in range(1, args.repeat + 1):
            for case in cases:
                for faulty in (True, False):
                    key = (identity, case.key, int(faulty), rep)
                    if db.execute("SELECT 1 FROM trials WHERE suite=? AND name=? AND faulty=? AND rep=?",
                                  key).fetchone():
                        continue
                    left = deadline - time.monotonic()
                    if left <= 0:
                        print("time budget exhausted; results retained", flush=True)
                        return 2
                    limits = {"job": job, "endpoint": max(1, int(spec.get("max_parallel", 1))),
                              "machine": int(routing["max_local_concurrent"]),
                              "seconds": min(left, args.case_seconds), "tokens": metadata["tokens"]}
                    while True:
                        if job:
                            with runs.guard(job):
                                pass
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            print("time budget exhausted; results retained", flush=True)
                            return 2
                        limits["seconds"] = min(remaining, args.case_seconds)
                        row = _bounded(spec, case.sources(faulty), limits)
                        if row.get("reason") != "capacity busy":
                            break
                        time.sleep(min(5, max(0, deadline - time.monotonic())))
                    row.update(case=case.key, faulty=faulty, repeat=rep)
                    with runs.guard(job) if job else nullcontext():
                        db.execute("INSERT OR IGNORE INTO trials VALUES(?,?,?,?,?)", (*key, json.dumps(row)))
                        db.commit()
                    print(case.key, rep, "faulty" if faulty else "clean", row["first_valid"], flush=True)
                    if "unconfirmed" in row.get("reason", ""):
                        return 2
        rows = [json.loads(r[0]) for r in db.execute("SELECT result FROM trials WHERE suite=?", (identity,))]
        print(json.dumps(summarize(rows, {c.key for c in cases}, args.repeat)))
        return 0
    except sqlite3.OperationalError as exc:
        # Extended result codes share the primary code in their low byte.
        code = getattr(exc, "sqlite_errorcode", 0) & 0xff
        if code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        print("Qualification paused: a database is busy. Release the lock and rerun with "
              "the same --out to resume from committed trials.", flush=True)
        return 2
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
