import json
import threading
from pathlib import Path

from crosscheck import config, discovery, findings, ledger, net, planner, profiles, prompts, secrets

ROOT = Path(__file__).resolve().parents[1]


def test_secret_detection_by_name_and_value():
    assert secrets.is_secret("OMLX_API_KEY", "abc")
    assert secrets.is_secret("FIXTURE_SERVICE_API", "whatever")          # _API suffix
    assert secrets.is_secret("SOMETHING", "omlx-FAKEfakeFAKEfake0123456789")   # value prefix
    assert secrets.is_secret("X", "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY")         # value shape
    assert not secrets.is_secret("OneDrive", r"C:\ExampleWorkspace\Documents")
    assert not secrets.is_secret("OMLX_URL", "https://your-mac.your-tailnet.ts.net/v1")
    assert secrets.redact_text("key=sk-abcdefghijk", ["sk-abcdefghijk"]).startswith("key=<redacted")


def test_classify_host():
    assert net.classify_host("http://127.0.0.1:1234/v1") == "loopback"
    assert net.classify_host("https://your-mac.your-tailnet.ts.net/v1") == "tailnet"
    assert net.classify_host("http://100.101.2.3:8000/v1") == "tailnet"
    assert net.classify_host("http://192.168.1.20:1234/v1") == "lan"
    assert net.classify_host("http://review-host:1234/v1") == "lan"
    assert net.classify_host("https://api.openai.com/v1") == "cloud"


def test_environment_reads_only_approved_names_after_matching_destination(monkeypatch):
    cfg = config.load(None)
    ep = {"_user_owned": True, "billing": "self_hosted", "name": "mac", "base_url_env": "MAC_URL", "api_key_env": "MAC_KEY"}
    cfg["endpoints"] = [ep]
    reads = []
    values = {"MAC_URL": "https://mac.local/v1", "MAC_KEY": "local-test"}
    def lookup(name):
        reads.append(name)
        return values[name]
    monkeypatch.setattr(discovery, "_named_value", lookup)
    cfg["routing"].update(scan_env=True, env_credentials=True, allow_cloud_endpoints=True)
    assert discovery.env_snapshot(cfg) == {} and not reads
    ep.update(approved_base_url="https://mac.local/v1", approved_env=["MAC_URL", "MAC_KEY"])
    assert discovery.env_snapshot(cfg) == values and reads == ["MAC_URL", "MAC_KEY"]
    reads.clear()
    values["MAC_URL"] = "https://another.local/v1"
    assert discovery.env_snapshot(cfg) == {} and reads == ["MAC_URL"]
    reads.clear()
    ep["approved_base_url"] = "https://public.example.com/v1"
    assert discovery.env_snapshot(cfg) == {} and not reads


def test_candidate_endpoints_dedupe_config_wins():
    cfg = config.load(None)
    cfg["routing"]["scan_env"] = True
    cfg["endpoints"] = [{"name": "lms-main", "base_url": "http://localhost:1234", "max_parallel": 2}]
    eps = discovery.candidate_endpoints(cfg, {"LMSTUDIO_BASE_URL": "http://127.0.0.1:1234/v1"})
    lms = [e for e in eps if e["base_url"].endswith(":1234/v1")]
    assert len(lms) == 1 and lms[0]["name"] == "lms-main" and lms[0]["max_parallel"] == 2


def test_base_url_from_env_merges_with_env_discovery():
    cfg = config.load(None)
    cfg["routing"]["scan_ports"] = False
    cfg["endpoints"] = [{"name": "mac", "base_url_env": "MAC_URL_ENDPOINT", "api_key_env": "MAC_API_KEY",
                         "assume_available": True, "_user_owned": True, "billing": "self_hosted",
                         "approved_env": ["MAC_URL_ENDPOINT", "MAC_API_KEY"],
                         "approved_base_url": "https://m.example.ts.net/v1"}]
    env = {"MAC_URL_ENDPOINT": "https://m.example.ts.net/v1", "MAC_API_KEY": "sk-abcdefghijklmnop"}
    eps = discovery.candidate_endpoints(cfg, env)
    assert len(eps) == 1 and eps[0]["name"] == "mac" and eps[0]["assume_available"]
    assert eps[0]["scope"] == "tailnet"


