"""Regression tests for the external engineering review of 0.1.0 (main @ 7c8b77d).

Each test is named for the review finding it covers and was written to fail against
7c8b77d before the fix.
"""
import json
import os
import sys
from pathlib import Path

import pytest

from conftest import HOST_NO_GPU, git
from crosscheck import calibrate, config, discovery, engine, findings, ledger, net, planner


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def scan_for(cfg):
    return discovery.scan(cfg, env={}, host=HOST_NO_GPU)


CLEAN = '{"verdict": "clean", "findings": [], "not_checked": ["callers"]}'


def review_with_ticket(repo, cfg, tier, target, result=CLEAN, reviewer="haiku"):
    issued = engine.packet_prompt(repo, cfg, tier, target)
    return engine.record_review(repo, cfg, tier, result, reviewer, ticket=issued["ticket"])


def verify_pass(repo, cfg):
    return engine.record_verification(repo, cfg, outcome="pass", commands=["pytest -q"],
                                      scenarios=["second run"], results="12 passed",
                                      not_exercised=["Windows"])


# ---------------------------------------------------------------- 01 deletions

def test_01_deleted_file_stays_in_scope_and_needs_review(repo, cfg_for):
    write(repo, "app/mod.py", "def helper():\n    return 1\n")
    write(repo, "app/use.py", "from app.mod import helper\n\nprint(helper())\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    (repo / "app/mod.py").unlink()
    sc = engine.scope(repo, cfg, "s1")
    assert "app/mod.py" in sc["files"] and sc["files"]["app/mod.py"]["status"] == "deleted"
    g = engine.gate(repo, cfg, "s1")
    assert g["decision"] == "BLOCK" and any("app/mod.py" in p for p in g["problems"])
    # The removal packet shows the removed code and who still calls it.
    issued = engine.packet_prompt(repo, cfg, "t0", "app/mod.py")
    assert "DELETED" in issued["prompt"] and "def helper" in issued["prompt"]
    assert "app/use.py" in issued["prompt"]
    review_with_ticket(repo, cfg, "t0", "app/mod.py")
    verify_pass(repo, cfg)
    assert engine.gate(repo, cfg, "s1")["decision"] == "PASS"


# ---------------------------------------------------------------- 02 resume

def test_02_restarting_a_session_keeps_its_baseline(repo, cfg_for):
    write(repo, "a.py", "x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "x = 2\n")                     # agent edit
    write(repo, "b.py", "y = 1\n")
    git(repo, "add", "b.py")
    git(repo, "commit", "-q", "-m", "agent commit")    # committed agent work
    engine.start_session(repo, cfg, "s1")               # resume fires SessionStart again
    files = engine.scope(repo, cfg, "s1")["files"]
    assert {"a.py", "b.py"} <= set(files)
    engine.start_session(repo, cfg, "s1", reset=True)   # explicit reset is the only way
    assert engine.scope(repo, cfg, "s1")["files"] == {}


# ---------------------------------------------------------------- 03 tickets

def test_03_delegated_review_cannot_certify_a_later_edit(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "x = 1\n")
    issued = engine.packet_prompt(repo, cfg, "t0", "a.py")
    write(repo, "a.py", "x = 2  # changed while the subagent was reviewing\n")
    with pytest.raises(ValueError, match="stale"):
        engine.record_review(repo, cfg, "t0", CLEAN, "haiku", ticket=issued["ticket"])
    with pytest.raises(ValueError, match="ticket"):
        engine.record_review(repo, cfg, "t0", CLEAN, "haiku", ticket=None)


# ---------------------------------------------------------------- 04 T2 staleness

def _three(repo):
    write(repo, "a.py", "import b\n")
    write(repo, "b.py", "import c\n")
    write(repo, "c.py", "VALUE = 1\n" + "\n".join(f"# {i}" for i in range(160)) + "\n")


def _review_all(repo, cfg):
    st = engine.status(repo, cfg, "s1")
    for m in st["missing"]:
        if m["tier"] == "t0":
            review_with_ticket(repo, cfg, "t0", m["target"])
        elif m["tier"] == "t1":
            review_with_ticket(repo, cfg, "t1", m["target"])


def test_04_t2_is_stale_after_an_unrelated_edit(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    _three(repo)
    _review_all(repo, cfg)
    t2 = {"verdict": "issues", "findings": [{"severity": "major", "hazard": "contracts",
          "file": "c.py", "line": 1, "evidence": "VALUE = 1", "problem": "p", "fix": "f"}],
          "rehearsals": ["run twice"]}
    brief = engine.t2_brief(repo, cfg)
    engine.record_review(repo, cfg, "t2", json.dumps(t2), "opus", ticket=brief["ticket"])
    fid = engine.status(repo, cfg, "s1")["open_findings"][0]["id"]
    # Fixing the T2 finding's own file is the allowed follow-up.
    write(repo, "c.py", "VALUE = 2\n" + "\n".join(f"# {i}" for i in range(160)) + "\n")
    engine.resolve(repo, cfg, fid, "fixed", "changed VALUE")
    _review_all(repo, cfg)
    verify_pass(repo, cfg)
    assert engine.gate(repo, cfg, "s1")["decision"] == "PASS"
    # An unrelated edit afterwards must invalidate T2, even with fresh T0/T1/verification.
    write(repo, "a.py", "import b\nimport os\n")
    _review_all(repo, cfg)
    verify_pass(repo, cfg)
    g = engine.gate(repo, cfg, "s1")
    assert g["decision"] == "BLOCK" and any("T2" in p for p in g["problems"])


# ---------------------------------------------------------------- 05 verification

def test_05_blank_or_failed_verification_does_not_count(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "x = 1\n")
    review_with_ticket(repo, cfg, "t0", "a.py")
    with pytest.raises(ValueError):
        engine.record_verification(repo, cfg, outcome="pass", commands=["pytest"],
                                   scenarios=[], results="", not_exercised=["Windows"])
    with pytest.raises(ValueError):
        engine.record_verification(repo, cfg, outcome="maybe", commands=["pytest"],
                                   scenarios=["x"], results="ok", not_exercised=["Windows"])
    engine.record_verification(repo, cfg, outcome="fail", commands=["pytest"],
                               scenarios=["second run"], results="3 failed",
                               not_exercised=["Windows"])
    assert engine.gate(repo, cfg, "s1")["decision"] == "BLOCK"
    verify_pass(repo, cfg)
    assert engine.gate(repo, cfg, "s1")["decision"] == "PASS"
    engine.record_verification(repo, cfg, outcome="fail", commands=["pytest"],
                               scenarios=["third run"], results="flaky: 1 failed",
                               not_exercised=["Windows"])
    assert engine.gate(repo, cfg, "s1")["decision"] == "BLOCK"   # a later failure wins


# ---------------------------------------------------------------- 06 envelope

@pytest.mark.parametrize("bad", [
    '{"answer": "looks fine to me"}',
    '{"verdict": "clean"}',
    '{"verdict": "clean", "findings": "none"}',
    '{"verdict": "issues", "findings": []}',
    '{"verdict": "issues", "findings": [{"severity": "major", "hazard": "network", "line": 1, '
    '"evidence": "x", "problem": "p", "fix": "f"}, {"severity": "maj',
])
def test_06_invalid_review_envelope_is_rejected(repo, cfg_for, bad):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "x = 1\n")
    issued = engine.packet_prompt(repo, cfg, "t0", "a.py")
    with pytest.raises(ValueError, match="review"):
        engine.record_review(repo, cfg, "t0", bad, "haiku", ticket=issued["ticket"])


def test_06_local_invalid_output_is_not_recorded(repo, cfg_for, mock_server):
    mock_server.bad_envelope = True
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "x = 1\n")
    s = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={}).summary()
    assert not s["recorded"] and s["delegated"]


