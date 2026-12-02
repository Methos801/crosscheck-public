"""Machine-wide concurrency caps and the hybrid local/host split (0.2.1).

Owner observation on 0.1.x: 6-7 concurrent requests reached oMLX at once (several agent
sessions, each with its own MCP server, plus overlapping jobs), and host subagents were
rarely used because packets were delegated only after local review failed.
"""
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from conftest import HOST_NO_GPU
from crosscheck import discovery, engine, slots

SRC = Path(__file__).resolve().parents[1] / "src"

HOLDER = r"""
import sys, time
from crosscheck import slots
lease = slots.try_acquire(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
print("GOT" if lease else "NONE", flush=True)
sys.stdin.read()  # hold until the parent closes stdin or kills us
"""


def _holder(url, per, total):
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    p = subprocess.Popen([sys.executable, "-c", HOLDER, url, str(per), str(total)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)
    replies = queue.Queue()
    threading.Thread(target=lambda: replies.put(p.stdout.readline().strip()), daemon=True).start()
    try:
        return p, replies.get(timeout=15)
    except queue.Empty:
        _stop(p)
        pytest.fail("slot holder did not report startup within 15 seconds")


def _stop(p):
    try:
        p.stdin.close()
    except OSError:
        pass
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait(timeout=10)
    p.stdout.close()


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def scan_for(cfg):
    return discovery.scan(cfg, env={}, host=HOST_NO_GPU)


def test_slots_are_shared_across_processes_and_freed_when_a_holder_dies():
    a, b = "http://mac.example:8000/v1", "http://127.0.0.1:1234/v1"
    procs = []
    try:
        got = []
        for url in (a, a, a, b, b):  # endpoint cap 2, machine cap 3
            p, line = _holder(url, 2, 3)
            procs.append(p)
            got.append(line)
        assert got == ["GOT", "GOT", "NONE", "GOT", "NONE"]
        assert slots.in_use(a, 2, 3) == {"machine": 3, "machine_cap": 3,
                                          "endpoint": 2, "endpoint_cap": 2}
        assert slots.try_acquire(b, 2, 3) is None
        procs[0].kill()  # a crashed holder must not leave its slot taken
        procs[0].wait(timeout=10)
        deadline = time.monotonic() + 10
        lease = None
        while lease is None and time.monotonic() < deadline:
            lease = slots.try_acquire(b, 2, 3)
            time.sleep(0.05)
        assert lease is not None
        lease.release()
        lease.release()  # idempotent
    finally:
        for p in procs:
            _stop(p)


def test_slots_apply_between_threads_of_one_process():
    url = "http://127.0.0.1:1234/v1/"
    first = slots.try_acquire(url, 1, 4)
    assert first is not None
    # same server under another spelling shares the endpoint cap
    assert slots.try_acquire("HTTP://127.0.0.1:1234/v1", 1, 4) is None
    t = time.monotonic()
    assert slots.acquire(url, 1, 4, wait_s=0.4) is None
    assert time.monotonic() - t >= 0.35
    threading.Timer(0.3, first.release).start()
    second = slots.acquire(url, 1, 4, wait_s=5)
    assert second is not None
    second.release()


def _pk(key, size, chunks=1):
    return [{"tier": "t0", "key": key, "unit": {"file": key, "start": 1 + i * size,
                                                  "end": (i + 1) * size, "chunks": chunks,
                                                  "chunk": i + 1}} for i in range(chunks)]


def test_split_keeps_small_targets_local_and_never_splits_a_file():
    packets = _pk("big.py", 900, chunks=3) + _pk("a.py", 10) + _pk("b.py", 20) \
        + _pk("c.py", 30) + _pk("d.py", 40) + _pk("e.py", 50)
    routing = {"hybrid": "split", "local_packets_per_slot": 2}
    local, over = engine.split_packets(packets, 2, routing)
    assert [p["key"] for p in local] == ["a.py", "b.py", "c.py", "d.py"]
    assert {p["key"] for p in over} == {"e.py", "big.py"}
    assert sum(1 for p in over if p["key"] == "big.py") == 3
    # few packets: nothing delegated
    assert engine.split_packets(packets[3:6], 2, routing) == (packets[3:6], [])
    # 0.2.0 behaviour on request
    assert engine.split_packets(packets, 1, {"hybrid": "local-first"}) == (packets, [])
    # one huge file alone still stays local rather than delegating everything
    local, over = engine.split_packets(_pk("huge.py", 500, chunks=6), 1, routing)
    assert len(local) == 6 and not over


def _cfg(cfg_for, repo, mock_server, **routing):
    cfg = cfg_for(repo)
    cfg["routing"].update(routing)
    return cfg


def test_two_jobs_never_exceed_the_machine_cap(repo, cfg_for, mock_server):
    cfg = _cfg(cfg_for, repo, mock_server, max_local_concurrent=2,
               max_parallel_per_endpoint=2, hybrid="local-first")
    engine.start_session(repo, cfg, "s1")
    names = [f"m{i}.py" for i in range(8)]
    for n in names:
        write(repo, n, f"v_{n[:-3]} = 1\n")
    mock_server.delay = 0.3
    report = scan_for(cfg)
    jobs = [engine.Job("t0"), engine.Job("t0")]
    threads = [threading.Thread(target=engine.run, args=(repo, cfg, "t0"),
                                kwargs={"session_id": "s1", "only": part, "job": j,
                                        "report": report, "env": {}})
               for j, part in zip(jobs, (names[:4], names[4:]))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    sums = [j.summary() for j in jobs]
    assert all(s["done"] for s in sums)
    assert sum(len(s["recorded"]) for s in sums) == 8, sums
    assert mock_server.peak <= 2, mock_server.peak  # 0.2.0 reached 4 here (2 per job)
    assert mock_server.peak == 2  # and the cap is actually used


def test_overflow_is_delegated_up_front_and_status_returns_early(repo, cfg_for, mock_server):
    cfg = _cfg(cfg_for, repo, mock_server, max_local_concurrent=1,
               max_parallel_per_endpoint=1, local_packets_per_slot=2, hybrid="split")
    engine.start_session(repo, cfg, "s1")
    for i in range(6):
        write(repo, f"f{i}.py", "".join(f"x{i}_{k} = {k}\n" for k in range((i + 1) * 5)))
    mock_server.delay = 1.0
    job = engine.Job("t0")
    t = threading.Thread(target=engine.run, args=(repo, cfg, "t0"),
                         kwargs={"session_id": "s1", "job": job, "report": scan_for(cfg),
                                 "env": {}})
    t0 = time.monotonic()
    t.start()
    job.wait(20)
    first = job.summary()
    assert time.monotonic() - t0 < 1.5, "status must not wait for the local review"
    assert not first["done"]
    assert sorted(d["file"] for d in first["new_delegated"]) == ["f2.py", "f3.py", "f4.py",
                                                                  "f5.py"]
    assert all(d["reason"].startswith("overflow") for d in first["new_delegated"])
    assert {d["suggested_agent"] for d in first["new_delegated"]} == {"crosscheck_unit_luna"}
    job.wait(20)  # nothing new to announce: waits for completion instead of spinning
    t.join(timeout=30)
    final = job.summary()
    assert final["done"] and final["new_delegated"] == []
    assert sorted(r["target"] for r in final["recorded"]) == ["f0.py", "f1.py"]
    assert final["packets_finished"] == final["packets_total"] == 6
    # the host records the delegated ones through tickets as before
    issued = engine.packet_prompt(repo, cfg, "t0", "f5.py")
    res = engine.record_review(repo, cfg, "t0", '{"verdict":"clean","findings":[]}',
                               "gpt-6-luna", ticket=issued["ticket"])
    assert res["verdict"] == "clean"


def test_busy_machine_delegates_instead_of_queueing(repo, cfg_for, mock_server):
    cfg = _cfg(cfg_for, repo, mock_server, max_local_concurrent=2, slot_wait_s=0.5)
    engine.start_session(repo, cfg, "s1")
    for i in range(3):
        write(repo, f"g{i}.py", f"g{i} = 1\n")
    held = [slots.try_acquire("http://elsewhere:1/v1", 2, 2) for _ in range(2)]
    assert all(held)
    try:
        t = time.monotonic()
        s = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg),
                       env={}).summary()
        elapsed = time.monotonic() - t
    finally:
        for h in held:
            h.release()
    assert s["done"] and not s["recorded"]
    assert sorted(d["file"] for d in s["delegated"]) == ["g0.py", "g1.py", "g2.py"]
    assert all("slots busy" in d["reason"] for d in s["delegated"])
    assert elapsed < 6, elapsed  # only the first packet waits the full slot_wait_s
    assert not [r for r in mock_server.requests if r[0] == "/v1/chat/completions"]


