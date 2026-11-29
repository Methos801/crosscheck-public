"""Release-candidate regressions using disposable repositories and no model endpoints."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from crosscheck import cli, config, discovery, engine, ledger

from conftest import git


def _two_scopes(repo):
    source = repo / "a.py"
    source.write_text("value = 1\n", encoding="utf-8")
    git(repo, "add", "a.py")
    git(repo, "commit", "-qm", "baseline")
    cfg = config.load(repo)
    engine.start_session(repo, cfg, "older")
    source.write_text('value = "\u2192 \u2713"\n', encoding="utf-8")
    # An explicit reset gives the later session a different, documented baseline.
    engine.start_session(repo, cfg, "later", reset=True)
    assert sorted(engine.scope(repo, cfg, "older")["files"]) == ["a.py"]
    assert engine.scope(repo, cfg, "later")["files"] == {}
    return cfg


def test_prompt_uses_requested_session_and_writes_unicode_under_cp1252(repo):
    _two_scopes(repo)
    source_path = str(Path(__file__).resolve().parents[1] / "src")
    env = {**os.environ, "PYTHONPATH": source_path, "PYTHONIOENCODING": "cp1252"}
    result = subprocess.run(
        [sys.executable, "-m", "crosscheck", "prompt", "t0", "a.py",
         "--root", str(repo), "--session", "older"],
        env=env, capture_output=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    assert "\u2192 \u2713" in result.stdout.decode("utf-8")
    tickets = [r for r in ledger.records(repo) if r.get("kind") == "ticket"]
    assert tickets[-1]["session"] == "older"
    assert list(tickets[-1]["subject"]) == ["a.py"]


def test_verification_records_requested_scope_not_latest_scope(repo, capsys):
    _two_scopes(repo)
    rc = cli.main([
        "verify", "--root", str(repo), "--session", "older", "--outcome", "pass",
        "--command", "fixture comparison", "--scenario", "two distinct session baselines",
        "--results", "The fixture bytes match the expected edited source.",
        "--not-exercised", "Model inference and real host hooks",
    ])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["covers_files"] == 1
    verification = [r for r in ledger.records(repo) if r.get("kind") == "verification"][-1]
    assert list(verification["subject"]) == ["a.py"]


def test_public_pilot_warns_without_claiming_missing_reviews_pass(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("CROSSCHECK_HOME", str(tmp_path / "empty-user-home"))
    monkeypatch.delenv("CROSSCHECK_GATE", raising=False)
    cfg = config.load(repo)
    assert cfg["gate"]["mode"] == "warn"
    assert cfg["routing"]["auto_load"] == "never"
    assert cfg["routing"]["allow_cloud_endpoints"] is False
    assert cfg["routing"]["env_credentials"] is False
    engine.start_session(repo, cfg, "pilot")
    (repo / "new.py").write_text("value = 1\n", encoding="utf-8")
    result = engine.gate(repo, cfg, "pilot")
    assert result["decision"] == "WARN"
    assert any("T0" in problem for problem in result["problems"])
    assert any("verification" in problem for problem in result["problems"])
    cfg["gate"]["mode"] = "enforce"
    assert engine.gate(repo, cfg, "pilot")["decision"] == "BLOCK"


def test_public_pilot_does_not_route_an_unloaded_model(tmp_path, monkeypatch):
    monkeypatch.setenv("CROSSCHECK_HOME", str(tmp_path / "empty-user-home"))
    monkeypatch.delenv("CROSSCHECK_GATE", raising=False)
    cfg = config.load(None)
    model = {"id": "ornith-1.5-9b", "type": "llm", "loaded": False,
             "size_bytes": 7 * 1024**3}
    endpoint = {"name": "fixture", "base_url": "http://127.0.0.1:1234/v1",
                "kind": "lmstudio", "scope": "loopback", "reachable": True,
                "models": [model]}
    report = {"host": {"gpus": [{"vram_free_gb": 14.0}], "contention": []},
              "endpoints": [endpoint]}
    assert discovery.routes(report, cfg, "t0")["routes"] == []
    cfg["routing"]["auto_load"] = "if-free"
    assert discovery.routes(report, cfg, "t0")["routes"][0]["status"] == "loadable"


def test_project_cannot_loosen_user_enforcement_without_environment_override(repo, monkeypatch):
    monkeypatch.delenv("CROSSCHECK_GATE", raising=False)
    user_home = config.home_dir()
    assert 'mode = "enforce"' in (user_home / "config.toml").read_text(encoding="utf-8")
    (repo / ".crosscheck").mkdir(exist_ok=True)
    (repo / ".crosscheck" / "config.toml").write_text(
        '[gate]\nmode = "warn"\n[routing]\nauto_load = "if-free"\n', encoding="utf-8")
    cfg = config.load(repo)
    assert cfg["gate"]["mode"] == "enforce"
    assert cfg["routing"]["auto_load"] == "never"
    assert "gate.mode (would loosen)" in cfg["_ignored_project_keys"]
    assert "routing" in cfg["_ignored_project_keys"]
