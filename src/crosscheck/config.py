"""Layered configuration.

Order: built-in defaults -> user file (~/.crosscheck/config.toml, or
$CROSSCHECK_HOME/config.toml) -> project file (<root>/.crosscheck/config.toml).

Trust: the user file is trusted. The project file travels with the repository, so it
is not: it may only make the gate STRICTER and add contention rules. It cannot add
endpoints, credentials or profiles, change routing, loosen thresholds, hide files, or
turn the gate off. Ignored project keys are listed in cfg["_ignored_project_keys"].
"""
from __future__ import annotations

import copy
import os
import tomllib
from pathlib import Path
from typing import Any

LIST_TABLES = ("endpoints", "profiles", "contention")

DEFAULTS: dict[str, Any] = {
    "gate": {
        # enforce: stop hooks block completion; warn: report only; off: no gate.
        # Public pilot: report missing evidence until the user opts into enforcement.
        "mode": "warn",
        # claims: block a turn end only when the final message claims completion (done,
        # fixed, working, ready, tests pass...) or cannot be read. always: block any turn end
        # while the gate is open.
        "block_on": "claims",
        # A change is "small" when exactly one code file changed and at most this many
        # lines changed. Small changes need only a T0 review.
        "small_change_max_lines": 40,
        # T1 (seam) review is required for each cluster of related changed files once at
        # least this many code files changed.
        "t1_min_files": 2,
        # T2 (system) review is required once either threshold is reached.
        "t2_min_files": 3,
        "t2_min_changed_lines": 150,
        # Require a verification record (what was run, what was NOT exercised) after the
        # last code change before completion is allowed.
        "require_verification": True,
        # After this many consecutive blocks in one session the hook lets the turn end
        # and tells the human, instead of burning tokens in a loop.
        "max_consecutive_blocks": 3,
        # Findings at these severities keep the gate closed until fixed or waived.
        "blocking_severities": ["blocker", "major"],
        "code_extensions": [
            ".py", ".pyw", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".gd", ".cs",
            ".rs", ".go", ".java", ".kt", ".swift", ".c", ".h", ".cc", ".cpp", ".hpp",
            ".rb", ".php", ".ps1", ".psm1", ".sh", ".bash", ".lua", ".dart", ".vue",
            ".svelte", ".sql",
        ],
        "exclude_globs": [
            "node_modules/*", "*/node_modules/*", ".venv/*", "venv/*", "dist/*",
            "build/*", ".git/*", ".crosscheck/*", "*.min.js", "*/__pycache__/*",
            "*.generated.*", "vendor/*", "third_party/*",
        ],
    },
    "routing": {
        # Endpoints whose host is not loopback, private LAN, or a tailnet are "cloud".
        # They are never used for automatic routing unless this is true.
        "allow_cloud_endpoints": False,
        "scan_env": False,
        # Attach API keys found by environment-name pairing to probes and reviews. Off by
        # default: pairing is a heuristic. Endpoints with api_key_env in the USER config
        # file are explicit and always get their key.
        "env_credentials": False,
        "scan_ports": True,
        "probe_ports": {
            "lmstudio": 1234, "ollama": 11434, "llamacpp": 8080, "vllm": 8000,
            "jan": 1337, "koboldcpp": 5001,
        },
        "probe_timeout_s": 2.5,
        "request_timeout_s": 420,
        # Concurrency. Every Crosscheck process on this machine (one MCP server per agent
        # session, CLI runs, calibration) shares these caps through slot locks in
        # ~/.crosscheck/slots, so several sessions cannot stack up requests on one server.
        # An endpoint entry may set max_parallel to raise or lower its own cap.
        "max_parallel_per_endpoint": 2,
        "max_local_concurrent": 4,
        # How long a review waits for a free slot before handing the packet to the host.
        "slot_wait_s": 45,
        # split: local models take what their slots can clear in local_packets_per_slot
        # rounds and the rest is delegated to host subagents at once, so both work in
        # parallel. local-first: delegate only what local review cannot do (0.2.0).
        "hybrid": "local-first",
        "local_packets_per_slot": 2,
        # Request concise review output by default. Model behavior varies; calibrate on
        # the intended corpus before changing priorities. A profile may select "auto".
        "thinking": "off",
        # never: use only models already loaded (plus remote models marked
        # assume_available). if-free: a local JIT server may load a model when the
        # estimated size fits in free VRAM minus headroom and nothing contends for it.
        "auto_load": "never",
        "vram_headroom_gb": 1.5,
        # A model is reported but not auto-routed when its profile has no roles.
        # Remote generic endpoints (e.g. oMLX over Tailscale) cannot report load state;
        # they are routable only when the endpoint entry sets assume_available = true.
        # Thinking models spend output tokens reasoning before the JSON; 2048 truncated
        # Ornith 35B on oMLX in live testing. A cut-off reply is retried once at 2x.
        "max_output_tokens": 6144,
        # Share of the effective context a single packet may use for source text.
        "packet_context_share": 0.40,
        # Hard ceiling on packet source tokens, whatever the context.
        "packet_max_tokens": 24000,
    },
    "endpoints": [],
    "profiles": [],
    "contention": [
        {"name": "ComfyUI", "match": ["comfyui", "comfy\\main.py", "comfy/main.py"],
         "reserve_vram_gb": 10.0, "block_auto_load": True},
        {"name": "Stable Diffusion WebUI", "match": ["stable-diffusion-webui", "webui.py", "forge"],
         "reserve_vram_gb": 10.0, "block_auto_load": True},
        {"name": "Strata", "match": ["strata-desktop", "strata.exe"],
         "reserve_vram_gb": 0.0, "block_auto_load": False},
        {"name": "Ollama runner", "match": ["ollama_llama_server", "ollama runner"],
         "reserve_vram_gb": 0.0, "block_auto_load": False},
        {"name": "llama.cpp server", "match": ["llama-server"],
         "reserve_vram_gb": 0.0, "block_auto_load": False},
    ],
}


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in over.items():
        if key in LIST_TABLES and isinstance(value, list):
            out[key] = list(value) + list(out.get(key, []))
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def home_dir() -> Path:
    env = os.environ.get("CROSSCHECK_HOME")
    return Path(env) if env else Path.home() / ".crosscheck"