def test_mcp_review_start_joins_a_running_identical_job(repo, cfg_for, mock_server,
                                                        monkeypatch):
    pytest.importorskip("mcp")
    import anyio
    from crosscheck import server

    from crosscheck import runs
    owner = runs.create(repo, "foreground", "turn")
    launched = []
    from types import SimpleNamespace
    monkeypatch.setattr(server.owned_worker, "subprocess",
                        SimpleNamespace(Popen=lambda *a, **kw: launched.append(a), DEVNULL=-3))
    async def start():
        return await server.crosscheck_review_start("t0", str(repo), session_id="foreground",
                run_id=owner["run_id"], owner_token=owner["owner_token"])
    a = anyio.run(start)
    b = anyio.run(start)
    assert b["job_id"] == a["job_id"] and b["already_running"]
    assert len(launched) == 1
    assert "error" in anyio.run(server.crosscheck_review_start, "t0", str(repo))
    runs.publish(a["job_id"], {"delegated": [{"file": "example.py"}]}, "finished")
    def poll(*args):
        return anyio.run(server.crosscheck_review_status, a["job_id"], 0, *args)
    assert len(poll()["new_delegated"]) == 1
    assert not poll()["new_delegated"]
    assert len(poll(0)["new_delegated"]) == 1


def test_two_sessions_do_not_load_the_same_model_twice(mock_server):
    """LM Studio's load endpoint adds an instance even if one is resident."""
    from crosscheck.dispatch import Route
    mock_server.loaded["other-coder-14b"] = False
    mock_server.load_delay = 0.6
    spec = {"endpoint": "mock", "base_url": mock_server.base, "kind": "lmstudio",
            "model": "other-coder-14b", "status": "loadable", "context": 32768,
            "profile": {}}
    routes = [Route(dict(spec), {}, 10, 512) for _ in range(3)]  # three sessions
    errors = []

    def go(r):
        try:
            r.ensure_loaded()
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
    ts = [threading.Thread(target=go, args=(r,)) for r in routes]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=30)
    assert not errors
    assert len(mock_server.loads) == 1, mock_server.loads
    assert all(r._loaded for r in routes)
    # the ones that found it resident trust the loaded context (mock reports 32768)
    assert all(r.spec["context"] == 32768 for r in routes)