def test_profiles_do_not_match_size_substrings():
    assert profiles.resolve("google/gemma-4-12b-qat")["roles"] == ["t0"]
    assert profiles.resolve("ornith-1.5-35b-a3b")["roles"] == ["t0", "t1"]
    assert profiles.resolve("qwen/qwen3.5-4b")["roles"] == []
    assert profiles.resolve("ternary-bonsai-2-27b")["roles"] == []
    assert profiles.resolve("text-embedding-qwen3-embedding-4b")["roles"] == []
    assert profiles.params_b("ornith-1.5-35b-a3b") == (35.0, 3.0)
    # Unknown families fall to size inference; "12b" must not hit a "2b" rule.
    assert profiles.resolve("mistral-small-12b")["roles"] == ["t0"]
    assert profiles.resolve("acme-30b-a3b")["roles"] == ["t0"]
    # Live bug: "-4bit" must not read as 4B; real small models still excluded.
    assert profiles.resolve("Arete-27B-MLX-4bit")["roles"] == ["t0", "t1"]
    assert profiles.resolve("Ornith-1.5-9B-MLX-8bit")["roles"] == ["t0"]
    assert profiles.resolve("google/gemma-4-e2b")["roles"] == []
    assert profiles.resolve("recursivesi/flint", params_hint=40.0)["roles"] == ["t0", "t1"]
    assert profiles.params_from_string("4.2B") == 4.2 and profiles.params_from_string("64x1.3B") is None
    user = [{"match": ["*bonsai*"], "roles": ["t0"], "priority": 10}]
    assert profiles.resolve("ternary-bonsai-2-27b", user)["roles"] == ["t0"]


def _report(models, **ep):
    base = {"name": "lms", "base_url": "http://127.0.0.1:1234/v1", "kind": "lmstudio",
            "scope": "loopback", "reachable": True, "models": models}
    base.update(ep)
    return base


def test_routes_prefer_loaded_and_check_vram_and_contention():
    cfg = config.load(None)
    cfg["routing"]["auto_load"] = "if-free"  # this case tests explicit loading opt-in
    models = [{"id": "ornith-1.5-9b", "type": "llm", "loaded": False, "size_bytes": 7 * 1024**3},
              {"id": "ornith-1.5-35b-a3b", "type": "llm", "loaded": False,
               "size_bytes": 23 * 1024**3}]
    host = {"gpus": [{"vram_free_gb": 13.5}], "contention": []}
    r = discovery.routes({"host": host, "endpoints": [_report(models)]}, cfg, "t0")
    assert [x["model"] for x in r["routes"]] == ["ornith-1.5-9b"]
    assert r["routes"][0]["status"] == "loadable"
    assert any("35b" in e.get("model", "") and "VRAM" in e["reason"] for e in r["excluded"])
    host_busy = {"gpus": [{"vram_free_gb": 13.5}],
                 "contention": [{"name": "ComfyUI", "reserve_vram_gb": 10, "block_auto_load": True}]}
    r = discovery.routes({"host": host_busy, "endpoints": [_report(models)]}, cfg, "t0")
    assert r["routes"] == [] and any("ComfyUI" in e["reason"] for e in r["excluded"])
    loaded = [dict(models[1], loaded=True, loaded_context=8192)]
    r = discovery.routes({"host": host_busy, "endpoints": [_report(loaded)]}, cfg, "t1")
    assert r["routes"][0]["status"] == "ready" and r["routes"][0]["context"] == 8192


def test_routes_exclude_cloud_and_unknown_remote():
    cfg = config.load(None)
    m = [{"id": "ornith-1.5-35b-a3b", "type": "llm", "loaded": None}]
    eps = [_report(m, name="cloud", base_url="https://api.example.com/v1", scope="cloud",
                   kind="openai"),
           _report(m, name="mac", base_url="https://mac.tail1.ts.net/v1", scope="tailnet",
                   kind="openai"),
           _report(m, name="mac2", base_url="https://mac2.tail1.ts.net/v1", scope="tailnet",
                   kind="openai", assume_available=True)]
    r = discovery.routes({"host": {}, "endpoints": eps}, cfg, "t0")
    assert [x["endpoint"] for x in r["routes"]] == ["mac2"]
    assert r["routes"][0]["status"] == "assumed"


