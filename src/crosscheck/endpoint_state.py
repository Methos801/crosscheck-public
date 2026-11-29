"""Per-endpoint memory across runs: which model last worked on an endpoint that cannot
report its load state (oMLX and other generic servers).

Asking such a server for a different model makes it load one, which can evict the model
the user is working with or fail outright (oMLX answered HTTP 507 when a second large
model would exceed the Mac's Metal memory cap). Preferring the model that already worked
keeps Crosscheck from thrashing remote memory.
"""
from __future__ import annotations

import json
import os
import tempfile
import time

from . import config as cfgmod
from . import ledger


def _path():
    return cfgmod.home_dir() / "endpoints.json"


def load() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):  # ValueError covers JSONDecodeError and UnicodeDecodeError
        return {}
    return data if isinstance(data, dict) else {}


def remember(endpoint: str, model: str, ok: bool, note: str = "") -> None:
    """Best effort. Read-modify-write happens under a lock so two processes (an MCP
    server and a CLI run) cannot drop each other's updates."""
    path = _path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with ledger.locked(path.parent, subdir=False):
            data = load()
            entry = data.setdefault(endpoint, {})
            if not isinstance(entry, dict):
                entry = data[endpoint] = {}
            if ok:
                entry["last_ok_model"] = model
                entry["last_ok"] = time.time()
            else:
                entry.setdefault("failures", {})[model] = {"when": time.time(),
                                                           "note": note[:300]}
            fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2)
                ledger.retry(lambda: os.replace(name, path))
            finally:
                if os.path.exists(name):
                    os.unlink(name)
    except (OSError, TimeoutError):
        pass  # routing still works without it