def test_cli_record_reads_stdin_as_utf8(repo, cfg_for):
    """`crosscheck record -` must not depend on the console code page."""
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "u.py", "name = 'café'\n")
    issued = engine.packet_prompt(repo, cfg, "t0", "u.py", session_id="s1")
    payload = ('﻿{"verdict":"issues","findings":[{"severity":"minor","hazard":"contracts",'
               '"file":"u.py","line":1,"evidence":"name = \'café\'","problem":"é check",'
               '"fix":"none"}]}').encode("utf-8")
    env = {**os.environ, "PYTHONPATH": str(SRC), "PYTHONIOENCODING": "cp1252"}
    out = subprocess.run([sys.executable, "-m", "crosscheck", "record", "--root", str(repo),
                          "t0", "-", "--reviewer", "t", "--ticket", issued["ticket"]],
                         input=payload, capture_output=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    from crosscheck import ledger
    rec = [r for r in ledger.records(repo) if r.get("kind") == "review"][-1]
    # mis-decoded stdin turns é into mojibake, the quote no longer matches the file and
    # the finding is demoted to unconfirmed
    assert [f["severity"] for f in rec["findings"]] == ["minor"], rec["findings"]


def test_unexpected_error_in_a_worker_does_not_hang_the_job(repo, cfg_for, mock_server,
                                                             monkeypatch):
    """0.2.0: an exception other than ValueError/OSError (say a KeyError from an odd
    reply) killed the worker thread, its packet was never finished, and the job waited
    for it forever."""
    from crosscheck import findings as fmod
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "h0.py", "a = 1\n")
    write(repo, "h1.py", "b = 1\n")
    real = fmod.normalize

    def flaky(parsed, lines, default):
        if default == "h0.py":
            raise KeyError("severity")
        return real(parsed, lines, default)
    monkeypatch.setattr(engine.findings, "normalize", flaky)
    job = engine.Job("t0")
    t = threading.Thread(target=engine.run, args=(repo, cfg, "t0"),
                         kwargs={"session_id": "s1", "job": job, "report": scan_for(cfg),
                                 "env": {}}, daemon=True)
    t.start()
    t.join(timeout=20)
    assert not t.is_alive(), "job hung"
    s = job.summary()
    assert [r["target"] for r in s["recorded"]] == ["h1.py"]
    assert [d["file"] for d in s["delegated"]] == ["h0.py"]
    assert "KeyError" in s["delegated"][0]["reason"]
    assert not slots.in_use(total=4)["machine"]  # the slot was given back


