"""Recover review inputs and edit decisions across compaction; retain the verified receipt."""
from __future__ import annotations

from pathlib import Path
import hashlib
import sqlite3
import time
from contextlib import contextmanager

from . import config, engine, ledger, planner, runs


@contextmanager
def store():
    home = config.home_dir()
    home.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(home / "review-material-v1.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS packets (
            root TEXT, owner TEXT, ticket TEXT, digest TEXT, prompt TEXT,
            PRIMARY KEY(root,owner,ticket))""")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    finally:
        db.close()


def retain_packet(root, owner, ticket, prompt):
    digest = hashlib.sha256(prompt.encode()).hexdigest()
    with store() as db:
        db.execute("INSERT INTO packets VALUES(?,?,?,?,?)",
                   (str(root.resolve()), owner or "", ticket, digest, prompt))


def repair(root, session, target, before, after, action):
    """Persist the proposed edit before the coding agent touches the file."""
    target = planner.safe_path(root, target).relative_to(root).as_posix()
    if not all(isinstance(x, str) and x.strip() for x in (session, before, after, action)):
        raise ValueError("session, both fingerprints and repair description required")
    state = ledger.load_state(root)
    baseline = state.get("sessions", {}).get(session)
    if baseline is None:
        raise ValueError("unknown repair session")
    current = planner.fingerprint(root, target, planner.base_ref(root, baseline.get("head")))
    if current != before:
        raise ValueError("repair input changed before the intent was saved")
    return ledger.append(root, {"kind": "repair", "observed_before": current, "session": session, "file": target,
                                "before": before, "after": after, "action": action})


def worklist(root: Path, cfg, session):
    state = engine.status(root, cfg, session)
    session = state["scope"]["session_id"]
    records = ledger.records(root)
    ref = planner.base_ref(root, state["scope"]["base_commit"])
    repairs = []
    # A later intent can witness the output of an earlier repair before a further
    # edit changes those bytes. Preserve that observation across chat compaction.
    witnessed = set()
    for rec in reversed(records):
        if rec.get("session") != session or rec.get("kind") != "repair":
            continue
        rec = {**rec, "file": planner.safe_path(root, rec["file"]).relative_to(root).as_posix()}
        current = planner.fingerprint(root, rec["file"], ref)
        disposition = ("applied" if current == rec["after"] or (rec["file"], rec["after"]) in witnessed else
                       "pending" if current == rec["before"] else "inspect")
        repairs.append({**rec, "current": current, "disposition": disposition})
        if rec.get("observed_before"):
            witnessed.add((rec["file"], rec["observed_before"]))
    repairs.reverse()
    with store() as db:
        packets = [dict(row) for row in db.execute(
            "SELECT ticket,digest FROM packets WHERE root=? AND owner=? ORDER BY ticket",
            (str(root.resolve()), session or ""))]
    return {"session": session, "scope": state["requirements"]["scope_hash"],
            "missing": state["missing"], "findings": state["open_findings"],
            "repairs": repairs, "packets": packets}


def packet(root, session, ticket):
    with store() as db:
        row = db.execute("SELECT prompt FROM packets WHERE root=? AND owner=? AND ticket=?",
                         (str(root.resolve()), session, ticket)).fetchone()
    if not row:
        raise ValueError("no resumable packet for this owner and ticket")
    return row["prompt"]


def finalize(root, cfg, session, apply=False):
    pending = worklist(root, cfg, session)
    session = pending["session"]
    gate = engine.gate(root, cfg, session)
    if (gate["decision"] != "PASS" or gate["status"]["requirements"]["scope_hash"] != pending["scope"]
            or any(r["disposition"] != "applied" for r in pending["repairs"])):
        raise ValueError("verification or repair reconciliation outstanding")
    manifest = pending["packets"]
    with runs.database() as registry, store() as db:
        active = registry.execute("""SELECT w.id FROM workers w JOIN runs r ON r.id=w.run
            WHERE r.root=? AND r.session=? AND w.state='active'""",
            (str(root.resolve()), session)).fetchall()
        if active:
            raise ValueError("active review attempts must finish before cleanup")
        records = ledger.records(root)
        used = {r["ticket"] for r in records if r.get("kind") == "review" and r.get("ticket")}
        tickets = {r["ticket"]: r for r in records if r.get("kind") == "ticket"}
        scope_files = gate["status"]["scope"]["files"]
        for item in manifest:
            issued = tickets.get(item["ticket"])
            if issued is None:
                raise ValueError("missing ticket; material retained")
            if item["ticket"] in used or any(scope_files.get(f, {}).get("hash") != h
                                             for f, h in issued["subject"].items()):
                continue
            closed = registry.execute("""SELECT 1 FROM runs WHERE id=? AND root=? AND session=?
                                      AND (status!='active' OR deadline<=?)""",
                                      (issued.get("run_id"), str(root.resolve()), session, time.time())).fetchone()
            replacement = next((r for r in reversed(records) if r.get("kind") == "review"
                                and r["tier"] == issued["tier"] and r["subject"] == issued["subject"]
                                and r["ts"] >= issued["ts"]), None)
            if not closed or not replacement:
                raise ValueError("an unanswered current ticket still references a packet")
            item["superseded_by"] = replacement["id"]
        if not apply:
            return {"decision": "PASS", "scope": pending["scope"], "eligible": manifest}
        receipt = next((r for r in reversed(records) if r.get("kind") == "finalized"
                        and r.get("session") == session and r.get("scope") == pending["scope"]
                        and (not manifest or r.get("manifest") == manifest)), None)
        def confirm_current(expected=None):
            current = engine.gate(root, cfg, session)
            now = current.get("status", {})
            fingerprints = {f: meta["hash"] for f, meta in now.get("scope", {}).get("files", {}).items()}
            if (current["decision"] != "PASS" or now["requirements"]["scope_hash"] != pending["scope"]
                    or (expected is not None and expected != fingerprints)):
                raise ValueError("review scope changed during finalization; material retained")

        confirm_current()
        if receipt is None:
            receipt = ledger.append(root, {"kind": "finalized", "session": session,
                "scope": pending["scope"], "decision": "PASS", "manifest": manifest,
                "baseline": gate["status"]["scope"]["base_commit"],
                "fingerprints": {f: meta["hash"] for f, meta in scope_files.items()}})
        saved = next((r for r in ledger.records(root) if r.get("id") == receipt["id"]), None)
        if saved != receipt:
            raise IOError("receipt read-back failed")
        confirm_current(saved["fingerprints"])
        for item in manifest:
            db.execute("DELETE FROM packets WHERE root=? AND owner=? AND ticket=? AND digest=?",
                       (str(root.resolve()), session or "", item["ticket"], item["digest"]))
        confirm_current(saved["fingerprints"])
    return {"receipt": receipt["id"], "scope": pending["scope"], "cleaned": len(manifest)}
