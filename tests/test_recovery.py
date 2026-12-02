"""Replay the gap between applying a repair and acknowledging it after compaction."""
import pytest

from crosscheck import engine, ledger, planner, recovery


def test_repair_compaction_and_narrow_cleanup(repo, cfg_for, monkeypatch):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "session_a")
    path = repo / "job.py"
    path.write_bytes(b"value = 0\n")
    before = planner.file_hash(path)
    after = planner._content_hash(b"value = 1\n")
    intent = recovery.repair(repo, "session_a", "job.py", before, after, "set initial value")
    first = engine.packet_prompt(repo, cfg, "t0", "job.py", session_id="session_a")
    assert recovery.packet(repo, "session_a", first["ticket"]) == first["prompt"]
    assert recovery.worklist(repo, cfg, "session_a")["repairs"][0]["disposition"] == "pending"
    path.write_bytes(b"value = 2\n")
    assert recovery.worklist(repo, cfg, "session_a")["repairs"][0]["disposition"] == "inspect"
    with pytest.raises(ValueError):
        recovery.finalize(repo, cfg, "session_a", True)
    path.write_bytes(b"value = 1\n")
    assert recovery.worklist(repo, cfg, "session_a")["repairs"][0]["disposition"] == "applied"
    second = engine.packet_prompt(repo, cfg, "t0", "job.py", session_id="session_a")
    engine.record_review(repo, cfg, "t0", {"verdict":"clean","findings":[]}, "fixture", ticket=second["ticket"])
    engine.record_verification(repo, cfg, outcome="pass", commands=["fixture"], scenarios=["resume"],
                               results="value == 1", not_exercised=["live provider"], session_id="session_a")
    unrelated = repo / ".crosscheck" / "notes.txt"
    unrelated.write_text("user-owned")
    assert len(recovery.finalize(repo, cfg, "session_a")["eligible"]) == 2
    original_append = ledger.append
    def full_disk(root, record):
        if record["kind"] == "finalized":
            raise OSError("simulated full disk")
        return original_append(root, record)
    with monkeypatch.context() as patch:
        patch.setattr(ledger, "append", full_disk)
        with pytest.raises(OSError, match="full disk"):
            recovery.finalize(repo, cfg, "session_a", True)
    assert recovery.packet(repo, "session_a", second["ticket"]) == second["prompt"]
    # A locked DELETE rolls back the full transaction after the receipt is durable.
    with recovery.store() as db:
        db.execute("""CREATE TRIGGER locked_packet BEFORE DELETE ON packets
                      BEGIN SELECT RAISE(ABORT,'simulated locked packet'); END""")
    import sqlite3
    with pytest.raises(sqlite3.DatabaseError, match="locked packet"):
        recovery.finalize(repo, cfg, "session_a", True)
    assert recovery.packet(repo, "session_a", second["ticket"]) == second["prompt"]
    with recovery.store() as db:
        db.execute("DROP TRIGGER locked_packet")
    result = recovery.finalize(repo, cfg, "session_a", True)
    assert result["cleaned"] == 2
    assert recovery.finalize(repo, cfg, "session_a", True)["receipt"] == result["receipt"]
    assert unrelated.read_text() == "user-owned"
    ids = {r["id"] for r in ledger.records(repo)}
    assert {intent["id"], result["receipt"]} <= ids
    with pytest.raises(ValueError):
        recovery.packet(repo, "session_a", second["ticket"])


def test_late_delegated_result_after_turn_end(repo, cfg_for):
    from crosscheck import runs
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "chat")
    (repo / "example.py").write_text("value = 1")
    owner = runs.create(repo, "chat", "turn")
    ticket = engine.packet_prompt(repo, cfg, "t0", "example.py", session_id="chat", **{
        "run_id": owner["run_id"], "owner_token": owner["owner_token"]})["ticket"]
    runs.close_turn("chat", "turn")
    with pytest.raises(ValueError, match="cancelled"):
        engine.record_review(repo, cfg, "t0", {"verdict":"clean","findings":[]}, "late", ticket=ticket)
    assert not any(r.get("ticket") == ticket and r["kind"] == "review" for r in ledger.records(repo))


def test_multiple_repairs_and_replacement_for_revoked_ticket(repo, cfg_for):
    from crosscheck import runs
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "chat")
    path = repo / "job.py"
    path.write_bytes(b"x=0")
    for i in range(2):
        after = f"x={i+1}".encode()
        recovery.repair(repo, "chat", "job.py", planner.file_hash(path),
                        planner._content_hash(after), f"advance to {i+1}")
        path.write_bytes(after)
    assert [r["disposition"] for r in recovery.worklist(repo, cfg, "chat")["repairs"]] == ["applied"] * 2
    def ticket(turn):
        owner = runs.create(repo, "chat", turn)
        packet = engine.packet_prompt(repo, cfg, "t0", "job.py", session_id="chat",
                                      run_id=owner["run_id"], owner_token=owner["owner_token"])
        return packet["ticket"]
    first, second = ticket("first"), ticket("second")
    accepted = engine.record_review(repo, cfg, "t0", {"verdict":"clean", "findings":[]},
                                    "reviewer", ticket=second)
    engine.record_verification(repo, cfg, outcome="pass", commands=["fixture"], scenarios=["resume"],
                               results="x=2", not_exercised=["live provider"], session_id="chat")
    with pytest.raises(ValueError, match="unanswered"):
        recovery.finalize(repo, cfg, "chat", True)
    runs.close_turn("chat", "first")
    preview = recovery.finalize(repo, cfg, "chat")
    assert next(i for i in preview["eligible"] if i["ticket"] == first)["superseded_by"] == accepted["recorded"]
    assert recovery.finalize(repo, cfg, "chat", True)["cleaned"] == 2
