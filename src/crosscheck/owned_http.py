"""Interrupt only sockets belonging to this worker and observe a local LM Studio drain."""
import http.client
import json
import shutil
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit

from . import runs

_lock = threading.Lock()
_connections = {}
_interrupted = False


def interrupt():
    global _interrupted
    with _lock:
        _interrupted = True
        pending = list(_connections.values())
        for sock, _, _, _ in pending:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
    return [(url, model, deadline) for _, url, model, deadline in pending]


def local_idle(url, model):
    dest = urlsplit(url)
    if dest.hostname not in ("127.0.0.1", "localhost", "::1") or not model:
        return False
    exe = shutil.which("lms")
    if not exe:
        return False

    def query(*args):
        data = subprocess.check_output([exe, *args, "--json"], timeout=2, stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(data)
    try:
        server = query("server", "status")
        if not server.get("running") or server.get("port") != (dest.port or 80):
            return False
        rows = query("ps")
        matches = [r for r in rows if r.get("identifier") == model]
        return bool(matches) and all(r.get("status") == "idle" for r in matches)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return False


def post(job_id, url, body, headers, timeout):
    from .net import HttpError
    dest = urlsplit(url)
    factory = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}[dest.scheme]
    conn = factory(dest.hostname, dest.port, timeout=timeout)
    deadline = time.monotonic() + timeout
    try:
        conn.connect()
        model = body.get("model") if isinstance(body, dict) else None
        with _lock:
            if _interrupted:
                raise HttpError(None, "run cancelled")
            with runs.guard(job_id):
                _connections[id(conn)] = (conn.sock, url, model, deadline)
        path = (dest.path or "/") + ("?" + dest.query if dest.query else "")
        conn.request("POST", path, json.dumps(body).encode(), headers)
        response = conn.getresponse()
        data = response.read()
        if response.status >= 300:
            raise HttpError(response.status, data[:500].decode("utf-8", "replace"))
        obj = json.loads(data) if data else {}
        if not isinstance(obj, dict):
            raise HttpError(response.status, "expected JSON object")
        return obj
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise HttpError(None, f"{type(exc).__name__}: {exc}") from None
    finally:
        # The engine holds its model slot until this function returns. On interruption,
        # keep that slot through observed idle or the original request deadline.
        with _lock:
            entry = _connections.pop(id(conn), None)
            interrupted = _interrupted
        conn.close()
        if interrupted and entry:
            while time.monotonic() < deadline and not local_idle(url, model):
                time.sleep(min(0.5, max(0, deadline - time.monotonic())))
