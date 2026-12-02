import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import HOST_NO_GPU, git
from crosscheck import discovery, engine, hooks, ledger, planner

SRC = Path(__file__).resolve().parents[1] / "src"


def write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def three_files(root):
    write(root, "app/net.py", "import urllib.request\n\ndef get(u):\n"
          "    return urllib.request.urlopen(u)  # BUG_HERE\n")
    write(root, "app/store.py", "import json\n\ndef save(p, d):\n    json.dump(d, open(p, 'w'))\n")
    write(root, "app/main.py", "from app.net import get\nfrom app import store\n\n"
          "def run():\n    store.save('x', get('http://h'))\n" + "\n".join(
              f"# line {i}" for i in range(160)) + "\n")


def scan_for(cfg):
    return discovery.scan(cfg, env={}, host=HOST_NO_GPU)


def test_changed_files_baseline_and_commit(repo, cfg_for):
    cfg = cfg_for(repo)
    write(repo, "human.py", "x = 1\n")  # the human's edit, before the session
    engine.start_session(repo, cfg, "s1")
    write(repo, "agent.py", "y = 2\n")
    sc = engine.scope(repo, cfg, "s1")
    assert sorted(sc["files"]) == ["agent.py"] and sc["preexisting_unchanged"] == ["human.py"]
    git(repo, "add", "agent.py")
    git(repo, "commit", "-q", "-m", "agent work")  # committing must not hide it
    assert "agent.py" in engine.scope(repo, cfg, "s1")["files"]
    write(repo, "human.py", "x = 2\n")  # agent touched the human's file: now in scope
    assert "human.py" in engine.scope(repo, cfg, "s1")["files"]
    write(repo, "notes.md", "not code\n")
    assert "notes.md" not in engine.scope(repo, cfg, "s1")["files"]


def test_clusters_python_js_gdscript(repo):
    write(repo, "pkg/a.py", "from pkg.b import thing\n")
    write(repo, "pkg/b.py", "def thing():\n    pass\n")
    write(repo, "web/x.ts", "import { y } from './y'\n")
    write(repo, "web/y.ts", "export const y = 1\n")
    write(repo, "game/player.gd", "class_name PlayerBody\nextends Node\n")
    write(repo, "game/level.gd", "var p: PlayerBody\n")
    write(repo, "lonely.py", "z = 3\n")
    files = ["pkg/a.py", "pkg/b.py", "web/x.ts", "web/y.ts", "game/player.gd",
             "game/level.gd", "lonely.py"]
    cl = planner.clusters(repo, files)
    assert ["pkg/a.py", "pkg/b.py"] in cl
    assert ["web/x.ts", "web/y.ts"] in cl
    assert ["game/level.gd", "game/player.gd"] in cl
    assert not any("lonely.py" in c for c in cl)


