"""A seam advances only after its own exact members clear file review."""
from crosscheck import engine
from test_engine import scan_for, three_files, write


def test_session_a_review_replans_after_an_early_fix(repo, cfg_for, mock_server):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "session_a")
    three_files(repo)

    def run(tier):
        return engine.run(repo, cfg, tier, session_id="session_a", report=scan_for(cfg),
                          env={}).summary()

    before = len(mock_server.requests)
    first = run("t1")
    assert first["waiting"] and first["packets_total"] == 0
    assert len(mock_server.requests) == before

    assert run("t0")["recorded"]
    blocked = run("t1")
    assert any("app/net.py" in members for members in blocked["waiting"].values())
    write(repo, "app/net.py", "def get(url):\n    return url\n")
    missing = engine.status(repo, cfg, "session_a")["missing"]
    assert [m["target"] for m in missing if m["tier"] == "t0"] == ["app/net.py"]
    assert run("t1")["waiting"]
    later = run("t0")
    assert [r["target"] for r in later["recorded"]] == ["app/net.py"]
    final = run("t1")
    assert len(final["recorded"]) == 1 and not final["waiting"]
