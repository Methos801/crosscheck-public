from unittest.mock import Mock
import json
import sqlite3

import pytest

from crosscheck import qualification_cases, trials


def test_busy_results_database_resumes_without_repeating_committed_trials(repo, tmp_path, cfg_for,
                                                                          mock_server, monkeypatch, capsys):
    from contextlib import closing
    from crosscheck import qualify

    cfg = cfg_for(repo)
    monkeypatch.setattr(qualify.config, "load", lambda: cfg)
    output = tmp_path / "existing.sqlite3"
    args = ["--root", str(repo), "--endpoint", "mock", "--model", "good-coder-14b",
            "--role", "t0", "--deployment", "loopback", "--limit", "1", "--repeat", "1",
            "--out", str(output)]
    assert qualify.main(args) == 0
    calls = len(mock_server.requests)
    assert calls > 0
    with closing(sqlite3.connect(output)) as other:
        other.execute("BEGIN IMMEDIATE")
        assert qualify.main(args) == 2
        assert "rerun with the same --out" in capsys.readouterr().out
        other.rollback()
    assert qualify.main(args) == 0
    assert len(mock_server.requests) == calls
    with closing(sqlite3.connect(output)) as saved:
        assert saved.execute("SELECT count(*) FROM trials").fetchone()[0] == 2


def test_delayed_chat_qualification_requires_live_owner_before_discovery(repo, tmp_path, monkeypatch):
    from crosscheck import qualify, runs

    monkeypatch.setenv("CODEX_THREAD_ID", "session_a")
    scan = Mock(side_effect=AssertionError("revoked qualification reached discovery"))
    monkeypatch.setattr(qualify.discovery, "scan", scan)
    output = tmp_path / "trials.sqlite3"
    args = ["--root", str(repo), "--endpoint", "fixture", "--model", "fixture",
            "--role", "t0", "--deployment", "fixture", "--out", str(output)]
    with pytest.raises(SystemExit) as refused:
        qualify.main(args)
    assert refused.value.code == 2
    owner = runs.create(repo, "session_a", "finished-turn")
    monkeypatch.setenv("CROSSCHECK_OWNER_TOKEN", owner["owner_token"])
    runs.close_turn("session_a", "finished-turn")
    with pytest.raises(SystemExit) as closed:
        qualify.main([*args, "--run", owner["run_id"]])
    assert closed.value.code == 2
    assert not scan.called and not output.exists() and not runs.jobs(owner["run_id"])


def test_owned_qualification_discards_cancelled_trial_and_peer_can_finish(
        repo, tmp_path, mock_server, monkeypatch):
    from crosscheck import config, qualify, runs

    config.home_dir().mkdir(exist_ok=True)
    (config.home_dir() / "config.toml").write_text(
        '[routing]\nscan_env=false\nscan_ports=false\nauto_load="never"\n'
        '[[endpoints]]\nname="mock"\nkind="lmstudio"\nbase_url=' + json.dumps(mock_server.base),
        encoding="utf-8")
    monkeypatch.setenv("CODEX_THREAD_ID", "session_a")
    args = ["--root", str(repo), "--endpoint", "mock", "--model", "good-coder-14b",
            "--role", "t0", "--deployment", "loopback fixture", "--repeat", "1", "--limit", "1",
            "--case-seconds", "12", "--budget-seconds", "45"]
    owner = runs.create(repo, "session_a", "cancel")
    peer = runs.create(repo, "session_a", "peer")
    monkeypatch.setenv("CROSSCHECK_OWNER_TOKEN", owner["owner_token"])
    mock_server.on_request = lambda body: runs.cancel(owner["run_id"])
    cancelled = tmp_path / "cancel.sqlite3"
    assert qualify.main([*args, "--run", owner["run_id"], "--out", str(cancelled)]) == 2
    with sqlite3.connect(cancelled) as db:
        assert db.execute("SELECT count(*) FROM trials").fetchone()[0] == 0
    assert runs.jobs(owner["run_id"])[0]["state"] == "stopped"
    assert len(mock_server.requests) == 1
    monkeypatch.setenv("CROSSCHECK_OWNER_TOKEN", peer["owner_token"])
    mock_server.on_request = None
    finished = tmp_path / "finished.sqlite3"
    assert qualify.main([*args, "--run", peer["run_id"], "--out", str(finished)]) == 0
    with sqlite3.connect(finished) as db:
        assert db.execute("SELECT count(*) FROM trials").fetchone()[0] == 2
    assert runs.jobs(peer["run_id"])[0]["state"] == "finished"


def test_cases_are_paired_and_verdict_never_enters_review_prompt():
    for suite in (qualification_cases.UNITS, qualification_cases.SEAMS):
        assert len({c.key for c in suite}) == 6
        for c in suite:
            good, faulty = c.sources(False), c.sources(True)
            assert good.keys() == faulty.keys()
            assert [p for p in good if good[p] != faulty[p]] == [c.file]
            reviewer = Mock(max_tokens=512)
            reviewer._chat.return_value = ('{"verdict":"clean","findings":[]}', "stop")
            for sources in (good, faulty):
                trials.review_case(reviewer, sources, "compact")
            # Aside from the single edited source line, the reviewer sees identical
            # instructions and context on the clean and faulty variants.
            normalized = []
            for call, sources in zip(reviewer._chat.call_args_list, (good, faulty)):
                prompt = "\n".join(message["content"] for message in call.args[0])
                assert c.key not in prompt
                changed_line = next(line for line, other in zip(
                    sources[c.file].splitlines(), (faulty if sources is good else good)[c.file].splitlines()
                ) if line != other)
                assert changed_line in prompt
                normalized.append(prompt.replace(changed_line, "<changed line>", 1))
            assert normalized[0] == normalized[1]


def test_missing_invalid_and_unadjudicated_trials_remain_in_denominator():
    cases = {"case"}
    rows = [{"case":"case", "faulty":True, "repeat":1, "first_valid":True, "findings":[]},
            {"case":"case", "faulty":False, "repeat":1, "first_valid":False, "findings":[]}]
    report = trials.summarize(rows, cases, 3)
    assert (report["expected"], report["missing"], report["first_valid"]) == (6, 4, 1)
    assert report["adjudicated_hits"] == {"case": 0}


def test_invalid_clean_reply_still_counts_its_evidence_backed_false_alarm():
    rows = [{"case": "case", "faulty": False, "repeat": 1, "first_valid": False,
             "findings": [{"severity": "blocker", "evidence_ok": True},
                          {"severity": "major", "evidence_ok": False}]}]
    report = trials.summarize(rows, {"case"}, 1)
    assert (report["first_valid"], report["critical_alarms"], report["major_alarms"]) == (0, 1, 0)