def test_full_flow_to_pass_and_back(repo, cfg_for, mock_server):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    three_files(repo)
    g = engine.gate(repo, cfg, "s1")
    assert g["decision"] == "BLOCK"
    st = g["status"]
    assert st["requirements"]["t2_required"]
    assert len(st["requirements"]["t1_clusters"]) == 1

    job = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={})
    s = job.summary()
    assert s["packets_finished"] == 3 and not s["delegated"], s
    flagged = [r for r in s["recorded"] if r["verdict"] == "issues"]
    assert [r["target"] for r in flagged] == ["app/net.py"]
    # The mock wraps JSON in <think> and a fence; structured output was requested.
    assert all("response_format" in b for p, b in mock_server.requests if p.endswith("completions"))

    g = engine.gate(repo, cfg, "s1")
    assert any("app/net.py" in p and "open t0 major" in p for p in g["problems"])
    write(repo, "app/net.py", "import urllib.request\n\ndef get(u):\n"
          "    return urllib.request.urlopen(u, timeout=30)\n")
    engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={})
    engine.run(repo, cfg, "t1", session_id="s1", report=scan_for(cfg), env={})
    st = engine.status(repo, cfg, "s1")
    assert st["t0"] == {"app/main.py": "ok", "app/net.py": "ok", "app/store.py": "ok"}
    assert set(st["t1"].values()) == {"ok"}
    assert st["t2"] == "missing" and st["verification"] == "missing"

    t2 = {"verdict": "issues", "findings": [{"severity": "major", "hazard": "io-filesystem",
          "file": "app/store.py", "line": 4, "evidence": "json.dump(d, open(p, 'w'))",
          "problem": "non-atomic write, handle never closed", "fix": "tmp + os.replace"}],
          "rehearsals": ["save while another process reads"]}
    brief = engine.t2_brief(repo, cfg, "s1")
    rec = engine.record_review(repo, cfg, "t2", json.dumps(t2), "host-opus", ticket=brief["ticket"])
    assert rec["findings"] == 1 and rec["rehearsals"]
    fid = engine.status(repo, cfg, "s1")["open_findings"][0]["id"]
    engine.resolve(repo, cfg, fid, "fixed", "used os.replace")
    # A later clean review cannot erase an earlier unresolved finding on the same bytes.
    another = engine.t2_brief(repo, cfg, "s1")
    engine.record_review(repo, cfg, "t2", {"verdict": "clean", "findings": [],
                         "rehearsals": ["retry the same save"]}, "second reviewer", ticket=another["ticket"])
    # Claimed fixed but file unchanged -> still blocks.
    assert any("not changed since T2" in p for p in engine.gate(repo, cfg, "s1")["problems"])
    write(repo, "app/store.py", "import json, os\n\ndef save(p, d):\n"
          "    tmp = p + '.tmp'\n    with open(tmp, 'w') as fh:\n        json.dump(d, fh)\n"
          "    os.replace(tmp, p)\n")
    engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={})
    engine.run(repo, cfg, "t1", session_id="s1", report=scan_for(cfg), env={})
    with pytest.raises(ValueError):
        engine.record_verification(repo, cfg, outcome="pass", commands=["pytest"],
                                   scenarios=["x"], results="ok", not_exercised=["nothing"])
    engine.record_verification(repo, cfg, outcome="pass", commands=["pytest -q"],
                               scenarios=["two writers"], results="12 passed",
                               not_exercised=["Windows path handling"])
    g = engine.gate(repo, cfg, "s1")
    assert g["decision"] == "PASS", g["problems"]
    # Any further change reopens T0 for that file and the verification.
    write(repo, "app/main.py", "from app.net import get\n")
    g = engine.gate(repo, cfg, "s1")
    assert g["decision"] == "BLOCK"
    assert any("app/main.py" in p for p in g["problems"])
    assert any("verification" in p for p in g["problems"])


def test_parallel_clean_review_does_not_clear_open_finding(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "value = 1 / 0\n")
    issue = {"severity": "major", "hazard": "error-paths", "file": "one.py", "line": 1,
             "evidence": "value = 1 / 0", "problem": "Division by zero during import",
             "fix": "Use a nonzero denominator"}
    for findings in ([issue], []):
        ticket = engine.packet_prompt(repo, cfg, "t0", "one.py")["ticket"]
        engine.record_review(repo, cfg, "t0", {"verdict": "issues" if findings else "clean",
                             "findings": findings}, "reviewer", ticket=ticket)
    assert engine.status(repo, cfg, "s1")["t0"]["one.py"] == "open-findings"


def test_deletion_ticket_tracks_the_caller_revision(repo, cfg_for):
    write(repo, "helpers.py", "def helper(): return 1\n")
    write(repo, "caf\u00e9.py", "from helpers import helper\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "with a caller")
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "deletion")
    (repo / "helpers.py").unlink()
    ticket = engine.packet_prompt(repo, cfg, "t0", "helpers.py")["ticket"]
    write(repo, "caf\u00e9.py", "from helpers import helper\nresult = helper()\n")
    with pytest.raises(ValueError, match="stale ticket"):
        engine.record_review(repo, cfg, "t0", {"verdict": "clean", "findings": []}, "fixture", ticket=ticket)