def test_a_recording_failure_is_reported_not_fatal(repo, cfg_for, mock_server, monkeypatch):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "r0.py", "a = 1\n")

    def boom(*a, **k):
        raise TimeoutError("could not lock ledger")
    monkeypatch.setattr(engine, "_record_local", boom)
    job = engine.Job("t0")
    t = threading.Thread(target=engine.run, args=(repo, cfg, "t0"),
                         kwargs={"session_id": "s1", "job": job, "report": scan_for(cfg),
                                 "env": {}}, daemon=True)
    t.start()
    t.join(timeout=20)
    assert not t.is_alive(), "job hung"
    s = job.summary()
    assert [d["file"] for d in s["delegated"]] == ["r0.py"]
    assert any("could not record" in e for e in s["errors"])
    assert s["packets_finished"] == s["packets_total"] == 1


def test_offline_fallback_billing_question_and_explicit_host_route(repo, cfg_for, monkeypatch):
    import anyio
    from crosscheck import discovery, engine, runs, server
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "separate")
    (repo / "short.py").write_text("value = 1")
    for mode in ("auto", "host"):
        def offline(*args, **kwargs):
            assert mode == "auto"
            return {"host": {}, "endpoints": []}
        monkeypatch.setattr(discovery, "scan", offline)
        result = engine.run(repo, cfg, "t0", session_id="separate", inference=mode).summary()
        assert [p["suggested_agent"] for p in result["new_delegated"]] == ["crosscheck_unit_luna"]
        assert result["billing"]["api_authorized"] is False
    owner = runs.create(repo, "separate", "turn")
    job, _ = runs.reserve(owner["run_id"], repo, "separate", owner["owner_token"], "t0", [])
    runs.publish(job, result, "finished")
    args = (job, ["short.py"], "example provider", "Luna", "high", 0.05, 1, ["EXAMPLE_API_KEY"])
    proposal = anyio.run(server.crosscheck_paid_review_proposal, *args)
    assert proposal["action"] == "ask_user" and not proposal["api_authorized"]
    assert "US$0.05" in proposal["question"] and "short.py" in proposal["question"]
    runs.close_turn("separate", "turn")
    with pytest.raises(ValueError, match="ended"):
        anyio.run(server.crosscheck_paid_review_proposal, *args)
