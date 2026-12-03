"""Small HTTP helpers on the standard library.

Local, LAN and tailnet endpoints bypass any configured HTTP proxy: a corporate or
agent proxy cannot reach 127.0.0.1 or a 100.x tailnet address and would turn every
probe into a false "unreachable".
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
import urllib.error
import urllib.request
from urllib.parse import urlparse

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

TAILNET_V4 = ipaddress.ip_network("100.64.0.0/10")


class HttpError(Exception):
    def __init__(self, status: int | None, message: str):
        super().__init__(message)
        self.status = status


def classify_host(url: str) -> str:
    """Return loopback | lan | tailnet | cloud for an endpoint URL."""
    host = (urlparse(url).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost"):
        return "loopback"
    if host.endswith(".ts.net") or host.endswith(".tailscale.net"):
        return "tailnet"
    if host.endswith(".local") or host.endswith(".lan") or host.endswith(".home.arpa"):
        return "lan"
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:  # bare machine name such as "review-host"
            return "lan"
        return "cloud"
    if ip.is_loopback:
        return "loopback"
    if ip.version == 4 and ip in TAILNET_V4:
        return "tailnet"
    if ip.is_private or ip.is_link_local:
        return "lan"
    return "cloud"


def _opener(url: str):
    return _DIRECT


def request_json(method: str, url: str, *, body: dict | None = None,
                 api_key: str | None = None, timeout: float = 5.0) -> dict:
    job_id = os.environ.get("CROSSCHECK_WORKER_ID")
    if job_id and method.upper() != "GET":
        from . import runs
        with runs.guard(job_id):
            pass
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    if job_id and method.upper() == "POST":
        if classify_host(url) == "cloud":
            raise HttpError(None, "owned model dispatch requires a local or private endpoint; delegate this packet")
        from . import owned_http
        return owned_http.post(job_id, url, body, dict(req.header_items()), timeout)
    try:
        with _opener(url).open(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:500]
        except Exception:
            pass
        raise HttpError(exc.code, f"HTTP {exc.code}: {detail}") from None
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError,
            http.client.HTTPException, ValueError) as exc:
        # HTTPException covers IncompleteRead/RemoteDisconnected; ValueError a bad URL.
        raise HttpError(None, f"{type(exc).__name__}: {exc}") from None
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        raise HttpError(200, "response was not JSON") from None
    if not isinstance(data, dict):
        raise HttpError(200, f"expected a JSON object, got {type(data).__name__}")
    return data


def port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
