"""Review ledger: append-only JSONL plus a small state file, both under <root>/.crosscheck.

Several processes touch these files at once (the MCP server's worker threads, a stop
hook, a second agent session), and the folder may sit inside OneDrive. So: a lock file
for every write, append-only records, atomic replace for state, and retries when Windows
or a sync client briefly holds a file.
"""
from __future__ import annotations

import contextlib
import json
import os
import time
import uuid
from pathlib import Path

TAIL_SCAN_BYTES = 1 << 20


def cc_dir(root: Path) -> Path:
    d = Path(root) / ".crosscheck"
    d.mkdir(parents=True, exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        try:
            gi.write_text("# Crosscheck working state (local to this machine)\n*\n!config.toml\n",
                          encoding="utf-8")
        except OSError:
            pass
    return d


def _try_lock(fd: int) -> bool:
    """Non-blocking exclusive OS lock on byte 0 of an open file. The kernel releases it
    when the holder closes the file or dies, so there is no stale-lock breaking (and no
    race in breaking one)."""
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def locked(root: Path, timeout: float = 15.0, subdir: bool = True):
    """Exclusive inter-process lock. subdir=True locks <root>/.crosscheck; False locks root
    itself (used for the per-user ~/.crosscheck folder). The lock file is permanent; the
    lock is the OS byte-range lock on it, not its existence."""
    lock = (cc_dir(root) if subdir else Path(root)) / ".lock"
    deadline = time.monotonic() + timeout
    fd = None
    while fd is None:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_RDWR)
        except PermissionError:  # a sync client or scanner briefly holding the file
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)
            continue
        # Never write to the lock file: Windows byte-range locks are mandatory, so a write
        # by one thread into a byte another holds fails with EACCES. Locking byte 0 of an
        # empty file is allowed (a range past EOF can be locked) and needs no content.
        if not _try_lock(fd):
            os.close(fd)
            fd = None
            if time.monotonic() > deadline:
                raise TimeoutError(f"could not lock {lock}")
            time.sleep(0.05)
    try:
        yield
    finally:
        _unlock(fd)
        os.close(fd)


def retry(fn, attempts: int = 20, delay: float = 0.1):
    for i in range(attempts):
        try:
            return fn()
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay)


def append(root: Path, record: dict) -> dict:
    record = dict(record)
    record.setdefault("id", uuid.uuid4().hex[:12])
    record.setdefault("ts", time.time())
    line = json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
    path = cc_dir(root) / "ledger.jsonl"

    def write():
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

    jid = os.environ.get("CROSSCHECK_WORKER_ID")
    if jid:
        from . import runs
    with (runs.guard(jid) if jid else contextlib.nullcontext()), locked(root):
        retry(lambda: _quarantine_torn_tail(path))
        ticket = record.get("ticket")
        if record.get("kind") == "review" and ticket:
            for prior in records(root):
                if prior.get("kind") == "review" and prior.get("ticket") == ticket:
                    raise ValueError(f"ticket {ticket} was already used; get a new packet")
        retry(write)
    return record


def _quarantine_torn_tail(path: Path) -> None:
    """A writer that crashed mid-line leaves an unterminated tail. Appending after it
    would glue the next record onto that fragment and lose it. Move the fragment to
    ledger.quarantine.jsonl and cut the ledger back to its last complete line. Called
    only under the writer lock. The fragment was never acknowledged: its append() never
    returned."""
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return
    if size == 0:
        return
    with open(path, "r+b") as fh:
        fh.seek(-1, os.SEEK_END)
        if fh.read(1) == b"\n":
            return
        # Find the last newline, however far back: the fragment may be larger than any
        # fixed window, and cutting at a guess would destroy acknowledged records.
        keep, pos = 0, size
        while pos > 0:
            step = min(pos, TAIL_SCAN_BYTES)
            pos -= step
            fh.seek(pos)
            chunk = fh.read(step)
            cut = chunk.rfind(b"\n")
            if cut != -1:
                keep = pos + cut + 1
                break
        fh.seek(keep)
        fragment = fh.read()
        with open(path.with_name("ledger.quarantine.jsonl"), "ab") as q:
            q.write(json.dumps({"quarantined": time.time(),
                                "fragment": fragment.decode("utf-8", "replace")}).encode() + b"\n")
            q.flush()
            os.fsync(q.fileno())
        fh.truncate(keep)
        fh.flush()
        os.fsync(fh.fileno())


def integrity(root: Path) -> dict:
    """Unreadable ledger lines and quarantined fragments, for the gate and the report."""
    d = Path(root) / ".crosscheck"
    bad = 0
    path = d / "ledger.jsonl"
    if path.is_file():
        text = retry(lambda: path.read_text(encoding="utf-8"))
        # Only complete lines count. An unterminated last line is an append in progress
        # (readers do not take the lock) or a torn write that the next append quarantines.
        complete = text[: text.rfind("\n") + 1] if "\n" in text else ""
        for line in complete.splitlines():
            if line.strip():
                try:
                    json.loads(line)
                except json.JSONDecodeError:
                    bad += 1
    q = d / "ledger.quarantine.jsonl"
    quarantined = 0
    if q.is_file():
        quarantined = sum(1 for x in q.read_text(encoding="utf-8").splitlines() if x.strip())
    return {"unreadable_lines": bad, "quarantined_lines": quarantined}


def records(root: Path) -> list[dict]:
    path = Path(root) / ".crosscheck" / "ledger.jsonl"
    if not path.is_file():
        return []
    out = []
    text = retry(lambda: path.read_text(encoding="utf-8"))
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue  # a torn final line from a crash is skipped, never fatal
    return out


def load_state(root: Path) -> dict:
    path = Path(root) / ".crosscheck" / "state.json"
    if not path.is_file():
        return {"sessions": {}}
    try:
        return json.loads(retry(lambda: path.read_text(encoding="utf-8")))
    except (json.JSONDecodeError, OSError):
        return {"sessions": {}}


def update_state(root: Path, mutate) -> dict:
    """Read-modify-write under the lock; mutate(state) edits in place."""
    with locked(root):
        state = load_state(root)
        mutate(state)
        path = cc_dir(root) / "state.json"
        tmp = path.with_suffix(f".{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(state, indent=2, sort_keys=True))
                fh.flush()
                os.fsync(fh.fileno())
            retry(lambda: os.replace(tmp, path))
        finally:
            tmp.unlink(missing_ok=True)
    return state


def latest_session(state: dict) -> tuple[str | None, dict]:
    sessions = state.get("sessions", {})
    if not sessions:
        return None, {}
    sid = max(sessions, key=lambda s: sessions[s].get("started", 0))
    return sid, sessions[sid]