def test_hallucinated_evidence_does_not_block(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1  # FAKE_EVIDENCE\n")
    engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={})
    st = engine.status(repo, cfg, "s1")
    assert st["t0"]["one.py"] == "ok" and len(st["unconfirmed"]) == 1


def test_structured_output_fallback_and_lmstudio_load(repo, cfg_for, mock_server):
    mock_server.reject_response_format = True
    mock_server.loaded = {"good-coder-14b": False}
    cfg = cfg_for(repo)
    cfg["routing"]["auto_load"] = "if-free"
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1\n")
    host = {"gpus": [{"vram_free_gb": 15.0}], "contention": []}
    report = discovery.scan(cfg, env={}, host=host)
    job = engine.run(repo, cfg, "t0", session_id="s1", report=report, env={})
    assert job.summary()["recorded"], job.summary()
    assert mock_server.loads and mock_server.loads[0]["context_length"] == 32768


def test_route_failure_delegates(repo, cfg_for, mock_server):
    mock_server.fail_all = True
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1\n")
    write(repo, "two.py", "y = 1\n")
    s = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={}).summary()
    assert s["done"] and len(s["delegated"]) == 2 and not s["recorded"]
    issued = engine.packet_prompt(repo, cfg, "t0", "one.py")
    assert "FILE: one.py" in issued["prompt"] and "Reply with ONE JSON object" in issued["prompt"]
    res = engine.record_review(repo, cfg, "t0", '{"verdict":"clean","findings":[]}',
                               "claude-haiku", ticket=issued["ticket"])
    assert res["verdict"] == "clean"
    assert engine.status(repo, cfg, "s1")["t0"]["one.py"] == "ok"


def test_file_changed_during_review_is_discarded(repo, cfg_for, mock_server):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1\n")
    mock_server.on_request = lambda body: write(repo, "one.py", "x = 2\n")
    s = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={}).summary()
    assert s["stale"] == ["one.py"] and not s["recorded"]


def test_no_routes_delegates_everything(repo, cfg_for):
    cfg = cfg_for(repo)
    cfg["endpoints"] = []
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1\n")
    s = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={}).summary()
    assert s["delegated"][0]["reason"].startswith("no local route")


def test_small_change_needs_only_t0_and_verification(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1\n")
    req = engine.status(repo, cfg, "s1")["requirements"]
    assert req["small_change"] and not req["t1_clusters"] and not req["t2_required"]


def test_waive_requires_user(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "r = get(u)  # BUG_HERE\n")
    engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={})
    fid = engine.status(repo, cfg, "s1")["open_findings"][0]["id"]
    with pytest.raises(ValueError):
        engine.resolve(repo, cfg, fid, "waived", "I think it's fine")
    engine.resolve(repo, cfg, fid, "waived", "user: 'ignore the timeout one'", user_approved=True)
    assert not engine.status(repo, cfg, "s1")["open_findings"]


def _hook(repo, event, payload):
    return hooks.handle(event, json.dumps(payload), cwd=str(repo))


def test_hook_flow_and_loop_guard(repo):
    # SessionStart records a baseline; first stop with no changes passes silently.
    assert _hook(repo, "session-start", {"session_id": "abc", "cwd": str(repo)}) == (0, "")
    assert _hook(repo, "stop", {"session_id": "abc", "cwd": str(repo)}) == (0, "")
    write(repo, "a.py", "x = 1\n")
    code, out = _hook(repo, "stop", {"sessionId": "abc", "cwd": str(repo)})  # Copilot casing
    data = json.loads(out)
    assert code == 0 and data["decision"] == "block" and "T0 unit review" in data["reason"]
    _hook(repo, "stop", {"session_id": "abc"})
    _hook(repo, "stop", {"session_id": "abc"})
    code, out = _hook(repo, "stop", {"session_id": "abc"})  # 4th block > limit of 3
    assert "systemMessage" in json.loads(out) and "decision" not in json.loads(out)