def test_extract_json_variants():
    assert findings.extract_json('<think>{"no": 1}</think>Sure: {"a": [1, 2,], }') == {"a": [1, 2]}
    assert findings.extract_json('```json\n{"verdict": "clean"}\n```') == {"verdict": "clean"}
    assert findings.extract_json('text {"s": "brace } in string"} tail') == {"s": "brace } in string"}
    assert findings.extract_json("no json here") is None
    cut = '{"verdict": "issues", "findings": [{"severity": "major", "hazard": "network", "line": 3, ' \
          '"evidence": "x", "problem": "p", "fix": "f"}, {"severity": "major", "hazard": "conc'
    got = findings.extract_json(cut)
    assert got["truncated"] and len(got["findings"]) == 1


def test_normalize_checks_evidence():
    lines = ["import x", "def f():", "    return requests.get(url)"]
    raw = {"findings": [
        {"severity": "HIGH", "hazard": "network", "line": 2,
         "evidence": "return requests.get(url)", "problem": "p", "fix": "f"},
        {"severity": "blocker", "hazard": "concurrency", "line": 1,
         "evidence": "lock.acquire()", "problem": "made up", "fix": "f"},
        {"severity": "weird", "hazard": "x", "line": 1, "evidence": "e"},
    ]}
    out = findings.normalize(raw, {"a.py": lines}, "a.py")
    sev = {f["claimed_severity"]: f for f in out["findings"]}
    assert sev["major"]["line"] == 3 and sev["major"]["evidence_ok"]
    assert sev["blocker"]["severity"] == "unconfirmed"
    assert out["dropped"] == 1 and out["verdict"] == "issues"


def test_hazard_ids_documented_in_skill():
    text = (ROOT / "skill/crosscheck/references/hazard-lens.md").read_text(encoding="utf-8")
    for hid in prompts.HAZARD_IDS:
        assert f"`{hid}`" in text, hid


def test_skill_copies_in_sync():
    src = ROOT / "skill/crosscheck"
    for dest in (ROOT / "adapters/claude-code/skills/crosscheck",
                 ROOT / "adapters/copilot/skills/crosscheck"):
        for f in src.rglob("*"):
            if f.is_file():
                other = dest / f.relative_to(src)
                assert other.is_file(), other
                assert other.read_bytes() == f.read_bytes(), other