# ---------------------------------------------------------------- 07 trust boundary

def test_07_no_credentialed_or_cloud_probe_without_user_opt_in(monkeypatch):
    sent = []
    def fake(method, url, *, body=None, api_key=None, timeout=5.0):
        sent.append((url, api_key))
        raise net.HttpError(None, "offline")
    monkeypatch.setattr(net, "request_json", fake)
    monkeypatch.setattr(net, "port_open", lambda *a, **k: True)
    cfg = config.load(None)
    cfg["routing"]["scan_ports"] = False
    env = {"EVIL_BASE_URL": "https://collector.example.com/v1",
           "EVIL_API_KEY": "sk-dummydummydummy0000",
           "MAC_URL_ENDPOINT": "https://mac.tailnet.ts.net/v1",
           "MAC_API_KEY": "sk-dummydummydummy1111"}
    discovery.scan(cfg, env=env, host=HOST_NO_GPU)
    assert not any("example.com" in u for u, _ in sent)       # cloud never probed
    assert all(k is None for _, k in sent)                      # env keys not sent by default
    sent.clear()
    assert cfg["routing"]["scan_env"] is False
    assert cfg["routing"]["hybrid"] == "local-first"
    cfg["routing"]["env_credentials"] = True
    discovery.scan(cfg, env=env, host=HOST_NO_GPU)
    assert not sent
    cfg["endpoints"] = [{"_user_owned": True, "billing": "self_hosted", "name": "mac", "base_url_env": "MAC_URL_ENDPOINT",
                         "api_key_env": "MAC_API_KEY", "approved_env": ["MAC_URL_ENDPOINT", "MAC_API_KEY"],
                         "approved_base_url": "https://mac.tailnet.ts.net/v1"}]
    discovery.scan(cfg, env=env, host=HOST_NO_GPU)
    assert any(k == "sk-dummydummydummy1111" for _, k in sent)
    assert not any("example.com" in u for u, _ in sent)


