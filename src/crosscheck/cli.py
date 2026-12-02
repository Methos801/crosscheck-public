"""Command line: the same operations as the MCP server, plus hooks and install helpers."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, discovery, engine, hooks, require_local_execution


def _out(obj) -> None:
    print(obj if isinstance(obj, str) else engine.dumps(obj))


def _rc(args):
    root = engine.resolve_root(args.root)
    return root, engine.load_cfg(root)


def cmd_scan(args):
    cfg = engine.load_cfg(None if args.root is None else engine.resolve_root(args.root))
    report = discovery.scan(cfg)
    out = discovery.public_report(report)
    for role in ("t0", "t1"):
        ri = discovery.routes(report, cfg, role)
        out[f"routes_{role}"] = [f"{r['endpoint']}/{r['model']} [{r['status']}, ctx "
                                 f"{r['context']}, score {r['score']}, "
                                 f"{r['profile'].get('source')}]" for r in ri["routes"]]
        out[f"excluded_{role}"] = [f"{e.get('endpoint')}/{e.get('model', '-')}: {e['reason']}"
                                   for e in ri["excluded"]]
    out["concurrency"] = engine.concurrency_report(cfg)
    _out(out)


def cmd_plan(args):
    root, cfg = _rc(args)
    st = engine.status(root, cfg, args.session)
    _out({k: st[k] for k in ("requirements", "t0", "t1", "t2", "verification", "missing",
                             "open_findings", "resolutions", "dismissals", "ledger")}
         | {"scope_warnings": st["scope"]["warnings"]})


def cmd_review(args):
    root, cfg = _rc(args)
    job = engine.Job(args.tier)
    import threading
    t = threading.Thread(target=engine.run, args=(root, cfg, args.tier),
                         kwargs={"session_id": args.session, "only": args.files or None,
                                 "job": job}, daemon=True)
    t.start()
    shown = 0
    while not job.done.wait(2):
        with job.lock:
            new = job.events[shown:]
            shown = len(job.events)
        for e in new:
            print(e, file=sys.stderr)
    with job.lock:
        rest = job.events[shown:]
    for e in rest:
        print(e, file=sys.stderr)
    _out(job.summary())


def cmd_prompt(args):
    root, cfg = _rc(args)
    issued = engine.packet_prompt(root, cfg, args.tier, args.target, session_id=args.session)
    print(f"TICKET: {issued['ticket']}", file=sys.stderr)
    _out(issued["prompt"])


def cmd_record(args):
    root, cfg = _rc(args)
    # utf-8-sig: PowerShell 5.1 writes a BOM. stdin is read as bytes: its text encoding
    # is the locale's (cp1252 on many Windows machines), not the UTF-8 a reviewer emits.
    text = (Path(args.result).read_text(encoding="utf-8-sig") if args.result != "-"
            else sys.stdin.buffer.read().decode("utf-8-sig"))
    _out(engine.record_review(root, cfg, args.tier, text, args.reviewer, ticket=args.ticket))


def cmd_verify(args):
    root, cfg = _rc(args)
    _out(engine.record_verification(root, cfg, outcome=args.outcome, commands=args.command,
                                    scenarios=args.scenario, results=args.results,
                                    not_exercised=args.not_exercised, session_id=args.session))


def cmd_resolve(args):
    root, cfg = _rc(args)
    _out(engine.resolve(root, cfg, args.finding_id, args.status, args.note, args.user_approved))


def cmd_gate(args):
    root, cfg = _rc(args)
    res = engine.gate(root, cfg, args.session)
    res.pop("status", None)
    _out(res)
    return 0 if res["decision"] in ("PASS", "SKIP", "WARN") else 2


def cmd_brief(args):
    root, cfg = _rc(args)
    issued = engine.t2_brief(root, cfg, args.session)
    print(f"TICKET: {issued['ticket']}", file=sys.stderr)
    _out(issued["brief"])


def cmd_session(args):
    root, cfg = _rc(args)
    _out(engine.start_session(root, cfg, args.session, reset=args.reset))


def cmd_hook(args):
    return hooks.main(args.event)


def cmd_serve(args):
    from . import server
    server.main()


def cmd_calibrate(args):
    from . import calibrate
    cfg = engine.load_cfg(None)
    _out(calibrate.run(cfg, model=args.model, endpoint=args.endpoint, thinking=args.thinking))


def build() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="crosscheck", description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--root", default=None, help="repository path (default: cwd)")
        sp.add_argument("--session", default=None, help="session id (default: latest)")
        sp.set_defaults(fn=fn)
        return sp

    add("scan", cmd_scan, "find endpoints, loaded models, free VRAM, routes")
    add("plan", cmd_plan, "show review scope and what is still required")
    sp = add("review", cmd_review, "run local T0/T1 review now")
    sp.add_argument("--tier", choices=["t0", "t1"], default="t0")
    sp.add_argument("files", nargs="*")
    sp = add("prompt", cmd_prompt, "print the prompt for one delegated packet")
    sp.add_argument("tier", choices=["t0", "t1"])
    sp.add_argument("target")
    sp = add("record", cmd_record, "record a host/subagent review result (JSON file or -)")
    sp.add_argument("tier", choices=["t0", "t1", "t2"])
    sp.add_argument("result")
    sp.add_argument("--reviewer", required=True)
    sp.add_argument("--ticket", required=True, help="from `crosscheck prompt` or `crosscheck brief`")
    sp = add("verify", cmd_verify, "record verification after the last change")
    sp.add_argument("--outcome", choices=["pass", "fail", "not-run"], required=True)
    sp.add_argument("--command", action="append", default=[], required=True)
    sp.add_argument("--scenario", action="append", default=[], required=True)
    sp.add_argument("--results", required=True)
    sp.add_argument("--not-exercised", action="append", default=[], required=True)
    sp = add("resolve", cmd_resolve, "mark a T2 finding fixed, or waive (user only)")
    sp.add_argument("finding_id")
    sp.add_argument("status", choices=["fixed", "dismissed", "waived"])
    sp.add_argument("--note", required=True)
    sp.add_argument("--user-approved", action="store_true")
    add("gate", cmd_gate, "PASS/BLOCK for the current change (exit 2 on BLOCK)")
    add("brief", cmd_brief, "print the T2 system-review brief")
    sp = add("session", cmd_session, "record a session baseline (idempotent per session)")
    sp.add_argument("--reset", action="store_true", help="replace an existing baseline")
    sp = sub.add_parser("hook", help="run as a Stop/SessionStart hook (reads stdin JSON)")
    sp.add_argument("event", choices=["session-start", "stop"])
    sp.set_defaults(fn=cmd_hook)
    sp = sub.add_parser("serve", help="run the MCP server on stdio")
    sp.set_defaults(fn=cmd_serve)
    sp = sub.add_parser("calibrate", help="score local models on planted defects")
    sp.add_argument("--model")
    sp.add_argument("--endpoint")
    sp.add_argument("--thinking", choices=["auto", "off"],
                    help="off: ask Qwen-style models to skip reasoning (faster T0)")
    sp.set_defaults(fn=cmd_calibrate)
    return p


def _utf8_stdio() -> None:
    """Keep source text and evidence readable on legacy Windows console code pages."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            # Test capture streams and embedded hosts may not expose reconfigure.
            pass


def main(argv=None) -> int:
    _utf8_stdio()
    args = build().parse_args(argv)
    try:
        require_local_execution()
        rc = args.fn(args)
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 1
    return int(rc or 0)
