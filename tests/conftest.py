import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    # Keep inherited Git command-line settings out of the disposable repositories.
    # Windows can drop an inherited empty GIT_CONFIG_VALUE when a fixture restores it.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "0")
    test_home = tmp_path / "cchome"
    test_home.mkdir()
    # Existing gate regressions exercise an explicit enforcement installation.
    # Public pilot defaults are covered separately without this configuration.
    (test_home / "config.toml").write_text('[gate]\nmode = "enforce"\n', encoding="utf-8")
    monkeypatch.setenv("CROSSCHECK_HOME", str(test_home))
    monkeypatch.delenv("CROSSCHECK_GATE", raising=False)
    # The default test caller is a standalone foreground CLI. Hosted scenarios opt in below.
    for name in ("CODEX_THREAD_ID", "CODEX_SESSION_ID", "CROSSCHECK_WORKER_ID"):
        monkeypatch.delenv(name, raising=False)


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "t")
    (root / "README.md").write_text("x\n")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    return root


class MockState:
    def __init__(self):
        self.reject_response_format = False
        self.fail_all = False
        self.bad_envelope = False
        self.delay = 0.0
        self.on_request = None
        self.requests = []
        self.loaded = {"good-coder-14b": True}
        self.loads = []
        self.lock = threading.Lock()
        self.inflight = 0
        self.peak = 0
        self.load_delay = 0.0


def _review_for(content: str) -> dict:
    """Pretend reviewer: flags any numbered line containing BUG_HERE; one fake finding with
    evidence that is not in the file when FAKE_EVIDENCE appears."""
    findings = []
    file = None
    for line in content.split("\n"):
        if line.startswith("FILE: "):
            file = line[6:].split()[0]
        if "|" in line and "BUG_HERE" in line:
            num, _, code = line.partition("|")
            if num.strip().isdigit():
                findings.append({"severity": "major", "hazard": "network", "file": file,
                                 "line": int(num.strip()), "evidence": code.strip(),
                                 "problem": "planted", "fix": "remove it"})
        if "FAKE_EVIDENCE" in line:
            findings.append({"severity": "blocker", "hazard": "concurrency", "file": file,
                             "line": 1, "evidence": "this text is not in the file at all",
                             "problem": "hallucinated", "fix": "n/a"})
    return {"verdict": "issues" if findings else "clean", "findings": findings,
            "not_checked": ["callers"]}


def make_handler(state: MockState):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            with state.lock:  # snapshot: a load request may be mutating it
                loaded = dict(state.loaded)
            if self.path == "/v1/models":
                return self._send(200, {"data": [{"id": m} for m in loaded]})
            if self.path == "/api/v0/models":
                return self._send(200, {"data": [
                    {"id": m, "type": "llm", "state": "loaded" if up else "not-loaded",
                     "max_context_length": 65536,
                     "loaded_context_length": 32768 if up else None}
                    for m, up in loaded.items()]})
            self._send(404, {"error": "nope"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            with state.lock:
                state.requests.append((self.path, body))
                # Each request keeps the behavior selected when it arrived.
                load_delay = state.load_delay
                fail_all = state.fail_all
                reject_response_format = state.reject_response_format
                on_request = state.on_request
                delay = state.delay
                bad_envelope = state.bad_envelope
            if self.path == "/api/v1/models/load":
                with state.lock:
                    state.loads.append(body)
                if load_delay:
                    time.sleep(load_delay)  # a real load takes a while
                with state.lock:
                    state.loaded[body["model"]] = True
                return self._send(200, {"status": "loaded", "load_config":
                                        {"context_length": body.get("context_length")}})
            if self.path != "/v1/chat/completions":
                return self._send(404, {})
            if fail_all:
                return self._send(503, {"error": "down"})
            if reject_response_format and "response_format" in body:
                return self._send(400, {"error": "response_format unsupported"})
            with state.lock:
                state.inflight += 1
                state.peak = max(state.peak, state.inflight)
            try:
                if on_request:
                    on_request(body)
                if delay:
                    time.sleep(delay)
                content = body["messages"][-1]["content"]
                review = {"answer": "looks fine"} if bad_envelope else _review_for(content)
                text = "<think>let me look</think>\n```json\n" + json.dumps(review) + "\n```"
            finally:
                with state.lock:
                    state.inflight -= 1
            self._send(200, {"choices": [{"message": {"content": text}}]})
    return H


@pytest.fixture
def mock_server():
    state = MockState()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(state))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    state.port = srv.server_address[1]
    state.base = f"http://127.0.0.1:{state.port}/v1"
    yield state
    srv.shutdown()


@pytest.fixture
def cfg_for(mock_server):
    """Config that sees only the mock server, as an LM Studio-like endpoint."""
    def make(root=None, **gate):
        from crosscheck import config
        cfg = config.load(root)
        cfg["routing"]["scan_env"] = False
        cfg["routing"]["scan_ports"] = False
        cfg["routing"]["request_timeout_s"] = 10
        cfg["endpoints"] = [{"name": "mock", "base_url": mock_server.base, "kind": "lmstudio"}]
        cfg["profiles"] = [{"match": ["good-coder-14b", "other-coder-14b"], "roles": ["t0", "t1"],
                            "priority": 50, "context_cap": 32768}]
        cfg["gate"].update(gate)
        return cfg
    return make


HOST_NO_GPU = {"host": "t", "ram": {}, "gpus": [], "contention": []}
