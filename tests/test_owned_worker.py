"""Exercise the real worker subprocess and shared model endpoint across two turns."""
import json
import os
from pathlib import Path
import threading
import time

import pytest

from crosscheck import config, engine, hooks, ledger, owned_worker, runs


def until(check, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.1)
    pytest.fail("timed out waiting for review worker")


def test_session_a_cancel_inflight_and_reject_delayed_followup(repo, mock_server, monkeypatch):
    src = Path(engine.__file__).resolve().parents[1]
    monkeypatch.setenv("PYTHONPATH", str(src) + os.pathsep + os.getenv("PYTHONPATH", ""))
    config.home_dir().mkdir(exist_ok=True)
    (config.home_dir() / "config.toml").write_text(
        '[routing]\nscan_env=false\nscan_ports=false\nrequest_timeout_s=10\n'
        '[[endpoints]]\nname="mock"\nkind="lmstudio"\nbase_url=' + json.dumps(mock_server.base)
        + '\n[[profiles]]\nmatch=["good-coder-14b"]\nroles=["t0","t1"]\npriority=99\n')
    engine.start_session(repo, config.load(repo), "session_a")
    engine.start_session(repo, config.load(repo), "second-chat")
    (repo / "second.py").write_text("other = 2\n")
    (repo / "fixture.py").write_text("value = 1\n")
    owner = runs.create(repo, "session_a", "turn")
    other = runs.create(repo, "second-chat", "other-turn")
    release = threading.Event()
    mock_server.on_request = lambda body: release.wait(15)
    args = (repo, "session_a", owner["run_id"], owner["owner_token"], "t0", ["fixture.py"])
    jid = owned_worker.start(*args)["job_id"]
    assert owned_worker.start(*args)["job_id"] == jid
    peer = owned_worker.start(repo, "second-chat", other["run_id"], other["owner_token"],
                              "t0", ["second.py"])["job_id"]
    until(lambda: mock_server.inflight == 2)
    payload = {"session_id": "session_a", "turn_id": "turn", "cwd": str(repo),
               "last_assistant_message": "I have a question."}
    hooks.handle("stop", json.dumps(payload))
    until(lambda: owned_worker.progress(jid).get("provider_stop") == "draining")
    release.set()
    until(lambda: owned_worker.progress(peer)["done"])
    assert [r["target"] for r in owned_worker.progress(peer)["recorded"]] == ["second.py"]
    until(lambda: owned_worker.progress(jid)["done"])
    assert owned_worker.progress(jid)["provider_stop"] == "unconfirmed"
    with pytest.raises(ValueError, match="closed"):
        owned_worker.start(*args)
    until(lambda: mock_server.inflight == 0)
    assert len(mock_server.requests) == 2
    assert [r["target"] for r in ledger.records(repo) if r["kind"] == "review"] == ["second.py"]
    assert runs.status(other["run_id"])["status"] == "active"
    assert runs.jobs(owner["run_id"])[0]["state"] == "stopped"


def test_projectless_host_refuses_legacy_shell_before_hook(repo, tmp_path, mock_server, cfg_for, monkeypatch):
    monkeypatch.setenv("CODEX_THREAD_ID", "projectless-chat")
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "session_a")
    (repo / "new.py").write_text("x = 1")
    report = engine.run(repo, cfg, "t0", session_id="session_a").summary()
    assert "owned worker" in report["errors"][0] and not mock_server.requests
    payload = {"session_id":"projectless-chat", "turn_id":"turn", "cwd":str(tmp_path)}
    hooks.handle("turn-start", json.dumps(payload))
    assert runs.has_turn("projectless-chat")
    hooks.handle("stop", json.dumps(payload))
    with pytest.raises(ValueError, match="ended"):
        runs.create(repo, "projectless-chat", "turn")

def test_plain_review_with_closed_implicit_session_never_dispatches(repo, cfg_for, mock_server):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "session_a")
    (repo / "new.py").write_text("x = 1")
    runs.close_turn("session_a", "ended-turn")
    result = engine.run(repo, cfg, "t0").summary()
    assert any("owned worker" in err for err in result["errors"])
    assert not mock_server.requests
