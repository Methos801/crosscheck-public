"""Durable, per-user authority for model work across MCP and CLI processes."""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .config import home_dir

LEASE_SECONDS = 300
MAX_BACKGROUND_SECONDS = 24 * 3600


@contextmanager
def database():
    directory = home_dir()
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "review-runs-v1.sqlite3", timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS turns (
            session TEXT, turn TEXT, closed INTEGER DEFAULT 0,
            PRIMARY KEY(session, turn))""")
        db.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, root TEXT NOT NULL, session TEXT NOT NULL,
            turn TEXT NOT NULL, secret TEXT NOT NULL, mode TEXT NOT NULL,
            deadline REAL NOT NULL, status TEXT NOT NULL, report TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS workers (
            id TEXT PRIMARY KEY, run TEXT NOT NULL, request TEXT NOT NULL,
            state TEXT NOT NULL, seen REAL NOT NULL, report TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS workers_by_run ON workers(run,state)")
        db.execute("CREATE TABLE IF NOT EXISTS cursors (job TEXT PRIMARY KEY, seen INTEGER)")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _expire(db):
    db.execute("""UPDATE runs SET status='expired'
                  WHERE status='active' AND deadline<=?""", (time.time(),))


def create(root: Path, session: str, turn: str, background_seconds: int = 0):
    """Create a run before staging work. The returned credential is owner-only."""
    if not session or not turn:
        raise ValueError("session and turn are required")
    if not 0 <= background_seconds <= MAX_BACKGROUND_SECONDS:
        raise ValueError("background duration outside supported range")
    run_id = uuid.uuid4().hex
    token = secrets.token_urlsafe(32)
    mode = "background" if background_seconds else "attached"
    with database() as db:
        if db.execute("SELECT 1 FROM turns WHERE session=? AND turn=? AND closed=1",
                      (session, turn)).fetchone():
            raise ValueError("this turn already ended")
        db.execute("INSERT OR IGNORE INTO turns(session,turn) VALUES(?,?)", (session, turn))
        db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?)",
                   (run_id, str(root.resolve()), session, turn, _digest(token), mode,
                    time.time() + (background_seconds or LEASE_SECONDS), "active", "{}"))
    return {"run_id": run_id, "owner_token": token, "mode": mode}


def close_turn(session: str, turn: str):
    """Persist a tombstone even when a delayed child has not registered yet."""
    if not session or not turn:
        return
    with database() as db:
        db.execute("INSERT INTO turns VALUES(?,?,1) ON CONFLICT(session,turn) DO UPDATE SET closed=1", (session, turn))
        db.execute("""UPDATE runs SET status='cancelled' WHERE session=? AND turn=?
                      AND mode='attached' AND status='active'""", (session, turn))


def _row(db, run_id):
    row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if row is None:
        raise ValueError("unknown run")
    return row


def authorize(run_id: str, root: Path, session: str, token: str, *, renew=False):
    """Read-only inspection and worker progress never renew an owner lease."""
    with database() as db:
        _expire(db)
        row = _row(db, run_id)
        if (row["root"] != str(root.resolve()) or row["session"] != session
                or not secrets.compare_digest(row["secret"], _digest(token))):
            raise ValueError("run ownership does not match")
        if row["status"] != "active":
            raise ValueError("run is " + row["status"])
        if renew and row["mode"] == "attached":
            db.execute("UPDATE runs SET deadline=? WHERE id=?",
                       (time.time() + LEASE_SECONDS, run_id))


def status(run_id: str):
    with database() as db:
        _expire(db)
        row = dict(_row(db, run_id))
    del row["secret"]
    row["report"] = json.loads(row["report"])
    return row


def list_runs():
    with database() as db:
        _expire(db)
        rows = db.execute("""SELECT id,root,session,turn,mode,deadline,status FROM runs
                             ORDER BY rowid DESC LIMIT 100""").fetchall()
    return [dict(row) for row in rows]


def cancel(run_id: str):
    with database() as db:
        _expire(db)
        _row(db, run_id)
        db.execute("UPDATE runs SET status='cancelled' WHERE id=? AND status='active'",
                   (run_id,))
    return status(run_id)


def reserve(run_id, root, session, token, tier, files, inference="auto"):
    """Atomically join duplicate requests or reserve the next stage."""
    if inference not in ("auto", "host"):
        raise ValueError("inference must be auto or host")
    payload = [tier, sorted(set(files or ()))]
    if inference == "host":
        payload.append(inference)
    request = json.dumps(payload)
    with database() as db:
        row = _row(db, run_id)
        if row["root"] != str(root.resolve()) or row["session"] != session:
            raise ValueError("run ownership does not match")
        if not secrets.compare_digest(row["secret"], _digest(token)):
            raise ValueError("invalid owner credential")
        if row["status"] != "active" or row["deadline"] <= time.time():
            raise ValueError("run has expired or closed")
        active = db.execute("SELECT * FROM workers WHERE run=? AND state='active'",
                            (run_id,)).fetchone()
        if active and active["seen"] + 60 < time.time():
            db.execute("UPDATE workers SET state='lost' WHERE id=?", (active["id"],))
            active = None
        if active:
            if active["request"] == request:
                return active["id"], False
            raise ValueError("another stage is running; resume after it returns")
        job_id = uuid.uuid4().hex
        db.execute("INSERT INTO workers VALUES(?,?,?,'active',?,?)",
                   (job_id, run_id, request, time.time(), "{}"))
        return job_id, True


def worker_status(job_id):
    with database() as db:
        db.execute("UPDATE workers SET state='lost' WHERE id=? AND state='active' AND seen<?",
                   (job_id, time.time() - 60))
        row = db.execute("""SELECT w.*, r.status AS owner_status, r.deadline, r.root, r.session
                            FROM workers w JOIN runs r ON r.id=w.run WHERE w.id=?""",
                         (job_id,)).fetchone()
    if row is None:
        raise ValueError("unknown job")
    result = dict(row)
    result["report"] = json.loads(result["report"])
    if result["owner_status"] == "active" and result["deadline"] <= time.time():
        result["owner_status"] = "expired"
    return result


def publish(job_id, report=None, state="active"):
    """Checkpoint progress without granting additional dispatch time."""
    encoded = json.dumps(report) if report is not None else None
    with database() as db:
        changed = db.execute("""UPDATE workers SET state=?,seen=?,report=COALESCE(?,report)
                      WHERE id=? AND state='active'""", (state, time.time(), encoded, job_id))
        if encoded is not None and changed.rowcount:
            db.execute("""UPDATE runs SET report=? WHERE id=(SELECT run FROM workers WHERE id=?)
                          AND status='active'""", (encoded, job_id))


def guard(job_id):
    from contextlib import contextmanager

    @contextmanager
    def admitted():
        with database() as db:
            row = db.execute("""SELECT r.status,r.deadline,w.state FROM workers w
                                JOIN runs r ON r.id=w.run WHERE w.id=?""", (job_id,)).fetchone()
            if not row or row["status"] != "active" or row["state"] != "active" or row["deadline"] <= time.time():
                raise ValueError("review authority expired or cancelled")
            yield
    return admitted()


def jobs(run_id):
    with database() as db:
        _row(db, run_id)
        ids = [r[0] for r in db.execute("SELECT id FROM workers WHERE run=? ORDER BY rowid", (run_id,))]
    return [worker_status(j) for j in ids]


def has_turn(session):
    if not session:
        return False
    with database() as db:
        return db.execute("SELECT 1 FROM turns WHERE session=? LIMIT 1", (session,)).fetchone() is not None


def opened_turn(session, turn):
    with database() as db:
        db.execute("INSERT OR IGNORE INTO turns(session,turn) VALUES(?,?)", (session, turn))

def cursor(job, advance=None):
    """Atomic default delivery offset; explicit cursors support independent readers."""
    with database() as db:
        row = db.execute("SELECT seen FROM cursors WHERE job=?", (job,)).fetchone()
        old = row[0] if row else 0
        if advance is not None and advance > old:
            db.execute("INSERT INTO cursors VALUES(?,?) ON CONFLICT(job) DO UPDATE SET seen=excluded.seen",
                       (job, advance))
        return old


@contextmanager
def active_owner(run_id):
    """Serialize acceptance of delegated evidence against cancellation."""
    with database() as db:
        row = _row(db, run_id)
        if row["status"] != "active" or row["deadline"] <= time.time():
            raise ValueError("delegated run expired or cancelled")
        yield
