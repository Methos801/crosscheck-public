"""Discover local reviewers from loopback ports and explicitly configured endpoints."""
from __future__ import annotations

import concurrent.futures as cf
import os
import time
import re
from urllib.parse import urlparse

from . import config, endpoint_state, hostinfo, net, profiles

JIT_KINDS = {"lmstudio", "ollama"}


def _named_value(name):
    """Look up a single approved name, including a Windows change made after app launch."""
    value = os.environ.get(name)
    if value is not None or os.name != "nt":
        return value
    import winreg
    for hive, path in ((winreg.HKEY_CURRENT_USER, "Environment"),
                       (winreg.HKEY_LOCAL_MACHINE,
                        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        try:
            with winreg.OpenKey(hive, path) as key:
                value, _ = winreg.QueryValueEx(key, name)
            if isinstance(value, str):
                return value
        except OSError:
            continue
    return None


def _environment_approved(ep):
    names = {ep[k] for k in ("base_url_env", "api_key_env") if ep.get(k)}
    allowed = ep.get("approved_env", [])
    return (ep.get("_user_owned") and ep.get("billing") == "self_hosted" and isinstance(allowed, list) and names <= set(allowed)
            and bool(ep.get("approved_base_url")))


def env_snapshot(cfg=None) -> dict[str, str]:
    """Never enumerate keys. Read only explicitly authorized names for a private destination."""
    env = {}
    for ep in (cfg if cfg is not None else config.load()).get("endpoints", []):
        if not _environment_approved(ep):
            continue
        expected = _normalize_base(ep["approved_base_url"])
        if not expected or net.classify_host(expected) == "cloud":
            continue
        url_name = ep.get("base_url_env")
        url = ep.get("base_url")
        if not url and url_name:
            url = _named_value(url_name)
        if _normalize_base(url or "") != expected:
            continue
        if url_name:
            env[url_name] = url
        key_name = ep.get("api_key_env")
        if key_name:
            value = _named_value(key_name)
            if value:
                env[key_name] = value
    return env


def _normalize_base(value: str) -> str | None:
    v = value.strip().strip('"').rstrip("/")
    if not v:
        return None
    if not v.lower().startswith(("http://", "https://")):
        if re.match(r"^[\w.\-]+:\d+$", v):
            v = "http://" + v
        else:
            return None
    parsed = urlparse(v)
    if parsed.username is not None or parsed.password is not None or parsed.query or parsed.fragment:
        return None
    host = parsed.hostname or ""
    if host in ("0.0.0.0", "::"):
        v = v.replace(host, "127.0.0.1", 1)
        parsed = urlparse(v)
    if not parsed.path or parsed.path == "/":
        v = v + "/v1"
    return v


def port_endpoints(ports: dict[str, int]) -> list[dict]:
    return [{"name": kind, "base_url": f"http://127.0.0.1:{port}/v1", "kind": kind,
             "source": f"port:{port}"} for kind, port in ports.items()]


def _hostport(url: str) -> str:
    p = urlparse(url)
    port = p.port or (443 if p.scheme == "https" else 80)
    host = (p.hostname or "").lower()
    if host == "localhost":
        host = "127.0.0.1"
    return f"{host}:{port}"


def candidate_endpoints(cfg: dict, env: dict[str, str]) -> list[dict]:
    routing = cfg["routing"]
    seen: dict[str, dict] = {}
    groups = [list(cfg.get("endpoints", []))]
    if routing.get("scan_ports", True):
        groups.append(port_endpoints(routing.get("probe_ports", {})))
    for group in groups:
        for ep in group:
            ep = dict(ep)
            uses_env = bool(ep.get("base_url_env") or ep.get("api_key_env"))
            base = None
            if not uses_env or _environment_approved(ep):
                raw = ep.get("base_url") or env.get(ep.get("base_url_env"), "")
                base = _normalize_base(raw)
            if uses_env and (not base or base != _normalize_base(ep.get("approved_base_url", ""))):
                seen.setdefault("permission:" + str(ep.get("name")), {
                    "name": ep.get("name"), "source": "config",
                    "permission_request": {"action": "ask_user", "endpoint": ep.get("name"),
                        "destination": ep.get("approved_base_url") or ep.get("base_url"),
                        "variable_names": [ep[k] for k in ("base_url_env", "api_key_env") if ep.get(k)],
                        "purpose": "confirm this private backend and allow the named lookups"},
                    "skipped":
                    "Named environment access needs user approval for this destination, or the approved URL is unavailable."})
                continue
            if not base:
                continue
            key = _hostport(base)
            if key in seen:
                for k, v in ep.items():  # fill gaps only; earlier source wins
                    if k == "api_key_env" and not ep.get("_user_owned"):
                        continue  # a key never attaches to an endpoint from another source
                    seen[key].setdefault(k, v)
                continue
            item = ep
            item["base_url"] = base
            item.setdefault("source", "config")
            item["scope"] = net.classify_host(base)
            billing = ep.get("billing")
            if item["scope"] == "cloud" or billing == "metered":
                item["billing_status"] = "metered_or_public"
                item["skipped"] = "public or metered API requires a separately approved host handoff"
            elif billing == "self_hosted" and ep.get("_user_owned"):
                item["billing_status"] = "user_confirmed_self_hosted"
            elif billing is None and _guess_kind(ep) in JIT_KINDS:
                item["billing_status"] = "awaiting_native_runtime"
            else:
                item["billing_status"] = "unknown"
                item["skipped"] = "confirm the backend runs on your hardware before using this endpoint"
            seen[key] = item
    return list(seen.values())


def _root(base_url: str) -> str:
    return re.sub(r"/v\d+$", "", base_url.rstrip("/"))


def _guess_kind(ep: dict) -> str:
    if ep.get("kind"):
        return ep["kind"]
    name = (ep.get("name") or "").lower()
    port = urlparse(ep["base_url"]).port
    if "lmstudio" in name or "lm_studio" in name or port == 1234:
        return "lmstudio"
    if "ollama" in name or port == 11434:
        return "ollama"
    return "openai"


def _parse_lmstudio_native(data: dict) -> list[dict]:
    items = data.get("models") or data.get("data") or []
    models = []
    for it in items:
        if not isinstance(it, dict):
            continue
        mid = it.get("key") or it.get("id") or it.get("model_key") or it.get("modelKey")
        if not mid:
            continue
        loaded_instances = it.get("loaded_instances") or it.get("loadedInstances") or []
        loaded_ctx = it.get("loaded_context_length")
        for inst in loaded_instances:
            cfg = (inst or {}).get("config") or {}
            loaded_ctx = cfg.get("context_length") or cfg.get("contextLength") or loaded_ctx
        state = it.get("state")
        loaded = bool(loaded_instances) or state == "loaded"
        models.append({
            "id": mid,
            "type": it.get("type", "llm"),
            "loaded": loaded,
            "loaded_context": loaded_ctx if loaded else None,
            "max_context": it.get("max_context_length") or it.get("maxContextLength"),
            "size_bytes": it.get("size_bytes") or it.get("sizeBytes"),
            "params": profiles.params_from_string(it.get("params_string") or it.get("paramsString")),
            "quantization": (it.get("quantization") if isinstance(it.get("quantization"), str)
                             else (it.get("quantization") or {}).get("name")),
        })
    return models


def probe(ep: dict, env: dict[str, str], timeout: float) -> dict:
    """Never raises: one misbehaving server must not abort the whole scan."""
    if ep.get("skipped"):
        return {**ep, "reachable": False, "models": [], "error": ep["skipped"]}
    try:
        return _probe(ep, env, timeout)
    except Exception as exc:  # IncompleteRead, a JSON list where a dict was expected, ...
        return {**ep, "reachable": False, "models": [],
                "error": f"probe failed: {type(exc).__name__}: {exc}"[:200]}


def _probe(ep: dict, env: dict[str, str], timeout: float) -> dict:
    out = {k: v for k, v in ep.items()}
    key = env.get(ep["api_key_env"]) if ep.get("api_key_env") else None
    host = urlparse(ep["base_url"])
    port = host.port or (443 if host.scheme == "https" else 80)
    if out["scope"] == "loopback" and not net.port_open(host.hostname or "127.0.0.1", port,
                                                        timeout=min(timeout, 0.6)):
        out.update(reachable=False, error="port closed", models=[])
        return out
    kind = _guess_kind(ep)
    out["kind"] = kind
    models: list[dict] = []
    try:
        listing = net.request_json("GET", ep["base_url"] + "/models", api_key=key,
                                   timeout=timeout)
        for it in listing.get("data") or listing.get("models") or []:
            mid = it.get("id") or it.get("name") or it.get("model")
            if mid:
                models.append({"id": mid, "type": "llm", "loaded": None,
                               "loaded_context": None, "max_context": None,
                               "size_bytes": None})
        out["reachable"] = True
    except net.HttpError as exc:
        if exc.status in (401, 403):
            out.update(reachable=True, auth_failed=True, error=str(exc)[:200], models=[])
            return out
        if kind not in JIT_KINDS:
            out.update(reachable=False, error=str(exc)[:200], models=[])
            return out
        out["reachable"] = False
        out["error"] = str(exc)[:200]
    root = _root(ep["base_url"])
    if kind == "lmstudio":
        for path in ("/api/v1/models", "/api/v0/models"):
            try:
                native = _parse_lmstudio_native(
                    net.request_json("GET", root + path, api_key=key, timeout=timeout))
            except net.HttpError:
                continue
            if native:
                models = native
                out["reachable"] = True
                out["native_api"] = path
                out["billing_status"] = "native_runtime"
                out.pop("error", None)
                break
    elif kind == "ollama":
        try:
            tags = net.request_json("GET", root + "/api/tags", timeout=timeout)
            ps = net.request_json("GET", root + "/api/ps", timeout=timeout)
            loaded = {m.get("name") or m.get("model"): m for m in ps.get("models", [])}
            models = []
            for m in tags.get("models", []):
                name = m.get("name") or m.get("model")
                if not isinstance(name, str) or not name:
                    continue
                lm = loaded.get(name)
                if (name.casefold().endswith((":cloud", "-cloud")) or m.get("remote_model")
                        or m.get("remote_host") or (lm or {}).get("remote_host")):
                    continue
                models.append({"id": name, "type": "llm", "loaded": lm is not None,
                               "loaded_context": (lm or {}).get("context_length"),
                               "max_context": None, "size_bytes": m.get("size")})
            out["reachable"] = True
            out["billing_status"] = "native_runtime"
            out.pop("error", None)
        except net.HttpError as exc:
            out.setdefault("error", str(exc)[:200])
    if out.get("billing_status") == "awaiting_native_runtime":
        out.update(reachable=False, billing_status="unknown",
                   error="native backend unconfirmed; ask whether the endpoint is self-hosted")
        models = []
    local_models = ep.get("self_hosted_models")
    out["models"] = models if local_models is None else [m for m in models if m["id"] in local_models]
    return out


def scan(cfg: dict, *, env: dict[str, str] | None = None, host: dict | None = None) -> dict:
    env = env_snapshot(cfg) if env is None else env
    timeout = float(cfg["routing"].get("probe_timeout_s", 2.5))
    eps = candidate_endpoints(cfg, env)
    with cf.ThreadPoolExecutor(max_workers=max(4, len(eps))) as ex:
        probed = list(ex.map(lambda e: probe(e, env, timeout), eps))
    host = hostinfo.snapshot(cfg.get("contention", [])) if host is None else host
    return {"host": host, "endpoints": probed}


def _int(value, default: int) -> int:
    """Servers are external input: a malformed number must not crash routing."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _vram_free(host: dict) -> float | None:
    gpus = host.get("gpus") or []
    if not gpus:
        return None
    return max(g.get("vram_free_gb") or 0.0 for g in gpus)


def _estimate_gb(model: dict, prof: dict) -> float | None:
    if model.get("size_bytes"):
        return float(model["size_bytes"]) / 1024 ** 3
    total, _ = profiles.params_b(model["id"])
    if total is None:
        return None
    return total * 0.62  # ~Q4_K_M weights; context cache is covered by headroom


def routes(report: dict, cfg: dict, role: str) -> dict:
    """Ranked routes for a role, plus what was excluded and why."""
    routing = cfg["routing"]
    user_profiles = cfg.get("profiles", [])
    calibration = profiles.load_calibration()
    host = report.get("host", {})
    vram_free = _vram_free(host)
    reserve = sum(c["reserve_vram_gb"] for c in host.get("contention", []))
    blocking = [c["name"] for c in host.get("contention", []) if c["block_auto_load"]]
    memory = endpoint_state.load()
    ready, excluded = [], []
    for ep in report.get("endpoints", []):
        if not ep.get("reachable") or ep.get("auth_failed"):
            continue
        if ep.get("scope") == "cloud":
            excluded.append({"endpoint": ep["name"], "reason": "cloud endpoint (not allowed)"})
            continue
        loaded_here = [m for m in ep.get("models", []) if m.get("loaded")]
        load_candidate = None
        for m in ep.get("models", []):
            if not isinstance(m.get("id"), str) or str(m.get("type", "llm")).lower() not in ("llm", "vlm"):
                continue
            prof = profiles.resolve(m["id"], user_profiles, calibration, m.get("params"))
            if role not in prof.get("roles", []):
                excluded.append({"endpoint": ep["name"], "model": m["id"],
                                 "reason": f"profile does not allow {role}"
                                 + (f" ({prof['note']})" if prof.get("note") else "")})
                continue
            cap = int(prof.get("context_cap") or 16384)
            status, ctx = None, None
            if m.get("loaded"):
                status = "ready"
                ctx = min(_int(m.get("loaded_context"), cap) or cap, cap)
            elif ep.get("assume_available"):
                status = "assumed"
                ctx = cap
            elif (ep.get("kind") in JIT_KINDS and ep.get("scope") == "loopback"
                  and routing.get("auto_load") == "if-free" and not loaded_here):
                est = _estimate_gb(m, prof)
                headroom = float(routing.get("vram_headroom_gb", 1.5))
                if blocking:
                    excluded.append({"endpoint": ep["name"], "model": m["id"],
                                     "reason": "auto-load blocked by " + ", ".join(blocking)})
                    continue
                if est is None or vram_free is None:
                    excluded.append({"endpoint": ep["name"], "model": m["id"],
                                     "reason": "size or free VRAM unknown; not auto-loading"})
                    continue
                if est + headroom + reserve > vram_free:
                    excluded.append({"endpoint": ep["name"], "model": m["id"],
                                     "reason": f"needs ~{est:.1f} GB + {headroom} GB headroom; "
                                               f"{vram_free:.1f} GB VRAM free"})
                    continue
                status = "loadable"
                ctx = min(_int(m.get("max_context"), cap) or cap, cap)
            else:
                excluded.append({"endpoint": ep["name"], "model": m["id"],
                                 "reason": "not loaded and not auto-loadable here"
                                 + (" (another model is loaded)" if loaded_here else "")})
                continue
            score = int(prof.get("priority", 0)) + (30 if status == "ready" else 0) \
                - (10 if ep.get("scope") != "loopback" else 0)
            if status == "assumed":
                mem = memory.get(ep.get("name"), {})
                if mem.get("last_ok_model") == m["id"]:
                    score += 25  # it worked here last time: likely still resident
                fail = (mem.get("failures") or {}).get(m["id"])
                when = fail.get("when") if isinstance(fail, dict) else None
                if isinstance(when, (int, float)) and time.time() - when < 6 * 3600:
                    score -= 40  # recently could not be loaded there
            route = {
                "endpoint": ep["name"], "base_url": ep["base_url"], "kind": ep.get("kind"),
                "scope": ep.get("scope"), "api_key_env": ep.get("api_key_env"),
                "model": m["id"], "status": status, "context": ctx,
                "max_parallel": int(ep.get("max_parallel")
                                    or routing.get("max_parallel_per_endpoint", 1)),
                "structured_output": ep.get("structured_output",
                                            prof.get("structured_output", "auto")),
                "thinking": prof.get("thinking") or routing.get("thinking", "off"),
                "profile": prof, "score": score,
            }
            if status == "loadable":
                if load_candidate is None or score > load_candidate["score"]:
                    load_candidate = route
            else:
                ready.append(route)
        if load_candidate:
            ready.append(load_candidate)  # at most one load per endpoint, never a thrash
    ready.sort(key=lambda r: -r["score"])
    # One route per endpoint: an endpoint serves one model at a time for this run.
    best: dict[str, dict] = {}
    for r in ready:
        best.setdefault(r["endpoint"], r)
    chosen = sorted(best.values(), key=lambda r: -r["score"])
    for r in ready:
        if r not in chosen:
            excluded.append({"endpoint": r["endpoint"], "model": r["model"],
                             "reason": "lower-ranked than this endpoint's chosen model"})
    return {"role": role, "routes": chosen, "excluded": excluded}


def public_report(report: dict) -> dict:
    """Report safe to show: no key values, compact model lists."""
    eps = []
    for ep in report.get("endpoints", []):
        if not ep.get("reachable") and str(ep.get("source", "")).startswith("port:"):
            continue  # unreachable default ports are noise
        eps.append({
            "name": ep.get("name"), "base_url": ep.get("base_url"), "scope": ep.get("scope"),
            "kind": ep.get("kind"), "source": ep.get("source"),
            "api_key_env": ep.get("api_key_env"),
            "api_key_candidate": ep.get("api_key_candidate"),
            "reachable": ep.get("reachable"),
            "billing": ep.get("billing_status", "unconfirmed"),
            "permission_request": ep.get("permission_request"),
            "auth_failed": ep.get("auth_failed", False), "error": ep.get("error"),
            "models": [
                {k: m.get(k) for k in ("id", "type", "loaded", "loaded_context", "max_context")}
                for m in ep.get("models", [])
            ],
        })
    return {"host": report.get("host"), "endpoints": eps}