def test_ledger_concurrent_appends(tmp_path):
    root = tmp_path
    errors = []
    def work(i):
        try:
            for j in range(40):
                ledger.append(root, {"kind": "x", "i": i, "j": j})
        except Exception as exc:  # surface thread failures instead of losing them
            errors.append(repr(exc))
    ts = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors, errors
    recs = ledger.records(root)
    assert len(recs) == 320 and len({(r["i"], r["j"]) for r in recs}) == 320
    def bump(s):
        s["n"] = s.get("n", 0) + 1
    ts = [threading.Thread(target=lambda: [ledger.update_state(root, bump) for _ in range(10)])
          for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert ledger.load_state(root)["n"] == 60


def test_torn_ledger_line_is_skipped(tmp_path):
    ledger.append(tmp_path, {"kind": "a"})
    with open(tmp_path / ".crosscheck" / "ledger.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"kind": "torn"')
    assert [r["kind"] for r in ledger.records(tmp_path)] == ["a"]


def test_t0_units_chunk_with_overlap(tmp_path):
    (tmp_path / "big.py").write_text("\n".join(f"x{i} = {i}  # padding padding" for i in range(3000)))
    units = planner.t0_units(tmp_path, "big.py", 2000)
    assert len(units) > 3
    assert units[0]["start"] == 1 and units[-1]["end"] == 3000
    for a, b in zip(units, units[1:]):
        assert b["start"] <= a["end"]  # overlap, no gap


def test_config_with_bom_and_bad_toml(tmp_path, monkeypatch):
    home = tmp_path / "h"
    home.mkdir()
    monkeypatch.setenv("CROSSCHECK_HOME", str(home))
    (home / "config.toml").write_bytes(b"\xef\xbb\xbf[gate]\nmode = \"warn\"\n")
    assert config.load(None)["gate"]["mode"] == "warn"
    (home / "config.toml").write_text("[gate\n", encoding="utf-8")
    import pytest
    with pytest.raises(ValueError, match="config.toml"):
        config.load(None)


def test_calibration_scoring_and_save(tmp_path, monkeypatch):
    from crosscheck import calibrate
    lines = calibrate.FIXTURE.split("\n")
    exp = calibrate._expected_lines()
    raw = {"findings": [{"severity": "major", "hazard": h, "line": n, "evidence": lines[n - 1].strip(),
                         "problem": "p", "fix": "f"} for h, n in exp[:5]]
           + [{"severity": "major", "hazard": "security", "line": 1, "evidence": "import json",
               "problem": "false alarm", "fix": "f"}]}
    res = findings.normalize(raw, {"fixture.py": lines}, "fixture.py")
    sc = calibrate.score(res)
    assert sc["found"] == 5 and sc["planted"] == 8 and sc["unmatched_confirmed"] == 1
    # The save path closes its temp handle before replacing (Windows WinError 32).
    monkeypatch.setattr(calibrate.discovery, "scan", lambda cfg, env=None: {"host": {}, "endpoints": []})
    out = calibrate.run(config.load(None))
    assert out == [] and (tmp_path / "cchome" / "calibration.json").is_file()


def test_endpoint_state_survives_bad_files_and_concurrency(tmp_path):
    from crosscheck import endpoint_state
    home = tmp_path / "cchome"
    home.mkdir(exist_ok=True)
    (home / "endpoints.json").write_text("[1, 2]", encoding="utf-8")
    assert endpoint_state.load() == {}
    (home / "endpoints.json").write_bytes(b"\xff\xfe\x00garbage")
    assert endpoint_state.load() == {}
    ts = [threading.Thread(target=endpoint_state.remember, args=(f"ep{i}", "m", True)) for i in range(12)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(endpoint_state.load()) == 12           # no lost updates
    assert not list(home.glob("*.tmp"))               # no orphaned temp files


def test_probe_never_raises():
    ep = {"name": "x", "base_url": "http://127.0.0.1:9/v1", "scope": "lan", "kind": "openai"}
    import crosscheck.net as cnet
    real = cnet.request_json
    cnet.request_json = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("weird"))
    try:
        out = discovery.probe(ep, {}, 0.5)
    finally:
        cnet.request_json = real
    assert out["reachable"] is False and "probe failed" in out["error"]


def test_ledger_concurrent_appends_from_processes(tmp_path):
    """Several processes appending at once, the case the OS lock exists for."""
    import subprocess, sys
    src = str(Path(__file__).resolve().parents[1] / "src")
    code = ("import sys; sys.path.insert(0, %r); from pathlib import Path; "
            "from crosscheck import ledger\nfor j in range(60):\n"
            "    ledger.append(Path(%r), {'kind': 'p', 'w': sys.argv[1], 'j': j})" % (src, str(tmp_path)))
    procs = [subprocess.Popen([sys.executable, "-c", code, str(w)]) for w in range(6)]
    assert all(p.wait(timeout=120) == 0 for p in procs)
    recs = ledger.records(tmp_path)
    assert len(recs) == 360 and len({(r["w"], r["j"]) for r in recs}) == 360


def test_network_location_and_backend_billing_are_independent():
    cfg = config.load(None)
    cfg["routing"].update(scan_ports=False, allow_cloud_endpoints=True)
    cfg["endpoints"] = [{"name": name, "base_url": url, "kind": "openai",
                         "_user_owned": True, "billing": billing}
                        for name, url, billing in [
                            ("my-model", "https://mac.tailnet.ts.net/v1", "self_hosted"),
                            ("gateway", "http://100.100.100.101:8800/v1", "metered"),
                            ("unknown", "http://localhost:8800/v1", None),
                            ("openai", "https://api.openai.com/v1", "self_hosted"),
                            ("anthropic", "https://api.anthropic.com/v1", "self_hosted")]]
    found = {e["name"]: e for e in discovery.candidate_endpoints(cfg, {})}
    assert found["my-model"]["scope"] == "tailnet" and not found["my-model"].get("skipped")
    assert found["gateway"]["scope"] == "tailnet" and found["gateway"]["skipped"]
    assert all(found[n]["skipped"] for n in ("openai", "anthropic", "unknown"))


def test_public_adapter_versions_match_the_public_wheel():
    import tomllib
    from crosscheck import __version__

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == __version__
    for path in ("adapters/claude-code/.claude-plugin/plugin.json", "adapters/copilot/plugin.json"):
        assert json.loads((ROOT / path).read_text(encoding="utf-8"))["version"] == __version__
    for path in (".claude-plugin/marketplace.json", ".github/plugin/marketplace.json"):
        catalog = json.loads((ROOT / path).read_text(encoding="utf-8"))
        plugin, = [entry for entry in catalog["plugins"] if entry["name"] == "crosscheck"]
        assert plugin["version"] == __version__
        if "metadata" in catalog:
            assert catalog["metadata"]["version"] == __version__