def test_hook_unknown_session_does_not_block(repo):
    write(repo, "a.py", "x = 1\n")
    code, out = _hook(repo, "stop", {"session_id": "new", "cwd": str(repo)})
    assert "decision" not in json.loads(out)
    assert "new" in ledger.load_state(repo)["sessions"]


def test_hook_outside_git_and_warn_mode(tmp_path, repo, monkeypatch):
    assert hooks.handle("stop", "{}", cwd=str(tmp_path)) == (0, "")
    monkeypatch.setenv("CROSSCHECK_GATE", "warn")
    _hook(repo, "session-start", {"session_id": "w"})
    write(repo, "a.py", "x = 1\n")
    out = json.loads(_hook(repo, "stop", {"session_id": "w"})[1])
    assert out["systemMessage"].startswith("Crosscheck (warn mode)")


def _child_env(repo):
    # Inherit the real environment: on Windows a child without SYSTEMROOT cannot even
    # initialize sockets (WinError 10106).
    return {**os.environ, "PYTHONPATH": str(SRC), "CROSSCHECK_HOME": str(repo / ".h")}


def test_cli_hook_subprocess_fails_open_on_garbage(repo):
    p = subprocess.run([sys.executable, "-m", "crosscheck", "hook", "stop"], input="not json",
                       capture_output=True, text=True, cwd=repo, env=_child_env(repo))
    assert p.returncode == 0, p.stderr
    assert "decision" not in p.stdout


def test_mcp_server_lists_tools(repo):
    """Raw JSON-RPC over stdio: initialize, then tools/list."""
    proc = subprocess.Popen([sys.executable, "-m", "crosscheck", "serve"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=repo,
                            env=_child_env(repo))
    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()
    import queue
    import threading
    lines: queue.Queue = queue.Queue()
    threading.Thread(target=lambda: [lines.put(x) for x in iter(proc.stdout.readline, "")]
                     + [lines.put("")], daemon=True).start()

    def recv(deadline=30):
        while True:
            try:
                line = lines.get(timeout=deadline)  # a hung server fails the test, not CI
            except queue.Empty:
                proc.kill()
                raise AssertionError(f"MCP server did not answer within {deadline}s")
            if not line:
                raise RuntimeError("MCP server closed stdout before returning a response")
            msg = json.loads(line)
            if "id" in msg:
                return msg
    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "t", "version": "0"}}})
        assert "result" in recv()
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in recv()["result"]["tools"]}
        assert {"crosscheck_gate", "crosscheck_review_start", "crosscheck_scan",
                "crosscheck_record_review", "crosscheck_record_verification"} <= names
        send({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "crosscheck_plan", "arguments": {"root": str(repo)}}})
        res = recv()
        assert "result" in res and not res["result"].get("isError"), res
    finally:
        proc.kill()
        proc.wait(timeout=30)  # reap it and release the pipe handles (Windows)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass


def test_capacity_error_drops_route_and_is_remembered(repo, cfg_for, mock_server):
    from crosscheck import endpoint_state
    import crosscheck.net as cnet
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1\n")
    real = cnet.request_json
    def fake(method, url, **kw):
        if url.endswith("/chat/completions"):
            raise cnet.HttpError(507, "HTTP 507: projected memory would exceed the metal_cap")
        return real(method, url, **kw)
    cnet.request_json = fake
    try:
        s = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={}).summary()
    finally:
        cnet.request_json = real
    assert s["delegated"] and any("no memory" in e for e in s["errors"])
    assert "good-coder-14b" in endpoint_state.load()["mock"]["failures"]