def _read_toml(path: Path) -> dict:
    if not path.is_file():
        return {}
    # utf-8-sig: Windows PowerShell 5.1 `Set-Content -Encoding utf8` writes a BOM, which
    # tomllib rejects as an invalid statement at line 1.
    text = path.read_text(encoding="utf-8-sig")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from None


_MODE_RANK = {"off": 0, "warn": 1, "enforce": 2}
_BLOCK_ON_RANK = {"claims": 0, "always": 1}
_LOWER_IS_STRICTER = ("small_change_max_lines", "t1_min_files", "t2_min_files",
                      "t2_min_changed_lines")


def _apply_project(cfg: dict, project: dict) -> list[str]:
    """Tighten-only merge of an untrusted project file. Returns ignored keys."""
    ignored = []
    for key, value in project.items():
        if key == "contention" and isinstance(value, list):
            cfg["contention"] = [dict(v) for v in value if isinstance(v, dict)] + cfg["contention"]
        elif key == "gate" and isinstance(value, dict):
            gate = cfg["gate"]
            for gk, gv in value.items():
                if gk == "mode" and gv in _MODE_RANK:
                    if _MODE_RANK[gv] >= _MODE_RANK[gate["mode"]]:
                        gate["mode"] = gv
                    else:
                        ignored.append("gate.mode (would loosen)")
                elif gk == "block_on" and gv in _BLOCK_ON_RANK:
                    if _BLOCK_ON_RANK[gv] >= _BLOCK_ON_RANK[gate["block_on"]]:
                        gate["block_on"] = gv
                    else:
                        ignored.append("gate.block_on (would loosen)")
                elif gk in _LOWER_IS_STRICTER and isinstance(gv, int) and not isinstance(gv, bool):
                    if gv <= gate[gk]:
                        gate[gk] = gv
                    else:
                        ignored.append(f"gate.{gk} (would loosen)")
                elif gk == "require_verification" and gv is True:
                    gate[gk] = True
                elif gk in ("blocking_severities", "code_extensions") and isinstance(gv, list):
                    gate[gk] = sorted(set(gate[gk]) | {str(x) for x in gv})
                else:
                    ignored.append(f"gate.{gk}")
        else:
            ignored.append(key)
    return ignored


def load(root: str | os.PathLike | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    cfg = _deep_merge(cfg, _read_toml(home_dir() / "config.toml"))
    if cfg["gate"].get("mode") not in _MODE_RANK:
        raise ValueError("Invalid user gate.mode; choose enforce, warn, or off")
    for ep in cfg.get("endpoints", []):
        ep["_user_owned"] = True
    if root is not None:
        cfg["_ignored_project_keys"] = _apply_project(
            cfg, _read_toml(Path(root) / ".crosscheck" / "config.toml"))
    env_mode = os.environ.get("CROSSCHECK_GATE")
    if env_mode in ("enforce", "warn", "off"):
        cfg["gate"]["mode"] = env_mode
    return cfg
