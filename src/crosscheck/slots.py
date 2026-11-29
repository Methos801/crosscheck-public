"""Machine-wide limits on concurrent local-model requests.

Every Crosscheck process on this machine (each MCP server a host starts, one per agent
session, plus CLI runs and the calibrator) takes a slot before it sends a review request,
and gives it back when the request ends. Slots are OS byte-range locks on files under
~/.crosscheck/slots, so they are shared across processes and threads, and the kernel frees
a slot when its holder exits or crashes: no stale slot can block anyone.

Two caps apply to each request: one for its endpoint (one server, keyed by base URL, so
two names for the same server share a cap) and one for the whole machine.
"""
from __future__ import annotations

import hashlib
import os
import random
import threading
import time
from pathlib import Path

from . import config as cfgmod
from . import ledger


def _dir() -> Path:
    d = cfgmod.home_dir() / "slots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def endpoint_key(base_url: str) -> str:
    norm = (base_url or "").strip().rstrip("/").lower()
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


class Lease:
    """Held slots. release() is idempotent; the slots are also freed if the process dies."""

    def __init__(self, fds: list[int], names: list[str]):
        self._fds = fds
        self.names = names
        self._lock = threading.Lock()

    def release(self) -> None:
        with self._lock:
            fds, self._fds = self._fds, []
        for fd in reversed(fds):
            ledger._unlock(fd)
            try:
                os.close(fd)
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()


def _take_one(prefix: str, count: int) -> tuple[int, str] | None:
    """Try each of `count` slot files once, in random order so waiters spread out."""
    d = _dir()
    order = list(range(max(1, count)))
    random.shuffle(order)
    for i in order:
        path = d / f"{prefix}.{i}.lock"
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_RDWR)
        except OSError:  # a scanner or sync client holding the file: try the next one
            continue
        if ledger._try_lock(fd):
            return fd, path.name
        os.close(fd)
    return None


def try_acquire(base_url: str, per_endpoint: int, total: int) -> Lease | None:
    """One attempt: an endpoint slot, then a machine slot. All or nothing. Endpoint first,
    so requests queued behind a busy server never hold one of the machine slots that a
    request for an idle server could use."""
    ep = _take_one("ep-" + endpoint_key(base_url), per_endpoint)
    if ep is None:
        return None
    got = _take_one("all", total)
    if got is None:
        ledger._unlock(ep[0])
        os.close(ep[0])
        return None
    return Lease([ep[0], got[0]], [ep[1], got[1]])


def acquire(base_url: str, per_endpoint: int, total: int, wait_s: float,
            stop: threading.Event | None = None) -> Lease | None:
    """Wait up to wait_s for both slots. None means the machine is busy (other sessions'
    reviews hold the slots) or `stop` was set; the caller should hand the work elsewhere
    rather than queue behind them."""
    deadline = time.monotonic() + max(0.0, wait_s)
    while True:
        lease = try_acquire(base_url, per_endpoint, total)
        if lease is not None:
            return lease
        if time.monotonic() >= deadline or (stop is not None and stop.is_set()):
            return None
        time.sleep(0.15 + random.random() * 0.25)


def in_use(base_url: str | None = None, per_endpoint: int = 0, total: int = 0) -> dict:
    """How many slots are held right now (probe by trying each lock). For crosscheck_scan
    and tests; never holds anything after returning."""
    def held(prefix: str, count: int) -> int:
        n = 0
        d = _dir()
        for i in range(count):
            path = d / f"{prefix}.{i}.lock"
            if not path.exists():
                continue
            try:
                fd = os.open(str(path), os.O_RDWR)
            except OSError:
                n += 1
                continue
            try:
                if ledger._try_lock(fd):
                    ledger._unlock(fd)
                else:
                    n += 1
            finally:
                os.close(fd)
        return n
    out = {"machine": held("all", total), "machine_cap": total}
    if base_url:
        out["endpoint"] = held("ep-" + endpoint_key(base_url), per_endpoint)
        out["endpoint_cap"] = per_endpoint
    return out