def test_assumed_endpoint_prefers_last_good_model(monkeypatch):
    from crosscheck import config, endpoint_state
    cfg = config.load(None)
    cfg["profiles"] = [{"match": ["a-27b", "b-27b"], "roles": ["t0"], "priority": 50}]
    ep = {"name": "mac", "base_url": "https://m.t.ts.net/v1", "scope": "tailnet", "kind": "openai",
          "reachable": True, "assume_available": True,
          "models": [{"id": "a-27b", "type": "llm"}, {"id": "b-27b", "type": "llm"}]}
    first = discovery.routes({"host": {}, "endpoints": [ep]}, cfg, "t0")["routes"][0]["model"]
    other = "b-27b" if first == "a-27b" else "a-27b"
    endpoint_state.remember("mac", other, True)
    assert discovery.routes({"host": {}, "endpoints": [ep]}, cfg, "t0")["routes"][0]["model"] == other


def test_hook_blocks_only_completion_claims(repo, tmp_path):
    _hook(repo, "session-start", {"session_id": "c"})
    write(repo, "a.py", "x = 1\n")
    q = _hook(repo, "stop", {"session_id": "c", "last_assistant_message":
                             "The parser reads the header first. Want me to change that?"})
    assert q == (0, "")
    claim = _hook(repo, "stop", {"session_id": "c", "last_assistant_message":
                                 "Done. All tests pass and the app works."})
    assert json.loads(claim[1])["decision"] == "block"
    honest = _hook(repo, "stop", {"session_id": "c", "last_assistant_message":
                                  "Implemented, but not reviewed: you asked me to skip review."})
    assert honest == (0, "")
    # Claude Code style transcript
    tr = tmp_path / "t.jsonl"
    tr.write_text("\n".join(json.dumps(e) for e in [
        {"type": "user", "message": {"role": "user", "content": "fix it"}},
        {"type": "assistant", "message": {"role": "assistant",
                                          "content": [{"type": "text", "text": "Fixed and verified."}]}},
    ]), encoding="utf-8")
    t = _hook(repo, "stop", {"session_id": "c", "transcript_path": str(tr)})
    assert json.loads(t[1])["decision"] == "block"
    # Unreadable message: stay strict.
    u = _hook(repo, "stop", {"session_id": "c", "transcript_path": str(tmp_path / "missing.jsonl")})
    assert json.loads(u[1])["decision"] == "block"  # 3rd block: still under the limit


def test_thinking_off_falls_back_when_server_rejects_kwargs(repo, cfg_for, mock_server):
    cfg = cfg_for(repo)
    cfg["profiles"][0]["thinking"] = "off"
    engine.start_session(repo, cfg, "s1")
    write(repo, "one.py", "x = 1\n")
    seen = []
    def reject_kwargs(body):
        seen.append(dict(body))
    mock_server.on_request = reject_kwargs
    import crosscheck.net as cnet
    real = cnet.request_json
    def fake(method, url, body=None, **kw):
        if body and "chat_template_kwargs" in body:
            raise cnet.HttpError(400, "unknown field chat_template_kwargs")
        return real(method, url, body=body, **kw)
    cnet.request_json = fake
    try:
        s = engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={}).summary()
    finally:
        cnet.request_json = real
    assert s["recorded"], s
    assert seen and "/no_think" in seen[-1]["messages"][-1]["content"]
    assert "chat_template_kwargs" not in seen[-1]


