"""Rehearse a turn closing while an independent client still has model work."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from crosscheck import runs


def test_system_review_follows_its_owner_through_cancellation(repo, cfg_for):
    from crosscheck import engine, ledger

    cfg = cfg_for(repo)
    session = "system-review"
    engine.start_session(repo, cfg, session)
    (repo / "example.py").write_text("value = 1\n")
    legacy = engine.t2_brief(repo, cfg, session)["ticket"]
    first = runs.create(repo, session, "first")
    peer = runs.create(repo, session, "peer")
    reply = {"verdict": "clean", "findings": [], "rehearsals": ["Read the saved value."]}

    with pytest.raises(ValueError, match="owner credential"):
        engine.t2_brief(repo, cfg, session)
    with pytest.raises(ValueError):
        engine.t2_brief(repo, cfg, session, first["run_id"], peer["owner_token"])
    first_ticket = engine.t2_brief(repo, cfg, session, first["run_id"], first["owner_token"])["ticket"]
    peer_ticket = engine.t2_brief(repo, cfg, session, peer["run_id"], peer["owner_token"])["ticket"]
    runs.close_turn(session, "first")
    with pytest.raises(ValueError, match="cancelled"):
        engine.record_review(repo, cfg, "t2", reply, "local", ticket=first_ticket)
    with pytest.raises(ValueError, match="new brief"):
        engine.record_review(repo, cfg, "t2", reply, "local", ticket=legacy)
    engine.record_review(repo, cfg, "t2", reply, "local", ticket=peer_ticket)
    assert [r["ticket"] for r in ledger.records(repo) if r["kind"] == "review"] == [peer_ticket]


def test_session_a_delayed_child_and_other_owner(repo):
    first = runs.create(repo, "session", "first")
    second = runs.create(repo, "session", "second")
    runs.close_turn("session", "first")
    with pytest.raises(ValueError, match="ended"):
        runs.create(repo, "session", "first")
    with pytest.raises(ValueError, match="cancelled"):
        runs.authorize(first["run_id"], repo, "session", first["owner_token"])
    runs.authorize(second["run_id"], repo, "session", second["owner_token"], renew=True)
    assert all("secret" not in row and "owner_token" not in row for row in runs.list_runs())


def test_cancel_is_idempotent_and_scoped(repo):
    first = runs.create(repo, "one", "turn")
    detached = runs.create(repo, "one", "turn", background_seconds=120)
    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(runs.cancel, [first["run_id"]] * 2))
    assert all(s["status"] == "cancelled" for s in states)
    runs.close_turn("one", "turn")
    assert runs.status(detached["run_id"])["status"] == "active"


def test_expiry_and_inspection_do_not_revive_authority(repo, monkeypatch):
    now = [1000]
    monkeypatch.setattr(runs.time, "time", lambda: now[0])
    run = runs.create(repo, "one", "turn")
    before = runs.status(run["run_id"])["deadline"]
    now[0] += 10
    with pytest.raises(ValueError, match="ownership"):
        runs.authorize(run["run_id"], repo, "one", "other", renew=True)
    assert runs.status(run["run_id"])["deadline"] == before
    now[0] = before + 1
    with pytest.raises(ValueError, match="expired"):
        runs.authorize(run["run_id"], repo, "one", run["owner_token"], renew=True)
    assert runs.status(run["run_id"])["status"] == "expired"


def test_cli_lost_worker_returns_failure(repo, monkeypatch):
    from argparse import Namespace
    from crosscheck import cli, owned_worker
    monkeypatch.setattr(owned_worker, "start", lambda *args: {"job_id": "lost"})
    monkeypatch.setattr(owned_worker, "progress", lambda *args, **kwargs: {
        "done": True, "state": "lost", "owner_status": "active", "errors": []})
    args = Namespace(root=str(repo), session="s", run="r", tier="t0", files=[], inference="auto")
    assert cli.cmd_review(args) == 1