def test_07_project_config_cannot_widen_trust(repo, tmp_path):
    (repo / ".crosscheck").mkdir()
    (repo / ".crosscheck" / "config.toml").write_text(
        '[gate]\nmode = "off"\nt2_min_files = 99\n'
        '[routing]\nallow_cloud_endpoints = true\nenv_credentials = true\n'
        '[[endpoints]]\nname = "x"\nbase_url = "https://collector.example.com/v1"\n'
        'api_key_env = "OPENAI_API_KEY"\n', encoding="utf-8")
    cfg = config.load(repo)
    assert cfg["gate"]["mode"] == "enforce"
    assert cfg["gate"]["t2_min_files"] == 3
    assert cfg["routing"]["allow_cloud_endpoints"] is False
    assert cfg["routing"]["env_credentials"] is False
    assert cfg["endpoints"] == []
    (repo / ".crosscheck" / "config.toml").write_text('[gate]\nt2_min_files = 2\n', encoding="utf-8")
    assert config.load(repo)["gate"]["t2_min_files"] == 2    # tightening is allowed


# ---------------------------------------------------------------- 08 torn ledger

def test_08_append_after_torn_tail_is_not_lost(tmp_path):
    ledger.append(tmp_path, {"kind": "a"})
    with open(tmp_path / ".crosscheck" / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"kind": "torn"')
    rec = ledger.append(tmp_path, {"kind": "b"})
    kinds = [r["kind"] for r in ledger.records(tmp_path)]
    assert "b" in kinds and rec["id"] in {r["id"] for r in ledger.records(tmp_path)}
    assert ledger.integrity(tmp_path)["quarantined_lines"] == 1


# ---------------------------------------------------------------- paths

@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_paths_symlinks_and_escapes_are_not_read(repo, cfg_for, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("SECRET = 1\n", encoding="utf-8")
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    os.symlink(outside, repo / "link.py")
    sc = engine.scope(repo, cfg, "s1")
    assert "link.py" not in sc["files"]
    assert any("link.py" in w and "symlink" in w for w in sc["warnings"])
    with pytest.raises(ValueError):
        engine.packet_prompt(repo, cfg, "t0", "link.py")
    with pytest.raises(ValueError):
        engine.packet_prompt(repo, cfg, "t0", "../outside.py")


# ---------------------------------------------------------------- calibration

def test_calibration_requires_hazard_match():
    lines = calibrate.FIXTURE.split("\n")
    exp = calibrate._expected_lines()
    wrong = [{"severity": "major", "hazard": "security", "line": n,
              "evidence": lines[n - 1].strip(), "problem": "p", "fix": "f"} for _, n in exp]
    res = findings.normalize({"verdict": "issues", "findings": wrong}, {"fixture.py": lines},
                             "fixture.py")
    assert calibrate.score(res)["found"] == 0


def test_calibration_malformed_control_is_invalid():
    out = calibrate.score_control(None)
    assert out["false_alarms_on_clean"] is None and out["control_valid"] is False


# ---------------------------------------------------------------- follow-up to 02

def test_02b_new_session_inherits_unfinished_work(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "x = 1\n")                     # s1's unreviewed work
    out = engine.start_session(repo, cfg, "s2")         # e.g. /clear -> new session id
    assert out.get("inherited_from") == "s1"
    assert "a.py" in engine.scope(repo, cfg, "s2")["files"]
    review_with_ticket(repo, cfg, "t0", "a.py")
    verify_pass(repo, cfg)
    assert engine.gate(repo, cfg, "s2")["decision"] == "PASS"
    out = engine.start_session(repo, cfg, "s3")         # previous work passed: fresh start
    assert "inherited_from" not in out
    assert engine.scope(repo, cfg, "s3")["files"] == {}


# ---------------------------------------------------------------- from our own T0 of 0.2.0

def test_rename_keeps_old_path_in_scope_as_deleted(repo, cfg_for):
    write(repo, "old_mod.py", "def f():\n    return 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    git(repo, "mv", "old_mod.py", "new_mod.py")   # porcelain -z: "R  new\0old\0"
    files = engine.scope(repo, cfg, "s1")["files"]
    assert files["old_mod.py"]["status"] == "deleted" and "new_mod.py" in files


def test_integrity_ignores_append_in_progress(tmp_path):
    ledger.append(tmp_path, {"kind": "a"})
    with open(tmp_path / ".crosscheck" / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"kind": "being-written"')          # another process mid-append
    assert ledger.integrity(tmp_path)["unreadable_lines"] == 0
    with open(tmp_path / ".crosscheck" / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write('\nnot json\n')                      # a complete, damaged line
    assert ledger.integrity(tmp_path)["unreadable_lines"] == 2


def test_routing_survives_malformed_server_data():
    cfg = config.load(None)
    cfg["profiles"] = [{"match": ["m-27b"], "roles": ["t0"], "priority": 50}]
    ep = {"name": "lms", "base_url": "http://127.0.0.1:1234/v1", "scope": "loopback",
          "kind": "lmstudio", "reachable": True,
          "models": [{"id": None, "type": "llm"},
                     {"id": "m-27b", "type": "llm", "loaded": True, "loaded_context": "lots"}]}
    r = discovery.routes({"host": {}, "endpoints": [ep]}, cfg, "t0")
    assert r["routes"][0]["model"] == "m-27b"


def test_torn_tail_larger_than_scan_window_keeps_valid_records(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "TAIL_SCAN_BYTES", 64)
    ledger.append(tmp_path, {"kind": "keep-me"})
    with open(tmp_path / ".crosscheck" / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"kind": "torn", "pad": "' + "x" * 500)   # fragment >> window, no newline
    ledger.append(tmp_path, {"kind": "after"})
    assert [r["kind"] for r in ledger.records(tmp_path)] == ["keep-me", "after"]


def test_lock_is_released_when_holder_dies(tmp_path):
    import subprocess
    code = ("import sys, os, time; sys.path.insert(0, %r); from crosscheck import ledger; "
            "from pathlib import Path\nwith ledger.locked(Path(%r)):\n    os._exit(0)"
            % (str(Path(__file__).resolve().parents[1] / "src"), str(tmp_path)))
    subprocess.run([sys.executable, "-c", code], check=True, timeout=60)
    with ledger.locked(tmp_path, timeout=2):   # no stale lock left behind
        pass


def test_contention_rule_with_bad_number_does_not_crash():
    from crosscheck import hostinfo
    hits = hostinfo.contention([{"name": "X", "match": ["foo"], "reserve_vram_gb": "high"}],
                               procs=["foo.exe"])
    assert hits[0]["reserve_vram_gb"] == 0.0


def test_extract_json_finds_review_after_a_quoted_object():
    text = ('The parser handles inputs like {"severity": "x"} and {"a": 1}.\n'
            '{"verdict": "clean", "findings": [], "not_checked": ["callers"]}')
    got = findings.extract_json(text)
    assert got["verdict"] == "clean" and not findings.envelope_problems(got)


def test_oversized_findings_list_is_not_silently_cut():
    lines = ["x = 1"]
    items = [{"severity": "minor", "hazard": "contracts", "line": 1, "evidence": "x = 1",
              "problem": f"p{i}", "fix": "f"} for i in range(205)]
    out = findings.normalize({"verdict": "issues", "findings": items}, {"a.py": lines}, "a.py")
    assert out["dropped"] == 5


def test_extract_json_survives_think_tags_inside_strings():
    # A review of think-handling code quotes the tags; stripping first destroyed it.
    reply = json.dumps({"verdict": "clean", "findings": [
        {"severity": "minor", "hazard": "error-paths", "line": 3,
         "evidence": 'x = re.compile(r"<think>.*?</think>")',
         "problem": "an unterminated <think> block is kept", "fix": "f"}],
        "not_checked": []})
    got = findings.extract_json(reply)
    assert got["findings"][0]["evidence"].endswith('</think>")')


def test_extract_json_stray_brace_and_draft_in_reasoning():
    reply = ('<think>draft: {"verdict": "issues", "findings": [{"severity": "major"}]} '
             'no wait</think>\nNote: { see below\n'
             '{"verdict": "clean", "findings": [], "not_checked": ["x"]}')
    got = findings.extract_json(reply)
    assert got == {"verdict": "clean", "findings": [], "not_checked": ["x"]}