def test_head_can_dismiss_with_reason_and_it_is_reported(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    write(repo, "a.py", "r = get(u)  # BUG_HERE\n")
    engine.run(repo, cfg, "t0", session_id="s1", report=scan_for(cfg), env={})
    fid = engine.status(repo, cfg, "s1")["open_findings"][0]["id"]
    with pytest.raises(ValueError):
        engine.resolve(repo, cfg, fid, "dismissed", "nah")
    engine.resolve(repo, cfg, fid, "dismissed", "get() is a local stub with a 5 s timeout set on line 1")
    st = engine.status(repo, cfg, "s1")
    assert not st["open_findings"] and st["resolutions"]["dismissed_by_head"] == 1
    assert st["dismissals"][0]["note"].startswith("get() is a local stub")


def test_large_component_covers_every_dependency_edge(repo):
    for i in range(7):
        write(repo, f"p/m{i}.py", "".join(f"from p.m{j} import x\n" for j in range(7) if j != i) + "x = 1\n")
    cl = planner.clusters(repo, [f"p/m{i}.py" for i in range(7)], max_size=6)
    from itertools import combinations
    expected = set(combinations([f"p/m{i}.py" for i in range(7)], 2))
    assert all(2 <= len(group) <= 6 for group in cl)
    assert {edge for group in cl for edge in combinations(sorted(group), 2)} == expected


def test_unreadable_session_base_fails_closed(repo, cfg_for):
    cfg = cfg_for(repo)
    engine.start_session(repo, cfg, "s1")
    def corrupt(s):
        s["sessions"]["s1"]["head"] = "0" * 40  # a commit that does not exist
    ledger.update_state(repo, corrupt)
    g = engine.gate(repo, cfg, "s1")
    assert g["decision"] == "BLOCK" and any("session base" in p for p in g["problems"])


def test_mcp_long_status_wait_does_not_block_other_requests(repo, mock_server, tmp_path, monkeypatch):
    """A status long-poll must not freeze the server (MCP SDK 1.x runs sync tools on the
    event loop). tools/list sent after a 20 s status wait must be answered first."""
    import queue
    import threading
    import time as _t
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CROSSCHECK_HOME", str(home))
    (home / "config.toml").write_text(
        '[routing]\nscan_env = false\nscan_ports = false\nrequest_timeout_s = 30\n'
        f'[[endpoints]]\nname = "mock"\nbase_url = "{mock_server.base}"\nkind = "lmstudio"\n'
        '[[profiles]]\nmatch = ["good-coder-14b"]\nroles = ["t0"]\npriority = 50\n', encoding="utf-8")
    mock_server.delay = 6.0                       # the review job takes ~6 s
    env = {**os.environ, "PYTHONPATH": str(SRC), "CROSSCHECK_HOME": str(home)}
    proc = subprocess.Popen([sys.executable, "-m", "crosscheck", "serve"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=repo, env=env)
    lines: queue.Queue = queue.Queue()
    threading.Thread(target=lambda: [lines.put(x) for x in iter(proc.stdout.readline, "")],
                     daemon=True).start()

    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    def recv_id(want, deadline=40):
        end = _t.time() + deadline
        while _t.time() < end:
            msg = json.loads(lines.get(timeout=max(end - _t.time(), 0.1)))
            if msg.get("id") == want:
                return msg
        raise AssertionError(f"no reply for id {want}")

    def call(i, name, args):
        send({"jsonrpc": "2.0", "id": i, "method": "tools/call",
              "params": {"name": name, "arguments": args}})

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "t", "version": "0"}}})
        recv_id(1)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        call(2, "crosscheck_session_start", {"root": str(repo), "session_id": "s"})
        recv_id(2)
        write(repo, "a.py", "x = 1\n")
        call(6, "crosscheck_review_open", {"root": str(repo), "session_id": "s", "turn_id": "test"})
        owner = json.loads(recv_id(6)["result"]["content"][0]["text"])
        call(3, "crosscheck_review_start", {"tier": "t0", "root": str(repo), "session_id": "s",
             "run_id": owner["run_id"], "owner_token": owner["owner_token"]})
        job = json.loads(recv_id(3)["result"]["content"][0]["text"])["job_id"]
        call(4, "crosscheck_review_status", {"job_id": job, "wait_seconds": 20})
        _t.sleep(0.5)
        sent = _t.time()
        send({"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
        order = []
        while len(order) < 2:
            msg = json.loads(lines.get(timeout=40))
            if msg.get("id") in (4, 5):
                order.append((msg["id"], round(_t.time() - sent, 1)))
        assert order[0][0] == 5 and order[0][1] < 3, order   # tools/list was not held up
    finally:
        from crosscheck import runs
        runs.close_turn("s", "test")
        deadline = _t.monotonic() + 35
        while any(j["state"] == "active" for r in runs.list_runs() for j in runs.jobs(r["id"])):
            if _t.monotonic() >= deadline:
                break
            _t.sleep(0.1)
        proc.kill()
        proc.wait(timeout=30)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass
